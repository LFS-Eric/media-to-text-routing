#!/usr/bin/env python3
from __future__ import annotations
import os
from pathlib import Path
DRAFT = "资产状态：draft_requires_proofreading"
VERIFIED = "资产状态：proofread_verified"
def is_verified_final(path: Path) -> bool:
    return path.is_file() and VERIFIED in path.read_text(encoding="utf-8", errors="ignore")
def promote(draft: Path, final: Path, *, verified_by: str) -> Path:
    text = draft.read_text(encoding="utf-8")
    if DRAFT not in text or not verified_by.strip():
        raise ValueError("只有经过明确校对验收的 draft 才能 promote。")
    if final.exists():
        raise FileExistsError(f"正式资产已存在，拒绝覆盖：{final}")
    final.parent.mkdir(parents=True, exist_ok=True)
    temporary = final.with_suffix(final.suffix + ".tmp")
    temporary.write_text(text.replace(DRAFT, f"{VERIFIED}\n校对验收：{verified_by.strip()}", 1), encoding="utf-8")
    os.replace(temporary, final)
    return final
