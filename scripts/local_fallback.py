#!/usr/bin/env python3
"""Shared offline fallback for long-form pipelines."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ASR_PYTHON = Path.home() / ".venvs" / "asr" / "bin" / "python"
LOCAL_ASR = Path(__file__).with_name("local_asr.py")


def run_local_fallback(media: Path, output_dir: Path, *, language: str | None = None) -> Path:
    if not ASR_PYTHON.is_file():
        raise RuntimeError("本地 ASR 环境不存在：~/.venvs/asr/bin/python。请恢复既有 ASR venv；本流程不会自动安装或下载模型。")
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(ASR_PYTHON), str(LOCAL_ASR), str(media), "--formats", "json", "--output-dir", str(output_dir)]
    if language:
        cmd += ["--language", language]
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError(f"本地 ASR fallback 失败：{result.stderr.strip() or result.stdout.strip()}")
    output = output_dir / f"{media.stem}.json"
    if not output.is_file():
        raise RuntimeError(f"本地 ASR 未生成预期 JSON：{output}")
    payload = json.loads(output.read_text(encoding="utf-8"))
    segments = payload.get("segments") or []
    if not any(str(row.get("text", "")).strip() for row in segments if isinstance(row, dict)):
        raise RuntimeError("本地 ASR JSON 没有可用正文。")
    return output
