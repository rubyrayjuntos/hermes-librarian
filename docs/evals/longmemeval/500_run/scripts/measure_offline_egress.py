#!/usr/bin/env python3
"""Offline functionality and egress for the flag-off prefetch over 500 questions (free, no model calls).

Runs lme_quantity_exit.py --phase off_pre inside a network namespace with no route to the outside
(unshare -rn; only loopback is brought up). The eval Postgres, published on host loopback 5453, is
reached through a Unix socket that socat (started by the wrapper, outside the namespace) forwards to
127.0.0.1:5453. Unix sockets do not use the network namespace.

Egress is read from /proc/net/dev of the namespace: bytes received and transmitted on every
interface except loopback, before and after the run. It covers the retrieval path only, not the
chat model's answer call and not ingest.

Usage: python3 measure_offline_egress.py --artifact-dir <fresh dir> --socket-dir <dir> --out <json>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent


def parse_net_dev(text: str) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        cols = rest.split()
        if len(cols) >= 9:
            out[name.strip()] = (int(cols[0]), int(cols[8]))
    return out


def non_loopback_delta(before: dict, after: dict) -> dict:
    names = sorted(n for n in set(before) | set(after) if n != "lo")
    rx = tx = 0
    for n in names:
        b = before.get(n, (0, 0))
        a = after.get(n, (0, 0))
        rx += a[0] - b[0]
        tx += a[1] - b[1]
    return {"rx_bytes": rx, "tx_bytes": tx, "interfaces": names}


def socket_dsn(dsn: str, socket_dir: str) -> str:
    p = urllib.parse.urlsplit(dsn)
    userinfo = p.netloc.rsplit("@", 1)[0]
    db = p.path.lstrip("/")
    return f"{p.scheme}://{userinfo}@/{db}?host={socket_dir}"


def _net_dev() -> dict:
    return parse_net_dev(Path("/proc/net/dev").read_text())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact-dir", type=Path, required=True)
    ap.add_argument("--socket-dir", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    traces = args.artifact_dir / "lme_traces"
    if traces.is_dir() and any(traces.glob("quantity_*.jsonl")):
        raise SystemExit(f"refusing {args.artifact_dir}: it already holds a quantity trace (the runner would resume)")
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    ifaces = sorted(os.listdir("/sys/class/net"))
    probe = subprocess.run(["curl", "-s", "-m", "5", "-o", "/dev/null", "-w", "%{http_code}", "https://example.com"],
                           capture_output=True, text=True, check=False)
    before = _net_dev()
    env = dict(os.environ, LME_ARTIFACT_DIR=str(args.artifact_dir.resolve()),
               HYBRID_AGE_DSN=socket_dsn(os.environ["HYBRID_AGE_DSN"], args.socket_dir),
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    proc = subprocess.run([sys.executable, str(HERE / "lme_quantity_exit.py"), "run", "--phase", "off_pre"],
                          env=env, capture_output=True, text=True, check=False)
    after = _net_dev()
    log = proc.stdout + proc.stderr
    errors = [ln for ln in log.splitlines() if any(k in ln.lower() for k in ("error", "traceback", "exception", "failed"))]
    result = {
        "interfaces_in_namespace": ifaces,
        "outside_probe": {"curl_https_example_com_http_code": probe.stdout.strip(), "curl_exit": probe.returncode},
        "runner_exit": proc.returncode,
        "runner_line": next((ln for ln in log.splitlines() if "to run" in ln), ""),
        "error_lines": len(errors),
        "error_samples": errors[:5],
        "net_dev_non_loopback_delta": non_loopback_delta(before, after),
        "net_dev_loopback_delta": {"rx_bytes": after.get("lo", (0, 0))[0] - before.get("lo", (0, 0))[0],
                                   "tx_bytes": after.get("lo", (0, 0))[1] - before.get("lo", (0, 0))[1]},
    }
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
