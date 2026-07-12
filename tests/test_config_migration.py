#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("setup_under_test", ROOT / "scripts" / "setup.py")
setup = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = setup
spec.loader.exec_module(setup)


def test_config_migration_is_atomic_and_preserves_user_fields():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setup.CONFIG_PATH = root / "config.json"
        setup.CONFIG_DIR = root
        setup.WORKSPACE_ROOT = root / "workspace"
        setup.CONFIG_PATH.write_text(json.dumps({"custom": "keep", "schema_version": 1, "allow_local_asr_fallback": False}), encoding="utf-8")
        setup.ensure_config()
        payload = json.loads(setup.CONFIG_PATH.read_text(encoding="utf-8"))
        assert payload["custom"] == "keep"
        assert payload["schema_version"] == 2
        assert payload["allow_local_asr_fallback"] is True
        assert not setup.CONFIG_PATH.with_suffix(".json.tmp").exists()


def test_bad_json_is_reported_without_overwrite():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setup.CONFIG_PATH = root / "config.json"
        setup.CONFIG_DIR = root
        setup.WORKSPACE_ROOT = root / "workspace"
        original = "{broken"
        setup.CONFIG_PATH.write_text(original, encoding="utf-8")
        try:
            setup.ensure_config()
        except SystemExit as exc:
            assert "未覆盖原文件" in str(exc)
        else:
            raise AssertionError("bad config must stop migration")
        assert setup.CONFIG_PATH.read_text(encoding="utf-8") == original


if __name__ == "__main__":
    test_config_migration_is_atomic_and_preserves_user_fields()
    test_bad_json_is_reported_without_overwrite()
    print("config migration tests passed")
