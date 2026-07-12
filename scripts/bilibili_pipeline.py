#!/usr/bin/env python3
"""Bilibili transcript pipeline for this project.

The pipeline keeps Bilibili media as temporary input only. Final platform-video
assets are Markdown files under 已校对/视频/Bilibili/<UP主>/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from typing import Any

from mtr_config import allow_local_asr_fallback, final_video_root, tmp_root, workspace_root
from local_fallback import run_local_fallback
from asset_state import DRAFT, is_verified_final
from mtr_platform import venv_executable
from video_transcript_to_markdown import normalize_body


SKILL_ROOT = pathlib.Path(__file__).resolve().parents[1]
PROJECT_ROOT = workspace_root()
YTDLP = pathlib.Path(__file__).with_name("yt_dlp_wrapper.py")
MARKDOWN_SCRIPT = SKILL_ROOT / "scripts" / "video_transcript_to_markdown.py"
BAIDU_LISTENNOTE_SCRIPT = SKILL_ROOT / "scripts" / "baidu_listennote_pipeline.py"
DEFAULT_OUTPUT_DIR = final_video_root()
DEFAULT_TMP_ROOT = tmp_root()
BAIDU_LISTENNOTE_ROOT = workspace_root()
TRANSCRIPT_AUDIO_FORMAT = "30216/ba[ext=m4a][abr<=50]/ba[abr<=50]/worstaudio"
DOWNLOAD_SOCKET_TIMEOUT = "60"
DOWNLOAD_RETRIES = "30"
DOWNLOAD_RETRY_SLEEP = "5"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")



def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", title).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:180] or "untitled"


def sequence_prefix(item: dict[str, Any]) -> str:
    raw = item.get("index")
    try:
        index = int(raw)
    except (TypeError, ValueError):
        return ""
    return f"{index:02d} "


def format_duration(seconds: Any) -> str:
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return ""
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def baidu_safe_name(path: pathlib.Path) -> str:
    name = path.stem
    for char in '/\\:*?"<>|':
        name = name.replace(char, "_")
    return name.strip() or "media"


def bilibili_upload_stem(item: dict[str, Any]) -> str:
    bvid = str(item.get("bvid") or "unknown")
    try:
        index = int(item.get("index") or 0)
    except (TypeError, ValueError):
        index = 0
    prefix = f"{index:03d}_" if index else ""
    stem = f"bilibili_{prefix}{bvid}"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "bilibili_audio"


def safe_audio_target(item: dict[str, Any], media_dir: pathlib.Path, suffix: str = ".m4a") -> pathlib.Path:
    return media_dir / f"{bilibili_upload_stem(item)}{suffix.lower()}"


def ensure_safe_audio_path(item: dict[str, Any], audio: pathlib.Path, media_dir: pathlib.Path) -> pathlib.Path:
    suffix = audio.suffix.lower() if audio.suffix else ".m4a"
    target = safe_audio_target(item, media_dir, suffix)
    if audio.resolve() == target.resolve():
        return audio
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(audio, target)
    except OSError:
        shutil.copy2(audio, target)
    return target


def transcript_dir_matches_bvid(path: pathlib.Path, bvid: str) -> bool:
    name = path.name
    return f"[{bvid}]" in name or re.search(rf"\[{re.escape(bvid)}_p\d+\]", name) is not None


def run(cmd: list[str], *, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
    )


def require_success(result: subprocess.CompletedProcess[str], label: str) -> str:
    if result.returncode != 0:
        raise RuntimeError(
            f"{label} failed with exit code {result.returncode}\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result.stdout


def load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def write_jsonl(path: pathlib.Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    path.write_text(payload + ("\n" if payload else ""), encoding="utf-8")


def append_jsonl(path: pathlib.Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def fetch_json(url: str, *, referer: str | None = None, timeout: int = 20) -> dict[str, Any]:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))



def final_markdown_path(item: dict[str, Any], output_dir: pathlib.Path) -> pathlib.Path:
    title = safe_filename(str(item.get("title") or item.get("bvid")))
    if output_dir.name == "Bilibili":
        return output_dir / f"{sequence_prefix(item)}{title}.md"
    owner = str(item.get("owner_name") or item.get("owner_mid") or "unknown_bilibili_owner")
    return output_dir / "Bilibili" / safe_filename(owner) / f"{sequence_prefix(item)}{title}.md"


def final_markdown_is_valid(item: dict[str, Any], output_dir: pathlib.Path) -> bool:
    path = final_markdown_path(item, output_dir)
    if not path.exists() or path.stat().st_size == 0:
        return False
    return str(item.get("url") or "") in path.read_text(encoding="utf-8", errors="ignore") and is_verified_final(path)


def draft_markdown_path(item: dict[str, Any], task_root: pathlib.Path) -> pathlib.Path:
    return task_root / "drafts" / f"{bilibili_upload_stem(item)}.draft.md"


def valid_draft(item: dict[str, Any], task_root: pathlib.Path, method: str | None = None) -> bool:
    path = draft_markdown_path(item, task_root)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    text = path.read_text(encoding="utf-8", errors="ignore")
    if DRAFT not in text or str(item.get("url") or "") not in text:
        return False
    return method is None or f"转写方式：{method}" in text


def pick_subtitle(item: dict[str, Any]) -> dict[str, Any] | None:
    subtitles = item.get("subtitles") if isinstance(item.get("subtitles"), list) else []
    if not subtitles:
        return None
    preferred = sorted(
        [sub for sub in subtitles if isinstance(sub, dict) and sub.get("subtitle_url")],
        key=lambda sub: (
            0 if str(sub.get("lan", "")).startswith("zh") else 1,
            0 if sub.get("ai_type") in (0, None) else 1,
            str(sub.get("lan_doc") or ""),
        ),
    )
    return preferred[0] if preferred else None


def download_subtitle(item: dict[str, Any], raw_dir: pathlib.Path) -> pathlib.Path | None:
    subtitle = pick_subtitle(item)
    if not subtitle:
        return None
    subtitle_url = str(subtitle["subtitle_url"])
    if subtitle_url.startswith("//"):
        subtitle_url = "https:" + subtitle_url
    payload = fetch_json(subtitle_url, referer=str(item["url"]))
    body = payload.get("body") if isinstance(payload.get("body"), list) else []
    segments = []
    lines = []
    for index, seg in enumerate(body, start=1):
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("content") or "").strip()
        if not text:
            continue
        start = float(seg.get("from") or 0)
        end = float(seg.get("to") or start)
        segments.append({"index": index, "start": start, "end": end, "text": text})
        lines.append(text)
    if not segments:
        return None
    bvid = str(item["bvid"])
    out = raw_dir / f"{bvid}.subtitle.json"
    out.write_text(
        json.dumps(
            {
                "language": subtitle.get("lan"),
                "source": "bilibili_subtitle",
                "segments": segments,
                "text": "\n".join(lines),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return out


def existing_audio(item: dict[str, Any], media_dir: pathlib.Path) -> pathlib.Path | None:
    bvid = str(item["bvid"])
    candidates = sorted(
        (
            path
            for path in media_dir.iterdir()
            if path.is_file() and f"[{bvid}]" in path.name
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ) if media_dir.exists() else []
    safe_stem = bilibili_upload_stem(item)
    candidates.sort(key=lambda path: (0 if path.stem == safe_stem else 1, -path.stat().st_mtime))
    for path in candidates:
        if path.suffix.lower() in {".m4a", ".m4s", ".mp3", ".wav", ".aac", ".opus", ".webm"}:
            return ensure_safe_audio_path(item, path, media_dir)
    return None


def item_audio_path(item: dict[str, Any], media_dir: pathlib.Path) -> pathlib.Path | None:
    return existing_audio(item, media_dir)


def download_audio(item: dict[str, Any], media_dir: pathlib.Path, cookies_from_browser: str) -> pathlib.Path:
    existing = existing_audio(item, media_dir)
    if existing:
        return existing
    media_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(YTDLP),
        "--cookies-from-browser",
        cookies_from_browser,
        "--no-playlist",
        "--format",
        TRANSCRIPT_AUDIO_FORMAT,
        "--paths",
        str(media_dir),
        "--output",
        f"{bilibili_upload_stem(item)}.%(ext)s",
        "--print",
        "after_move:filepath",
        "--socket-timeout",
        DOWNLOAD_SOCKET_TIMEOUT,
        "--retries",
        DOWNLOAD_RETRIES,
        "--fragment-retries",
        DOWNLOAD_RETRIES,
        "--retry-sleep",
        DOWNLOAD_RETRY_SLEEP,
        "--concurrent-fragments",
        "1",
        str(item["url"]),
    ]
    stdout = require_success(run(cmd, timeout=900), f"audio download {item['bvid']}")
    paths: list[pathlib.Path] = []
    for raw in stdout.splitlines():
        path = pathlib.Path(raw.strip()).expanduser()
        if path.exists():
            paths.append(ensure_safe_audio_path(item, path.resolve(), media_dir))
    if paths:
        return paths[-1]
    existing = existing_audio(item, media_dir)
    if existing:
        return existing
    raise RuntimeError(f"audio download did not produce a file for {item['bvid']}")


def transcript_path_for_audio(audio: pathlib.Path, raw_dir: pathlib.Path) -> pathlib.Path:
    return raw_dir / f"{audio.stem}.json"


def build_final_markdown(
    item: dict[str, Any],
    transcript: pathlib.Path,
    output_dir: pathlib.Path,
    method: str,
) -> pathlib.Path:
    final_dir = final_markdown_path(item, output_dir).parent
    cmd = [
        sys.executable,
        str(MARKDOWN_SCRIPT),
        "--transcript",
        str(transcript),
        "--source",
        "Bilibili",
        "--link",
        str(item["url"]),
        "--title",
        str(item["title"]),
        "--method",
        method,
        "--output-dir",
        str(final_dir),
    ]
    stdout = require_success(run(cmd, timeout=120), f"markdown {item['bvid']}")
    output = pathlib.Path(stdout.strip().splitlines()[-1]).expanduser().resolve()
    if not output.exists():
        raise RuntimeError(f"Markdown output missing: {output}")
    return output


def load_status(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        return {"items": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_status(path: pathlib.Path, status: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def download_audio_manifest(args: argparse.Namespace) -> None:
    manifest = pathlib.Path(args.manifest).expanduser().resolve()
    rows = load_jsonl(manifest)
    task_root = pathlib.Path(args.task_root).expanduser().resolve()
    media_dir = task_root / "media"
    status_path = task_root / "audio_status.json"
    audit_path = task_root / "audio_batches.jsonl"
    status = load_status(status_path)
    status.setdefault("items", {})

    selected = [
        item
        for item in rows
        if int(item.get("index", 0)) >= args.start_index
        and (args.end_index is None or int(item.get("index", 0)) <= args.end_index)
    ]
    if args.limit:
        selected = selected[: args.limit]

    batch_started = time.monotonic()
    batch_wall_started = now_utc()
    batch_items: list[dict[str, Any]] = []
    batch_no = 1
    for item in selected:
        bvid = str(item["bvid"])
        started = time.monotonic()
        try:
            audio = download_audio(item, media_dir, args.cookies_from_browser)
            elapsed = round(time.monotonic() - started, 2)
            record = {
                "state": "audio_downloaded",
                "title": item.get("title"),
                "url": item.get("url"),
                "audio": str(audio),
                "bytes": audio.stat().st_size,
                "seconds": elapsed,
                "updated_at": now_utc(),
            }
            status["items"][bvid] = record
            batch_items.append({"bvid": bvid, "state": "audio_downloaded", "seconds": elapsed, "bytes": audio.stat().st_size})
        except Exception as exc:  # noqa: BLE001 - keep batch resumable
            elapsed = round(time.monotonic() - started, 2)
            record = {
                "state": "error",
                "title": item.get("title"),
                "url": item.get("url"),
                "error": str(exc),
                "seconds": elapsed,
                "updated_at": now_utc(),
            }
            status["items"][bvid] = record
            batch_items.append({"bvid": bvid, "state": "error", "error": str(exc), "seconds": elapsed})
            if args.stop_on_error:
                save_status(status_path, status)
                break
        save_status(status_path, status)

        if len(batch_items) >= args.node_size:
            append_audio_audit(audit_path, batch_no, batch_wall_started, batch_started, batch_items)
            batch_no += 1
            batch_started = time.monotonic()
            batch_wall_started = now_utc()
            batch_items = []

    if batch_items:
        append_audio_audit(audit_path, batch_no, batch_wall_started, batch_started, batch_items)

    total = len(rows)
    items = status.get("items", {})
    downloaded = sum(1 for row in rows if items.get(str(row["bvid"]), {}).get("state") == "audio_downloaded")
    errors = sum(1 for row in rows if items.get(str(row["bvid"]), {}).get("state") == "error")
    summary = {"total": total, "audio_downloaded": downloaded, "errors": errors, "pending": total - downloaded - errors}
    status["summary"] = summary
    status["updated_at"] = now_utc()
    save_status(status_path, status)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.stop_on_error and (errors or summary["pending"]):
        raise RuntimeError(f"--stop-on-error: Bilibili audio incomplete: {summary}")


def append_audio_audit(
    audit_path: pathlib.Path,
    batch_no: int,
    batch_wall_started: str,
    batch_started: float,
    items: list[dict[str, Any]],
) -> None:
    elapsed = round(time.monotonic() - batch_started, 2)
    done = [item for item in items if item.get("state") == "audio_downloaded"]
    errors = [item for item in items if item.get("state") == "error"]
    audit = {
        "batch": batch_no,
        "node_size": len(items),
        "started_at": batch_wall_started,
        "ended_at": now_utc(),
        "elapsed_seconds": elapsed,
        "seconds_per_video": round(elapsed / len(items), 2) if items else 0,
        "done": len(done),
        "errors": len(errors),
        "bytes": sum(int(item.get("bytes") or 0) for item in done),
        "items": items,
        "optimization_note": "B 站抓取侧已收敛到音频优先；后续瓶颈转移到听记/ASR 后端。",
    }
    append_jsonl(audit_path, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))


def read_baidu_raw_markdown(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8").strip()
    text = re.sub(r"^# .+? raw transcript\s*", "", text, flags=re.S)
    return text.strip() + "\n"


def write_draft_markdown_from_text(item: dict[str, Any], body: str, draft_dir: pathlib.Path, method: str) -> pathlib.Path:
    output = draft_dir / f"{bilibili_upload_stem(item)}.draft.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and output.stat().st_size > 0:
        raise FileExistsError(f"有效 draft 已存在，拒绝覆盖：{output}")
    normalized_body = normalize_body(body)
    total = item.get("manifest_total") or item.get("total")
    sequence = str(item.get("index") or "").strip()
    sequence_line = f"合集序号：{int(sequence):02d}/{total}\n" if sequence.isdigit() and total else (
        f"合集序号：{int(sequence):02d}\n" if sequence.isdigit() else ""
    )
    duration = format_duration(item.get("duration"))
    markdown = (
        f"来源：Bilibili\n"
        f"链接：{item['url']}\n"
        f"BV号：{item.get('bvid') or ''}\n"
        f"UP主：{item.get('owner_name') or item.get('owner_mid') or ''}\n"
        f"{sequence_line}"
        f"内容日期：{item.get('pubdate_local') or ''}\n"
        "日期类型：发布时间\n"
        f"时长：{duration}\n"
        f"转写方式：{method}\n{DRAFT}\n说明：按 proofreading-rules 校对后通过 promote gate 才能进入正式目录。\n\n"
        f"# {item['title']}\n\n"
        f"{normalized_body}"
    )
    output.write_text(markdown, encoding="utf-8")
    return output


def import_netdisk_manifest(args: argparse.Namespace) -> None:
    manifest = pathlib.Path(args.manifest).expanduser().resolve()
    rows = load_jsonl(manifest)
    task_root = pathlib.Path(args.task_root).expanduser().resolve()
    media_dir = task_root / "media"
    output_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    baidu_root = pathlib.Path(args.baidu_root).expanduser().resolve()
    status_path = task_root / "netdisk_import_status.json"
    status = load_status(status_path)
    status.setdefault("items", {})

    selected = [
        item
        for item in rows
        if int(item.get("index", 0)) >= args.start_index
        and (args.end_index is None or int(item.get("index", 0)) <= args.end_index)
    ]
    if args.limit:
        selected = selected[: args.limit]

    for item in selected:
        item["manifest_total"] = len(rows)
        bvid = str(item["bvid"])
        if valid_draft(item, task_root, "baidu_netdisk_listennote"):
            status["items"][bvid] = {
                "state": "draft_requires_proofreading",
                "draft": str(draft_markdown_path(item, task_root)),
                "updated_at": now_utc(),
            }
            save_status(status_path, status)
            continue
        audio = item_audio_path(item, media_dir)
        if audio:
            transcript_dir_path = baidu_root / "transcripts" / baidu_safe_name(audio)
        else:
            matches = [
                path
                for path in (baidu_root / "transcripts").iterdir()
                if path.is_dir() and transcript_dir_matches_bvid(path, bvid)
            ]
            transcript_dir_path = matches[0] if matches else None
        if transcript_dir_path is None:
            status["items"][bvid] = {"state": "missing_netdisk_transcript", "updated_at": now_utc()}
            save_status(status_path, status)
            continue
        stem = transcript_dir_path.name
        raw_md = transcript_dir_path / f"{stem}_raw.md"
        timed_md = transcript_dir_path / f"{stem}.md"
        jsonl = transcript_dir_path / f"{stem}.jsonl"
        source_md = timed_md if timed_md.exists() else raw_md
        if not source_md.exists():
            status["items"][bvid] = {
                "state": "missing_netdisk_transcript",
                "audio": str(audio) if audio else None,
                "expected": str(source_md),
                "updated_at": now_utc(),
            }
            save_status(status_path, status)
            continue
        body = read_baidu_raw_markdown(raw_md) if raw_md.exists() else source_md.read_text(encoding="utf-8").strip()
        output = write_draft_markdown_from_text(item, body, task_root / "drafts", "baidu_netdisk_listennote")
        status["items"][bvid] = {
            "state": "draft_requires_proofreading",
            "audio": str(audio) if audio else None,
            "netdisk_markdown": str(source_md),
            "netdisk_jsonl": str(jsonl) if jsonl.exists() else None,
            "final_markdown": str(output),
            "updated_at": now_utc(),
        }
        save_status(status_path, status)

    items = status.get("items", {})
    total = len(selected)
    selected_ids = {str(row["bvid"]) for row in selected}
    done = sum(1 for bvid in selected_ids if items.get(bvid, {}).get("state") == "done")
    missing = sum(1 for bvid in selected_ids if bvid in items and items[bvid].get("state") != "done")
    summary = {"total": total, "done": done, "not_done_recorded": missing, "pending": total - done - missing}
    status["summary"] = summary
    status["updated_at"] = now_utc()
    save_status(status_path, status)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def selected_manifest_rows(args: argparse.Namespace, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected = [
        item
        for item in rows
        if int(item.get("index", 0)) >= args.start_index
        and (args.end_index is None or int(item.get("index", 0)) <= args.end_index)
    ]
    if args.limit:
        selected = selected[: args.limit]
    return selected


def baidupcs_candidates() -> list[str | pathlib.Path]:
    return [
        "BaiduPCS-Go",
        "baidupcs-go",
        BAIDU_LISTENNOTE_ROOT / "tools" / "bin" / "BaiduPCS-Go",
        BAIDU_LISTENNOTE_ROOT / "tools" / "bin" / "baidupcs-go",
    ]


def find_baidupcs() -> pathlib.Path | None:
    for candidate in baidupcs_candidates():
        candidate_path = pathlib.Path(candidate)
        if candidate_path.is_absolute() and os.access(candidate_path, os.X_OK):
            return candidate_path
        resolved = shutil.which(str(candidate))
        if resolved:
            return pathlib.Path(resolved)
    return None


def resolve_upload_mode(raw_mode: str) -> tuple[str, str]:
    if raw_mode != "pcs":
        return raw_mode, f"explicit:{raw_mode}"
    pcs = find_baidupcs()
    if pcs:
        return "pcs", f"required:found_baidupcs:{pcs}"
    return "pcs", "required:baidupcs_not_found"


def write_upload_map(task_root: pathlib.Path, rows: list[dict[str, Any]], media_files: list[pathlib.Path]) -> None:
    by_bvid = {str(row.get("bvid")): row for row in rows}
    records = []
    for audio in media_files:
        match = re.search(r"\[(BV[0-9A-Za-z]+)(?:_p\d+)?\]|(BV[0-9A-Za-z]+)", audio.stem)
        bvid = (match.group(1) or match.group(2)) if match else ""
        item = by_bvid.get(bvid, {})
        records.append(
            {
                "bvid": bvid,
                "title": item.get("title"),
                "audio": str(audio),
                "baidu_transcript_stem": baidu_safe_name(audio),
                "expected_transcript_dir": str(BAIDU_LISTENNOTE_ROOT / "transcripts" / baidu_safe_name(audio)),
            }
        )
    (task_root / "baidu_upload_map.json").write_text(
        json.dumps({"created_at": now_utc(), "items": records}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_baidu_netdisk_batch(
    *,
    media_files: list[pathlib.Path],
    remote_dir: str,
    upload_mode: str,
    timeout: float,
    poll_interval: float,
    dry_run: bool,
    rerun_existing: bool,
    min_existing_bytes: int,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(BAIDU_LISTENNOTE_SCRIPT),
        "--use-app-cookies",
        "run-netdisk-batch",
        "--upload-mode",
        upload_mode,
        "--remote-dir",
        remote_dir,
        "--timeout",
        str(timeout),
        "--poll-interval",
        str(poll_interval),
        "--min-existing-bytes",
        str(min_existing_bytes),
    ]
    if dry_run:
        cmd.append("--dry-run")
    if rerun_existing:
        cmd.append("--rerun-existing")
    cmd.extend(str(path) for path in media_files)
    return subprocess.run(
        cmd,
        cwd=str(BAIDU_LISTENNOTE_ROOT),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def apply_local_fallbacks(
    selected: list[dict[str, Any]],
    audio_items: list[dict[str, Any]],
    task_root: pathlib.Path,
    output_dir: pathlib.Path,
) -> tuple[int, list[dict[str, str]]]:
    done = 0
    errors: list[dict[str, str]] = []
    audio_by_bvid = {str(row.get("bvid")): pathlib.Path(str(row.get("audio"))) for row in audio_items if row.get("audio")}
    for item in selected:
        if final_markdown_is_valid(item, output_dir):
            continue
        if valid_draft(item, task_root):
            continue
        bvid = str(item.get("bvid"))
        audio = audio_by_bvid.get(bvid)
        if not audio or not audio.is_file():
            errors.append({"bvid": bvid, "error": "missing audio for local fallback"})
            continue
        try:
            payload_path = run_local_fallback(audio, task_root / "local_asr", language="zh")
            payload = json.loads(payload_path.read_text(encoding="utf-8"))
            body = "\n\n".join(str(row.get("text", "")).strip() for row in payload.get("segments", []) if str(row.get("text", "")).strip())
            write_draft_markdown_from_text(item, body, task_root / "drafts", "local_asr_fallback")
            done += 1
        except Exception as exc:  # noqa: BLE001
            errors.append({"bvid": bvid, "error": str(exc)})
    return done, errors


def require_complete_outputs(selected: list[dict[str, Any]], output_dir: pathlib.Path) -> int:
    done = sum(1 for item in selected if final_markdown_is_valid(item, output_dir))
    if done != len(selected):
        raise RuntimeError(f"长期文稿未完成：{done}/{len(selected)}；不得以成功状态退出。")
    return done


def process_baidu_manifest(args: argparse.Namespace) -> None:
    started = time.monotonic()
    manifest = pathlib.Path(args.manifest).expanduser().resolve()
    rows = load_jsonl(manifest)
    task_root = pathlib.Path(args.task_root).expanduser().resolve()
    media_dir = task_root / "media"
    output_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    remote_dir = args.remote_dir or f"/AI转写/inbox/{task_root.name}"
    upload_mode, upload_mode_reason = resolve_upload_mode(args.upload_mode)
    status_path = task_root / "baidu_process_status.json"
    selected = selected_manifest_rows(args, rows)

    audio_started = time.monotonic()
    audio_items: list[dict[str, Any]] = []
    for item in selected:
        bvid = str(item["bvid"])
        item_started = time.monotonic()
        try:
            audio = download_audio(item, media_dir, args.cookies_from_browser)
            audio_items.append(
                {
                    "bvid": bvid,
                    "state": "audio_downloaded",
                    "audio": str(audio),
                    "bytes": audio.stat().st_size,
                    "seconds": round(time.monotonic() - item_started, 2),
                }
            )
        except Exception as exc:  # noqa: BLE001
            audio_items.append(
                {
                    "bvid": bvid,
                    "state": "error",
                    "error": str(exc),
                    "seconds": round(time.monotonic() - item_started, 2),
                }
            )
            if args.stop_on_error:
                break
    audio_elapsed = round(time.monotonic() - audio_started, 2)
    media_files = [
        pathlib.Path(item["audio"])
        for item in audio_items
        if item.get("state") == "audio_downloaded" and pathlib.Path(str(item.get("audio"))).exists()
    ]
    write_upload_map(task_root, selected, media_files)
    if len(media_files) != len(selected):
        summary = {
            "state": "audio_incomplete",
            "total": len(selected),
            "audio_downloaded": len(media_files),
            "audio_errors": [item for item in audio_items if item.get("state") == "error"],
            "audio_seconds": audio_elapsed,
            "upload_mode": upload_mode,
            "upload_mode_reason": upload_mode_reason,
            "updated_at": now_utc(),
        }
        status_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if args.stop_on_error:
            raise RuntimeError(f"--stop-on-error: Bilibili process-baidu audio incomplete: {summary}")

    baidu_started = time.monotonic()
    baidu_result = run_baidu_netdisk_batch(
        media_files=media_files,
        remote_dir=remote_dir,
        upload_mode=upload_mode,
        timeout=args.baidu_timeout,
        poll_interval=args.poll_interval,
        dry_run=args.dry_run,
        rerun_existing=args.rerun_existing,
        min_existing_bytes=args.min_existing_bytes,
    )
    baidu_elapsed = round(time.monotonic() - baidu_started, 2)
    if baidu_result.returncode != 0:
        import_started = time.monotonic()
        imported_summary: dict[str, Any] | None = None
        if not args.dry_run:
            import_args = argparse.Namespace(
                manifest=str(manifest),
                task_root=str(task_root),
                output_dir=str(output_dir),
                baidu_root=str(BAIDU_LISTENNOTE_ROOT),
                start_index=args.start_index,
                end_index=args.end_index,
                limit=args.limit,
            )
            import_netdisk_manifest(import_args)
            final_done = sum(1 for item in selected if final_markdown_is_valid(item, output_dir))
            imported_summary = {"final_markdown_done": final_done}
        else:
            final_done = 0
        import_elapsed = round(time.monotonic() - import_started, 2)
        local_done = 0
        local_errors: list[dict[str, str]] = []
        if not args.dry_run and allow_local_asr_fallback():
            local_done, local_errors = apply_local_fallbacks(selected, audio_items, task_root, output_dir)
            final_done = sum(1 for item in selected if final_markdown_is_valid(item, output_dir))
        summary = {
            "state": "done_via_local_fallback" if final_done == len(selected) else ("baidu_partial_failed" if final_done else "baidu_failed"),
            "total": len(selected),
            "final_markdown_done": final_done,
            "audio_seconds": audio_elapsed,
            "baidu_seconds": baidu_elapsed,
            "import_seconds": import_elapsed,
            "returncode": baidu_result.returncode,
            "upload_mode": upload_mode,
            "upload_mode_reason": upload_mode_reason,
            "partial_import": imported_summary,
            "local_fallback_done": local_done,
            "local_fallback_errors": local_errors,
            "stdout_tail": baidu_result.stdout[-4000:],
            "stderr_tail": baidu_result.stderr[-4000:],
            "updated_at": now_utc(),
        }
        status_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        require_complete_outputs(selected, output_dir)
        return

    import_started = time.monotonic()
    import_args = argparse.Namespace(
        manifest=str(manifest),
        task_root=str(task_root),
        output_dir=str(output_dir),
        baidu_root=str(BAIDU_LISTENNOTE_ROOT),
        start_index=args.start_index,
        end_index=args.end_index,
        limit=args.limit,
    )
    if not args.dry_run:
        import_netdisk_manifest(import_args)
    import_elapsed = round(time.monotonic() - import_started, 2)

    final_done = 0
    if not args.dry_run:
        final_done = sum(1 for item in selected if final_markdown_is_valid(item, output_dir))
        if final_done != len(selected) and allow_local_asr_fallback():
            local_done, local_errors = apply_local_fallbacks(selected, audio_items, task_root, output_dir)
            final_done = sum(1 for item in selected if final_markdown_is_valid(item, output_dir))
        else:
            local_done, local_errors = 0, []
    elapsed = round(time.monotonic() - started, 2)
    speedup = None
    if args.baseline_seconds and elapsed:
        speedup = round((float(args.baseline_seconds) - elapsed) / float(args.baseline_seconds), 4)
    summary = {
        "state": "dry_run" if args.dry_run else ("done" if final_done == len(selected) else "import_incomplete"),
        "total": len(selected),
        "final_markdown_done": final_done,
        "audio_seconds": audio_elapsed,
        "baidu_seconds": baidu_elapsed,
        "import_seconds": import_elapsed,
        "elapsed_seconds": elapsed,
        "baseline_seconds": args.baseline_seconds,
        "speedup_fraction": speedup,
        "remote_dir": remote_dir,
        "upload_mode": upload_mode,
        "upload_mode_reason": upload_mode_reason,
        "dry_run": bool(args.dry_run),
        "baidu_stdout_tail": baidu_result.stdout[-4000:],
        "baidu_stderr_tail": baidu_result.stderr[-4000:],
        "local_fallback_done": local_done if not args.dry_run else 0,
        "local_fallback_errors": local_errors if not args.dry_run else [],
        "updated_at": now_utc(),
    }
    status_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not args.dry_run:
        require_complete_outputs(selected, output_dir)


def append_batch_audit(
    audit_path: pathlib.Path,
    batch_no: int,
    batch_wall_started: str,
    batch_started: float,
    items: list[dict[str, Any]],
) -> None:
    elapsed = round(time.monotonic() - batch_started, 2)
    done = [item for item in items if item.get("state") in {"done", "skipped_existing"}]
    errors = [item for item in items if item.get("state") == "error"]
    subtitles = [item for item in done if item.get("method") == "bilibili_subtitle"]
    audit = {
        "batch": batch_no,
        "node_size": len(items),
        "started_at": batch_wall_started,
        "ended_at": now_utc(),
        "elapsed_seconds": elapsed,
        "seconds_per_video": round(elapsed / len(items), 2) if items else 0,
        "done": len(done),
        "errors": len(errors),
        "subtitle_count": len(subtitles),
        "items": items,
        "optimization_note": optimization_note(items, elapsed),
    }
    append_jsonl(audit_path, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))


def optimization_note(items: list[dict[str, Any]], elapsed: float) -> str:
    errors = [item for item in items if item.get("state") == "error"]
    if errors:
        return "先修复失败项，再扩大并发；失败会比模型速度更影响整体吞吐。"
    if elapsed and len(items) >= 5 and elapsed / len(items) < 120:
        return "当前单批吞吐可接受；下一批可维持串行以降低风控和文件冲突。"
    return "继续观察下一批；先保持音频优先和断点续跑。"


def summarize_status(rows: list[dict[str, Any]], status: dict[str, Any]) -> dict[str, Any]:
    items = status.get("items", {}) if isinstance(status.get("items"), dict) else {}
    total = len(rows)
    done = sum(1 for row in rows if items.get(str(row["bvid"]), {}).get("state") == "done")
    errors = sum(1 for row in rows if items.get(str(row["bvid"]), {}).get("state") == "error")
    pending = total - done - errors
    return {"total": total, "done": done, "errors": errors, "pending": pending}


def print_status(args: argparse.Namespace) -> None:
    rows = load_jsonl(pathlib.Path(args.manifest).expanduser().resolve())
    status_path = pathlib.Path(args.task_root).expanduser().resolve() / "download_status.json"
    status = load_status(status_path)
    print(json.dumps(summarize_status(rows, status), ensure_ascii=False, indent=2))


def verify_manifest_outputs(args: argparse.Namespace) -> None:
    rows = load_jsonl(pathlib.Path(args.manifest).expanduser().resolve())
    task_root = pathlib.Path(args.task_root).expanduser().resolve()
    output_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    media_dir = task_root / "media"
    baidu_root = pathlib.Path(args.baidu_root).expanduser().resolve()

    missing_final: list[dict[str, Any]] = []
    missing_audio: list[dict[str, Any]] = []
    missing_netdisk: list[dict[str, Any]] = []
    method_mismatches: list[dict[str, Any]] = []
    for item in rows:
        bvid = str(item["bvid"])
        final_path = final_markdown_path(item, output_dir)
        final_valid = final_markdown_is_valid(item, output_dir)
        if not final_valid:
            missing_final.append({"bvid": bvid, "title": item.get("title")})
        elif args.require_method or args.forbid_method:
            text = final_path.read_text(encoding="utf-8", errors="ignore")
            method_match = re.search(r"^转写方式：(.+)$", text, flags=re.M)
            method = method_match.group(1).strip() if method_match else ""
            if args.require_method and method != args.require_method:
                method_mismatches.append(
                    {
                        "bvid": bvid,
                        "title": item.get("title"),
                        "method": method,
                        "expected": args.require_method,
                    }
                )
            if args.forbid_method and args.forbid_method in method:
                method_mismatches.append(
                    {
                        "bvid": bvid,
                        "title": item.get("title"),
                        "method": method,
                        "forbidden": args.forbid_method,
                    }
                )
        if not args.check_intermediates:
            continue
        audio = item_audio_path(item, media_dir)
        if not audio:
            missing_audio.append({"bvid": bvid, "title": item.get("title")})
            continue
        stem = baidu_safe_name(audio)
        transcript_dir_path = baidu_root / "transcripts" / stem
        raw_md = transcript_dir_path / f"{stem}_raw.md"
        if not raw_md.exists():
            missing_netdisk.append({"bvid": bvid, "title": item.get("title"), "expected": str(raw_md)})

    summary = {
        "total": len(rows),
        "final_markdown_done": len(rows) - len(missing_final),
        "intermediates_checked": bool(args.check_intermediates),
        "audio_present": len(rows) - len(missing_audio) if args.check_intermediates else None,
        "netdisk_transcript_present": len(rows) - len(missing_netdisk) if args.check_intermediates else None,
        "subtitle_total": sum(int(row.get("subtitle_count") or 0) for row in rows),
        "usable_subtitle_total": sum(int(row.get("usable_subtitle_count") or 0) for row in rows),
        "missing_final": missing_final,
        "missing_audio": missing_audio,
        "missing_netdisk": missing_netdisk,
        "method_mismatches": method_mismatches,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if missing_final or method_mismatches:
        raise SystemExit(2)


def ensure_project_tmp_path(path: pathlib.Path) -> None:
    tmp_root = DEFAULT_TMP_ROOT.resolve()
    try:
        path.resolve().relative_to(tmp_root)
    except ValueError as exc:
        raise RuntimeError(f"Refusing to clean outside project _tmp/: {path}") from exc


def cleanup_task(args: argparse.Namespace) -> None:
    rows = load_jsonl(pathlib.Path(args.manifest).expanduser().resolve())
    task_root = pathlib.Path(args.task_root).expanduser().resolve()
    output_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    ensure_project_tmp_path(task_root)

    missing = [row for row in rows if not final_markdown_is_valid(row, output_dir)]
    if missing and not args.force:
        raise RuntimeError(
            "Refusing cleanup because final Markdown is incomplete: "
            + ", ".join(str(row.get("bvid")) for row in missing[:10])
        )

    removed: list[str] = []
    for name in ("media", "raw", "metadata", "asr_benchmark"):
        target = task_root / name
        if target.exists():
            shutil.rmtree(target)
            removed.append(str(target))

    print(json.dumps({"removed": removed, "kept": str(task_root)}, ensure_ascii=False, indent=2))


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--task-root",
        default=str(DEFAULT_TMP_ROOT / "bilibili-316183842-last-year"),
        help="Task directory for manifest, media, raw transcripts, and status.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bilibili manifest and transcript pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)


    process_baidu = sub.add_parser(
        "process-baidu",
        help="Download Bilibili audio, run Baidu Netdisk Listen Note, import final Markdown, and verify speed.",
    )
    add_common(process_baidu)
    process_baidu.add_argument("--manifest", required=True)
    process_baidu.add_argument("--cookies-from-browser", default="chrome")
    process_baidu.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    process_baidu.add_argument("--start-index", type=int, default=1)
    process_baidu.add_argument("--end-index", type=int)
    process_baidu.add_argument("--limit", type=int)
    process_baidu.add_argument(
        "--upload-mode",
        choices=("pcs", "web"),
        default="pcs",
        help="Default requires BaiduPCS-Go. Use web only for explicit manual diagnostics.",
    )
    process_baidu.add_argument("--remote-dir")
    process_baidu.add_argument("--baidu-timeout", type=float, default=45 * 60)
    process_baidu.add_argument("--poll-interval", type=float, default=30)
    process_baidu.add_argument("--min-existing-bytes", type=int, default=200)
    process_baidu.add_argument("--rerun-existing", action="store_true")
    process_baidu.add_argument("--dry-run", action="store_true")
    process_baidu.add_argument("--stop-on-error", action="store_true")
    process_baidu.add_argument("--baseline-seconds", type=float)

    audio = sub.add_parser("download-audio", help="Download Bilibili audio only for manifest entries.")
    add_common(audio)
    audio.add_argument("--manifest", required=True)
    audio.add_argument("--cookies-from-browser", default="chrome")
    audio.add_argument("--start-index", type=int, default=1)
    audio.add_argument("--end-index", type=int)
    audio.add_argument("--limit", type=int)
    audio.add_argument("--node-size", type=int, default=5)
    audio.add_argument("--stop-on-error", action="store_true")

    import_netdisk = sub.add_parser("import-netdisk", help="Import Baidu Listen Note outputs into final Markdown.")
    add_common(import_netdisk)
    import_netdisk.add_argument("--manifest", required=True)
    import_netdisk.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    import_netdisk.add_argument("--baidu-root", default=str(BAIDU_LISTENNOTE_ROOT))
    import_netdisk.add_argument("--start-index", type=int, default=1)
    import_netdisk.add_argument("--end-index", type=int)
    import_netdisk.add_argument("--limit", type=int)

    status = sub.add_parser("status", help="Print processing status.")
    add_common(status)
    status.add_argument("--manifest", required=True)

    verify = sub.add_parser("verify", help="Verify final Markdown and intermediate availability.")
    add_common(verify)
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    verify.add_argument("--baidu-root", default=str(BAIDU_LISTENNOTE_ROOT))
    verify.add_argument("--check-intermediates", action="store_true")
    verify.add_argument("--require-method")
    verify.add_argument("--forbid-method")

    cleanup = sub.add_parser("cleanup", help="Remove bulky Bilibili intermediate media after verification.")
    add_common(cleanup)
    cleanup.add_argument("--manifest", required=True)
    cleanup.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    cleanup.add_argument("--force", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "process-baidu":
        process_baidu_manifest(args)
        return 0
    if args.command == "download-audio":
        download_audio_manifest(args)
        return 0
    if args.command == "import-netdisk":
        import_netdisk_manifest(args)
        return 0
    if args.command == "status":
        print_status(args)
        return 0
    if args.command == "verify":
        verify_manifest_outputs(args)
        return 0
    if args.command == "cleanup":
        cleanup_task(args)
        return 0
    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
