#!/usr/bin/env python3
"""Smoke tests for bilibili_pipeline.py speed/stability defaults."""

from __future__ import annotations

import importlib.util
import json
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bilibili_pipeline.py"
sys.path.insert(0, str(ROOT / "scripts"))


def load_pipeline():
    spec = importlib.util.spec_from_file_location("bilibili_pipeline_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample_item() -> dict[str, object]:
    return {
        "index": 1,
        "bvid": "BV1Hk4y187jF",
        "title": "💪🏻B站版《健身新手的训练完全手册》™",
        "url": "https://www.bilibili.com/video/BV1Hk4y187jF",
    }


def test_bilibili_upload_stem_is_ascii_and_stable() -> None:
    pipeline = load_pipeline()
    stem = pipeline.bilibili_upload_stem(sample_item())
    assert stem == "bilibili_001_BV1Hk4y187jF"
    assert stem.encode("ascii").decode("ascii") == stem


def test_download_audio_uses_low_bitrate_safe_output() -> None:
    pipeline = load_pipeline()
    captured: dict[str, list[str]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        media_dir = Path(tmp) / "media"

        def fake_run(cmd: list[str], *, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
            captured["cmd"] = cmd
            out = media_dir / "bilibili_001_BV1Hk4y187jF.m4a"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"audio")
            return subprocess.CompletedProcess(cmd, 0, stdout=str(out) + "\n", stderr="")

        pipeline.run = fake_run
        audio = pipeline.download_audio(sample_item(), media_dir, "chrome")

    cmd = captured["cmd"]
    assert audio.name == "bilibili_001_BV1Hk4y187jF.m4a"
    assert pipeline.TRANSCRIPT_AUDIO_FORMAT in cmd
    assert "%(title)" not in " ".join(cmd)
    assert "--socket-timeout" in cmd
    assert "--retries" in cmd


def test_upload_mode_defaults_to_pcs_required() -> None:
    pipeline = load_pipeline()
    explicit, reason = pipeline.resolve_upload_mode("web")
    assert explicit == "web"
    assert reason == "explicit:web"

    mode, reason = pipeline.resolve_upload_mode("pcs")
    assert mode == "pcs"
    assert reason.startswith("required:")


def test_bilibili_has_no_discovery_or_space_manifest_owner() -> None:
    pipeline = load_pipeline()
    assert not hasattr(pipeline, "extract_flat_entries")
    assert not hasattr(pipeline, "fetch_view")
    parser = pipeline.build_parser()
    help_text = parser.format_help()
    assert "space-url" not in help_text


def test_baidu_failure_local_fallback_writes_draft_only() -> None:
    pipeline = load_pipeline()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        audio = root / "audio.m4a"
        audio.write_bytes(b"audio")
        payload = root / "payload.json"
        payload.write_text(json.dumps({"segments": [{"start": 0, "end": 1, "text": "本地识别正文"}]}), encoding="utf-8")
        pipeline.run_local_fallback = lambda *args, **kwargs: payload
        item = sample_item()
        done, errors = pipeline.apply_local_fallbacks([item], [{"bvid": item["bvid"], "audio": str(audio)}], root / "task", root / "out")
        assert done == 1 and not errors
        outputs = list((root / "task" / "drafts").rglob("*.md"))
        assert len(outputs) == 1
        text = outputs[0].read_text(encoding="utf-8")
        assert "本地识别正文" in text and "draft_requires_proofreading" in text
        assert not pipeline.final_markdown_is_valid(item, root / "out")


def test_promote_gate_is_required_for_final_acceptance() -> None:
    pipeline = load_pipeline()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        item = sample_item()
        draft = pipeline.write_draft_markdown_from_text(item, "草稿", root / "drafts", "baidu_netdisk_listennote")
        final = pipeline.final_markdown_path(item, root / "out")
        assert not pipeline.final_markdown_is_valid(item, root / "out")
        from asset_state import promote
        promote(draft, final, verified_by="test-proofreader")
        assert pipeline.final_markdown_is_valid(item, root / "out")


def test_stop_on_error_cli_returns_nonzero() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manifest = root / "manifest.jsonl"
        manifest.write_text(json.dumps({"index": 1, "bvid": "BVbad", "title": "bad"}) + "\n", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), "download-audio", "--manifest", str(manifest),
                                 "--task-root", str(root / "task"), "--stop-on-error"], check=False,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert result.returncode != 0


def test_baidu_draft_is_preserved_and_skips_local_fallback() -> None:
    pipeline = load_pipeline()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        item = sample_item()
        draft = pipeline.write_draft_markdown_from_text(item, "百度成功正文", root / "task" / "drafts", "baidu_netdisk_listennote")
        before = hashlib.sha256(draft.read_bytes()).hexdigest()
        called = []
        pipeline.run_local_fallback = lambda *args, **kwargs: called.append(True)
        done, errors = pipeline.apply_local_fallbacks([item], [], root / "task", root / "out")
        assert done == 0 and not errors and not called
        assert hashlib.sha256(draft.read_bytes()).hexdigest() == before
        try:
            pipeline.write_draft_markdown_from_text(item, "覆盖", root / "task" / "drafts", "local_asr_fallback")
        except FileExistsError:
            pass
        else:
            raise AssertionError("valid draft must not be overwritten")


def test_process_baidu_stop_on_audio_error_cli_returns_nonzero() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manifest = root / "manifest.jsonl"
        manifest.write_text(json.dumps({"index": 1, "bvid": "BVbad", "title": "bad"}) + "\n", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), "process-baidu", "--manifest", str(manifest),
                                 "--task-root", str(root / "task"), "--output-dir", str(root / "out"),
                                 "--stop-on-error"], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert result.returncode != 0


if __name__ == "__main__":
    test_bilibili_upload_stem_is_ascii_and_stable()
    test_download_audio_uses_low_bitrate_safe_output()
    test_upload_mode_defaults_to_pcs_required()
    test_bilibili_has_no_discovery_or_space_manifest_owner()
    test_baidu_failure_local_fallback_writes_draft_only()
    test_promote_gate_is_required_for_final_acceptance()
    test_stop_on_error_cli_returns_nonzero()
    test_baidu_draft_is_preserved_and_skips_local_fallback()
    test_process_baidu_stop_on_audio_error_cli_returns_nonzero()
    print("bilibili_pipeline tests passed")
