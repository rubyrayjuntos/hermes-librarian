"""Offline LongMemEval-S artifact totals reproduce (#321/#340, AC-08).

Runs scripts/check_lme_artifacts.py, which recomputes the committed
403/500, 331/500 and 369/500 totals from committed rows. No database,
no API key, no new judged run (maintainer ruling 2026-12-22: proto
benchmarking is the validation proxy; LongMemEval is not re-run).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "check_lme_artifacts.py"


def test_committed_longmemeval_totals_reproduce_offline():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True, text=True, timeout=600,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for total in ("403/500", "331/500", "369/500"):
        assert total in proc.stdout
