#!/usr/bin/env python3
"""Build the SQLite tag database used by ComfyUI-TagAutocomplete.

Supported inputs
----------------
* JSONL  - Gelbooru API dump, one object per line
           (keys: tag_id / tag_name / post_count / category_id)
* CSV    - header is auto-detected (name|tag|tag_name / count|post_count / type|category_id)
* TXT    - one tag per line, optionally "tag,count" or "tag,count,category"

Examples
--------
    python scripts/build_db.py gelbooru_tags.jsonl
    python scripts/build_db.py gelbooru_tags.csv --min-count 3
    python scripts/build_db.py tags.txt --format txt --no-fts
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import sqlite3
import sys
import time

CATEGORY_NAMES = {
    0: "general",
    1: "artist",
    2: "invalid",
    3: "copyright",
    4: "character",
    5: "meta",
    6: "deprecated",
}

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.normpath(os.path.join(HERE, "..", "data", "tags.sqlite3"))


def log(msg: str) -> None:
    print(msg, flush=True)


def guess_format(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jsonl", ".json", ".ndjson"):
        return "jsonl"
    if ext in (".csv", ".tsv"):
        return "csv"
    if ext in (".txt",):
        return "txt"
    # sniff
    with open(path, encoding="utf-8", errors="replace") as f:
        first = f.readline()
    if first.lstrip().startswith("{"):
        return "jsonl"
    if "," in first and any(c.isdigit() for c in first):
        return "csv"
    return "txt"


def clean_name(raw, unescape: bool = True) -> str:
    if raw is None:
        return ""
    name = html.unescape(str(raw)) if unescape else str(raw)
    name = name.strip()
    # tag names never contain whitespace in a booru dump; collapse anyway
    name = " ".join(name.split())
    if not name:
        return ""
    if any(ch in name for ch in "\x00\r\n\t"):
        return ""
    return name.replace(" ", "_")


def iter_jsonl(path: str):
    """Yield (id, name, count, category)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(d, dict):
                continue
            name = d.get("tag_name") or d.get("name") or d.get("tag") or ""
            tid = d.get("tag_id", d.get("id"))
            count = d.get("post_count", d.get("count", 0)) or 0
            cat = d.get("category_id", d.get("type", d.get("category", 0)))
            yield (tid, name, count, cat)


def iter_csv(path: str):
    delim = "\t" if path.lower().endswith(".tsv") else ","
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f, delimiter=delim)
        try:
            header = next(reader)
        except StopIteration:
            return
        header = [h.strip().lower() for h in header]

        def idx(*cands, default=None):
            for c in cands:
                if c in header:
                    return header.index(c)
            return default

        i_name = idx("tag_name", "name", "tag", "tags", default=0)
        i_count = idx("post_count", "count", "posts", "total", default=1)
        i_cat = idx("category_id", "type", "category", "cat", default=None)
        i_id = idx("tag_id", "id", default=None)

        for row in reader:
            if not row:
                continue
            try:
                name = row[i_name]
                count = int(float(row[i_count])) if i_count is not None and len(row) > i_count else 0
                cat = int(float(row[i_cat])) if i_cat is not None and len(row) > i_cat else 0
                tid = int(row[i_id]) if i_id is not None and len(row) > i_id else None
            except (ValueError, IndexError):
                continue
            yield (tid, name, count, cat)


def iter_txt(path: str):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            name = parts[0]
            try:
                count = int(parts[1]) if len(parts) > 1 and parts[1] else 0
            except ValueError:
                count = 0
            try:
                cat = int(parts[2]) if len(parts) > 2 and parts[2] else 0
            except ValueError:
                cat = 0
            yield (None, name, count, cat)


