#!/usr/bin/env python3
"""Measure peak VRAM of the flag-off prefetch over the 500 LongMemEval questions (free, no model calls).

The exit runner resumes a phase whose trace already exists, so a reused artifact dir runs no
prefetch and loads no embedder. This helper refuses such a dir, starts the runner in a fresh dir,
samples nvidia-smi every 200 ms, and reports the peak device memory and the peak memory of the
runner's own PID only.

Usage: python3 measure_prefetch_vram.py --artifact-dir <fresh dir> --out <samples json> [--cpu-only]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require_fresh_artifact_dir(path: Path) -> None:
    traces = Path(path) / "lme_traces"
    if traces.is_dir() and any(traces.glob("quantity_*.jsonl")):
        raise SystemExit(f"refusing {path}: it already holds a quantity trace, so the runner would resume and skip work")


def peak_for_pid(rows, pid: int) -> int:
    peak = 0
    for row in rows:
        parts = [p.strip() for p in row.split(",")]
        if len(parts) >= 3 and parts[0] == str(pid):
            try:
                peak = max(peak, int(parts[-1]))
            except ValueError:
                continue
    return peak


def _ints(path: Path) -> list[int]:
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(int(line.strip()))
        except ValueError:
            continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cpu-only", action="store_true", help="hide CUDA (CPU-only on T1000 host)")
    args = ap.parse_args()
    require_fresh_artifact_dir(args.artifact_dir)
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, LME_ARTIFACT_DIR=str(args.artifact_dir.resolve()))
    if args.cpu_only:
        env["CUDA_VISIBLE_DEVICES"] = ""
    idle = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                          capture_output=True, text=True, check=False).stdout.strip()
    gpu_csv = args.out.with_suffix(".gpu.csv")
    apps_csv = args.out.with_suffix(".apps.csv")
    with open(gpu_csv, "w") as g, open(apps_csv, "w") as a:
        s1 = subprocess.Popen(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-lms", "200"], stdout=g)
        s2 = subprocess.Popen(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits", "-lms", "200"], stdout=a)
        t0 = time.monotonic()
        proc = subprocess.Popen([sys.executable, str(HERE / "lme_quantity_exit.py"), "run", "--phase", "off_pre"],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        log, _ = proc.communicate()
        wall = time.monotonic() - t0
        time.sleep(1)
        s1.terminate()
        s2.terminate()
    todo = next((ln for ln in log.splitlines() if "to run" in ln), "")
    trace = args.artifact_dir / "lme_traces" / "quantity_off_pre.jsonl"
    rows = sum(1 for ln in trace.read_text().splitlines() if ln.strip()) if trace.is_file() else 0
    apps = apps_csv.read_text().splitlines()
    result = {
        "cpu_only": args.cpu_only,
        "runner_pid": proc.pid,
        "runner_exit": proc.returncode,
        "runner_line": todo,
        "trace_rows": rows,
        "device_idle_mib_before": int(idle) if idle.isdigit() else idle,
        "device_peak_mib": max(_ints(gpu_csv), default=None),
        "runner_process_peak_mib": peak_for_pid(apps, proc.pid),
        "other_compute_pids": sorted({p.split(",")[0].strip() for p in apps if p.split(",")[0].strip() != str(proc.pid)}),
        "samples": len(_ints(gpu_csv)),
        "wall_s": round(wall, 2),
    }
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    if "0 done, 500 to run" not in todo or rows != 500:
        print("measurement did not run all 500 questions", file=sys.stderr)
        return 2
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
