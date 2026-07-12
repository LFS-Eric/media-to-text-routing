#!/usr/bin/env python3
"""Download one Douyin video with the existing vendored signing client."""

from __future__ import annotations

import argparse
import asyncio
import pathlib
import re
import sys
import os
from urllib.parse import parse_qs, urlparse

import aiohttp

SKILL_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "vendor" / "douyin-downloader"))

from core.api_client import DouyinAPIClient  # noqa: E402
from yt_dlp.cookies import extract_cookies_from_browser  # noqa: E402


class QuietLogger:
    def debug(self, *args, **kwargs): pass
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): pass
    def error(self, *args, **kwargs): pass


def extract_id(raw: str) -> str:
    if re.fullmatch(r"\d{12,25}", raw):
        return raw
    parsed = urlparse(raw)
    query = parse_qs(parsed.query)
    for key in ("modal_id", "aweme_id"):
        value = (query.get(key) or [""])[0]
        if re.fullmatch(r"\d{12,25}", value):
            return value
    match = re.search(r"/video/(\d{12,25})", parsed.path)
    if match:
        return match.group(1)
    value = (query.get("vid") or [""])[0]
    if re.fullmatch(r"\d{12,25}", value):
        return value
    raise SystemExit(f"无法从抖音链接提取视频 ID：{raw}")


async def resolve(raw: str) -> str:
    if urlparse(raw).netloc not in {"v.douyin.com", "v.iesdouyin.com"}:
        return raw
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        async with session.get(raw, allow_redirects=True) as response:
            return str(response.url)


def cookies(profile: str) -> dict[str, str]:
    jar = extract_cookies_from_browser("chrome", profile, QuietLogger())
    return {c.name: c.value for c in jar if "douyin.com" in (c.domain or "") and c.value}


def safe_stem(text: str, fallback: str) -> str:
    text = re.sub(r"[\\/:*?\"<>|]+", "_", (text or "").strip() or fallback)
    return re.sub(r"\s+", " ", text).strip()[:100] or fallback


async def main_async() -> int:
    parser = argparse.ArgumentParser(description="下载单条抖音视频，不导出 Cookie。")
    parser.add_argument("url_or_id")
    parser.add_argument("--output-dir", type=pathlib.Path, default=pathlib.Path.home() / "Downloads")
    parser.add_argument("--chrome-profile", default="Default")
    parser.add_argument("--filename", help="自定义文件名，不含扩展名")
    args = parser.parse_args()
    aweme_id = extract_id(await resolve(args.url_or_id))
    args.output_dir.expanduser().mkdir(parents=True, exist_ok=True)
    async with DouyinAPIClient(cookies=cookies(args.chrome_profile), proxy="") as client:
        detail = await client.get_video_detail(aweme_id)
        if not detail:
            raise SystemExit(f"抖音 API 没有返回视频详情：{aweme_id}")
        video = detail.get("video") or {}
        rates = video.get("bit_rate") or []
        play = max(rates, key=lambda row: int(row.get("bit_rate") or 0)).get("play_addr") if rates else video.get("play_addr")
        urls = list((play or {}).get("url_list") or [])
        if not urls:
            raise SystemExit("没有找到可下载的播放地址。")
        url = urls[0]
        if urlparse(url).netloc.endswith("douyin.com") and "X-Bogus=" not in url:
            url, ua = client.sign_url(url)
        else:
            ua = client.headers.get("User-Agent", "")
    stem = safe_stem(args.filename, aweme_id) if args.filename else safe_stem(detail.get('desc'), aweme_id)
    output = args.output_dir.expanduser().resolve() / f"{stem}.mp4"
    if output.exists():
        raise SystemExit(f"目标已存在，拒绝覆盖：{output}")
    part = output.with_suffix(output.suffix + ".part")
    if part.exists():
        part.unlink()
    headers = {"Referer": "https://www.douyin.com/", "Origin": "https://www.douyin.com", "User-Agent": ua}
    try:
        async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=60)) as session:
            async with session.get(url) as response:
                response.raise_for_status()
                with part.open("wb") as stream:
                    async for chunk in response.content.iter_chunked(512 * 1024):
                        stream.write(chunk)
        os.replace(part, output)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