def build(
    input_path: str,
    out_path: str,
    fmt: str,
    min_count: int = 1,
    fts_min_count: int = 20,
    keep_deprecated: bool = False,
    fts: bool = True,
    unescape: bool = True,
    batch: int = 20000,
) -> int:
    t0 = time.time()
    if os.path.exists(out_path):
        os.remove(out_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    rows = {"jsonl": iter_jsonl, "csv": iter_csv, "txt": iter_txt}[fmt](input_path)
    source = 0
    kept = 0
    out_of_range = 0

    con = sqlite3.connect(out_path)
    con.execute("PRAGMA journal_mode = OFF")
    con.execute("PRAGMA synchronous = OFF")
    con.execute("PRAGMA cache_size = -262144")  # 256 MB page cache
    con.execute(
        "CREATE TABLE tags ("
        " name TEXT COLLATE NOCASE NOT NULL,"
        " count INTEGER NOT NULL DEFAULT 0,"
        " category INTEGER NOT NULL DEFAULT 0,"
        " PRIMARY KEY (name)) WITHOUT ROWID"
    )

    insert_sql = (
        "INSERT INTO tags (name, count, category) VALUES (?, ?, ?)"
        " ON CONFLICT(name) DO UPDATE SET count = MAX(count, excluded.count)"
    )
    buf: list[tuple[str, int, int]] = []

    def flush() -> None:
        if buf:
            con.executemany(insert_sql, buf)
            con.commit()
            buf.clear()

    for _tid, raw_name, count, cat in rows:
        source += 1
        name = clean_name(raw_name, unescape)
        if not name:
            continue
        if int(count) < min_count:
            out_of_range += 1
            continue
        if not keep_deprecated and int(cat) == 6:
            out_of_range += 1
            continue
        buf.append((name, int(count), int(cat)))
        kept += 1
        if len(buf) >= batch:
            flush()
            if source % (batch * 10) == 0:
                log(f"  parsed {source:,} rows -> keeping {kept:,}  ({time.time() - t0:.0f}s)")
    flush()

    log(f"[1/4] parsed {source:,} rows, keeping {kept:,} (dropped {out_of_range:,} by count/category filter)")

    # the clustered primary key doubles as the name index, so something like
    # "WHERE name >= ? AND name < ?" is a plain range scan on the table itself
    total_rows = con.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
    if total_rows != kept:
        log(f"      merged {kept - total_rows:,} duplicate tag names")
    con.commit()
    log(f"[2/4] indexed {total_rows:,} tags ({time.time() - t0:.0f}s)")

    if fts:
        con.execute(
            "CREATE VIRTUAL TABLE tags_fts USING fts5("
            " name, count UNINDEXED, category UNINDEXED, tokenize='trigram')"
        )
        con.execute(
            "INSERT INTO tags_fts (name, count, category)"
            " SELECT name, count, category FROM tags WHERE count >= ?",
            (fts_min_count,),
        )
        con.execute("INSERT INTO tags_fts (tags_fts) VALUES ('optimize')")
        log(f"[3/4] built trigram index for tags with count >= {fts_min_count} ({time.time() - t0:.0f}s)")
    else:
        log("[3/4] skipped trigram index")

    con.commit()
    total = con.execute("SELECT COUNT(*) FROM tags").fetchone()[0]

    # small key/value metadata so clients (and the release script) know what this file is
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID")
    con.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        [
            ("source", os.path.basename(input_path)),
            ("source_format", fmt),
            ("built_at", time.strftime("%Y-%m-%dT%H:%M:%S")),
            ("tag_count", str(total)),
            ("min_count", str(min_count)),
            ("fts_min_count", str(fts_min_count if fts else 0)),
            ("schema", "2"),
        ],
    )
    con.commit()
    con.execute("ANALYZE")
    con.execute("VACUUM")
    con.close()

    size = os.path.getsize(out_path) / (1024 * 1024)
    log(f"[4/4] wrote {out_path}  ({total:,} tags, {size:.0f} MB, {time.time() - t0:.0f}s)")
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the ComfyUI-TagAutocomplete SQLite tag database.")
    ap.add_argument("input", help="jsonl / csv / txt tag dump")
    ap.add_argument("-o", "--out", default=DEFAULT_OUT, help=f"output sqlite file (default: {DEFAULT_OUT})")
    ap.add_argument("-f", "--format", choices=["jsonl", "csv", "txt"], default=None, help="input format (auto)")
    ap.add_argument("--min-count", type=int, default=1, help="drop tags with fewer posts (default: 1)")
    ap.add_argument("--fts-min-count", type=int, default=20,
                    help="only index tags with at least this many posts for substring search (default: 20)")
    ap.add_argument("--keep-deprecated", action="store_true", help="keep deprecated tags (category 6)")
    ap.add_argument("--no-fts", action="store_true", help="skip the substring (trigram) index")
    ap.add_argument(
        "--no-unescape",
        action="store_true",
        help="do not html.unescape tag names (use for already-clean dumps, otherwise "
        "re-importing an existing db double-unescapes a handful of tags)",
    )
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        log(f"input not found: {args.input}")
        return 1

    fmt = args.format or guess_format(args.input)
    log(f"input   : {args.input} ({fmt})")
    log(f"output  : {args.out}")
    build(
        args.input,
        args.out,
        fmt,
        min_count=max(0, args.min_count),
        fts_min_count=max(0, args.fts_min_count),
        keep_deprecated=args.keep_deprecated,
        fts=not args.no_fts,
        unescape=not args.no_unescape,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
