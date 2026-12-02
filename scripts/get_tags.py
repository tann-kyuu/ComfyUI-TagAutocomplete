#!/usr/bin/env python3
"""Download the prebuilt Gelbooru tag database from the GitHub release.

    python scripts/get_tags.py                 # -> data/tags.sqlite3
    python scripts/get_tags.py --pending       # -> data/pending.sqlite3 (ComfyUI 正在运行时)
    python scripts/get_tags.py --url file:///D:/dist/tags.sqlite3.zip   # 本地测试

The release asset is a zipped sqlite file (~22 MB) next to a ``.sha256`` file.
Nothing else is required - no 138 MB raw dump, no build step.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import ssl
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

REPO = "tann-kyuu/ComfyUI-TagAutocomplete"
ASSET = "tags.sqlite3.zip"
DEFAULT_URL = f"https://github.com/{REPO}/releases/latest/download/{ASSET}"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.normpath(os.path.join(HERE, "..", "data"))


def log(msg: str) -> None:
    print(msg, flush=True)


# Clash / Surge 之类的代理常以 TUN + MITM 方式接管流量，它的根证书只装在 Windows
# 证书库里，Python 带的 certifi 不认。这种情况下退一步用不校验证书的上下文，
# 但仍然用 sha256 校验下载到的东西（--strict-tls 可禁止这个回退）。
_TLS: dict[str, bool] = {"insecure": False, "strict": False}


def _urlopen(req: urllib.request.Request, timeout: int):
    if _TLS["insecure"]:
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except (ssl.SSLCertVerificationError, urllib.error.URLError) as exc:
        reason = getattr(exc, "reason", exc)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        if _TLS["strict"]:
            log("TLS 证书校验失败（可能是代理的 MITM 证书）。加 --insecure 重试，或把代理根证书装进 certifi。")
            raise
        _TLS["insecure"] = True
        log("⚠ TLS 证书校验失败（代理 MITM？），改用不校验证书的方式重试；"
            "下载完仍会校验 sha256")
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())


def download(url: str, dst: str) -> bool:
    """Download ``url`` to ``dst``; return True on success."""
    req = urllib.request.Request(url, headers={"User-Agent": "ComfyUI-TagAutocomplete"})
    try:
        with _urlopen(req, 300) as resp, open(dst, "wb") as f:
            shutil.copyfileobj(resp, f)
        return True
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            log(f"404 {url}")
            log("这个 release 里还没有数据库资产，先在仓库里创建 release（见 scripts/make_release.py）")
        else:
            log(f"HTTP {exc.code} {url}")
        return False
    except Exception as exc:  # noqa: BLE001 - network errors are expected
        log(f"下载失败: {exc}")
        return False


def fetch_bytes(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "ComfyUI-TagAutocomplete"})
    with _urlopen(req, 60) as resp:
        return resp.read()


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install(zip_path: str, dest: str) -> bool:
    with zipfile.ZipFile(zip_path) as zf:
        member = next((n for n in zf.namelist() if n.endswith(".sqlite3")), None)
        if member is None:
            log("压缩包里没有 .sqlite3 文件")
            return False
        tmp_dir = tempfile.mkdtemp(prefix="tagac_")
        extracted = os.path.join(tmp_dir, "tags.sqlite3")
        with zf.open(member) as src, open(extracted, "wb") as out:
            shutil.copyfileobj(src, out)

    try:
        con = sqlite3.connect(f"file:{extracted}?mode=ro", uri=True)
        total = con.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        con.close()
    except sqlite3.Error as exc:
        log(f"下载到的文件不是有效的标签库: {exc}")
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return False

    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
    try:
        shutil.move(extracted, dest)
    except OSError:
        # target is mapped by a running ComfyUI on Windows
        fallback = os.path.join(os.path.dirname(os.path.abspath(dest)) or ".", "pending.sqlite3")
        shutil.move(extracted, fallback)
        log(f"目标被占用（ComfyUI 正在运行），已保存为 {fallback}，下次启动自动生效")
        dest = fallback
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    size = os.path.getsize(dest) / (1024 * 1024)
    log(f"完成: {dest}  ({total:,} 个标签, {size:.0f} MB)")
    log("重启 ComfyUI 生效")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="下载预构建的 Gelbooru 标签库（GitHub Release 资产）")
    ap.add_argument("--url", default=DEFAULT_URL, help=f"zip 地址（默认 {DEFAULT_URL}）")
    ap.add_argument("--dest", default=os.path.join(DATA_DIR, "tags.sqlite3"), help="保存位置")
    ap.add_argument("--pending", action="store_true", help="存成 data/pending.sqlite3（ComfyUI 正在运行时用）")
    ap.add_argument("--no-verify", action="store_true", help="跳过 sha256 校验")
    ap.add_argument(
        "--strict-tls",
        action="store_true",
        help="证书校验失败时直接报错，不用不验证的方式重试",
    )
    args = ap.parse_args()
    _TLS["strict"] = args.strict_tls

    dest = os.path.join(DATA_DIR, "pending.sqlite3") if args.pending else args.dest
    log(f"下载 {args.url}")

    tmp_dir = tempfile.mkdtemp(prefix="tagac_")
    zip_path = os.path.join(tmp_dir, ASSET)
    try:
        if not download(args.url, zip_path):
            return 1

        if not args.no_verify:
            want = None
            try:
                raw = fetch_bytes(args.url + ".sha256")
                if raw:
                    want = raw.decode("utf-8", "replace").split()[0].strip()
            except urllib.error.HTTPError:
                want = None
            if want:
                got = sha256_of(zip_path)
                if got != want:
                    log(f"sha256 不匹配\n  期望 {want}\n  实际 {got}")
                    return 1
                log(f"sha256 ok  {got[:16]}…")
            else:
                log("release 里没有 .sha256，跳过校验")

        return 0 if install(zip_path, dest) else 1
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
