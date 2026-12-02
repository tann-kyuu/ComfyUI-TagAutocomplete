#!/usr/bin/env python3
"""Package ``data/tags.sqlite3`` as a GitHub release asset.

    python scripts/make_release.py                 # -> dist/tags.sqlite3.zip + .sha256
    python scripts/make_release.py --publish       # ... and create the GitHub release

GitHub limits: 100 MB per file in a repo (hard), 50 MB warning, 2 GB per release
asset.  Our database is ~45 MB, ~22 MB zipped - fine as an asset, wrong as a
tracked file (every future update would stay in the git history forever).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
DB = os.path.join(ROOT, "data", "tags.sqlite3")
DIST = os.path.join(ROOT, "dist")
ASSET = "tags.sqlite3.zip"


def log(msg: str) -> None:
    print(msg, flush=True)


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def db_meta(path: str) -> dict[str, str]:
    try:
        con = sqlite3.connect(f"file:{path.replace(chr(92), '/')}?mode=ro", uri=True)
        try:
            return dict(con.execute("SELECT key, value FROM meta").fetchall())
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tag", default="", help="release tag / github tag name (default: tags-<mtime>)")
    ap.add_argument("--publish", action="store_true", help="run `gh release create` too")
    ap.add_argument("--notes", default="", help="release notes")
    args = ap.parse_args()

    if not os.path.isfile(DB):
        log(f"找不到 {DB}，先用 scripts/build_db.py 生成")
        return 1

    meta = db_meta(DB)
    tag = args.tag or "tags-" + (
        meta.get("built_at", "")[:10]
        or time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(DB)))
    )

    tag = args.tag or "tags-" + (
        meta.get("built_at", "")[:10]
        or time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(DB)))
    )
    os.makedirs(DIST, exist_ok=True)
    zip_path = os.path.join(DIST, ASSET)

    log(f"压缩 {DB} ({os.path.getsize(DB) / 1048576:.1f} MB) ...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(DB, "tags.sqlite3")
    digest = sha256_of(zip_path)
    with open(zip_path + ".sha256", "w", encoding="utf-8") as f:
        f.write(f"{digest}  {ASSET}\n")

    log(f"asset : {zip_path}  ({os.path.getsize(zip_path) / 1048576:.1f} MB)")
    log(f"sha256: {digest}")

    notes = args.notes or (
        f"预构建的 Gelbooru 标签库：`tags.sqlite3`，{meta.get('tag_count', '?')} 个标签，"
        f"构建于 {meta.get('built_at', 'unknown')}。\n\n"
        "```powershell\npython scripts/get_tags.py\n```\n\n"
        f"构建参数： min_count={meta.get('min_count', '?')}, "
        f"fts_min_count={meta.get('fts_min_count', '?')}\n\n"
        "数据来源：DraconicDragon/Gelbooru-Tags-Full (2026-06-11)，见 NOTICE.md"
    )

    cmd = [
        "gh", "release", "create", tag,
        zip_path, zip_path + ".sha256",
        "--title", f"Tag database {tag}",
        "--notes", notes,
        "--latest",
    ]
    log("\n发布命令:\n  " + " ".join(cmd))

    if not args.publish:
        log("\n加 --publish 直接执行（需要已 gh auth login）")
        return 0

    if shutil.which("gh") is None:
        log("没找到 gh CLI: https://cli.github.com/")
        return 1
    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main())
