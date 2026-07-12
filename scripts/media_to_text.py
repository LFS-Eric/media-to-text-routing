#!/usr/bin/env python3
"""Small route explainer for media-to-text tasks.

This script intentionally does not execute downloads or transcription. It gives
the operator a deterministic first route and points to the correct project
entrypoint.
"""

from __future__ import annotations

import argparse
from urllib.parse import urlparse


def classify(value: str) -> str:
    lower = value.lower()
    host = urlparse(value).netloc.lower()
    if "youtube.com" in host or "youtu.be" in host:
        return "youtube"
    if "bilibili.com" in host or lower.startswith("bv"):
        return "bilibili"
    if "douyin.com" in host:
        return "douyin"
    if "xiaoe" in host or "xiaoetong" in host:
        return "xiaoetong"
    if "://" in value:
        return "unknown-web"
    return "local-or-theme"


ROUTES = {
    "youtube": "先检查可用字幕；无字幕则临时音频和百度听记，百度失败时走既有本地 ASR。",
    "bilibili": "发现交给 Agent Reach；确定来源后检查可用 subtitle_url；无字幕优先百度听记，失败时走既有本地 ASR。",
    "douyin": "走抖音专用下载路径；不要默认从普通 yt-dlp 开始。",
    "xiaoetong": "走小鹅通/本地媒体路线并接百度听记；不要长期保留课程视频；失败时可用既有本地 ASR。",
    "unknown-web": "先检查来源、访问权限、字幕情况和最终资产类型，再决定是否下载。",
    "local-or-theme": "本地媒体长期稿先走百度听记，失败时运行 local_long_form.py；主题发现交给 Agent Reach，再消费 source_cards/queue。",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="判断音视频转文稿任务的第一条路线")
    parser.add_argument("input", help="URL、本地路径、BV 号或主题描述")
    args = parser.parse_args()
    source = classify(args.input)
    print(f"来源={source}")
    print(f"路线={ROUTES[source]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
