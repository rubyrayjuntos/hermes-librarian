#!/usr/bin/env python3
"""Offline LongMemEval-S artifact re-verification (#321, #340, AC-08).

Recomputes the committed judged totals from their committed rows --
no database, no API key, no new judged run. Per the maintainer's
2026-12-22 ruling, LongMemEval is NOT re-run (cost); proto
benchmarking is the validation proxy and these historical totals are
reproduced offline only.

Expected totals (historical runs, distinct conditions):
  - 403/500  gap-ladder span_w400_f8 uncut arm
  - 331/500  sprint3 baseline arm (vs its gpt4o reference)
  - 369/500  gap-ladder span_w400_f8 gpt4o arm (preserved alternative)

Exit 0 only if all three recompute exactly.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "docs/evals/longmemeval/500_run/scripts"
COMMITTED = REPO / "docs/evals/longmemeval/500_run/artifacts/committed"
PUBLISH = SCRIPTS / "lme_publish_results.py"

CHECKS = [
    (
        "gap-ladder span_w400_f8 uncut",
        [str(COMMITTED / "results/2026-12-15-gap-ladder-span_w400_f8_uncut.json")],
        403,
    ),
    (
        "sprint3 baseline",
        [
            str(COMMITTED / "results/2026-12-08-sprint3-baseline.json"),
            "--against",
            str(COMMITTED / "2026-12-08-sprint3-baseline-gpt4o.json"),
            "--arm",
            "baseline",
        ],
        331,
    ),
    (
        "gap-ladder span_w400_f8 gpt4o (preserved alternative arm)",
        [str(COMMITTED / "results/2026-12-15-gap-ladder-span_w400_f8_gpt4o.json")],
        369,
    ),
]


def main() -> int:
    failures = []
    for label, args, expected in CHECKS:
        proc = subprocess.run(
            [sys.executable, str(PUBLISH), "check", *args],
            capture_output=True, text=True, timeout=300,
        )
        match = re.search(r"ok: (\d+)/500 recomputed from rows", proc.stdout)
        got = int(match.group(1)) if match else None
        status = "ok" if proc.returncode == 0 and got == expected else "FAIL"
        print(f"{status}: {label}: expected {expected}/500, recomputed {got}")
        if status == "FAIL":
            failures.append((label, proc.stdout.strip(), proc.stderr.strip()))
    for label, out, err in failures:
        print(f"--- {label} stdout ---\n{out}\n--- stderr ---\n{err}", file=sys.stderr)
    if failures:
        print(f"{len(failures)} artifact check(s) failed", file=sys.stderr)
        return 1
    print("all committed LongMemEval-S totals reproduce offline (403/331/369)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
