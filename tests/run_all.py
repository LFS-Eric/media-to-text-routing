#!/usr/bin/env python3
"""Run repository smoke tests with the Python standard library only."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    tests = sorted(path for path in (ROOT / "tests").glob("test_*.py"))
    for path in tests:
        result = subprocess.run([sys.executable, str(path)], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
    print(f"all {len(tests)} test files passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
