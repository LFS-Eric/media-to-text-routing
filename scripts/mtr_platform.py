"""Cross-platform paths and executable discovery for media-to-text-routing."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
IS_WINDOWS = os.name == "nt"
IS_MACOS = os.uname().sysname == "Darwin" if hasattr(os, "uname") else False
VENV_DIR = SKILL_ROOT / ".venv"
MIN_PYTHON_VERSIONS = {"3.12", "3.11", "3.10"}


def platform_name() -> str:
    if IS_WINDOWS:
        return "windows"
    if IS_MACOS:
        return "macos"
    return "linux"


def default_workspace_root() -> Path:
    return Path.home() / "Desktop" / "media to text"


def default_download_root() -> Path:
    return Path.home() / "Downloads"


def config_path() -> Path:
    raw = os.environ.get("MEDIA_TO_TEXT_CONFIG")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".media-to-text-routing" / "config.json"


def venv_bin_dir() -> Path:
    return VENV_DIR / ("Scripts" if IS_WINDOWS else "bin")


def executable_name(name: str) -> str:
    if IS_WINDOWS and not name.lower().endswith(".exe"):
        return f"{name}.exe"
    return name


def venv_python() -> Path:
    return venv_bin_dir() / executable_name("python")


def venv_executable(name: str) -> Path:
    return venv_bin_dir() / executable_name(name)


def command_version(command: list[str]) -> str:
    result = subprocess.run(
        command + ["-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.stdout.strip()


def python_candidate_commands() -> list[list[str]]:
    if IS_WINDOWS:
        return [
            ["py", "-3.12"],
            ["py", "-3.11"],
            ["py", "-3.10"],
            ["python"],
            ["python3"],
        ]
    candidates = [
        ["python3.12"],
        [str(Path.home() / ".local" / "bin" / "python3.12")],
        ["python3.11"],
        [str(Path.home() / ".local" / "bin" / "python3.11")],
        ["python3.10"],
        ["python3"],
    ]
    return candidates


def resolve_command(command: list[str]) -> list[str] | None:
    head = command[0]
    if os.sep in head or (IS_WINDOWS and "\\" in head):
        return command if Path(head).exists() else None
    resolved = shutil.which(head)
    if not resolved:
        return None
    return [resolved, *command[1:]]


def find_python_command() -> list[str]:
    for command in python_candidate_commands():
        resolved = resolve_command(command)
        if not resolved:
            continue
        if command_version(resolved) in MIN_PYTHON_VERSIONS:
            return resolved
    raise RuntimeError("需要 Python 3.10+。请先安装 Python 3.11 或 3.12。")


def find_executable(candidates: list[str | Path]) -> Path | None:
    for candidate in candidates:
        candidate_path = Path(candidate).expanduser()
        if candidate_path.is_absolute() and os.access(candidate_path, os.X_OK):
            return candidate_path
        resolved = shutil.which(str(candidate))
        if resolved:
            return Path(resolved)
    return None


def ffmpeg_candidates(configured: str | None = None) -> list[str | Path]:
    candidates: list[str | Path] = []
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.append("ffmpeg")
    if IS_WINDOWS:
        candidates.append("ffmpeg.exe")
    else:
        candidates.append(Path.home() / ".local" / "bin" / "ffmpeg")
    return candidates


def baidu_app_cookie_db() -> Path | None:
    if IS_MACOS:
        return (
            Path.home()
            / "Library/Containers/com.baidu.netdisk/Data/Library/Application Support/baidunetdisk/Cookies"
        )
    return None


def baidu_app_name() -> str:
    return "BaiduNetdisk.app" if IS_MACOS else "Baidu Netdisk desktop app"
