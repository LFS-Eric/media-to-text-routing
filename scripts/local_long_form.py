#!/usr/bin/env python3
"""Turn a local ASR fallback result into timestamped proofreading drafts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from local_fallback import run_local_fallback
from mtr_config import final_recording_root, final_video_root


def main() -> int:
    parser = argparse.ArgumentParser(description="百度听记失败后的本地长期稿 fallback。")
    parser.add_argument("media", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--title")
    parser.add_argument("--language")
    args = parser.parse_args()
    media = args.media.expanduser().resolve()
    if not media.is_file():
        raise SystemExit(f"媒体文件不存在：{media}")
    output_dir = args.output_dir.expanduser().resolve()
    if output_dir.is_relative_to(final_video_root().resolve()) or output_dir.is_relative_to(final_recording_root().resolve()):
        raise SystemExit("本地 fallback 只能写草稿目录，禁止直接写入正式目录。")
    payload_path = run_local_fallback(media, output_dir / "_local_asr", language=args.language)
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    segments = [row for row in payload.get("segments", []) if str(row.get("text", "")).strip()]
    if any(float(row.get("end") or 0) <= float(row.get("start") or 0) for row in segments):
        raise SystemExit("长期 JSONL 需要真实分段时间戳；当前本地引擎结果不可验收，请改用已有 MLX Whisper 时间轴模型。")
    jsonl = output_dir / f"{media.stem}.draft.jsonl"
    markdown = output_dir / f"{media.stem}.draft.md"
    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in segments), encoding="utf-8")
    body = "\n\n".join(str(row["text"]).strip() for row in segments)
    markdown.write_text(
        f"来源：本地媒体\n文件：{media}\n转写方式：local_asr_fallback\n"
        "资产状态：draft_requires_proofreading\n"
        "说明：Agent 必须按 proofreading-rules 校对并验收后，才能移动到正式目录。\n\n"
        f"# {args.title or media.stem}\n\n{body}\n",
        encoding="utf-8",
    )
    if not body or not jsonl.stat().st_size or "资产状态：draft_requires_proofreading" not in markdown.read_text(encoding="utf-8"):
        raise SystemExit("本地长期草稿生成失败。")
    print(markdown)
    print(jsonl)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
