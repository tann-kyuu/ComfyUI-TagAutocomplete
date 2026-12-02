"""ComfyUI-TagAutocomplete

Tab completion for prompt textareas, powered by a local SQLite index of the
Gelbooru tag list (~1.4M tags).  No nodes are added - this is a pure frontend
extension plus two small HTTP endpoints.

Build / refresh the tag database with::

    python scripts/build_db.py gelbooru_tags.jsonl

The database lives in ``data/tags.sqlite3`` (override with the
``TAG_AUTOCOMPLETE_DB`` environment variable).
"""

from __future__ import annotations

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.append(_HERE)

try:  # loaded as a normal package (ComfyUI)
    from .tag_db import CATEGORY_NAMES, TagSearch
except ImportError:  # loaded as a plain module by some managers
    from tag_db import CATEGORY_NAMES, TagSearch  # type: ignore[no-redef]

WEB_DIRECTORY = "./web"
NODE_CLASS_MAPPINGS: dict[str, type] = {}
NODE_DISPLAY_NAME_MAPPINGS: dict[str, str] = {}
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]

TAG_DB_PATH = os.environ.get("TAG_AUTOCOMPLETE_DB") or os.path.join(_HERE, "data", "tags.sqlite3")


def _apply_pending_db(live_path: str) -> None:
    """Swap in ``data/pending.sqlite3`` if one is waiting.

    Rebuilding the database while ComfyUI runs is impossible on Windows (the
    sqlite file is mapped by the running process), so ``scripts/build_db.py``
    can drop the fresh file next to the live one and it gets installed here on
    the next start - before the database is opened.
    """
    pending = os.path.join(os.path.dirname(live_path), "pending.sqlite3")
    if not os.path.isfile(pending):
        return
    try:
        os.replace(pending, live_path)
        print(f"[TagAutocomplete] installed pending tag database -> {live_path}")
    except OSError as exc:
        print(f"[TagAutocomplete] could not install {pending}: {exc}")


_apply_pending_db(TAG_DB_PATH)
SEARCH = TagSearch(TAG_DB_PATH)


def _status_line() -> str:
    stats = SEARCH.stats()
    if stats["error"]:
        return (
            f"[TagAutocomplete] WARNING: {stats['error']}\n"
            f"[TagAutocomplete]          run: python scripts/build_db.py <tag dump>"
        )
    size = os.path.getsize(stats["db"]) / (1024 * 1024)
    return (
        f"[TagAutocomplete] {stats['total']:,} tags loaded "
        f"({size:.0f} MB, substring index: {'yes' if stats['substring_index'] else 'no'})"
    )


try:
    from aiohttp import web
    from server import PromptServer

    routes = PromptServer.instance.routes

    @routes.get("/tagautocomplete/stats")
    async def tagac_stats(request):  # noqa: ANN001
        payload = SEARCH.stats()
        payload["categories"] = CATEGORY_NAMES
        return web.json_response(payload, headers={"Cache-Control": "no-store"})

    @routes.get("/tagautocomplete/search")
    async def tagac_search(request):  # noqa: ANN001
        raw = (request.query.get("q") or "").strip()[:128]
        try:
            limit = int(request.query.get("limit", 20))
        except (TypeError, ValueError):
            limit = 20
        substring = (request.query.get("substring", "1") or "1").lower() not in ("0", "false", "no")
        started = time.perf_counter()
        tags = SEARCH.search(raw, limit=limit, substring=substring)
        return web.json_response(
            {
                "q": raw,
                "tags": tags,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            },
            headers={"Cache-Control": "no-store"},
        )

    print(_status_line())
except Exception as exc:  # pragma: no cover - only when imported outside ComfyUI
    print(f"[TagAutocomplete] routes not registered ({exc}); {_status_line()}")
