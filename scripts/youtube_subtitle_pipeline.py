#!/usr/bin/env python3
"""Download YouTube subtitles with yt-dlp and convert them to proofreading drafts."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mtr_config import ensure_workspace_dirs, final_recording_root, final_video_root, tmp_root
from asset_state import DRAFT
from mtr_platform import find_executable, venv_executable


INVALID_FILENAME_CHARS = r'[\\/:*?"<>|]'
VIDEO_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "YouTube -> yt-dlp subtitles -> Markdown. Default route uses Chrome "
            "cookies, skips video download, and ignores missing video formats."
        )
    )
    parser.add_argument("urls", nargs="*", help="YouTube video URLs or bare video IDs")
    parser.add_argument("--url-file", help="Text file or JSONL queue containing YouTube URLs")
    parser.add_argument("--task-id", help="Task id under the media-to-text _tmp directory")
    parser.add_argument("--topic", help="Topic folder under final video root, for batch tasks")
    parser.add_argument("--output-dir", help="Override final Markdown output directory")
    parser.add_argument("--cookies-from-browser", default="chrome", help="Browser name for yt-dlp cookies")
    parser.add_argument("--no-cookies-from-browser", action="store_true", help="Do not pass browser cookies")
    parser.add_argument("--sub-langs", default="en.*,en", help="yt-dlp subtitle language selector")
    parser.add_argument("--sub-format", default="json3", choices=["json3"], help="Subtitle format to parse")
    parser.add_argument("--limit", type=int, help="Limit URLs processed from the input")
    parser.add_argument("--stop-on-error", action="store_true", help="Stop after the first failed video")
    return parser.parse_args()


def safe_filename(title: str) -> str:
    name = re.sub(INVALID_FILENAME_CHARS, "_", title).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:180] or "untitled"


def task_id_from_args(args: argparse.Namespace) -> str:
    if args.task_id:
        return safe_filename(args.task_id)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"youtube-subtitles-{stamp}"


def read_urls(args: argparse.Namespace) -> list[str]:
    urls = list(args.urls)
    if args.url_file:
        path = Path(args.url_file).expanduser()
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if path.suffix.lower() == ".jsonl":
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    continue
                value = (
                    payload.get("url")
                    or payload.get("link")
                    or payload.get("source_url")
                    or payload.get("youtube_url")
                    or payload.get("video_url")
                )
                if value:
                    urls.append(str(value))
            else:
                urls.append(line)
    cleaned: list[str] = []
    seen: set[str] = set()
    for url in urls:
        normalized = url.strip()
        if not normalized or normalized in seen:
            continue
        cleaned.append(normalized)
        seen.add(normalized)
    if args.limit:
        cleaned = cleaned[: args.limit]
    return cleaned


def extract_video_id(value: str) -> str | None:
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    parsed = urlparse(value)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        candidate = parsed.path.strip("/").split("/")[0]
        return candidate if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate) else None
    if "youtube.com" in host:
        query_id = parse_qs(parsed.query).get("v", [None])[0]
        if query_id and re.fullmatch(r"[A-Za-z0-9_-]{11}", query_id):
            return query_id
        parts = [part for part in parsed.path.split("/") if part]
        for marker in ("shorts", "embed", "live"):
            if marker in parts:
                index = parts.index(marker) + 1
                if index < len(parts) and re.fullmatch(r"[A-Za-z0-9_-]{11}", parts[index]):
                    return parts[index]
    match = VIDEO_ID_RE.search(value)
    return match.group(1) if match else None


def youtube_url(value: str) -> str:
    if value.startswith("http://") or value.startswith("https://"):
        return value
    return f"https://www.youtube.com/watch?v={value}"


def ytdlp_command(args: argparse.Namespace, ytdlp: Path) -> list[str]:
    command = [str(ytdlp), "--no-playlist"]
    if not args.no_cookies_from_browser and args.cookies_from_browser:
        command.extend(["--cookies-from-browser", args.cookies_from_browser])
    return command


def run_command(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def stderr_tail(text: str, limit: int = 3000) -> str:
    stripped = text.strip()
    return stripped[-limit:] if len(stripped) > limit else stripped


def parse_json_stdout(stdout: str) -> dict[str, Any]:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def load_metadata(url: str, args: argparse.Namespace, ytdlp: Path, task_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    command = [
        *ytdlp_command(args, ytdlp),
        "--dump-json",
        "--skip-download",
        "--ignore-no-formats-error",
        "--no-warnings",
        url,
    ]
    result = run_command(command, task_dir)
    audit = {
        "command": command,
        "returncode": result.returncode,
        "stderr_tail": stderr_tail(result.stderr),
    }
    return parse_json_stdout(result.stdout), audit


def download_subtitles(
    url: str,
    args: argparse.Namespace,
    ytdlp: Path,
    task_dir: Path,
    subtitle_dir: Path,
) -> dict[str, Any]:
    command = [
        *ytdlp_command(args, ytdlp),
        "--skip-download",
        "--ignore-no-formats-error",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        args.sub_langs,
        "--sub-format",
        args.sub_format,
        "--paths",
        str(subtitle_dir),
        "--output",
        "%(id)s.%(ext)s",
        url,
    ]
    result = run_command(command, task_dir)
    return {
        "command": command,
        "returncode": result.returncode,
        "stdout_tail": stderr_tail(result.stdout),
        "stderr_tail": stderr_tail(result.stderr),
    }


def pick_subtitle_file(subtitle_dir: Path, video_id: str) -> Path | None:
    candidates = sorted(subtitle_dir.glob(f"{video_id}*.json3"))
    if not candidates:
        return None
    preferred = [
        item for item in candidates if re.search(r"\.en(?:[-.][A-Za-z0-9_-]+)?\.json3$", item.name)
    ]
    return (preferred or candidates)[0]


def seconds_to_stamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def normalize_text(text: str) -> str:
    text = html.unescape(text)
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_json3(path: Path) -> list[tuple[float, float, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    events = payload.get("events", [])
    segments: list[tuple[float, float, str]] = []
    if not isinstance(events, list):
        return segments
    for event in events:
        if not isinstance(event, dict):
            continue
        segs = event.get("segs")
        if not isinstance(segs, list):
            continue
        text = normalize_text("".join(str(seg.get("utf8", "")) for seg in segs if isinstance(seg, dict)))
        if not text:
            continue
        start = float(event.get("tStartMs", 0)) / 1000
        duration = float(event.get("dDurationMs", 0)) / 1000
        segments.append((start, duration, text))
    return segments


def paragraphs_from_segments(segments: list[tuple[float, float, str]]) -> list[tuple[float, str]]:
    paragraphs: list[tuple[float, str]] = []
    current: list[str] = []
    start_time = 0.0
    last_end = 0.0

    def flush() -> None:
        nonlocal current, start_time
        text = normalize_text(" ".join(current))
        if text:
            paragraphs.append((start_time, text))
        current = []

    for start, duration, text in segments:
        gap = start - last_end
        if current and ((gap > 3 and len(" ".join(current)) > 160) or len(" ".join(current)) > 650):
            flush()
        if not current:
            start_time = start
        current.append(text)
        last_end = max(last_end, start + duration)
        joined = " ".join(current)
        if len(joined) > 360 and re.search(r'[.!?]"?$', text):
            flush()
    flush()
    return paragraphs


def format_upload_date(value: Any) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{8}", value):
        return None
    return f"{value[:4]}-{value[4:6]}-{value[6:]}"


def build_markdown(
    *,
    title: str,
    url: str,
    metadata: dict[str, Any],
    subtitle_file: Path,
    paragraphs: list[tuple[float, str]],
    task_id: str,
) -> str:
    upload_date = format_upload_date(metadata.get("upload_date"))
    uploader = str(metadata.get("uploader") or metadata.get("channel") or "").strip()
    date_block = f"内容日期：{upload_date}\n日期类型：发布时间\n" if upload_date else ""
    uploader_block = f"来源账号：{uploader}\n" if uploader else ""
    body = "\n\n".join(f"[{seconds_to_stamp(start)}] {text}" for start, text in paragraphs)
    return (
        "来源：YouTube\n"
        f"链接：{url}\n"
        f"{uploader_block}"
        f"{date_block}"
        "转写方式：yt-dlp_youtube_subtitles\n"
        f"{DRAFT}\n说明：按 proofreading-rules 校对后通过 promote gate 才能进入正式目录。\n"
        f"字幕轨道：{subtitle_file.name}\n"
        f"任务ID：{task_id}\n\n"
        f"# {title}\n\n"
        f"{body}\n"
    )


def resolve_output_dir(args: argparse.Namespace, task_id: str) -> Path:
    if args.output_dir:
        output = Path(args.output_dir).expanduser().resolve()
        if output.is_relative_to(final_video_root().resolve()) or output.is_relative_to(final_recording_root().resolve()):
            raise SystemExit("字幕结果仍是 draft，禁止直接写入正式目录。请使用任务 _tmp 或其他草稿目录。")
        return output
    return tmp_root() / task_id / "drafts"


def main() -> int:
    args = parse_args()
    urls = read_urls(args)
    if not urls:
        print("No YouTube URLs provided.", file=sys.stderr)
        return 2

    ytdlp = Path(__file__).with_name("yt_dlp_wrapper.py")
    if not ytdlp:
        print("yt-dlp not found. Run scripts/setup.py first.", file=sys.stderr)
        return 2

    ensure_workspace_dirs()
    task_id = task_id_from_args(args)
    task_dir = tmp_root() / task_id
    subtitle_dir = task_dir / "subtitles"
    output_dir = resolve_output_dir(args, task_id)
    subtitle_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    audit: dict[str, Any] = {
        "task_id": task_id,
        "route": "youtube -> yt-dlp subtitles -> markdown",
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "subtitle_dir": str(subtitle_dir),
        "output_dir": str(output_dir),
        "items": [],
    }
    failures = 0

    for raw_url in urls:
        url = youtube_url(raw_url)
        video_id = extract_video_id(url) or extract_video_id(raw_url)
        item: dict[str, Any] = {"input": raw_url, "url": url, "video_id": video_id}
        if not video_id:
            item["status"] = "failed"
            item["error"] = "could_not_extract_video_id"
            audit["items"].append(item)
            failures += 1
            print(f"FAIL: could not extract video id: {raw_url}")
            if args.stop_on_error:
                break
            continue

        metadata, metadata_audit = load_metadata(url, args, ytdlp, task_dir)
        item["metadata_command"] = metadata_audit
        item["title"] = metadata.get("title") or video_id

        subtitle_audit = download_subtitles(url, args, ytdlp, task_dir, subtitle_dir)
        item["subtitle_command"] = subtitle_audit
        subtitle_file = pick_subtitle_file(subtitle_dir, video_id)
        if not subtitle_file:
            item["status"] = "failed"
            item["error"] = "subtitle_missing_after_ytdlp"
            item["next_route"] = "temporary audio -> baidu_netdisk_listennote"
            audit["items"].append(item)
            failures += 1
            print(f"FAIL: no subtitle file for {video_id}; next route is Baidu listen note.")
            if args.stop_on_error:
                break
            continue

        segments = parse_json3(subtitle_file)
        paragraphs = paragraphs_from_segments(segments)
        if not paragraphs:
            item["status"] = "failed"
            item["error"] = "subtitle_file_has_no_text"
            item["subtitle_file"] = str(subtitle_file)
            item["next_route"] = "temporary audio -> baidu_netdisk_listennote"
            audit["items"].append(item)
            failures += 1
            print(f"FAIL: subtitle file has no text: {subtitle_file}")
            if args.stop_on_error:
                break
            continue

        title = str(metadata.get("title") or video_id).strip()
        output_file = output_dir / f"{safe_filename(title)}.draft.md"
        output_file.write_text(
            build_markdown(
                title=title,
                url=url,
                metadata=metadata,
                subtitle_file=subtitle_file,
                paragraphs=paragraphs,
                task_id=task_id,
            ),
            encoding="utf-8",
        )
        item["status"] = "ok"
        item["subtitle_file"] = str(subtitle_file)
        item["output_file"] = str(output_file)
        item["segment_count"] = len(segments)
        item["paragraph_count"] = len(paragraphs)
        audit["items"].append(item)
        print(f"OK: {output_file}")

    audit_path = task_dir / "youtube_subtitle_pipeline_audit.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Audit: {audit_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
