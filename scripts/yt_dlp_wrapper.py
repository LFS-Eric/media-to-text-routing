#!/usr/bin/env python3
"""Execute yt-dlp through the Skill venv Python, avoiding relocated shebangs."""

from __future__ import annotations

import os
import sys

from mtr_platform import venv_python

python = venv_python()
if not python.is_file():
    raise SystemExit("Skill Python 不存在；请运行 scripts/setup.py。")
os.execv(str(python), [str(python), "-m", "yt_dlp", *sys.argv[1:]])
