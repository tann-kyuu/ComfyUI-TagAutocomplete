"""SQLite backed tag lookup for ComfyUI-TagAutocomplete.

Three candidate sets are merged and ranked by post count:

* exact     - ``name = ?`` (boosted, see ``EXACT_BOOST``)
* prefix    - range scan on the clustered primary key ``name``
* word-start - ``MATCH '"_<q>"'`` on the trigram index, so typing a *given* name
  finds the family-name-first tag too (``reimu`` -> ``hakurei_reimu``,
  ``miku`` -> ``hatsune_miku``)

Only if those still leave empty slots, an anywhere-in-the-name (trigram)
substring match fills the rest.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading

CATEGORY_NAMES = {
    0: "general",
    1: "artist",
    2: "invalid",
    3: "copyright",
    4: "character",
    5: "meta",
    6: "deprecated",
}

DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tags.sqlite3")

# An exact tag name gets at least this score: typing a complete rare tag still surfaces
# it, while an 80k-post character tag outranks a 1-post junk tag with the same name.
EXACT_BOOST = 1000

_WHITESPACE = re.compile(r"\s+")


def normalize_query(query: str, underscore: bool = True) -> str:
    """Booru tags use ``_`` instead of spaces; accept either."""
    q = (query or "").strip()
    if not q:
        return ""
    q = q.replace("\\", "")  # escaped parens from prompt syntax
    if underscore:
        q = _WHITESPACE.sub("_", q)
    return q.lower()


class TagSearch:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or DEFAULT_DB
        self.error: str | None = None
        self.total = 0
        self.has_fts = False
        self.meta: dict[str, str] = {}
        self._lock = threading.Lock()
        self._con: sqlite3.Connection | None = None
        self._open()

    # ------------------------------------------------------------------ setup
    def _open(self) -> None:
        if not os.path.isfile(self.db_path):
            self.error = f"tag database not found: {self.db_path}"
            return
        try:
            uri = "file:" + self.db_path.replace("\\", "/") + "?mode=ro"
            con = sqlite3.connect(uri, uri=True, check_same_thread=False)
            con.execute("PRAGMA mmap_size = 268435456")
            self.total = con.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
            self.has_fts = (
                con.execute(
                    "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name = 'tags_fts'"
                ).fetchone()
                is not None
            )
            try:  # optional, older databases do not have it
                self.meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            except sqlite3.Error:
                self.meta = {}
            self._con = con
        except sqlite3.Error as exc:  # pragma: no cover - depends on user install
            self.error = f"failed to open tag database: {exc}"
            self._con = None

    def close(self) -> None:
        with self._lock:
            if self._con is not None:
                self._con.close()
                self._con = None

    def stats(self) -> dict:
        return {
            "db": self.db_path,
            "total": self.total,
            "substring_index": self.has_fts,
            "meta": self.meta,
            "error": self.error,
        }

    # ----------------------------------------------------------------- search
    def search(
        self,
        query: str,
        limit: int = 20,
        underscore: bool = True,
        substring: bool = True,
    ) -> list[dict]:
        if self._con is None:
            return []
        q = normalize_query(query, underscore)
        if not q:
            return []
        try:
            limit = max(1, min(int(limit), 100))
        except (TypeError, ValueError):
            limit = 20
        try:
            with self._lock:
                return self._search(q, limit, substring)
        except sqlite3.Error:
            return []

    def _search(self, q: str, limit: int, substring: bool) -> list[dict]:
        con = self._con
        assert con is not None

        # name -> {"name", "count", "category", "score"}
        found: dict[str, dict] = {}
        depth = max(limit * 2, 40)
        escaped = q.replace('"', '""')

        def collect(sql: str, params: tuple, boost: bool = False) -> None:
            for name, count, category in con.execute(sql, params):
                score = max(int(count), EXACT_BOOST) if boost else int(count)
                prev = found.get(name)
                if prev is None:
                    found[name] = {
                        "name": name,
                        "count": int(count),
                        "category": int(category),
                        "score": score,
                    }
                elif score > prev["score"]:
                    prev["score"] = score

        # 1) exact hit - boosted so a 2-post tag with the right name still shows up,
        #    but a 80k-post character tag outranks a junk exact match
        collect("SELECT name, count, category FROM tags WHERE name = ?", (q,), boost=True)

        # 2) prefix match (B-tree range scan on the clustered key)
        collect(
            "SELECT name, count, category FROM tags"
            " WHERE name >= ? AND name < ?"
            " ORDER BY count DESC, name LIMIT ?",
            (q, q + "\uffff", depth),
        )

        # 3) word-start match: "_q..." so that typing a *given* name finds the
        #    family-name-first tag too   (reimu -> hakurei_reimu, miku -> hatsune_miku)
        #    the trigram index makes this a plain substring lookup.
        if self.has_fts and len(q) >= 2:
            try:
                collect(
                    "SELECT name, count, category FROM tags_fts"
                    " WHERE tags_fts MATCH ?"
                    " ORDER BY count DESC, name LIMIT ?",
                    ('"_' + escaped + '"', depth),
                )
            except sqlite3.Error:
                pass

        ranked = sorted(found.values(), key=lambda r: (-r["score"], r["name"]))[:limit]

        # 4) only if there is still room: anywhere-in-the-name match
        if substring and self.has_fts and len(q) >= 3 and len(ranked) < limit:
            seen = {r["name"] for r in ranked}
            try:
                rows = con.execute(
                    "SELECT name, count, category FROM tags_fts"
                    " WHERE tags_fts MATCH ?"
                    " ORDER BY count DESC, name LIMIT ?",
                    ('"' + escaped + '"', limit),
                )
                for name, count, category in rows:
                    if name in seen or len(ranked) >= limit:
                        continue
                    seen.add(name)
                    ranked.append({"name": name, "count": int(count), "category": int(category)})
            except sqlite3.Error:
                pass

        return [
            {"name": r["name"], "count": r["count"], "category": r["category"]}
            for r in ranked
        ]


if __name__ == "__main__":  # tiny CLI for debugging: python tag_db.py long_h
    import sys

    db = TagSearch(sys.argv[2] if len(sys.argv) > 2 else None)
    print(db.stats())
    for row in db.search(" ".join(sys.argv[1:]) if len(sys.argv) > 1 else "long_h", limit=15):
        print(f"{row['count']:>10,}  {CATEGORY_NAMES.get(row['category'], row['category']):<10} {row['name']}")
