#!/usr/bin/env python3
"""Download the complete Gelbooru tag list to JSONL (resumable).

Gelbooru requires an account API key nowadays:

    https://gelbooru.com/index.php?page=account&s=options    ->  API Key / User ID

Usage
-----
    set GELBOORU_API_KEY=xxx
    set GELBOORU_USER_ID=12345
    python scripts/fetch_gelbooru_tags.py -o data/gelbooru_tags.jsonl

Re-running the same command resumes after the last downloaded tag id.
Then build the index:  python scripts/build_db.py data/gelbooru_tags.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://gelbooru.com/index.php"


def last_tag_id(path: str) -> int:
    if not os.path.isfile(path):
        return 0
    last = 0
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - 65536))
        tail = f.read().decode("utf-8", "replace").strip().splitlines()
    for line in reversed(tail):
        try:
            last = int(json.loads(line)["tag_id"])
            break
        except Exception:
            continue
    return last


def request_page(api_key: str, user_id: str, after_id: int, limit: int) -> list[dict]:
    params = {
        "page": "dapi",
        "s": "tag",
        "q": "index",
        "json": "1",
        "limit": str(limit),
        "after_id": str(after_id),
        "orderby": "id",
        "order": "asc",
        "api_key": api_key,
        "user_id": user_id,
    }
    url = f"{BASE}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "ComfyUI-TagAutocomplete/1.0"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.load(resp)
            return data.get("tag") or []
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise SystemExit(f"HTTP {exc.code}: check your api_key / user_id") from exc
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"giving up on after_id={after_id}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--out", default="data/gelbooru_tags.jsonl")
    ap.add_argument("--limit", type=int, default=100, help="tags per request (default 100)")
    ap.add_argument("--delay", type=float, default=0.6, help="seconds between requests")
    ap.add_argument("--api-key", default=os.environ.get("GELBOORU_API_KEY", ""))
    ap.add_argument("--user-id", default=os.environ.get("GELBOORU_USER_ID", ""))
    args = ap.parse_args()

    if not args.api_key or not args.user_id:
        print("missing api key: set GELBOORU_API_KEY / GELBOORU_USER_ID, or pass --api-key/--user-id")
        return 1

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    after = last_tag_id(args.out)
    print(f"resuming after tag id {after:,}, writing to {args.out}")

    total = 0
    started = time.time()
    with open(args.out, "a", encoding="utf-8") as f:
        while True:
            tags = request_page(args.api_key, args.user_id, after, args.limit)
            if not tags:
                break
            for t in tags:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
            f.flush()
            total += len(tags)
            after = int(tags[-1]["tag_id"])
            if total % (args.limit * 10) == 0:
                rate = total / max(1e-9, time.time() - started)
                print(f"  {after:>10,} ids | {total:,} tags | {rate:.0f} tags/s")
            time.sleep(args.delay)

    print(f"done: {total:,} new tags, last id {after:,}, {time.time() - started:.0f}s")
    print(f"next: python scripts/build_db.py {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
