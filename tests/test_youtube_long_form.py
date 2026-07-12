#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("youtube_long_form", ROOT / "scripts" / "youtube_long_form.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def test_no_subtitle_baidu_failure_uses_local_draft_chain():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        calls = []

        def runner(cmd, **kwargs):
            calls.append(cmd)
            if "--format" in cmd:
                media_dir = Path(cmd[cmd.index("--paths") + 1])
                media = media_dir / "youtube_test.m4a"
                media.write_bytes(b"audio")
                return subprocess.CompletedProcess(cmd, 0, stdout=str(media) + "\n")
            return subprocess.CompletedProcess(cmd, 1, stdout="")

        payload = root / "local.json"
        payload.write_text(json.dumps({"segments": [{"start": 0, "end": 1, "text": "本地草稿"}]}), encoding="utf-8")
        module.run_local_fallback = lambda *args, **kwargs: payload
        out = module.orchestrate("https://youtube.com/watch?v=abcdefghijk", root / "task", root / "drafts", runner=runner)
        text = out.read_text(encoding="utf-8")
        assert "local_asr_fallback" in text and "draft_requires_proofreading" in text
        assert any("youtube_subtitle_pipeline.py" in " ".join(cmd) for cmd in calls)
        assert any("baidu_listennote_pipeline.py" in " ".join(cmd) for cmd in calls)


def test_baidu_success_parses_current_multisegment_jsonl():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workspace = root / "workspace"
        module.workspace_root = lambda: workspace

        def runner(cmd, **kwargs):
            if "--format" in cmd:
                media_dir = Path(cmd[cmd.index("--paths") + 1])
                media = media_dir / "youtube_success.m4a"
                media.write_bytes(b"audio")
                return subprocess.CompletedProcess(cmd, 0, stdout=str(media) + "\n")
            if "baidu_listennote_pipeline.py" in " ".join(cmd):
                out = workspace / "transcripts" / "youtube_success" / "youtube_success.jsonl"
                out.parent.mkdir(parents=True)
                out.write_text(
                    json.dumps({"start_ms": 0, "end_ms": 1200, "text": "第一段"}, ensure_ascii=False) + "\n" +
                    json.dumps({"start_time": "00:00:01.200", "end_time": "00:00:02.500", "content": "第二段"}, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(cmd, 0, stdout="")
            return subprocess.CompletedProcess(cmd, 1, stdout="")

        out = module.orchestrate("https://youtube.com/watch?v=abcdefghijk", root / "task", root / "drafts", runner=runner)
        text = out.read_text(encoding="utf-8")
        assert "第一段" in text and "第二段" in text
        assert "baidu_netdisk_listennote" in text and "draft_requires_proofreading" in text


if __name__ == "__main__":
    test_no_subtitle_baidu_failure_uses_local_draft_chain()
    test_baidu_success_parses_current_multisegment_jsonl()
    print("youtube long-form tests passed")
