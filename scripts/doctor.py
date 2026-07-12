#!/usr/bin/env python3
"""Check local readiness for media-to-text routing."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from mtr_platform import (
    MIN_PYTHON_VERSIONS,
    SKILL_ROOT,
    config_path,
    default_workspace_root,
    ffmpeg_candidates,
    find_executable,
    platform_name,
    venv_executable,
    venv_python,
)

CONFIG_PATH = config_path()
DEFAULT_WORKSPACE_ROOT = default_workspace_root()


def load_config() -> dict[str, object]:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def config_path(config: dict[str, object], key: str, default: Path) -> Path:
    value = config.get(key)
    return Path(value) if isinstance(value, str) and value else default


def check_file(path: Path, label: str, required: bool = True) -> bool:
    exists = path.exists()
    status = "OK" if exists else ("MISSING" if required else "OPTIONAL-MISSING")
    print(f"{status}: {label}: {path}")
    return exists or not required


def check_dir(path: Path, label: str, required: bool = True) -> bool:
    exists = path.is_dir()
    status = "OK" if exists else ("MISSING" if required else "OPTIONAL-MISSING")
    print(f"{status}: {label}: {path}")
    return exists or not required


def run_help(path: Path, label: str) -> bool:
    if not path.exists():
        print(f"MISSING: {label}: {path}")
        return False
    python = venv_python() if venv_python().exists() else Path(sys.executable)
    result = subprocess.run(
        [str(python), str(path), "--help"],
        cwd=SKILL_ROOT if SKILL_ROOT.exists() else None,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    status = "OK" if result.returncode == 0 else f"FAIL({result.returncode})"
    print(f"{status}: {label} --help")
    return result.returncode == 0


def check_python() -> bool:
    python = venv_python()
    if not python.exists():
        print(f"MISSING: skill python: {python}")
        print("  先运行 scripts/setup.py 创建 Skill 独立 Python 环境。")
        return False
    result = subprocess.run(
        [str(python), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    version = result.stdout.strip()
    ok = version in MIN_PYTHON_VERSIONS
    print(f"{'OK' if ok else 'FAIL'}: skill python: {python} ({version or 'unknown'})")
    if not ok:
        print("  需要 Python 3.10+。请安装 Python 3.11 或 3.12 后重新运行 setup.py。")
    return ok


def check_executable(path: Path, label: str, version_args: list[str] | None = None) -> bool:
    if not path.exists():
        print(f"MISSING: {label}: {path}")
        return False
    result = subprocess.run(
        [str(path), *(version_args or ["--version"])],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    status = "OK" if result.returncode == 0 else f"FAIL({result.returncode})"
    print(f"{status}: {label}: {path}")
    return result.returncode == 0


def check_ffmpeg(config: dict[str, object]) -> bool:
    configured = config.get("ffmpeg_path")
    ffmpeg = find_executable(ffmpeg_candidates(configured if isinstance(configured, str) else None))
    if ffmpeg:
        result = subprocess.run(
            [str(ffmpeg), "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        print(f"{'OK' if result.returncode == 0 else f'FAIL({result.returncode})'}: ffmpeg: {ffmpeg}")
        return result.returncode == 0
    print("MISSING: ffmpeg")
    print("  macOS: brew install ffmpeg")
    print("  Windows: winget install Gyan.FFmpeg，然后重新打开终端")
    return False


def check_baidupcs() -> bool:
    candidates = [
        "BaiduPCS-Go",
        "baidupcs-go",
        DEFAULT_WORKSPACE_ROOT / "tools" / "bin" / "BaiduPCS-Go",
        DEFAULT_WORKSPACE_ROOT / "tools" / "bin" / "baidupcs-go",
    ]
    pcs = find_executable(candidates)
    if not pcs:
        print("MISSING: BaiduPCS-Go")
        print("  当前批量听记默认只走 PCS；请安装 BaiduPCS-Go 并登录，或放到 ~/Desktop/media to text/tools/bin/。")
        print("  可用百度网盘 App 登录态后运行 baidu_listennote_pipeline.py login-pcs-from-app 尝试种入登录。")
        return False
    result = subprocess.run(
        [str(pcs), "--version"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    print(f"{'OK' if result.returncode == 0 else f'FAIL({result.returncode})'}: BaiduPCS-Go: {pcs}")
    if result.returncode != 0:
        return False

    account_result = subprocess.run(
        [
            str(venv_python() if venv_python().exists() else Path(sys.executable)),
            str(SKILL_ROOT / "scripts" / "baidu_listennote_pipeline.py"),
            "account",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if account_result.returncode != 0:
        print("FAIL: BaiduPCS-Go login/account check")
        print("  PCS 已安装但登录态不可用；运行 baidu_listennote_pipeline.py login-pcs-from-app 或手动登录 PCS。")
        return False
    try:
        payload = json.loads(account_result.stdout)
    except json.JSONDecodeError:
        print("FAIL: BaiduPCS-Go login/account check returned non-JSON output")
        return False
    ok = payload.get("errno") == 0
    print(f"{'OK' if ok else 'FAIL'}: BaiduPCS-Go account login")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="按媒体路线检查依赖。")
    parser.add_argument("--route", choices=("download", "basic", "long"), default="long")
    args = parser.parse_args()
    config = load_config()
    workspace_root = config_path(config, "workspace_root", DEFAULT_WORKSPACE_ROOT)
    tmp_root = config_path(config, "tmp_root", workspace_root / "_tmp")
    final_video_root = config_path(config, "final_video_root", workspace_root / "已校对" / "视频")
    final_recording_root = config_path(config, "final_recording_root", workspace_root / "已校对" / "录音")
    allow_local_asr = bool(config.get("allow_local_asr_fallback", True))

    ok = True
    print(f"Platform: {platform_name()}")
    ok &= check_file(SKILL_ROOT / "SKILL.md", "skill file")
    ok &= check_file(CONFIG_PATH, "local config")
    ok &= check_python()
    ok &= check_executable(SKILL_ROOT / "scripts" / "yt_dlp_wrapper.py", "yt-dlp")
    ok &= check_ffmpeg(config)
    ok &= run_help(SKILL_ROOT / "scripts" / "download_media.py", "media downloader")
    if args.route in {"basic", "long"}:
        local_asr = Path.home() / ".venvs" / "asr" / "bin" / "python"
        local_ok = check_executable(local_asr, "local ASR python", ["--version"])
        if local_ok:
            result = subprocess.run([str(local_asr), str(SKILL_ROOT / "scripts" / "local_asr.py"), "/tmp/unused", "--doctor"], check=False)
            local_ok = result.returncode == 0
            print(f"{'OK' if local_ok else 'FAIL'}: existing offline ASR model")
        ok &= local_ok
    if args.route == "long":
        ok &= check_dir(workspace_root, "workspace root")
        ok &= check_dir(tmp_root, "tmp root")
        ok &= check_dir(final_video_root, "final video root")
        ok &= check_dir(final_recording_root, "final recording root")
        ok &= check_file(SKILL_ROOT / "references" / "route-table.md", "route table")
        ok &= check_file(SKILL_ROOT / "references" / "delivery-contract.md", "delivery contract")
        ok &= check_file(SKILL_ROOT / "scripts" / "validate_source_cards.py", "source card validator")
        ok &= run_help(SKILL_ROOT / "scripts" / "youtube_subtitle_pipeline.py", "youtube subtitle pipeline")
        ok &= run_help(SKILL_ROOT / "scripts" / "youtube_queue_runner.py", "youtube queue runner")
        ok &= run_help(SKILL_ROOT / "scripts" / "baidu_listennote_pipeline.py", "baidu listennote")
        ok &= run_help(SKILL_ROOT / "scripts" / "bilibili_pipeline.py", "bilibili pipeline")
        ok &= run_help(SKILL_ROOT / "scripts" / "douyin_batch_to_markdown.py", "douyin batch pipeline")
        baidu_ok = check_baidupcs()
        if not baidu_ok:
            print("OPTIONAL-UNAVAILABLE: Baidu route unavailable; long-form work will use local ASR fallback.")

    backend = Path(
        os.environ.get(
            "BAIDU_LISTENNOTE_SCRIPT",
            str(SKILL_ROOT / "scripts" / "baidu_listennote_pipeline.py"),
        )
    )
    if args.route == "long":
        ok &= check_file(backend, "baidu backend")

    if args.route == "long":
        ok &= allow_local_asr
        print(f"{'OK' if allow_local_asr else 'FAIL'}: local ASR fallback {'enabled' if allow_local_asr else 'disabled'}")

    if not ok:
        print("Doctor failed. 修复所选路线所需依赖后重试；不要下载新的 ASR 模型。")
        return 1
    print(f"Doctor passed for route={args.route}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
