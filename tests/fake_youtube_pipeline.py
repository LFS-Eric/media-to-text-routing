#!/usr/bin/env python3
"""Fake YouTube subtitle pipeline for queue-runner tests."""

from __future__ import annotations

import argparse
import time
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--task-id")
    parser.add_argument("--sub-langs")
    parser.add_argument("--output-dir")
    parser.add_argument("--topic")
    parser.add_argument("--cookies-from-browser")
    parser.add_argument("--no-cookies-from-browser", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if "slow" in args.url:
        time.sleep(5)
    if "fail" in args.url:
        print("FAIL: no subtitle file")
        return 1
    output_dir = Path(args.output_dir or ".").expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{args.url.rsplit('/', 1)[-1]}.md"
    output.write_text(
        "来源：YouTube\n"
        f"链接：{args.url}\n"
        "转写方式：yt-dlp_youtube_subtitles\n\n"
        "# Fake transcript\n\n"
        "Body\n",
        encoding="utf-8",
    )
    print(f"OK: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
