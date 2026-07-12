#!/usr/bin/env python3
"""Run a YouTube transcript queue until enough Markdown files are produced."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from mtr_config import ensure_workspace_dirs, final_video_root, tmp_root


OK_RE = re.compile(r"^OK:\s+(.+)$", re.MULTILINE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Process a YouTube transcript queue one URL at a time, stop after "
            "N successful Markdown files, and timeout slow items."
        )
    )
    parser.add_argument("--queue", required=True, help="transcript_queue.jsonl path")
    parser.add_argument("--target-count", type=int, required=True, help="Number of Markdown files to produce")
    parser.add_argument("--task-id", required=True, help="Task id under the media-to-text _tmp directory")
    parser.add_argument("--topic", help="Topic folder under final video root")
    parser.add_argument("--output-dir", help="Override final Markdown output directory")
    parser.add_argument("--timeout-sec", type=int, default=180, help="Timeout per URL")
    parser.add_argument("--sub-langs", default="en.*,en", help="Subtitle language selector")
    parser.add_argument("--cookies-from-browser", default="chrome", help="Browser name for yt-dlp cookies")
    parser.add_argument("--no-cookies-from-browser", action="store_true", help="Do not pass browser cookies")
    parser.add_argument(
        "--pipeline-script",
        default=str(Path(__file__).with_name("youtube_subtitle_pipeline.py")),
        help="Path to youtube_subtitle_pipeline.py; exposed for tests",
    )
    return parser.parse_args()


def read_queue(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError(f"line {line_no}: queue item must be a JSON object")
        items.append(payload)
    return items


def resolve_output_dir(args: argparse.Namespace) -> Path:
    if args.output_dir:
        return Path(args.output_dir).expanduser().resolve()
    if args.topic:
        return final_video_root() / safe_filename(args.topic)
    return final_video_root() / "YouTube"


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", title).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:180] or "untitled"


def build_pipeline_command(args: argparse.Namespace, url: str) -> list[str]:
    command = [
        sys.executable,
        str(Path(args.pipeline_script).expanduser()),
        url,
        "--task-id",
        args.task_id,
        "--sub-langs",
        args.sub_langs,
    ]
    if args.output_dir:
        command.extend(["--output-dir", args.output_dir])
    elif args.topic:
        command.extend(["--topic", args.topic])
    if args.no_cookies_from_browser:
        command.append("--no-cookies-from-browser")
    elif args.cookies_from_browser:
        command.extend(["--cookies-from-browser", args.cookies_from_browser])
    return command


def stdout_ok_paths(stdout: str) -> list[str]:
    return [match.group(1).strip() for match in OK_RE.finditer(stdout)]


def run_item(args: argparse.Namespace, item: dict[str, Any]) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    audit_item: dict[str, Any] = {
        "url": url,
        "title": item.get("title"),
        "source_card_id": item.get("source_card_id"),
        "route_hint": item.get("route_hint"),
    }
    if not url:
        audit_item["status"] = "skipped"
        audit_item["reason"] = "missing_url"
        return audit_item
    if item.get("platform") != "youtube" or item.get("route_hint") != "youtube_subtitle":
        audit_item["status"] = "skipped"
        audit_item["reason"] = "not_youtube_subtitle_route"
        return audit_item

    command = build_pipeline_command(args, url)
    audit_item["command"] = command
    started = dt.datetime.now()
    try:
        result = subprocess.run(
            command,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=args.timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        audit_item["status"] = "timeout"
        audit_item["timeout_sec"] = args.timeout_sec
        audit_item["elapsed_sec"] = (dt.datetime.now() - started).total_seconds()
        audit_item["stdout_tail"] = tail(exc.stdout)
        audit_item["stderr_tail"] = tail(exc.stderr)
        return audit_item

    ok_paths = stdout_ok_paths(result.stdout)
    existing_ok_paths = [path for path in ok_paths if Path(path).exists()]
    audit_item["returncode"] = result.returncode
    audit_item["elapsed_sec"] = (dt.datetime.now() - started).total_seconds()
    audit_item["stdout_tail"] = tail(result.stdout)
    audit_item["stderr_tail"] = tail(result.stderr)
    audit_item["output_files"] = existing_ok_paths
    audit_item["status"] = "ok" if result.returncode == 0 and existing_ok_paths else "failed"
    return audit_item


def tail(value: str | bytes | None, limit: int = 2000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    stripped = value.strip()
    return stripped[-limit:] if len(stripped) > limit else stripped


def write_audit(task_id: str, audit: dict[str, Any]) -> Path:
    task_dir = tmp_root() / safe_filename(task_id)
    task_dir.mkdir(parents=True, exist_ok=True)
    path = task_dir / "youtube_queue_runner_audit.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main() -> int:
    args = parse_args()
    if args.target_count < 1:
        print("--target-count must be >= 1", file=sys.stderr)
        return 2
    if args.timeout_sec < 1:
        print("--timeout-sec must be >= 1", file=sys.stderr)
        return 2

    ensure_workspace_dirs()
    output_dir = resolve_output_dir(args)
    output_dir.mkdir(parents=True, exist_ok=True)
    queue_path = Path(args.queue).expanduser()
    items = read_queue(queue_path)

    audit: dict[str, Any] = {
        "task_id": args.task_id,
        "queue": str(queue_path),
        "target_count": args.target_count,
        "timeout_sec": args.timeout_sec,
        "output_dir": str(output_dir),
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "items": [],
    }

    success_count = 0
    for index, item in enumerate(items, start=1):
        if success_count >= args.target_count:
            break
        print(f"RUN {index}/{len(items)}: {item.get('title') or item.get('url')}")
        audit_item = run_item(args, item)
        audit["items"].append(audit_item)
        if audit_item.get("status") == "ok":
            success_count += 1
            for output_file in audit_item.get("output_files", []):
                print(f"OK: {output_file}")
        else:
            print(f"{str(audit_item.get('status')).upper()}: {item.get('url')}")

    audit["success_count"] = success_count
    audit["processed_count"] = len(audit["items"])
    audit["stopped_early"] = success_count >= args.target_count and len(audit["items"]) < len(items)
    audit_path = write_audit(args.task_id, audit)
    print(f"Success: {success_count}/{args.target_count}")
    print(f"Processed: {len(audit['items'])}/{len(items)}")
    print(f"Audit: {audit_path}")
    return 0 if success_count >= args.target_count else 1


if __name__ == "__main__":
    raise SystemExit(main())
