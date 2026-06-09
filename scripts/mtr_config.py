"""Shared local configuration for media-to-text-routing scripts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mtr_platform import config_path, default_download_root, default_workspace_root


CONFIG_PATH = config_path()
DEFAULT_WORKSPACE_ROOT = default_workspace_root()


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _path(config: dict[str, Any], key: str, default: Path) -> Path:
    value = config.get(key)
    if isinstance(value, str) and value:
        return Path(value).expanduser()
    return default


def workspace_root() -> Path:
    config = load_config()
    return _path(config, "workspace_root", DEFAULT_WORKSPACE_ROOT)


def tmp_root() -> Path:
    root = workspace_root()
    config = load_config()
    return _path(config, "tmp_root", root / "_tmp")


def final_video_root() -> Path:
    root = workspace_root()
    config = load_config()
    return _path(config, "final_video_root", root / "已校对" / "视频")


def final_recording_root() -> Path:
    root = workspace_root()
    config = load_config()
    return _path(config, "final_recording_root", root / "已校对" / "录音")


def download_root() -> Path:
    config = load_config()
    return _path(config, "download_root", default_download_root())


def ffmpeg_path() -> Path | None:
    config = load_config()
    value = config.get("ffmpeg_path")
    if isinstance(value, str) and value:
        return Path(value).expanduser()
    return None


def allow_local_asr_fallback() -> bool:
    return bool(load_config().get("allow_local_asr_fallback", False))


def ensure_workspace_dirs() -> None:
    for path in (workspace_root(), tmp_root(), final_video_root(), final_recording_root()):
        path.mkdir(parents=True, exist_ok=True)
