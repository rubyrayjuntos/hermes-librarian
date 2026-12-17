"""Harness self-test: run the checker on the clean and faulty fixtures.

Output is labeled as a harness self-test. It is not a candidate result and not a
benchmark. Run:  python -m custody_harness.selftest  (from docs/evals/custody/harness)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .checker import evaluate
from .fixtures import EXPECTED, scenario_logs

LABEL = (
    "Synthetic harness self-test. Not a candidate result, not a benchmark, "
    "and not evidence for any KPI."
)
SEED = "hm00e1a-selftest"
WRITES = 8
OUTPUT = Path(__file__).resolve().parents[2] / "samples" / "harness-selftest.json"


def run_selftest(seed: str = SEED, writes: int = WRITES) -> dict[str, Any]:
    report: dict[str, Any] = {"label": LABEL, "seed": seed, "writes": writes, "scenarios": {}}
    for name, log in scenario_logs(seed, writes).items():
        result = evaluate(log)
        expected_verdict, responsible = EXPECTED[name]
        failing = [c["name"] for c in result["checks"] if c["status"] != "PASS"]
        report["scenarios"][name] = {
            "verdict": result["verdict"],
            "expected_verdict": expected_verdict,
            "responsible_check": responsible,
            "caught": result["verdict"] == expected_verdict
            and (responsible is None or responsible in failing),
            "checks": result["checks"],
        }
    report["all_caught"] = all(s["caught"] for s in report["scenarios"].values())
    return report


def main() -> None:
    report = run_selftest()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT} all_caught={report['all_caught']}")


if __name__ == "__main__":
    main()
