#!/usr/bin/env python3
"""Initialize local config and Python environment for media-to-text-routing."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from mtr_platform import (
    MIN_PYTHON_VERSIONS,
    VENV_DIR,
    config_path,
    default_download_root,
    default_workspace_root,
    find_python_command,
    platform_name,
    venv_python,
)

SKILL_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = config_path()
CONFIG_DIR = CONFIG_PATH.parent
WORKSPACE_ROOT = default_workspace_root()
VENDOR_REQUIREMENTS = SKILL_ROOT / "vendor" / "douyin-downloader" / "requirements.txt"


def ensure_config() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "workspace_root": str(WORKSPACE_ROOT),
        "tmp_root": str(WORKSPACE_ROOT / "_tmp"),
        "final_video_root": str(WORKSPACE_ROOT / "已校对" / "视频"),
        "final_recording_root": str(WORKSPACE_ROOT / "已校对" / "录音"),
        "download_root": str(default_download_root()),
        "ffmpeg_path": "",
        "transcription_engine": "baidu_netdisk_listennote",
        "allow_local_asr_fallback": False,
        "on_baidu_unavailable": "stop",
    }
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    for key in ("workspace_root", "tmp_root", "final_video_root", "final_recording_root"):
        Path(payload[key]).mkdir(parents=True, exist_ok=True)


def venv_version(python: Path) -> str:
    if not python.exists():
        return ""
    result = subprocess.run(
        [str(python), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.stdout.strip()


def ensure_venv() -> Path:
    python = venv_python()
    if venv_version(python) not in MIN_PYTHON_VERSIONS:
        if VENV_DIR.exists():
            shutil.rmtree(VENV_DIR)
        subprocess.run([*find_python_command(), "-m", "venv", str(VENV_DIR)], check=True)
    return python


def install_dependencies(python: Path) -> None:
    pip_cmd = [str(python), "-m", "pip", "install", "--upgrade", "pip", "yt-dlp"]
    if VENDOR_REQUIREMENTS.exists():
        pip_cmd.extend(["-r", str(VENDOR_REQUIREMENTS)])
    subprocess.run(pip_cmd, check=True)


def main() -> int:
    ensure_config()
    python = ensure_venv()
    install_dependencies(python)
    print(f"配置文件：{CONFIG_PATH}")
    print(f"工作区：{WORKSPACE_ROOT}")
    print(f"Skill Python：{python}")
    print(f"平台：{platform_name()}")
    print("setup 完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
