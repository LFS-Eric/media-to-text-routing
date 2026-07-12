#!/usr/bin/env python3
"""Batch Douyin author posts into cleaned Markdown transcripts."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import pathlib
import re
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from http.cookiejar import Cookie
from typing import Any
from urllib.parse import parse_qs, urlparse

from mtr_config import final_video_root, tmp_root
from mtr_platform import VENV_DIR, venv_python
from local_fallback import run_local_fallback
from asset_state import DRAFT, is_verified_final


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILL_DIR = PROJECT_ROOT
VENV_PYTHON = venv_python()
VENDOR = SKILL_DIR / "vendor" / "douyin-downloader"
BAIDU_PIPELINE = SKILL_DIR / "scripts" / "baidu_listennote_pipeline.py"
FINAL_DIR = final_video_root()
TMP_ROOT = tmp_root()

COOKIE_NAMES = {
    "msToken",
    "ttwid",
    "odin_tt",
    "passport_csrf_token",
    "sid_guard",
    "s_v_web_id",
    "__ac_nonce",
    "__ac_signature",
    "bd_ticket_guard_client_data",
    "bd_ticket_guard_client_data_v2",
}

INVALID_FILENAME_CHARS = r'[\\/:*?"<>|]+'
VIDEO_SUFFIXES = {".mp4", ".m4v", ".mov", ".mkv", ".webm"}


class BaiduRouteError(RuntimeError):
    """Expected Baidu route/subprocess failure eligible for local fallback."""


def reexec_in_skill_venv() -> None:
    if pathlib.Path(sys.prefix).resolve() == VENV_DIR.resolve():
        return
    if not VENV_PYTHON.exists():
        raise SystemExit(
            "Skill 独立 Python 环境不存在。请先运行："
            "`python3 scripts/setup.py`"
        )
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), __file__, *sys.argv[1:]])


reexec_in_skill_venv()
sys.path.insert(0, str(VENDOR))

import aiohttp  # noqa: E402
from core.api_client import DouyinAPIClient  # noqa: E402
from yt_dlp.cookies import extract_cookies_from_browser  # noqa: E402


class QuietLogger:
    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


@dataclass
class RunPaths:
    task_dir: pathlib.Path
    media_dir: pathlib.Path
    transcript_dir: pathlib.Path
    baidu_dir: pathlib.Path
    audio_dir: pathlib.Path
    metadata_dir: pathlib.Path
    audits_dir: pathlib.Path
    manifest_path: pathlib.Path
    status_path: pathlib.Path


def cookie_matches(cookie: Cookie) -> bool:
    domain = (cookie.domain or "").lower()
    return "douyin.com" in domain or "iesdouyin.com" in domain


def load_douyin_cookies(profile: str) -> dict[str, str]:
    jar = extract_cookies_from_browser("chrome", profile, QuietLogger())
    cookies: dict[str, str] = {}
    for cookie in jar:
        if cookie_matches(cookie) and cookie.name in COOKIE_NAMES and cookie.value:
            cookies[cookie.name] = cookie.value
    return cookies


def safe_filename(text: str, fallback: str = "untitled", limit: int = 160) -> str:
    text = (text or "").strip() or fallback
    text = re.sub(INVALID_FILENAME_CHARS, "_", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].strip(" .") or fallback


def compact_title(text: str, fallback: str) -> str:
    text = re.sub(r"#\S+", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return fallback
    return text[:90].strip(" ，。,.") or fallback


def parse_date(raw: str) -> datetime:
    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise SystemExit(f"日期格式必须是 YYYY-MM-DD：{raw}") from exc


def default_since_date() -> str:
    return (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")


def task_id_from_url(url: str) -> str:
    token = re.sub(r"\W+", "-", url).strip("-").lower()[-28:]
    return f"douyin-{token or datetime.now().strftime('%Y%m%d-%H%M%S')}"


def validate_task_id(task_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", task_id or ""):
        raise SystemExit(
            "--task-id 只能使用英文、数字、点、下划线和连字符，且不能包含路径分隔符。"
        )
    return task_id


def make_paths(task_id: str) -> RunPaths:
    task_id = validate_task_id(task_id)
    task_dir = (TMP_ROOT / task_id).resolve()
    tmp_root = TMP_ROOT.resolve()
    try:
        inside_tmp = task_dir.is_relative_to(tmp_root)
    except AttributeError:
        inside_tmp = str(task_dir).startswith(str(tmp_root) + os.sep)
    if not inside_tmp:
        raise SystemExit(f"任务目录必须位于项目 _tmp/ 内：{task_dir}")
    paths = RunPaths(
        task_dir=task_dir,
        media_dir=task_dir / "media",
        transcript_dir=task_dir / "transcripts",
        baidu_dir=task_dir / "baidu",
        audio_dir=task_dir / "audio",
        metadata_dir=task_dir / "metadata",
        audits_dir=task_dir / "audits",
        manifest_path=task_dir / "manifest.jsonl",
        status_path=task_dir / "status.json",
    )
    for path in (
        paths.media_dir,
        paths.transcript_dir,
        paths.baidu_dir,
        paths.audio_dir,
        paths.metadata_dir,
        paths.audits_dir,
        FINAL_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)
    return paths


def write_json(path: pathlib.Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_jsonl(path: pathlib.Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False))
        fh.write("\n")


def load_manifest(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            items.append(item)
    return items


def create_time_to_date(ts: Any) -> str:
    try:
        value = int(ts or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        return ""
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d")


def canonical_video_url(aweme_id: str) -> str:
    return f"https://www.douyin.com/video/{aweme_id}"


def extract_sec_uid_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for key in ("sec_uid", "sec_user_id"):
        value = query.get(key)
        if value and value[0]:
            return value[0]
    match = re.search(r"/user/([A-Za-z0-9_-]+)", parsed.path)
    if match:
        return match.group(1)
    return None


def extract_aweme_id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for key in ("modal_id", "aweme_id", "vid"):
        value = query.get(key)
        if value and re.fullmatch(r"\d{12,25}", value[0]):
            return value[0]
    match = re.search(r"/video/(\d{12,25})", parsed.path)
    if match:
        return match.group(1)
    if re.fullmatch(r"\d{12,25}", url):
        return url
    return None


async def resolve_input(url_or_id: str, client: DouyinAPIClient) -> tuple[str, str | None]:
    raw = url_or_id.strip()
    resolved = raw
    parsed = urlparse(raw)
    if parsed.netloc in {"v.douyin.com", "v.iesdouyin.com"} or raw.startswith(("v.douyin.com", "v.iesdouyin.com")):
        normalized = raw if parsed.scheme else f"https://{raw}"
        resolved = await client.resolve_short_url(normalized) or normalized

    sec_uid = extract_sec_uid_from_url(resolved)
    if sec_uid:
        return resolved, sec_uid

    aweme_id = extract_aweme_id_from_url(resolved)
    if aweme_id:
        detail = await client.get_video_detail(aweme_id)
        author = detail.get("author", {}) if isinstance(detail, dict) else {}
        sec_uid = author.get("sec_uid") if isinstance(author, dict) else None
        if sec_uid:
            return resolved, str(sec_uid)

    raise SystemExit(f"无法从链接中解析作者 sec_uid：{resolved}")


def normalize_page_items(page: dict[str, Any]) -> list[dict[str, Any]]:
    raw = page.get("aweme_list") or page.get("items") or []
    return [item for item in raw if isinstance(item, dict) and item.get("aweme_id")]


async def fetch_recent_posts(
    client: DouyinAPIClient,
    sec_uid: str,
    since: datetime,
    *,
    max_items: int = 0,
) -> list[dict[str, Any]]:
    since_ts = int(since.timestamp())
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    max_cursor = 0
    stopped_by_old_page = False

    while True:
        page = await client.get_user_post(sec_uid, max_cursor, 20)
        page_items = normalize_page_items(page)
        if not page_items:
            break

        newest_on_page = 0
        for item in page_items:
            aweme_id = str(item.get("aweme_id") or "")
            if not aweme_id or aweme_id in seen:
                continue
            seen.add(aweme_id)
            create_time = int(item.get("create_time") or 0)
            newest_on_page = max(newest_on_page, create_time)
            if create_time >= since_ts:
                items.append(item)
                if max_items and len(items) >= max_items:
                    return items

        if newest_on_page and newest_on_page < since_ts:
            stopped_by_old_page = True
            break

        if not page.get("has_more"):
            break
        next_cursor = int(page.get("max_cursor") or 0)
        if next_cursor == max_cursor:
            break
        max_cursor = next_cursor

    if not items and not stopped_by_old_page:
        return []
    return items


def media_type(detail: dict[str, Any]) -> str:
    if detail.get("image_post_info") or detail.get("images") or detail.get("image_list"):
        return "gallery"
    aweme_type = detail.get("aweme_type")
    if isinstance(aweme_type, int) and aweme_type in {2, 68, 150}:
        return "gallery"
    return "video"


def pick_best_play_addr(video: dict[str, Any]) -> dict[str, Any]:
    bit_rates = video.get("bit_rate")
    if isinstance(bit_rates, list) and bit_rates:
        best = max(bit_rates, key=lambda item: int(item.get("bit_rate") or 0))
        play_addr = best.get("play_addr")
        if isinstance(play_addr, dict):
            return play_addr
    return video.get("play_addr") or {}


def build_download_url(detail: dict[str, Any], client: DouyinAPIClient) -> tuple[str, dict[str, str]]:
    video = detail.get("video") or {}
    play_addr = pick_best_play_addr(video)
    urls = [url for url in (play_addr.get("url_list") or []) if url]
    urls.sort(key=lambda url: 0 if "watermark=0" in url else 1)
    headers = {
        "Referer": "https://www.douyin.com/",
        "Origin": "https://www.douyin.com",
        "Accept": "*/*",
        "User-Agent": client.headers.get("User-Agent", ""),
    }
    for url in urls:
        parsed = urlparse(url)
        if parsed.netloc.endswith("douyin.com") and "X-Bogus=" not in url:
            signed_url, ua = client.sign_url(url)
            headers["User-Agent"] = ua
            return signed_url, headers
        return url, headers
    raise RuntimeError("没有找到可下载的视频播放地址")


async def download_file(url: str, headers: dict[str, str], output: pathlib.Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=60)
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(url) as response:
            response.raise_for_status()
            with tmp.open("wb") as fh:
                async for chunk in response.content.iter_chunked(1024 * 512):
                    if chunk:
                        fh.write(chunk)
    os.replace(tmp, output)


async def download_video(detail: dict[str, Any], client: DouyinAPIClient, paths: RunPaths) -> pathlib.Path:
    aweme_id = str(detail.get("aweme_id") or "")
    publish_date = create_time_to_date(detail.get("create_time")) or "unknown-date"
    title = compact_title(str(detail.get("desc") or ""), aweme_id)
    output = paths.media_dir / f"{publish_date}_{safe_filename(title, aweme_id, 100)}_{aweme_id}.mp4"
    if output.exists() and output.stat().st_size > 0:
        return output
    last_error: Exception | None = None
    current_detail = detail
    for attempt in range(1, 4):
        try:
            download_url, headers = build_download_url(current_detail, client)
            await download_file(download_url, headers, output)
            return output
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            output.with_suffix(output.suffix + ".tmp").unlink(missing_ok=True)
            if attempt < 3:
                refreshed = await client.get_video_detail(aweme_id, suppress_error=True)
                if refreshed:
                    current_detail = refreshed
                await asyncio.sleep(1.5 * attempt)
    if last_error:
        raise last_error
    return output


def normalize_text(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"\s+", " ", text)
    text = text.replace(" ,", "，").replace(" .", "。")
    return text.strip()


def load_segments(transcript_json: pathlib.Path) -> list[dict[str, Any]]:
    payload = json.loads(transcript_json.read_text(encoding="utf-8"))
    segments = payload.get("segments") if isinstance(payload, dict) else None
    if not isinstance(segments, list):
        return []
    clean: list[dict[str, Any]] = []
    last_text = ""
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        text = normalize_text(str(segment.get("text") or ""))
        if not text or text == last_text:
            continue
        clean.append(
            {
                "start": float(segment.get("start") or 0),
                "end": float(segment.get("end") or 0),
                "text": text,
            }
        )
        last_text = text
    return clean


def load_baidu_segments(jsonl_path: pathlib.Path) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    if not jsonl_path.exists():
        return clean
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        text = normalize_text(str(item.get("text") or ""))
        if not text:
            continue
        try:
            start = float(item.get("start_ms") or 0) / 1000
            end = float(item.get("end_ms") or 0) / 1000
        except (TypeError, ValueError):
            start = 0.0
            end = 0.0
        clean.append({"start": start, "end": end, "text": text})
    return clean


def segments_to_markdown_body(segments: list[dict[str, Any]]) -> str:
    paragraphs: list[str] = []
    current = ""
    last_end = 0.0
    for segment in segments:
        text = str(segment["text"]).strip()
        start = float(segment.get("start") or 0)
        gap = start - last_end
        should_break = bool(current) and (
            gap >= 2.5
            or len(current) >= 180
            or current.endswith(("。", "！", "？", ".", "!", "?"))
        )
        if should_break:
            paragraphs.append(current.strip())
            current = text
        else:
            current = f"{current}{text}" if current else text
        last_end = float(segment.get("end") or start)
    if current.strip():
        paragraphs.append(current.strip())
    return "\n\n".join(paragraphs).strip() + "\n"


def final_markdown_path(detail: dict[str, Any], used_paths: set[pathlib.Path]) -> pathlib.Path:
    aweme_id = str(detail.get("aweme_id") or "")
    title = compact_title(str(detail.get("desc") or ""), aweme_id)
    author = detail.get("author", {}) if isinstance(detail.get("author"), dict) else {}
    author_name = str(author.get("nickname") or "unknown_douyin_author")
    output_dir = FINAL_DIR / "Douyin" / safe_filename(author_name, "unknown_douyin_author")
    output_dir.mkdir(parents=True, exist_ok=True)
    base = output_dir / f"{safe_filename(title, aweme_id)}.md"
    if base not in used_paths and not base.exists():
        used_paths.add(base)
        return base
    candidate = output_dir / f"{safe_filename(title, aweme_id)}_{aweme_id}.md"
    used_paths.add(candidate)
    return candidate


def find_existing_final_markdown(aweme_id: str) -> pathlib.Path | None:
    needle = canonical_video_url(aweme_id)
    for path in FINAL_DIR.rglob("*.md"):
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:2000]
        except OSError:
            continue
        if needle in head and is_verified_final(path):
            return path
    return None


def write_markdown(
    detail: dict[str, Any],
    transcript_path: pathlib.Path,
    output: pathlib.Path,
    *,
    resolved_url: str,
    method: str,
) -> None:
    if transcript_path.suffix.lower() == ".jsonl":
        segments = load_baidu_segments(transcript_path)
    else:
        segments = load_segments(transcript_path)
    body = segments_to_markdown_body(segments)
    aweme_id = str(detail.get("aweme_id") or "")
    title = compact_title(str(detail.get("desc") or ""), aweme_id)
    author = detail.get("author", {}) if isinstance(detail.get("author"), dict) else {}
    author_name = str(author.get("nickname") or "")
    publish_date = create_time_to_date(detail.get("create_time"))
    source_link = canonical_video_url(aweme_id)
    markdown = (
        "来源：Douyin\n"
        f"链接：{source_link}\n"
        f"作者：{author_name}\n"
        f"内容日期：{publish_date}\n"
        "日期类型：发布时间\n"
        f"转写方式：{method}\n{DRAFT}\n说明：按 proofreading-rules 校对后通过 promote gate 才能进入正式目录。\n"
        f"原始入口：{resolved_url}\n\n"
        f"# {title}\n\n"
        f"{body}"
    )
    output.write_text(markdown, encoding="utf-8")


def load_baidu_pipeline(paths: RunPaths):
    if not BAIDU_PIPELINE.exists():
        raise RuntimeError(f"找不到百度听记脚本：{BAIDU_PIPELINE}")
    spec = importlib.util.spec_from_file_location(
        "project_baidu_listennote_pipeline", BAIDU_PIPELINE
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载百度听记脚本：{BAIDU_PIPELINE}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.ROOT = paths.baidu_dir
    module.STATE_DIR = paths.baidu_dir / "_baidu_listennote_state"
    return module


def short_baidu_source(media_path: pathlib.Path, paths: RunPaths) -> pathlib.Path:
    match = re.search(r"(\d{15,25})", media_path.stem)
    aweme_id = match.group(1) if match else media_path.stem[:40]
    short_dir = paths.baidu_dir / "upload_media"
    short_dir.mkdir(parents=True, exist_ok=True)
    short_path = short_dir / f"{aweme_id}{media_path.suffix.lower()}"
    if short_path.exists() and short_path.stat().st_size > 0:
        return short_path
    try:
        os.link(media_path, short_path)
    except OSError:
        shutil.copy2(media_path, short_path)
    return short_path


def short_baidu_source_path(media_path: pathlib.Path, paths: RunPaths) -> pathlib.Path:
    match = re.search(r"(\d{15,25})", media_path.stem)
    aweme_id = match.group(1) if match else media_path.stem[:40]
    return paths.baidu_dir / "upload_media" / f"{aweme_id}{media_path.suffix.lower()}"


def run_baidu_transcribe(
    media_path: pathlib.Path,
    paths: RunPaths,
    args: argparse.Namespace,
) -> pathlib.Path:
    module = load_baidu_pipeline(paths)
    upload_source = short_baidu_source(media_path, paths)
    safe_name = module.safe_name(upload_source)
    out_dir = paths.baidu_dir / "transcripts" / safe_name
    out_jsonl = out_dir / f"{safe_name}.jsonl"
    if out_jsonl.exists() and out_jsonl.stat().st_size > 0:
        return out_jsonl

    baidu_args = argparse.Namespace(
        ffmpeg=args.ffmpeg,
        baidupcs="BaiduPCS-Go",
        audio_dir=paths.audio_dir,
        codec=args.audio_codec,
        force=False,
        glob=None,
        limit=None,
        cookie=None,
        use_app_cookies=args.baidu_use_app_cookies,
        sources=[str(upload_source)],
        remote_dir=args.baidu_remote_dir,
        remote_path=None,
        skip_upload=False,
        upload_mode=args.baidu_upload_mode,
        dry_run=False,
        owner_uk=None,
        create_note=args.baidu_create_note,
        timeout=args.baidu_timeout,
        poll_interval=args.baidu_poll_interval,
    )
    code = 99
    last_error = ""
    for attempt in range(1, 4):
        try:
            code = module.command_run_netdisk(baidu_args)
            if code == 0:
                break
            last_error = f"exit code {code}"
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            code = 99
        if attempt < 3:
            time.sleep(5 * attempt)
    if code != 0:
        raise BaiduRouteError(f"百度网盘听记失败，退出码 {code}：{last_error}")
    if out_jsonl.exists() and out_jsonl.stat().st_size > 0:
        return out_jsonl

    raw_md = out_dir / f"{safe_name}_raw.md"
    if raw_md.exists() and raw_md.stat().st_size > 0:
        fallback_json = paths.transcript_dir / f"{media_path.stem}.baidu.json"
        write_json(
            fallback_json,
            {
                "language": "zh",
                "segments": [
                    {
                        "index": 1,
                        "start": 0,
                        "end": 0,
                        "text": raw_md.read_text(encoding="utf-8"),
                    }
                ],
            },
        )
        return fallback_json
    raise BaiduRouteError(f"百度听记完成后没有找到 JSONL：{out_jsonl}")


def item_record(detail: dict[str, Any], author_name: str) -> dict[str, Any]:
    aweme_id = str(detail.get("aweme_id") or "")
    desc = str(detail.get("desc") or "")
    return {
        "aweme_id": aweme_id,
        "title": compact_title(desc, aweme_id),
        "desc": desc,
        "author": author_name,
        "publish_date": create_time_to_date(detail.get("create_time")),
        "create_time": detail.get("create_time"),
        "media_type": media_type(detail),
        "source_url": canonical_video_url(aweme_id),
    }


async def refresh_manifest(
    args: argparse.Namespace,
    paths: RunPaths,
    client: DouyinAPIClient,
    resolved_url: str,
    sec_uid: str,
    since: datetime,
) -> list[dict[str, Any]]:
    existing = load_manifest(paths.manifest_path)
    if existing and not args.refresh_manifest:
        return existing

    user_info = await client.get_user_info(sec_uid) or {}
    author_name = str(user_info.get("nickname") or sec_uid)
    posts = await fetch_recent_posts(client, sec_uid, since, max_items=args.limit)
    posts.sort(key=lambda item: int(item.get("create_time") or 0), reverse=True)

    paths.manifest_path.write_text("", encoding="utf-8")
    records: list[dict[str, Any]] = []
    for detail in posts:
        record = item_record(detail, author_name)
        records.append(record)
        append_jsonl(paths.manifest_path, record)
        metadata_path = paths.metadata_dir / f"{record['aweme_id']}.json"
        write_json(metadata_path, detail)

    status = {
        "task_id": args.task_id,
        "input_url": args.url,
        "resolved_url": resolved_url,
        "sec_uid": sec_uid,
        "author": author_name,
        "since_date": since.strftime("%Y-%m-%d"),
        "manifest_count": len(records),
        "video_count": sum(1 for item in records if item.get("media_type") == "video"),
        "non_video_count": sum(1 for item in records if item.get("media_type") != "video"),
        "refreshed_at": datetime.now().isoformat(timespec="seconds"),
    }
    write_json(paths.status_path, status)
    return records


def load_detail(paths: RunPaths, aweme_id: str) -> dict[str, Any]:
    path = paths.metadata_dir / f"{aweme_id}.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def write_batch_audit(paths: RunPaths, batch_no: int, entries: list[dict[str, Any]], elapsed: float) -> pathlib.Path:
    path = paths.audits_dir / f"batch_{batch_no:03d}.md"
    ok = sum(1 for item in entries if item.get("status") == "done")
    skipped = sum(1 for item in entries if str(item.get("status", "")).startswith("skipped"))
    failed = sum(1 for item in entries if item.get("status") == "failed")
    lines = [
        f"# Batch {batch_no:03d}",
        "",
        f"- 时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- 本批数量：{len(entries)}",
        f"- 完成：{ok}",
        f"- 跳过：{skipped}",
        f"- 失败：{failed}",
        f"- 耗时：{elapsed:.1f}s",
        "",
        "## 明细",
        "",
    ]
    for item in entries:
        lines.append(
            f"- {item.get('status')}: {item.get('publish_date', '')} "
            f"{item.get('title', item.get('aweme_id'))} ({item.get('aweme_id')})"
        )
        if item.get("error"):
            lines.append(f"  - error: {item['error']}")
        if item.get("output"):
            lines.append(f"  - output: {item['output']}")
    lines.extend(
        [
            "",
            "## 迭代观察",
            "",
            "- 每条视频以 aweme_id 做恢复锚点，重复运行会跳过已有转写和最终 Markdown。",
            "- 媒体文件只作为中间产物，默认在成功生成 Markdown 后删除。",
            "- 如果失败集中在下载阶段，优先检查抖音签名、临时 CDN 链接和登录态。",
            "- 如果失败集中在百度听记阶段，优先检查百度网盘登录态、上传目录和轮询超时；不要切到本地 ASR。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def cleanup_success_intermediates(media_path: pathlib.Path, paths: RunPaths, args: argparse.Namespace) -> None:
    if not args.cleanup_media:
        return
    media_path.unlink(missing_ok=True)
    short_baidu_source_path(media_path, paths).unlink(missing_ok=True)
    audio_stems = {media_path.stem, short_baidu_source_path(media_path, paths).stem}
    for stem in audio_stems:
        for suffix in (".m4a", ".mp3"):
            audio_path = paths.audio_dir / f"{stem}{suffix}"
            audio_path.unlink(missing_ok=True)


async def process_batches(
    args: argparse.Namespace,
    paths: RunPaths,
    client: DouyinAPIClient,
    records: list[dict[str, Any]],
    resolved_url: str,
) -> int:
    status_payload = json.loads(paths.status_path.read_text(encoding="utf-8")) if paths.status_path.exists() else {}
    completed = set(status_payload.get("completed_aweme_ids") or [])
    failed_records = status_payload.get("failed") or {}
    used_final_paths = {path for path in FINAL_DIR.rglob("*.md")}

    non_video_ids = sorted(
        item["aweme_id"] for item in records if item.get("media_type") != "video"
    )
    status_payload["skipped_non_video_aweme_ids"] = non_video_ids

    pending = [
        item
        for item in records
        if item.get("media_type") == "video" and item["aweme_id"] not in completed
    ]
    if args.max_videos:
        pending = pending[: args.max_videos]

    total_done = 0
    batch_no = int(status_payload.get("last_batch_no") or 0)

    for start in range(0, len(pending), args.batch_size):
        batch = pending[start : start + args.batch_size]
        if not batch:
            break
        if args.stop_after_batches and (batch_no + 1) > args.stop_after_batches:
            break

        batch_no += 1
        batch_start = time.time()
        entries: list[dict[str, Any]] = []

        for record in batch:
            aweme_id = record["aweme_id"]
            entry = dict(record)
            try:
                detail = load_detail(paths, aweme_id)
                if not detail:
                    detail = await client.get_video_detail(aweme_id) or {}
                    if detail:
                        write_json(paths.metadata_dir / f"{aweme_id}.json", detail)
                if not detail:
                    raise RuntimeError("无法获取视频详情")
                if media_type(detail) != "video":
                    entry["status"] = f"skipped_{media_type(detail)}"
                    completed.add(aweme_id)
                    entries.append(entry)
                    continue

                existing_final = find_existing_final_markdown(aweme_id)
                if existing_final is not None:
                    entry["status"] = "done"
                    entry["output"] = str(existing_final)
                    completed.add(aweme_id)
                    failed_records.pop(aweme_id, None)
                    total_done += 1
                    entries.append(entry)
                    continue

                final_target = final_markdown_path(detail, used_final_paths)
                final_path = paths.task_dir / "drafts" / f"{aweme_id}.draft.md"
                final_path.parent.mkdir(parents=True, exist_ok=True)
                if final_path.exists() and final_path.stat().st_size > 0:
                    entry["status"] = "draft_requires_proofreading"
                    entry["draft"] = str(final_path)
                    entry["intended_final"] = str(final_target)
                    entries.append(entry)
                    continue

                media_path = await download_video(detail, client, paths)
                try:
                    transcript_json = run_baidu_transcribe(media_path, paths, args)
                    method = "baidu_netdisk_listennote"
                except BaiduRouteError as baidu_error:
                    transcript_json = run_local_fallback(media_path, paths.transcript_dir, language="zh")
                    method = "local_asr_fallback"
                    entry["baidu_error"] = str(baidu_error)
                write_markdown(
                    detail,
                    transcript_json,
                    final_path,
                    resolved_url=resolved_url,
                    method=method,
                )
                entry["status"] = "draft_requires_proofreading"
                entry["draft"] = str(final_path)
                entry["intended_final"] = str(final_target)
            except Exception as exc:  # noqa: BLE001
                entry["status"] = "failed"
                entry["error"] = str(exc)
                failed_records[aweme_id] = entry
            entries.append(entry)

        audit_path = write_batch_audit(paths, batch_no, entries, time.time() - batch_start)
        status_payload.update(
            {
                "completed_aweme_ids": sorted(completed),
                "failed": failed_records,
                "last_batch_no": batch_no,
                "last_audit": str(audit_path),
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        write_json(paths.status_path, status_payload)
        print(f"BATCH_AUDIT={audit_path}", flush=True)

    return total_done


def cleanup_task(paths: RunPaths, *, keep_audits: bool) -> None:
    for folder in (
        paths.media_dir,
        paths.transcript_dir,
        paths.audio_dir,
        paths.baidu_dir,
    ):
        if folder.exists():
            shutil.rmtree(folder)
    if not keep_audits:
        for folder in (paths.metadata_dir, paths.audits_dir):
            if folder.exists():
                shutil.rmtree(folder)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="抓取抖音作者近一年视频并生成项目 Markdown 文稿。")
    parser.add_argument("url", help="抖音作者页、单条视频、短链或 aweme_id")
    parser.add_argument("--task-id", help="任务 ID；默认从 URL 生成")
    parser.add_argument("--since-date", default=default_since_date(), help="只处理该日期以来的视频，格式 YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=0, help="清单最多抓取多少条，0 为不限")
    parser.add_argument("--max-videos", type=int, default=0, help="本次最多处理多少条，0 为不限")
    parser.add_argument("--batch-size", type=int, default=5, help="每批处理条数，默认 5")
    parser.add_argument("--stop-after-batches", type=int, default=0, help="本次最多处理多少批，0 为不限")
    parser.add_argument("--transcript-source", choices=("baidu-first",), default="baidu-first", help="百度优先；失败时使用本机既有 ASR")
    parser.add_argument("--ffmpeg", type=pathlib.Path, help="ffmpeg 路径，留空自动查找")
    parser.add_argument("--audio-codec", choices=("aac", "mp3"), default="aac", help="上传百度听记的临时音频编码")
    parser.add_argument("--baidu-remote-dir", default="/AI转写/inbox", help="百度网盘上传目录")
    parser.add_argument("--baidu-upload-mode", choices=("web", "pcs"), default="web", help="百度上传模式")
    parser.add_argument("--baidu-timeout", type=float, default=45 * 60, help="百度听记轮询超时秒数")
    parser.add_argument("--baidu-poll-interval", type=float, default=30, help="百度听记轮询间隔秒数")
    parser.add_argument("--baidu-create-note", action="store_true", help="同时创建百度智能笔记")
    parser.add_argument("--baidu-use-app-cookies", action="store_true", help="在支持的平台读取本机百度网盘 App Cookie 到内存作为登录态补充")
    parser.add_argument("--chrome-profile", default="Default", help="Chrome profile 名称，默认 Default")
    parser.add_argument("--refresh-manifest", action="store_true", help="重新抓取作者清单")
    parser.add_argument("--list-only", action="store_true", help="只生成/刷新清单，不下载和转写")
    parser.add_argument("--cleanup-media", action=argparse.BooleanOptionalAction, default=True, help="成功生成 Markdown 后删除临时视频")
    parser.add_argument("--cleanup-task", action="store_true", help="清理本任务 media/transcripts 临时目录")
    parser.add_argument("--cleanup-task-only", action="store_true", help="只清理本任务临时目录，不抓取清单、不处理视频")
    parser.add_argument("--keep-audits", action=argparse.BooleanOptionalAction, default=True, help="清理时保留 metadata/audits/status")
    return parser.parse_args()


async def amain() -> int:
    args = parse_args()
    if args.batch_size < 1:
        raise SystemExit("--batch-size 必须大于 0")
    args.task_id = validate_task_id(args.task_id or task_id_from_url(args.url))
    since = parse_date(args.since_date)
    paths = make_paths(args.task_id)
    if args.cleanup_task_only:
        cleanup_task(paths, keep_audits=args.keep_audits)
        return 0
    cached_status = {}
    if paths.status_path.exists():
        try:
            cached_status = json.loads(paths.status_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cached_status = {}

    cookies = load_douyin_cookies(args.chrome_profile)
    async with DouyinAPIClient(cookies=cookies, proxy="") as client:
        cached_resolved = str(cached_status.get("resolved_url") or "")
        cached_sec_uid = str(cached_status.get("sec_uid") or "")
        if cached_resolved and cached_sec_uid and not args.refresh_manifest:
            resolved_url, sec_uid = cached_resolved, cached_sec_uid
        else:
            resolved_url, sec_uid = await resolve_input(args.url, client)
        records = await refresh_manifest(args, paths, client, resolved_url, sec_uid, since)
        print(f"MANIFEST={paths.manifest_path}", flush=True)
        print(f"MANIFEST_COUNT={len(records)}", flush=True)
        if args.list_only:
            return 0
        done = await process_batches(args, paths, client, records, resolved_url)
        print(f"DONE_THIS_RUN={done}", flush=True)

    if args.cleanup_task:
        cleanup_task(paths, keep_audits=args.keep_audits)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(amain()))
