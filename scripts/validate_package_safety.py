#!/usr/bin/env python3
"""Validate that this skill package does not include local assets or credentials."""

from __future__ import annotations

import re
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_DIRS = {
    "_tmp",
    "已校对",
    "browser_session",
    "audio_cache",
    "transcripts",
    "__pycache__",
}

FORBIDDEN_SUFFIXES = {
    ".mp4",
    ".m4v",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".flv",
    ".m4a",
    ".mp3",
    ".wav",
    ".aac",
    ".flac",
    ".ogg",
    ".opus",
    ".key",
    ".pem",
    ".token",
    ".secret",
}

FORBIDDEN_BASENAMES = re.compile(
    r"^(cookies?(-journal)?|login data( for account)?(-journal)?|\.env(\..*)?)$",
    re.IGNORECASE,
)


def main() -> int:
    issues: list[str] = []
    for path in SKILL_ROOT.rglob("*"):
        rel = path.relative_to(SKILL_ROOT)
        if any(part.startswith(".venv") or part == "__pycache__" for part in rel.parts):
            continue
        if path.is_dir():
            continue
        if any(part in FORBIDDEN_DIRS or part.startswith(".venv") for part in rel.parts):
            issues.append(f"forbidden path segment: {rel}")
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            issues.append(f"forbidden file suffix: {rel}")
            continue
        if FORBIDDEN_BASENAMES.match(path.name):
            issues.append(f"forbidden credential-like filename: {rel}")

    if issues:
        for issue in issues:
            print(f"FAIL: {issue}", file=sys.stderr)
        return 1

    print(f"OK: package safety passed for {SKILL_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
