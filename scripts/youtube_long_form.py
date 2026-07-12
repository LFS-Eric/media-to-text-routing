#!/usr/bin/env python3
"""Single-URL YouTube long-form orchestrator with a real no-subtitle fallback chain."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import datetime as dt
from pathlib import Path

from local_fallback import run_local_fallback
from mtr_config import final_recording_root, final_video_root, tmp_root, workspace_root

ROOT = Path(__file__).resolve().parents[1]
YTDLP = ROOT / "scripts" / "yt_dlp_wrapper.py"


def seconds(value) -> float:
    if isinstance(value, (int, float)):
        return float(value) / 1000 if float(value) > 10000 else float(value)
    if isinstance(value, str) and ":" in value:
        parts = [float(part) for part in value.replace(",", ".").split(":")]
        return sum(part * (60 ** index) for index, part in enumerate(reversed(parts)))
    return float(value or 0)


def load_segments(payload_path: Path) -> list[dict]:
    if payload_path.suffix == ".jsonl":
        rows = [json.loads(line) for line in payload_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        rows = payload.get("segments", [])
    segments = []
    for row in rows:
        text = str(row.get("text") or row.get("content") or "").strip()
        if not text:
            continue
        start = seconds(row.get("start_ms", row.get("start", row.get("start_time", 0))))
        end = seconds(row.get("end_ms", row.get("end", row.get("end_time", 0))))
        segments.append({"start": start, "end": end, "text": text})
    return segments


def write_draft(payload_path: Path, output_dir: Path, title: str, url: str, method: str) -> Path:
    segments = load_segments(payload_path)
    if not segments or any(float(row.get("end") or 0) <= float(row.get("start") or 0) for row in segments):
        raise RuntimeError("长期草稿需要真实时间戳，当前转写不可进入验收。")
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / f"{title}.draft.md"
    body = "\n\n".join(str(row["text"]).strip() for row in segments)
    out.write_text(
        f"来源：YouTube\n链接：{url}\n转写方式：{method}\n资产状态：draft_requires_proofreading\n"
        "说明：按 proofreading-rules 校对验收后才能移入正式目录。\n\n"
        f"# {title}\n\n{body}\n",
        encoding="utf-8",
    )
    return out


def orchestrate(url: str, task_dir: Path, output_dir: Path, *, runner=subprocess.run) -> Path:
    output_dir = output_dir.resolve()
    if output_dir.is_relative_to(final_video_root().resolve()) or output_dir.is_relative_to(final_recording_root().resolve()):
        raise RuntimeError("长期结果尚未校对，禁止直接写入正式目录。")
    subtitle_out = task_dir / "subtitle_output"
    subtitle_out.mkdir(parents=True, exist_ok=True)
    subtitle = runner([sys.executable, str(ROOT / "scripts" / "youtube_subtitle_pipeline.py"), url,
                       "--task-id", task_dir.name, "--output-dir", str(subtitle_out)], check=False)
    produced = sorted(subtitle_out.glob("*.md"))
    if subtitle.returncode == 0 and produced:
        return produced[0]

    media_dir = task_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    download = runner([str(YTDLP), "--no-playlist", "--format", "ba[ext=m4a][abr<=64]/ba[abr<=64]/worstaudio",
                       "--paths", str(media_dir), "--output", "youtube_%(id)s.%(ext)s", "--print", "after_move:filepath", url],
                      text=True, stdout=subprocess.PIPE, check=False)
    if download.returncode:
        raise RuntimeError("YouTube 无字幕且低码率音频下载失败。")
    media = next((Path(line.strip()) for line in download.stdout.splitlines() if Path(line.strip()).is_file()), None)
    if not media:
        raise RuntimeError("YouTube 音频下载未返回文件。")

    transcript_root = workspace_root() / "transcripts"
    before = {path: path.stat().st_mtime_ns for path in transcript_root.rglob("*.jsonl")} if transcript_root.exists() else {}
    baidu = runner([sys.executable, str(ROOT / "scripts" / "baidu_listennote_pipeline.py"), "--use-app-cookies",
                    "run-netdisk", str(media), "--upload-mode", "pcs"], check=False)
    candidates = [
        path for path in transcript_root.rglob("*.jsonl")
        if media.stem in str(path) and (path not in before or path.stat().st_mtime_ns != before[path])
    ] if transcript_root.exists() else []
    if baidu.returncode == 0 and candidates:
        return write_draft(candidates[0], output_dir, media.stem, url, "baidu_netdisk_listennote")
    payload = run_local_fallback(media, task_dir / "local_asr")
    return write_draft(payload, output_dir, media.stem, url, "local_asr_fallback")


def main() -> int:
    parser = argparse.ArgumentParser(description="YouTube 单条长期稿：字幕→音频→百度→本地草稿。")
    parser.add_argument("url")
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--output-dir", type=Path, help="显式草稿目录；默认任务 _tmp。")
    args = parser.parse_args()
    task_dir = tmp_root() / args.task_id
    out = orchestrate(args.url, task_dir, (args.output_dir or task_dir / "drafts").expanduser().resolve())
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
