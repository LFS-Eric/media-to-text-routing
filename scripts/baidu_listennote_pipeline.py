#!/usr/bin/env python3
"""Upload media to Baidu Netdisk and export Listen Note transcripts.

This workflow is intentionally staged:

1. prepare-audio: extract a compact speech-preserving audio file.
2. run-netdisk: upload the audio through Baidu Netdisk web upload endpoints.
3. run-netdisk: call Baidu Netdisk's own Listen Note endpoints for transcript text.
4. upload-pan/export: legacy BaiduPCS-Go and browser fallbacks.

The Netdisk path uses the user's existing Baidu Netdisk login/SVIP capability,
not Baidu Cloud's paid AASR API. Browser automation is kept only as a fallback.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree


try:
    import mtr_platform
    from mtr_config import ensure_workspace_dirs, ffmpeg_path, workspace_root
except ImportError:  # pragma: no cover - allows standalone script reuse
    mtr_platform = None

    def workspace_root() -> Path:
        return Path.home() / "Desktop" / "media to text"

    def ffmpeg_path() -> Path | None:
        return None

    def ensure_workspace_dirs() -> None:
        workspace_root().mkdir(parents=True, exist_ok=True)


ensure_workspace_dirs()
ROOT = workspace_root()
DEFAULT_FFMPEG = ffmpeg_path()
DEFAULT_LISTENNOTE_URL = "https://pan.baidu.com/embed/listennote"
DEFAULT_REMOTE_DIR = "/AI转写/inbox"
LOCAL_BAIDUPCS = ROOT / "tools" / "bin" / (
    mtr_platform.executable_name("BaiduPCS-Go") if mtr_platform else "BaiduPCS-Go"
)
DEFAULT_BAIDUPCS_CONFIG_DIR = Path.home() / ".config" / "BaiduPCS-Go"
STATE_DIR = ROOT / "transcripts" / "_baidu_listennote_state"
DOWNLOADS_DIR = Path.home() / "Downloads"
CDP_BASE = "http://127.0.0.1:3456"
WEB_ACCESS_CHECK = Path.home() / ".codex" / "skills" / "web-access" / "scripts" / "check-deps.mjs"
PAN_APP_ID = "250528"
PAN_AUDIO_APPLY_URL = "https://pan.baidu.com/aitrans/audio/apply"
PAN_AINOTE_CREATE_URL = "https://pan.baidu.com/api/ainote/create"
PAN_AINOTE_LIST_URL = "https://pan.baidu.com/api/ainote/list"
PAN_ACCOUNT_URL = "https://pan.baidu.com/api/account/uinfo"
PAN_CREATE_URL = "https://pan.baidu.com/api/create"
PAN_PRECREATE_URL = "https://pan.baidu.com/api/precreate"
PCS_SUPERFILE_URL = "https://d.pcs.baidu.com/rest/2.0/pcs/superfile2"
UPLOAD_BLOCK_SIZE = 4 * 1024 * 1024
BAIDU_APP_COOKIE_DB = mtr_platform.baidu_app_cookie_db() if mtr_platform else None

VIDEO_PATTERNS = ("*.mp4", "*.mov", "*.mkv", "*.avi", "*.m4v")
MEDIA_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".mp3", ".m4a", ".aac", ".wav", ".flac"}


def safe_name(path: Path) -> str:
    name = path.stem
    for char in '/\\:*?"<>|':
        name = name.replace(char, "_")
    return name.strip() or "media"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and proc.returncode != 0:
        if proc.stdout:
            print(proc.stdout, file=sys.stderr)
        raise subprocess.CalledProcessError(proc.returncode, proc.args, output=proc.stdout)
    return proc


def baidupcs_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("BAIDUPCS_GO_CONFIG_DIR", str(DEFAULT_BAIDUPCS_CONFIG_DIR))
    return env


def find_executable(candidates: list[str | Path]) -> Path | None:
    for candidate in candidates:
        candidate_path = Path(candidate)
        if candidate_path.is_absolute() and os.access(candidate_path, os.X_OK):
            return candidate_path
        resolved = shutil.which(str(candidate))
        if resolved:
            return Path(resolved)
    return None


def require_ffmpeg(path: Path | None = None) -> Path:
    if path and path.exists():
        return path
    if DEFAULT_FFMPEG and DEFAULT_FFMPEG.exists():
        return DEFAULT_FFMPEG
    if mtr_platform:
        resolved = mtr_platform.find_executable(
            mtr_platform.ffmpeg_candidates(str(DEFAULT_FFMPEG) if DEFAULT_FFMPEG else None)
        )
    else:
        resolved = find_executable(["ffmpeg"])
    if resolved:
        return resolved
    raise SystemExit("ffmpeg not found. Install ffmpeg or pass --ffmpeg /path/to/ffmpeg.")


def discover_media(patterns: list[str] | None = None) -> list[Path]:
    found: set[Path] = set()
    for pattern in patterns or list(VIDEO_PATTERNS):
        found.update(path for path in ROOT.glob(pattern) if path.is_file())
    return sorted(found)


def output_audio_path(source: Path, audio_dir: Path, codec: str) -> Path:
    suffix = ".m4a" if codec == "aac" else ".mp3"
    return audio_dir / f"{safe_name(source)}{suffix}"


def extract_audio(source: Path, output: Path, ffmpeg: Path, codec: str, force: bool) -> bool:
    if output.exists() and output.stat().st_size > 0 and not force:
        return False

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(f"{output.stem}.part{output.suffix}")
    if tmp.exists():
        tmp.unlink()

    cmd = [str(ffmpeg), "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "24000"]
    if codec == "aac":
        cmd += ["-c:a", "aac", "-b:a", "64k", str(tmp)]
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", "64k", str(tmp)]

    run(cmd)
    tmp.replace(output)
    return True


def state_path(source: Path) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR / f"{safe_name(source)}.json"


def read_state(source: Path) -> dict[str, Any]:
    path = state_path(source)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(source: Path, data: dict[str, Any]) -> None:
    path = state_path(source)
    merged = read_state(source)
    merged.update(data)
    merged["updated_at"] = utc_now()
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")


def transcript_dir(source: Path) -> Path:
    path = ROOT / "transcripts" / safe_name(source)
    path.mkdir(parents=True, exist_ok=True)
    return path


def http_json(path: str, *, data: str | bytes | None = None, timeout: float = 60) -> Any:
    url = f"{CDP_BASE}{path}"
    body: bytes | None
    if isinstance(data, str):
        body = data.encode("utf-8")
    else:
        body = data
    request = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def check_cdp() -> tuple[bool, str]:
    try:
        result = http_json("/targets", timeout=5)
    except Exception as exc:  # noqa: BLE001 - user-facing diagnostic
        return False, str(exc)
    return True, json.dumps(result, ensure_ascii=False)[:500]


def start_cdp_proxy() -> tuple[bool, str]:
    if not WEB_ACCESS_CHECK.exists():
        return False, f"missing {WEB_ACCESS_CHECK}"
    proc = run(["node", str(WEB_ACCESS_CHECK)], check=False)
    ok, detail = check_cdp()
    return ok, proc.stdout.strip() if proc.stdout.strip() else detail


def cdp_result(payload: Any) -> Any:
    if isinstance(payload, dict):
        for key in ("result", "value", "data"):
            if key in payload:
                return payload[key]
    return payload


@dataclass
class CdpTab:
    target: str

    @classmethod
    def open(cls, url: str) -> "CdpTab":
        payload = http_json(f"/new?url={urllib.parse.quote(url, safe='')}", timeout=120)
        if isinstance(payload, dict):
            target = payload.get("id") or payload.get("targetId") or payload.get("target")
            if isinstance(target, dict):
                target = target.get("id")
            if target:
                return cls(str(target))
        text = json.dumps(payload, ensure_ascii=False)
        match = re.search(r'"(?:id|targetId)"\s*:\s*"([^"]+)"', text)
        if match:
            return cls(match.group(1))
        raise RuntimeError(f"Could not create browser tab: {payload}")

    def eval(self, script: str, timeout: float = 60) -> Any:
        payload = http_json(f"/eval?target={urllib.parse.quote(self.target)}", data=script, timeout=timeout)
        return cdp_result(payload)

    def set_files(self, selector: str, files: list[Path]) -> Any:
        payload = {"selector": selector, "files": [str(path) for path in files]}
        return http_json(
            f"/setFiles?target={urllib.parse.quote(self.target)}",
            data=json.dumps(payload, ensure_ascii=False),
            timeout=120,
        )

    def screenshot(self, path: Path) -> None:
        http_json(
            f"/screenshot?target={urllib.parse.quote(self.target)}&file={urllib.parse.quote(str(path))}",
            timeout=120,
        )

    def close(self) -> None:
        try:
            http_json(f"/close?target={urllib.parse.quote(self.target)}", timeout=10)
        except Exception:
            pass


PAGE_SNAPSHOT_JS = r"""
(() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const controls = [...document.querySelectorAll('button,a,[role=button],input,label,div,span')]
    .filter(visible)
    .map((el, i) => ({
      i,
      tag: el.tagName.toLowerCase(),
      text: clean(el.innerText || el.value || el.getAttribute('aria-label') || el.title),
      className: el.className ? String(el.className).slice(0, 120) : '',
      id: el.id || '',
    }))
    .filter(x => x.text && x.text.length <= 80)
    .slice(0, 220);
  const fileInputs = [...document.querySelectorAll('input[type=file]')]
    .map((el, i) => ({
      i,
      accept: el.accept || '',
      multiple: !!el.multiple,
      id: el.id || '',
      className: el.className ? String(el.className).slice(0, 120) : '',
    }));
  return {
    title: document.title,
    url: location.href,
    bodyText: clean(document.body.innerText).slice(0, 6000),
    controls,
    fileInputs,
  };
})()
"""


CLICK_TEXT_JS = r"""
((patternSource) => {
  const pattern = new RegExp(patternSource, 'i');
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const candidates = [...document.querySelectorAll('button,a,[role=button],label,div,span')]
    .filter(visible)
    .map((el) => ({ el, text: clean(el.innerText || el.getAttribute('aria-label') || el.title) }))
    .filter(({ text }) => text && pattern.test(text));
  if (!candidates.length) return { clicked: false };
  candidates[0].el.click();
  return { clicked: true, text: candidates[0].text };
})
"""


EXTRACT_TRANSCRIPT_JS = r"""
(() => {
  const clean = (s) => (s || '').replace(/\u00a0/g, ' ').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  const visible = (el) => {
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 40 && rect.height > 20;
  };
  const nodes = [...document.querySelectorAll('textarea,[contenteditable=true],article,main,section,div')]
    .filter(visible)
    .map((el) => {
      const text = clean(el.value || el.innerText || '');
      let score = text.length;
      if (/逐字稿|原文|转写|字幕|说话人|00:\d{2}|0\d:\d{2}/.test(text)) score += 2000;
      if (/上传|登录|会员|首页|文件|下载/.test(text.slice(0, 200))) score -= 300;
      return { text, score };
    })
    .filter(x => x.text.length > 200)
    .sort((a, b) => b.score - a.score);
  return nodes[0] || { text: '', score: 0 };
})()
"""


def page_snapshot(tab: CdpTab) -> dict[str, Any]:
    result = tab.eval(PAGE_SNAPSHOT_JS, timeout=30)
    if isinstance(result, str):
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return {"raw": result}
    return result if isinstance(result, dict) else {"raw": result}


def click_by_text(tab: CdpTab, pattern: str) -> dict[str, Any]:
    script = f"{CLICK_TEXT_JS}({json.dumps(pattern, ensure_ascii=False)})"
    result = tab.eval(script, timeout=30)
    if isinstance(result, dict):
        return result
    return {"raw": result}


def wait_for_file_input(tab: CdpTab, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snapshot = page_snapshot(tab)
        if snapshot.get("fileInputs"):
            return True
        time.sleep(1)
    return False


def submit_local(source: Path, audio: Path, args: argparse.Namespace) -> int:
    ok, detail = check_cdp()
    if not ok and args.start_proxy:
        ok, detail = start_cdp_proxy()
    if not ok:
        print("Browser automation is not ready.")
        print("Open Chrome, visit chrome://inspect/#remote-debugging, enable remote debugging, then rerun:")
        print(f"  python3 scripts/baidu_listennote_pipeline.py submit-local {json.dumps(str(source), ensure_ascii=False)}")
        print(f"Detail: {detail}")
        return 2

    before = recent_downloads()
    tab = CdpTab.open(args.url)
    screenshot_path = STATE_DIR / f"{safe_name(source)}.submit.png"
    write_state(
        source,
        {
            "source": str(source),
            "audio": str(audio),
            "listennote_url": args.url,
            "target": tab.target,
            "submit_started_at": utc_now(),
            "downloads_before": [str(path) for path in before],
        },
    )

    time.sleep(args.page_wait)
    snapshot = page_snapshot(tab)
    (STATE_DIR / f"{safe_name(source)}.initial_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    text = snapshot.get("bodyText", "")
    if re.search(r"登录|扫码|请先登录", text) and not re.search(r"上传|导入|新建|转写|听记", text):
        tab.screenshot(screenshot_path)
        print("Baidu page appears to require login. I left a screenshot here:")
        print(screenshot_path)
        print("Log in to Baidu Netdisk in Chrome, then rerun submit-local.")
        return 3

    if not snapshot.get("fileInputs"):
        for pattern in (r"上传|导入|新建|本地|音频|视频", r"开始|创建|添加"):
            clicked = click_by_text(tab, pattern)
            if clicked.get("clicked"):
                time.sleep(2)
                break

    if not wait_for_file_input(tab, args.file_input_timeout):
        tab.screenshot(screenshot_path)
        print("Could not find an upload file input on the Listen Note page.")
        print("I saved a page screenshot for inspection:")
        print(screenshot_path)
        print("If the page is waiting for login or manual selection, complete that in Chrome and rerun.")
        return 4

    set_result = tab.set_files("input[type=file]", [audio])
    time.sleep(args.after_file_wait)

    for pattern in (r"开始转写|开始识别|开始|提交|确定|确认|上传|生成"):
        clicked = click_by_text(tab, pattern)
        if clicked.get("clicked"):
            time.sleep(2)
            break

    snapshot = page_snapshot(tab)
    (STATE_DIR / f"{safe_name(source)}.submitted_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tab.screenshot(screenshot_path)
    write_state(
        source,
        {
            "target": tab.target,
            "submit_finished_at": utc_now(),
            "set_files_result": set_result,
            "submit_screenshot": str(screenshot_path),
        },
    )
    print(f"Submitted or staged audio in Baidu Listen Note: {audio.name}")
    print(f"Browser target: {tab.target}")
    print(f"State: {state_path(source)}")
    return 0


def recent_downloads() -> list[Path]:
    if not DOWNLOADS_DIR.exists():
        return []
    candidates = [
        path
        for path in DOWNLOADS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".docx", ".txt", ".md", ".srt", ".vtt"}
    ]
    return sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[:50]


def docx_to_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml)
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for paragraph in root.findall(".//w:p", namespace):
        chunks = [node.text or "" for node in paragraph.findall(".//w:t", namespace)]
        text = "".join(chunks).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs).strip()


def collect_new_downloads(source: Path) -> list[Path]:
    state = read_state(source)
    before = {Path(path) for path in state.get("downloads_before", [])}
    current = recent_downloads()
    return [path for path in current if path not in before]


def export_transcript(source: Path, args: argparse.Namespace) -> int:
    state = read_state(source)
    target = args.target or state.get("target")
    out_dir = transcript_dir(source)

    collected = collect_new_downloads(source)
    if collected:
        for path in collected:
            dest = out_dir / f"baidu_export{path.suffix.lower()}"
            shutil.copy2(path, dest)
            if dest.suffix.lower() == ".docx":
                text = docx_to_text(dest)
                if text:
                    raw_md = out_dir / f"{safe_name(source)}_raw.md"
                    raw_md.write_text(f"# {source.stem} raw transcript\n\n{text}\n", encoding="utf-8")
        write_state(source, {"downloads_collected": [str(p) for p in collected], "exported_at": utc_now()})
        print(f"Collected {len(collected)} exported file(s) into {out_dir}")
        return 0

    ok, detail = check_cdp()
    if not ok:
        print("No new exported files found, and browser automation is not ready.")
        print(f"Detail: {detail}")
        return 2
    if not target:
        print("No browser target recorded. Rerun submit-local first or pass --target.")
        return 2

    tab = CdpTab(target)
    if args.click_export:
        for pattern in (r"导出|下载|Word|DOCX|复制|保存"):
            clicked = click_by_text(tab, pattern)
            if clicked.get("clicked"):
                time.sleep(args.after_export_wait)
                break
        collected = collect_new_downloads(source)
        if collected:
            return export_transcript(source, args)

    result = tab.eval(EXTRACT_TRANSCRIPT_JS, timeout=60)
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            result = {"text": result}
    text = (result or {}).get("text", "") if isinstance(result, dict) else ""
    if len(text.strip()) < args.min_text_chars:
        screenshot_path = STATE_DIR / f"{safe_name(source)}.export.png"
        tab.screenshot(screenshot_path)
        print("Transcript text was not found yet. The task may still be processing.")
        print(f"Screenshot: {screenshot_path}")
        return 5

    raw_path = out_dir / f"{safe_name(source)}_raw.md"
    raw_path.write_text(f"# {source.stem} raw transcript\n\n{text.strip()}\n", encoding="utf-8")
    write_state(source, {"transcript_markdown": str(raw_path), "exported_at": utc_now()})
    print(f"Saved transcript: {raw_path}")
    return 0


def upload_pan(paths: list[Path], remote_dir: str, args: argparse.Namespace) -> int:
    binary = find_executable([args.baidupcs, LOCAL_BAIDUPCS, "BaiduPCS-Go", "baidupcs-go"])
    if not binary:
        print("BaiduPCS-Go is not installed or not in PATH.")
        print("Install/login BaiduPCS-Go, then rerun upload-pan. The browser Listen Note path can still work without it.")
        return 2

    for path in paths:
        if not path.exists():
            print(f"Missing file: {path}", file=sys.stderr)
            return 2
        cmd = [str(binary), "upload", str(path), remote_dir]
        if args.dry_run:
            print(" ".join(cmd))
            continue
        print(f"Uploading {path.name} -> {remote_dir}")
        proc = subprocess.run(cmd, env=baidupcs_env())
        if proc.returncode != 0:
            return proc.returncode
    return 0


def pcs_binary(args: argparse.Namespace) -> Path:
    binary = find_executable([args.baidupcs, LOCAL_BAIDUPCS, "BaiduPCS-Go", "baidupcs-go"])
    if not binary:
        raise SystemExit("BaiduPCS-Go is not installed or not in PATH.")
    return binary


def pcs_capture(args: argparse.Namespace, pcs_args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = [str(pcs_binary(args)), *pcs_args]
    proc = subprocess.run(cmd, env=baidupcs_env(), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and proc.returncode != 0:
        if proc.stdout:
            print(proc.stdout, file=sys.stderr)
        raise subprocess.CalledProcessError(proc.returncode, proc.args, output=proc.stdout)
    return proc


def remote_child(remote_dir: str, local_path: Path) -> str:
    return f"{remote_dir.rstrip('/')}/{local_path.name}"


def parse_key_values(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    patterns = {
        "fs_id": r"(?:fs_id|fsid|文件id|文件ID)\s*(?:[:：]\s*|\s+)([0-9]+)",
        "md5": r"(?:md5|MD5)(?:\s*\([^)]*\))?\s*(?:[:：]\s*|\s+)([a-fA-F0-9]{32})",
        "path": r"(?:path|路径|文件路径)\s*(?:[:：]\s*|\s+)(/\S.*)",
        "server_filename": r"(?:server_filename|文件名称|文件名|filename|name)\s*(?:[:：]\s*|\s+)(.+)",
        "uk": r"(?:uk|UK)\s*(?:[:：]\s*|\s+)([0-9]+)",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            result[key] = match.group(1).strip()
    if "md5" not in result:
        match = re.search(r"\b([a-fA-F0-9]{32})\b", text)
        if match:
            result["md5"] = match.group(1)
    return result


def pcs_meta(remote_path: str, args: argparse.Namespace) -> dict[str, str]:
    proc = pcs_capture(args, ["meta", remote_path])
    parsed = parse_key_values(proc.stdout)
    parsed["raw"] = proc.stdout
    parsed.setdefault("path", remote_path)
    return parsed


def stored_netdisk_meta(source: Path, remote_path: str) -> dict[str, str] | None:
    state = read_state(source)
    meta = state.get("netdisk_meta")
    if not isinstance(meta, dict):
        return None
    if str(meta.get("path") or remote_path) != remote_path:
        return None
    if not meta.get("fs_id") or not meta.get("md5"):
        return None
    return {str(key): str(value) for key, value in meta.items()}


def json_block_list(values: list[str] | list[int]) -> str:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def file_checksums(path: Path, block_size: int = UPLOAD_BLOCK_SIZE) -> dict[str, Any]:
    full = hashlib.md5()
    slice_md5 = hashlib.md5()
    crc = 0
    block_list: list[str] = []
    size = 0
    with path.open("rb") as handle:
        while True:
            block = handle.read(block_size)
            if not block:
                break
            block_list.append(hashlib.md5(block).hexdigest())
            full.update(block)
            if size < 256 * 1024:
                need = 256 * 1024 - size
                slice_md5.update(block[:need])
            crc = zlib.crc32(block, crc)
            size += len(block)
    return {
        "size": size,
        "content_md5": full.hexdigest(),
        "slice_md5": slice_md5.hexdigest(),
        "crc32": str(crc & 0xFFFFFFFF),
        "block_list": block_list or [hashlib.md5(b"").hexdigest()],
    }


def pan_create_dir(remote_dir: str, args: argparse.Namespace) -> dict[str, Any]:
    return pan_request(PAN_CREATE_URL, args, {"path": remote_dir, "isdir": 1, "rtype": 3}, method="POST")


def ensure_pan_dirs(remote_dir: str, args: argparse.Namespace) -> None:
    parts = [part for part in remote_dir.split("/") if part]
    current = ""
    for part in parts:
        current += f"/{part}"
        response = pan_create_dir(current, args)
        errno = response.get("errno")
        if errno is None and response.get("category") == 6:
            continue
        if errno not in (0, "0", -8, "-8", 31061, "31061"):
            raise RuntimeError(f"Could not create remote directory {current}: {response}")


def pan_precreate(remote_path: str, checksums: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    return pan_request(
        PAN_PRECREATE_URL,
        args,
        {
            "path": remote_path,
            "size": checksums["size"],
            "isdir": 0,
            "block_list": json_block_list(checksums["block_list"]),
            "autoinit": 1,
            "content-md5": checksums["content_md5"],
            "slice-md5": checksums["slice_md5"],
            "contentCrc32": checksums["crc32"],
            "rtype": 3,
        },
        method="POST",
        timeout=90,
    )


def multipart_upload_block(
    local_path: Path,
    remote_path: str,
    uploadid: str,
    seq: int,
    args: argparse.Namespace,
    *,
    block_size: int = UPLOAD_BLOCK_SIZE,
) -> dict[str, Any]:
    with local_path.open("rb") as handle:
        handle.seek(seq * block_size)
        data = handle.read(block_size)
    boundary = f"----CodexBaidu{uuid.uuid4().hex}"
    head = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="blob"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    query = urllib.parse.urlencode(
        {
            "method": "upload",
            "app_id": PAN_APP_ID,
            "type": "tmpfile",
            "path": remote_path,
            "uploadid": uploadid,
            "partseq": seq,
            "partoffset": seq * block_size,
            "vip": 1,
        }
    )
    request = urllib.request.Request(
        f"{PCS_SUPERFILE_URL}?{query}",
        data=head + data + tail,
        method="POST",
        headers={
            "Cookie": baidu_cookie_header(args),
            "User-Agent": "netdisk;P2SP;3.0.0.8;netdisk;11.12.3;ANG-AN00;android-android;10.0;JSbridge4.4.0;jointBridge;1.1.0;",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        text = response.read().decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def pan_create_file(
    remote_path: str,
    remote_dir: str,
    uploadid: str,
    checksums: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, Any]:
    return pan_request(
        PAN_CREATE_URL,
        args,
        {
            "uploadid": uploadid,
            "path": remote_path,
            "size": checksums["size"],
            "isdir": 0,
            "rtype": 3,
            "block_list": json_block_list(checksums["block_list"]),
            "target_path": remote_dir.rstrip("/") or "/",
        },
        method="POST",
        timeout=90,
    )


def upload_pan_web(local_path: Path, remote_dir: str, args: argparse.Namespace) -> dict[str, str]:
    remote_path = remote_child(remote_dir, local_path)
    if args.dry_run:
        print(f"Would web-upload {local_path} -> {remote_path}")
        return {"path": remote_path}

    print(f"Ensuring remote directory: {remote_dir}")
    ensure_pan_dirs(remote_dir, args)
    print(f"Checksumming {local_path.name}...")
    checksums = file_checksums(local_path)
    print(f"Precreating upload: {remote_path}")
    precreate = pan_precreate(remote_path, checksums, args)
    if precreate.get("errno") not in (0, "0", None):
        raise RuntimeError(f"precreate failed: {precreate}")
    uploadid = precreate.get("uploadid")
    if not uploadid:
        raise RuntimeError(f"precreate did not return uploadid: {precreate}")

    if precreate.get("return_type") != 2:
        seqs = precreate.get("block_list")
        if not isinstance(seqs, list) or not seqs:
            seqs = list(range(len(checksums["block_list"])))
        for index, seq in enumerate(seqs, start=1):
            seq = int(seq)
            print(f"Uploading block {index}/{len(seqs)}...")
            block_response = multipart_upload_block(local_path, remote_path, uploadid, seq, args)
            if block_response.get("errno") not in (0, "0", None) or "md5" not in block_response:
                raise RuntimeError(f"block upload failed: {block_response}")

    print("Creating remote file...")
    created = pan_create_file(remote_path, remote_dir, uploadid, checksums, args)
    if created.get("errno") not in (0, "0", None):
        raise RuntimeError(f"create file failed: {created}")
    return {
        "path": str(created.get("path") or remote_path),
        "fs_id": str(created.get("fs_id") or created.get("fsid") or ""),
        "md5": checksums["content_md5"],
        "server_md5": str(created.get("md5") or ""),
        "server_filename": str(created.get("server_filename") or local_path.name),
        "size": str(created.get("size") or checksums["size"]),
        "raw": json.dumps({"precreate": precreate, "create": created}, ensure_ascii=False),
    }


def collect_cookie_pairs(value: Any) -> dict[str, str]:
    cookies: dict[str, str] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            lower = key.lower()
            if lower in {"bduss", "stoken", "baiduid", "ptoken", "panpsc", "bdclnd", "scrc"} and item:
                cookies[key.upper() if lower in {"bduss", "stoken"} else key] = str(item)
            cookies.update(collect_cookie_pairs(item))
    elif isinstance(value, list):
        for item in value:
            cookies.update(collect_cookie_pairs(item))
    elif isinstance(value, str):
        if "=" in value and ("BDUSS" in value or "STOKEN" in value or "BAIDUID" in value):
            for part in value.split(";"):
                if "=" not in part:
                    continue
                key, item = part.strip().split("=", 1)
                if key:
                    cookies[key] = item
    return cookies


def baidupcs_config_paths() -> list[Path]:
    paths = [
        DEFAULT_BAIDUPCS_CONFIG_DIR / "pcs_config.json",
        LOCAL_BAIDUPCS.parent / "pcs_config.json",
    ]
    if mtr_platform and mtr_platform.IS_MACOS:
        paths.append(LOCAL_BAIDUPCS.parent / "BaiduPCS-Go-v4.0.0-darwin-osx-arm64" / "pcs_config.json")
    env_path = os.environ.get("BAIDUPCS_GO_CONFIG_DIR")
    if env_path:
        paths.insert(0, Path(env_path) / "pcs_config.json")
    return list(dict.fromkeys(paths))


def baidu_app_cookies() -> dict[str, str]:
    if not BAIDU_APP_COOKIE_DB or not BAIDU_APP_COOKIE_DB.exists():
        return {}
    names = {
        "BDUSS",
        "BDUSS_BFESS",
        "STOKEN",
        "STOKEN_BFESS",
        "BAIDUID",
        "BAIDUID_BFESS",
        "PTOKEN",
        "PTOKEN_BFESS",
        "PANPSC",
        "SCRC",
        "BDCLND",
    }
    hosts = ("baidu.com", "pan.baidu.com", "pcs.baidu.com", "pcsdata.baidu.com", "tingji.baidu.com")
    cookies: dict[str, str] = {}
    try:
        conn = sqlite3.connect(f"file:{BAIDU_APP_COOKIE_DB}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "select host_key, name, value from cookies where value != '' order by host_key, name"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    for host, name, value in rows:
        if not any(str(host).endswith(item) or item in str(host) for item in hosts):
            continue
        if name in names and value:
            cookies.setdefault(name, value)
    return cookies


def baidu_cookie_header(args: argparse.Namespace) -> str:
    if args.cookie:
        return args.cookie
    cookies: dict[str, str] = {}
    for path in baidupcs_config_paths():
        if not path.exists():
            continue
        try:
            cookies.update(collect_cookie_pairs(json.loads(path.read_text(encoding="utf-8"))))
        except json.JSONDecodeError:
            cookies.update(collect_cookie_pairs(path.read_text(encoding="utf-8")))
    if getattr(args, "use_app_cookies", False):
        cookies.update(baidu_app_cookies())
    if not cookies:
        raise SystemExit(
            "No Baidu login cookies found. Log in with BaiduPCS-Go first; do not paste cookies into chat or project files."
        )
    return "; ".join(f"{key}={value}" for key, value in cookies.items() if value)


def pan_request(
    url: str,
    args: argparse.Namespace,
    params: dict[str, Any] | None = None,
    *,
    method: str = "GET",
    timeout: float = 60,
) -> dict[str, Any]:
    params = {key: value for key, value in (params or {}).items() if value is not None}
    common = {"clienttype": "8", "app_id": PAN_APP_ID}
    if method == "GET":
        query = urllib.parse.urlencode({**common, **params})
        full_url = f"{url}?{query}"
        body = None
    else:
        query = urllib.parse.urlencode(common)
        full_url = f"{url}?{query}"
        body = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(
        full_url,
        data=body,
        method=method,
        headers={
            "Cookie": baidu_cookie_header(args),
            "User-Agent": "netdisk;P2SP;3.0.0.8;netdisk;11.12.3;mac-mac",
            "Referer": "https://pan.baidu.com/embed/listennote",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def pan_account(args: argparse.Namespace) -> dict[str, Any]:
    return pan_request(PAN_ACCOUNT_URL, args, {"app_id": PAN_APP_ID}, method="GET")


def extract_uk(account: dict[str, Any], fallback: str | None = None) -> str | None:
    stack: list[Any] = [account]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key in ("uk", "UK", "user_uk"):
                value = item.get(key)
                if value:
                    return str(value)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return fallback


def normalize_content_item(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        parts: list[str] = []
        for key in ("sentence", "text", "content", "word", "onebest", "result"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        if parts:
            return " ".join(parts)
        nested: list[str] = []
        for value in item.values():
            text = normalize_content_item(value)
            if text:
                nested.append(text)
        return " ".join(nested)
    if isinstance(item, list):
        return " ".join(text for text in (normalize_content_item(value) for value in item) if text)
    return ""


def coerce_millis(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def format_millis(value: int) -> str:
    value = max(0, value)
    seconds, millis = divmod(value, 1000)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02d}:{minute:02d}:{second:02d}.{millis:03d}"


def iter_timed_content_items(item: Any) -> Any:
    if isinstance(item, dict):
        start_ms = coerce_millis(item.get("s"))
        end_ms = coerce_millis(item.get("e"))
        text = item.get("t")
        if start_ms is not None and end_ms is not None and isinstance(text, str) and text.strip():
            yield start_ms, end_ms, text.strip()
        for value in item.values():
            yield from iter_timed_content_items(value)
    elif isinstance(item, list):
        for value in item:
            yield from iter_timed_content_items(value)


def extract_timed_segments(responses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()
    for response in responses:
        payload = response.get("data") if isinstance(response.get("data"), dict) else response
        if not isinstance(payload, dict):
            continue
        org_lan = payload.get("org_lan")
        for entry in payload.get("content_list") or []:
            if payload.get("org_lan") and isinstance(entry, dict) and entry.get("lantype") != org_lan:
                continue
            content = entry.get("content") if isinstance(entry, dict) else entry
            for start_ms, end_ms, text in iter_timed_content_items(content):
                key = (start_ms, end_ms, text)
                if key in seen:
                    continue
                seen.add(key)
                segments.append(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "start": format_millis(start_ms),
                        "end": format_millis(end_ms),
                        "text": text,
                    }
                )
    return segments


def timed_segments_markdown(title: str, source: Path, segments: list[dict[str, Any]], *, block_ms: int = 5 * 60 * 1000) -> str:
    lines = [
        f"# {title}",
        "",
        f"- Source: `{source.name}`",
        "- Format: each bullet keeps the original start and end timestamp.",
        "",
    ]
    current_block: int | None = None
    for item in segments:
        start_ms = int(item["start_ms"])
        block_start = (start_ms // block_ms) * block_ms
        if block_start != current_block:
            current_block = block_start
            block_end = block_start + block_ms
            if lines[-1] != "":
                lines.append("")
            lines.append(f"## {format_millis(block_start)} - {format_millis(block_end)}")
            lines.append("")
        text = str(item["text"]).replace("\n", " ").strip()
        lines.append(f"- `{item['start']} - {item['end']}` {text}")
    return "\n".join(lines).rstrip() + "\n"


def parse_apply_content(data: dict[str, Any]) -> tuple[str, bool, int | None, int | None]:
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    res_code = payload.get("res_code")
    page = payload.get("page")
    page_count = payload.get("page_count")
    finished = bool(payload.get("finished"))
    lines: list[str] = []
    for entry in payload.get("content_list") or []:
        if payload.get("org_lan") and isinstance(entry, dict) and entry.get("lantype") != payload.get("org_lan"):
            continue
        content = entry.get("content") if isinstance(entry, dict) else entry
        if isinstance(content, list):
            lines.extend(text for text in (normalize_content_item(item) for item in content) if text)
        else:
            text = normalize_content_item(content)
            if text:
                lines.append(text)
    return "\n".join(lines), bool(res_code == 2 or finished), page, page_count


def apply_audio(meta: dict[str, str], owner_uk: str, args: argparse.Namespace, *, page: int, is_first: int) -> dict[str, Any]:
    params = {
        "owner_uk": owner_uk,
        "fs_id": meta["fs_id"],
        "md5": meta["md5"],
        "file_name": meta.get("server_filename") or Path(meta.get("path", "")).name,
        "page": page,
        "is_first": is_first,
        "tolan": "",
        "op_type": 8,
        "app_id": PAN_APP_ID,
    }
    return pan_request(PAN_AUDIO_APPLY_URL, args, params, method="POST", timeout=90)


def create_audio_note(meta: dict[str, str], owner_uk: str, args: argparse.Namespace) -> dict[str, Any]:
    params = {
        "owner_uk": owner_uk,
        "fsid": meta["fs_id"],
        "name": meta.get("server_filename") or Path(meta.get("path", "")).name,
        "type": 5,
        "op_type": 8,
        "app_id": PAN_APP_ID,
    }
    return pan_request(PAN_AINOTE_CREATE_URL, args, params, method="GET", timeout=60)


def save_netdisk_transcript(source: Path, texts: list[str], responses: list[dict[str, Any]]) -> Path:
    out_dir = transcript_dir(source)
    raw_json = out_dir / "baidu_netdisk_listennote_result.json"
    raw_md = out_dir / f"{safe_name(source)}_raw.md"
    segments_jsonl = out_dir / f"{safe_name(source)}.jsonl"
    timestamped_md = out_dir / f"{safe_name(source)}.md"
    raw_json.write_text(json.dumps(responses, ensure_ascii=False, indent=2), encoding="utf-8")
    text = "\n".join(part.strip() for part in texts if part.strip()).strip()
    raw_md.write_text(f"# {source.stem} raw transcript\n\n{text}\n", encoding="utf-8")
    timed_segments = extract_timed_segments(responses)
    state_update: dict[str, Any] = {
        "netdisk_transcript_markdown": str(raw_md),
        "netdisk_result_json": str(raw_json),
        "exported_at": utc_now(),
        "netdisk_timed_segment_count": len(timed_segments),
    }
    if timed_segments:
        segments_jsonl.write_text(
            "\n".join(json.dumps(item, ensure_ascii=False) for item in timed_segments) + "\n",
            encoding="utf-8",
        )
        timestamped_md.write_text(
            timed_segments_markdown(f"{source.stem} timestamped transcript", source, timed_segments),
            encoding="utf-8",
        )
        state_update.update(
            {
                "netdisk_timed_segments_jsonl": str(segments_jsonl),
                "netdisk_timestamped_markdown": str(timestamped_md),
            }
        )
    else:
        for path in (segments_jsonl, timestamped_md):
            if path.exists():
                path.unlink()
    write_state(source, state_update)
    return raw_md


def poll_netdisk_transcript(source: Path, meta: dict[str, str], owner_uk: str, args: argparse.Namespace) -> int:
    deadline = time.time() + args.timeout
    responses: list[dict[str, Any]] = []
    texts: list[str] = []
    is_first = 1
    while time.time() < deadline:
        response = apply_audio(meta, owner_uk, args, page=0, is_first=is_first)
        is_first = 0
        responses.append(response)
        if response.get("errno") not in (0, "0", None):
            write_state(source, {"netdisk_last_response": response, "netdisk_polled_at": utc_now()})
            print(json.dumps(response, ensure_ascii=False, indent=2))
            return 6
        data = response.get("data") if isinstance(response.get("data"), dict) else {}
        text, ready, _page, page_count = parse_apply_content(response)
        if ready and text:
            texts.append(text)
            if page_count and page_count > 1:
                for page in range(1, page_count):
                    page_response = apply_audio(meta, owner_uk, args, page=page, is_first=0)
                    responses.append(page_response)
                    page_text, _ready, _p, _pc = parse_apply_content(page_response)
                    if page_text:
                        texts.append(page_text)
            saved = save_netdisk_transcript(source, texts, responses)
            print(f"Saved transcript: {saved}")
            return 0
        res_code = data.get("res_code")
        finished = data.get("finished")
        write_state(
            source,
            {
                "netdisk_meta": meta,
                "netdisk_owner_uk": owner_uk,
                "netdisk_last_response": response,
                "netdisk_polled_at": utc_now(),
            },
        )
        print(f"Netdisk transcript not ready yet: res_code={res_code}, finished={finished}. Waiting {args.poll_interval}s...")
        time.sleep(args.poll_interval)
    print("Timed out waiting for Baidu Netdisk transcript.")
    write_state(source, {"netdisk_timeout_at": utc_now(), "netdisk_last_responses": responses[-3:]})
    return 5


def command_account(args: argparse.Namespace) -> int:
    account = pan_account(args)
    print(json.dumps(account, ensure_ascii=False, indent=2))
    return 0


def command_login_pcs_from_app(args: argparse.Namespace) -> int:
    args.use_app_cookies = True
    cookie = baidu_cookie_header(args)
    proc = pcs_capture(args, [f"login", f"-cookies={cookie}"], check=False)
    output = re.sub(r"(BDUSS|STOKEN|BAIDUID|PTOKEN|PANPSC|BDUSS_BFESS|STOKEN_BFESS)=[^;\\s]+", r"\1=<hidden>", proc.stdout)
    print(output.strip())
    return proc.returncode


def command_run_netdisk(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if len(sources) != 1:
        print("run-netdisk processes one source at a time. Pass one media file.")
        return 2
    source = sources[0]
    ffmpeg = require_ffmpeg(args.ffmpeg)
    audio = output_audio_path(source, args.audio_dir, args.codec) if source.suffix.lower() not in {".mp3", ".m4a", ".aac", ".wav", ".flac"} else source
    if audio != source:
        extract_audio(source, audio, ffmpeg, args.codec, args.force)
    write_state(source, {"source": str(source), "audio": str(audio), "prepared_at": utc_now()})

    remote_path = args.remote_path or remote_child(args.remote_dir, audio)
    meta: dict[str, str] = {"path": remote_path}
    if not args.skip_upload:
        if getattr(args, "upload_mode", "web") == "pcs":
            code = upload_pan([audio], args.remote_dir, args)
            if code != 0:
                return code
        else:
            try:
                meta = upload_pan_web(audio, args.remote_dir, args)
            except Exception as exc:  # noqa: BLE001 - keep CLI diagnostics readable
                print(f"Web upload failed: {exc}")
                return 8
        if args.dry_run:
            print(f"Would use remote path: {remote_path}")
            return 0
    if args.skip_upload:
        meta = stored_netdisk_meta(source, remote_path) or pcs_meta(remote_path, args)
    elif getattr(args, "upload_mode", "web") == "pcs":
        meta = pcs_meta(remote_path, args)
    if "fs_id" not in meta or "md5" not in meta:
        (STATE_DIR / f"{safe_name(source)}.pcs_meta.txt").write_text(meta.get("raw", ""), encoding="utf-8")
        print("Could not parse fs_id/md5 from BaiduPCS-Go meta output.")
        print(f"Meta output saved under {STATE_DIR}")
        return 7
    account = pan_account(args)
    owner_uk = args.owner_uk or extract_uk(account, meta.get("uk"))
    if not owner_uk:
        print("Could not determine owner_uk from Baidu account info.")
        print(json.dumps(account, ensure_ascii=False, indent=2))
        return 7
    if args.create_note:
        note_response = create_audio_note(meta, owner_uk, args)
        write_state(source, {"netdisk_create_note_response": note_response})
    write_state(source, {"remote_audio_path": remote_path, "netdisk_meta": meta, "netdisk_owner_uk": owner_uk})
    return poll_netdisk_transcript(source, meta, owner_uk, args)


def command_run_netdisk_batch(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if not sources:
        print("No media files found.")
        return 0
    metrics_path = STATE_DIR / "batch_metrics.jsonl"
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    failures: list[dict[str, Any]] = []
    for index, source in enumerate(sources, start=1):
        out_md = transcript_dir(source) / f"{safe_name(source)}.md"
        out_jsonl = transcript_dir(source) / f"{safe_name(source)}.jsonl"
        if (
            out_md.exists()
            and out_jsonl.exists()
            and out_md.stat().st_size >= args.min_existing_bytes
            and out_jsonl.stat().st_size >= args.min_existing_bytes
            and not args.rerun_existing
        ):
            print(f"[{index}/{len(sources)}] skip existing: {source.name}")
            continue

        print(f"[{index}/{len(sources)}] processing: {source.name}")
        start = time.monotonic()
        child = argparse.Namespace(**vars(args))
        child.sources = [str(source)]
        error_detail = ""
        try:
            code = command_run_netdisk(child)
        except Exception as exc:  # noqa: BLE001 - keep batch resilient to one bad media file
            code = 99
            error_detail = f"{type(exc).__name__}: {exc}"
            write_state(source, {"batch_error": error_detail, "batch_error_at": utc_now()})
            print(f"Failed: {source.name}: {error_detail}")
        elapsed = round(time.monotonic() - start, 2)
        record = {
            "source": str(source),
            "source_name": source.name,
            "elapsed_seconds": elapsed,
            "exit_code": code,
            "ok": code == 0,
            "finished_at": utc_now(),
        }
        if error_detail:
            record["error"] = error_detail
        with metrics_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        if code != 0:
            failures.append(record)
            if args.stop_on_error:
                break
    if failures:
        print(f"Batch finished with {len(failures)} failure(s). Metrics: {metrics_path}")
        return 9
    print(f"Batch finished. Metrics: {metrics_path}")
    return 0


def command_prepare(args: argparse.Namespace) -> int:
    ffmpeg = require_ffmpeg(args.ffmpeg)
    sources = resolve_sources(args)
    if not sources:
        print("No media files found.")
        return 0

    for source in sources:
        if source.suffix.lower() in {".mp3", ".m4a", ".aac", ".wav", ".flac"}:
            audio = source
            created = False
        else:
            audio = output_audio_path(source, args.audio_dir, args.codec)
            created = extract_audio(source, audio, ffmpeg, args.codec, args.force)
        write_state(
            source,
            {
                "source": str(source),
                "audio": str(audio),
                "audio_created": created,
                "prepared_at": utc_now(),
            },
        )
        status = "created" if created else "exists"
        print(f"{status}: {audio}")
    return 0


def command_upload_pan(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    upload_paths: list[Path] = []
    for source in sources:
        if args.upload_original:
            upload_paths.append(source)
            continue
        state = read_state(source)
        audio = Path(state.get("audio") or output_audio_path(source, args.audio_dir, args.codec))
        if not audio.exists():
            ffmpeg = require_ffmpeg(args.ffmpeg)
            extract_audio(source, audio, ffmpeg, args.codec, args.force)
        upload_paths.append(audio)
    return upload_pan(upload_paths, args.remote_dir, args)


def command_submit_local(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if len(sources) != 1:
        print("submit-local processes one source at a time. Pass one media file.")
        return 2
    source = sources[0]
    state = read_state(source)
    audio = Path(args.audio or state.get("audio") or output_audio_path(source, args.audio_dir, args.codec))
    if not audio.exists():
        ffmpeg = require_ffmpeg(args.ffmpeg)
        extract_audio(source, audio, ffmpeg, args.codec, args.force)
    return submit_local(source, audio, args)


def command_export(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if len(sources) != 1:
        print("export processes one source at a time. Pass one media file.")
        return 2
    return export_transcript(sources[0], args)


def command_run_one(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if len(sources) != 1:
        print("run-one processes one source at a time. Pass one media file.")
        return 2
    prepare_args = argparse.Namespace(**vars(args))
    code = command_prepare(prepare_args)
    if code != 0:
        return code
    if args.pan_upload:
        code = command_upload_pan(args)
        if code != 0 and not args.continue_without_pan:
            return code
    code = command_submit_local(args)
    if code != 0:
        return code
    print("Submission is done. When Baidu finishes processing, run:")
    print(f"  python3 scripts/baidu_listennote_pipeline.py export {json.dumps(str(sources[0]), ensure_ascii=False)}")
    return 0


def command_run_batch(args: argparse.Namespace) -> int:
    sources = resolve_sources(args)
    if not sources:
        print("No media files found.")
        return 0

    ffmpeg = require_ffmpeg(args.ffmpeg)
    failures: list[tuple[Path, int]] = []
    for index, source in enumerate(sources, 1):
        print(f"[{index}/{len(sources)}] {source.name}")
        state = read_state(source)
        audio = Path(state.get("audio") or output_audio_path(source, args.audio_dir, args.codec))
        if source.suffix.lower() not in {".mp3", ".m4a", ".aac", ".wav", ".flac"}:
            extract_audio(source, audio, ffmpeg, args.codec, args.force)
        else:
            audio = source
        write_state(source, {"source": str(source), "audio": str(audio), "prepared_at": utc_now()})

        if args.pan_upload:
            code = upload_pan([source if args.upload_original else audio], args.remote_dir, args)
            if code != 0 and not args.continue_without_pan:
                failures.append((source, code))
                if not args.keep_going:
                    break

        code = submit_local(source, audio, args)
        if code != 0:
            failures.append((source, code))
            if not args.keep_going:
                break

        if args.submit_gap > 0:
            time.sleep(args.submit_gap)

    if failures:
        print("Batch finished with failures:")
        for source, code in failures:
            print(f"  {source.name}: exit {code}")
        return failures[0][1]
    return 0


def command_export_clean_txt(args: argparse.Namespace) -> int:
    raise SystemExit("TXT export is deprecated for this project. Use Markdown plus JSONL handoff files instead.")


def command_doctor(args: argparse.Namespace) -> int:
    if mtr_platform:
        print(f"Platform: {mtr_platform.platform_name()}")
    print(f"Project: {ROOT}")
    print(f"ffmpeg: {require_ffmpeg(args.ffmpeg)}")
    pcs = find_executable([args.baidupcs, LOCAL_BAIDUPCS, "BaiduPCS-Go", "baidupcs-go"])
    print(f"BaiduPCS-Go: {pcs or 'not found'}")
    print(f"BaiduPCS-Go config: {os.environ.get('BAIDUPCS_GO_CONFIG_DIR', str(DEFAULT_BAIDUPCS_CONFIG_DIR))}")
    if BAIDU_APP_COOKIE_DB:
        print(f"{mtr_platform.baidu_app_name() if mtr_platform else 'Baidu app'} cookies: {'yes' if BAIDU_APP_COOKIE_DB.exists() else 'no'}")
    else:
        print("Baidu desktop app cookies: unsupported on this platform; use BaiduPCS-Go or Chrome login.")
    ok, detail = check_cdp()
    if not ok and args.start_proxy:
        ok, detail = start_cdp_proxy()
    print(f"Browser fallback CDP proxy: {'ready' if ok else 'not ready'}")
    if not ok:
        print("  Netdisk-native run-netdisk does not need this. Only legacy browser export uses it.")
        print(f"  Detail: {detail}")
    print(f"Downloads: {DOWNLOADS_DIR}")
    print(f"State dir: {STATE_DIR}")
    return 0


def resolve_sources(args: argparse.Namespace) -> list[Path]:
    if getattr(args, "sources", None):
        result = [Path(source).expanduser() for source in args.sources]
        return [path if path.is_absolute() else ROOT / path for path in result]
    videos = discover_media(args.glob)
    if args.limit:
        videos = videos[: args.limit]
    return videos


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path)
    parser.add_argument("--baidupcs", default="BaiduPCS-Go")
    parser.add_argument("--audio-dir", type=Path, default=ROOT / "audio_cache" / "baidu_listennote")
    parser.add_argument("--codec", choices=["aac", "mp3"], default="aac")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--glob", action="append", help="Media glob relative to project root.")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--cookie", help=argparse.SUPPRESS)
    parser.add_argument("--use-app-cookies", action="store_true", help=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="Check local tools and browser automation readiness.")
    doctor.add_argument("--start-proxy", action="store_true")
    doctor.set_defaults(func=command_doctor)

    prepare = sub.add_parser("prepare-audio", help="Extract compact speech-preserving audio for Baidu.")
    prepare.add_argument("sources", nargs="*")
    prepare.set_defaults(func=command_prepare)

    upload = sub.add_parser("upload-pan", help="Upload audio or original media with BaiduPCS-Go.")
    upload.add_argument("sources", nargs="*")
    upload.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    upload.add_argument("--upload-original", action="store_true")
    upload.add_argument("--dry-run", action="store_true")
    upload.set_defaults(func=command_upload_pan)

    account = sub.add_parser("account", help="Check Baidu Netdisk web login from BaiduPCS-Go cookies.")
    account.set_defaults(func=command_account)

    login_pcs = sub.add_parser("login-pcs-from-app", help="Seed BaiduPCS-Go login from local Baidu Netdisk app cookies when supported.")
    login_pcs.set_defaults(func=command_login_pcs_from_app)

    netdisk = sub.add_parser("run-netdisk", help="Upload audio and poll Baidu Netdisk Listen Note without paid Cloud API.")
    netdisk.add_argument("sources", nargs="+")
    netdisk.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    netdisk.add_argument("--remote-path")
    netdisk.add_argument("--skip-upload", action="store_true")
    netdisk.add_argument("--upload-mode", choices=("web", "pcs"), default="pcs")
    netdisk.add_argument("--dry-run", action="store_true")
    netdisk.add_argument("--owner-uk")
    netdisk.add_argument("--create-note", action="store_true")
    netdisk.add_argument("--timeout", type=float, default=45 * 60)
    netdisk.add_argument("--poll-interval", type=float, default=30)
    netdisk.set_defaults(func=command_run_netdisk)

    batch = sub.add_parser("run-netdisk-batch", help="Run the Netdisk-native transcription pipeline for many files.")
    batch.add_argument("sources", nargs="*")
    batch.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    batch.add_argument("--remote-path")
    batch.add_argument("--skip-upload", action="store_true")
    batch.add_argument("--upload-mode", choices=("web", "pcs"), default="pcs")
    batch.add_argument("--dry-run", action="store_true")
    batch.add_argument("--owner-uk")
    batch.add_argument("--create-note", action="store_true")
    batch.add_argument("--timeout", type=float, default=45 * 60)
    batch.add_argument("--poll-interval", type=float, default=30)
    batch.add_argument("--rerun-existing", action="store_true")
    batch.add_argument("--min-existing-bytes", type=int, default=100)
    batch.add_argument("--stop-on-error", action="store_true")
    batch.set_defaults(func=command_run_netdisk_batch)

    submit = sub.add_parser("submit-local", help="Submit one local audio/media file to Baidu Listen Note in Chrome.")
    submit.add_argument("sources", nargs="+")
    submit.add_argument("--audio")
    submit.add_argument("--url", default=DEFAULT_LISTENNOTE_URL)
    submit.add_argument("--start-proxy", action="store_true")
    submit.add_argument("--page-wait", type=float, default=5)
    submit.add_argument("--file-input-timeout", type=float, default=20)
    submit.add_argument("--after-file-wait", type=float, default=8)
    submit.set_defaults(func=command_submit_local)

    export = sub.add_parser("export", help="Collect exported docx/txt or extract transcript text from the browser page.")
    export.add_argument("sources", nargs="+")
    export.add_argument("--target")
    export.add_argument("--click-export", action="store_true")
    export.add_argument("--after-export-wait", type=float, default=10)
    export.add_argument("--min-text-chars", type=int, default=500)
    export.set_defaults(func=command_export)

    clean_txt = sub.add_parser("export-clean-txt", help="Deprecated: use Markdown plus JSONL handoff files instead.")
    clean_txt.add_argument("sources", nargs="*")
    clean_txt.add_argument("--output-dir", type=Path, default=ROOT / "文稿TXT")
    clean_txt.add_argument("--clean", action="store_true")
    clean_txt.set_defaults(func=command_export_clean_txt)

    run_one = sub.add_parser("run-one", help="Prepare audio, optionally upload to pan, then submit to Listen Note.")
    run_one.add_argument("sources", nargs="+")
    run_one.add_argument("--url", default=DEFAULT_LISTENNOTE_URL)
    run_one.add_argument("--start-proxy", action="store_true")
    run_one.add_argument("--page-wait", type=float, default=5)
    run_one.add_argument("--file-input-timeout", type=float, default=20)
    run_one.add_argument("--after-file-wait", type=float, default=8)
    run_one.add_argument("--pan-upload", action="store_true")
    run_one.add_argument("--continue-without-pan", action="store_true")
    run_one.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    run_one.add_argument("--upload-original", action="store_true")
    run_one.add_argument("--dry-run", action="store_true")
    run_one.set_defaults(func=command_run_one)

    run_batch = sub.add_parser("run-batch", help="Prepare and submit multiple files one by one.")
    run_batch.add_argument("sources", nargs="*")
    run_batch.add_argument("--url", default=DEFAULT_LISTENNOTE_URL)
    run_batch.add_argument("--start-proxy", action="store_true")
    run_batch.add_argument("--page-wait", type=float, default=5)
    run_batch.add_argument("--file-input-timeout", type=float, default=20)
    run_batch.add_argument("--after-file-wait", type=float, default=8)
    run_batch.add_argument("--pan-upload", action="store_true")
    run_batch.add_argument("--continue-without-pan", action="store_true")
    run_batch.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    run_batch.add_argument("--upload-original", action="store_true")
    run_batch.add_argument("--dry-run", action="store_true")
    run_batch.add_argument("--keep-going", action="store_true")
    run_batch.add_argument("--submit-gap", type=float, default=5)
    run_batch.set_defaults(func=command_run_batch)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
