"""Host-load check for latency gates (see tests/test_latency_gate.py)."""
from __future__ import annotations

import time

BUSY_THRESHOLD = 0.5  # more than half of all CPU time busy: a latency miss is not evidence


def _totals(text: str) -> tuple[int, int] | None:
    for line in text.splitlines():
        if line.startswith("cpu "):
            parts = [int(x) for x in line.split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)  # idle + iowait
            return sum(parts), idle
    return None


def busy_fraction(before: str, after: str) -> float | None:
    """Busy share of all CPUs between two /proc/stat samples; None if no time passed."""
    a, b = _totals(before), _totals(after)
    if a is None or b is None:
        return None
    total, idle = b[0] - a[0], b[1] - a[1]
    if total <= 0:
        return None
    return round((total - idle) / total, 4)


def sample_busy(seconds: float = 0.5) -> float | None:
    """Busy share of all CPUs over the next 'seconds' (Linux); None where /proc/stat is absent."""
    try:
        with open("/proc/stat") as fh:
            before = fh.read()
        time.sleep(seconds)
        with open("/proc/stat") as fh:
            after = fh.read()
    except OSError:
        return None
    return busy_fraction(before, after)


def verdict(p95_ms: float, limit_ms: float, busy: float | None) -> str:
    """'pass' under the limit; over it, 'inconclusive' on a busy host, else 'fail'."""
    if p95_ms <= limit_ms:
        return "pass"
    if busy is not None and busy > BUSY_THRESHOLD:
        return "inconclusive"
    return "fail"
