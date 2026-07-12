#!/usr/bin/env python3
"""Smoke tests for youtube_queue_runner.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "youtube_queue_runner.py"
FAKE_PIPELINE = ROOT / "tests" / "fake_youtube_pipeline.py"


def queue_item(url: str, index: int) -> dict[str, str]:
    return {
        "url": url,
        "platform": "youtube",
        "title": f"Video {index}",
        "creator": "Tester",
        "route_hint": "youtube_subtitle",
        "source_card_id": f"card-{index}",
        "priority": "normal",
    }


def run_runner(queue: Path, output_dir: Path, target_count: int, timeout_sec: int = 2) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--queue",
            str(queue),
            "--target-count",
            str(target_count),
            "--task-id",
            "youtube-queue-runner-test",
            "--output-dir",
            str(output_dir),
            "--timeout-sec",
            str(timeout_sec),
            "--pipeline-script",
            str(FAKE_PIPELINE),
            "--no-cookies-from-browser",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def test_stops_after_target_successes() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        queue = root / "queue.jsonl"
        output_dir = root / "out"
        queue.write_text(
            "\n".join(json.dumps(queue_item(f"https://youtube.test/ok-{i}", i)) for i in range(1, 11)),
            encoding="utf-8",
        )
        result = run_runner(queue, output_dir, target_count=5)
        assert result.returncode == 0, result.stderr + result.stdout
        assert "Success: 5/5" in result.stdout
        assert "Processed: 5/10" in result.stdout
        assert len(list(output_dir.glob("*.md"))) == 5


def test_skips_failures_and_timeouts_until_target() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        queue = root / "queue.jsonl"
        output_dir = root / "out"
        urls = [
            "https://youtube.test/ok-1",
            "https://youtube.test/fail-2",
            "https://youtube.test/slow-3",
            "https://youtube.test/ok-4",
            "https://youtube.test/ok-5",
        ]
        queue.write_text(
            "\n".join(json.dumps(queue_item(url, index)) for index, url in enumerate(urls, start=1)),
            encoding="utf-8",
        )
        result = run_runner(queue, output_dir, target_count=3, timeout_sec=1)
        assert result.returncode == 0, result.stderr + result.stdout
        assert "TIMEOUT" in result.stdout
        assert "FAILED" in result.stdout
        assert "Success: 3/3" in result.stdout
        assert "Processed: 5/5" in result.stdout
        assert len(list(output_dir.glob("*.md"))) == 3


if __name__ == "__main__":
    test_stops_after_target_successes()
    test_skips_failures_and_timeouts_until_target()
    print("youtube_queue_runner tests passed")
