"""Pilot tolerances as exact comparisons.

Decimal arithmetic avoids float rounding at the boundaries. Each function returns
PASS, FAIL or UNKNOWN. A missing measurement, a zero denominator or a control that
cannot be matched returns UNKNOWN, never PASS.

These limits are PROPOSED pilot tolerances (see manifest budgets). They are not an
approved budget and do not authorize a comparative run.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal
from typing import Optional

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"

P95_ADDED_LIMIT_MS: dict[int, Decimal] = {1: Decimal("5"), 8: Decimal("10")}
THROUGHPUT_MIN_RATIO = Decimal("0.90")
CPU_EXTRA_MAX = Decimal("0.10")
RETAINED_BYTES_PER_RECORD_MAX = Decimal("1024")
GENERATIVE_REQUESTS_PER_1000_MAX = 0


def _status(ok: Optional[bool]) -> str:
    if ok is None:
        return UNKNOWN
    return PASS if ok else FAIL


def p95_added_latency(concurrency: int, added_ms: Optional[Decimal]) -> str:
    if concurrency not in P95_ADDED_LIMIT_MS:
        raise ValueError(f"no tolerance declared for concurrency {concurrency}")
    if added_ms is None:
        return UNKNOWN
    return _status(added_ms <= P95_ADDED_LIMIT_MS[concurrency])


def throughput_ratio(candidate_per_s: Optional[Decimal], control_per_s: Optional[Decimal]) -> str:
    if candidate_per_s is None or control_per_s is None or control_per_s <= 0:
        return UNKNOWN
    return _status(candidate_per_s / control_per_s >= THROUGHPUT_MIN_RATIO)


def cpu_overhead(extra_fraction: Optional[Decimal]) -> str:
    if extra_fraction is None:
        return UNKNOWN
    return _status(extra_fraction <= CPU_EXTRA_MAX)


def retained_bytes_per_record(total_extra_bytes: Optional[int], records: Optional[int]) -> str:
    if total_extra_bytes is None or not records or records <= 0:
        return UNKNOWN
    per_record = Decimal(total_extra_bytes) / Decimal(records)
    return _status(per_record <= RETAINED_BYTES_PER_RECORD_MAX)


def generative_requests_per_1000(count: Optional[int]) -> str:
    if count is None:
        return UNKNOWN
    return _status(count <= GENERATIVE_REQUESTS_PER_1000_MAX)


def nearest_rank(values: Sequence[Decimal], percentile: int) -> Optional[Decimal]:
    """Nearest-rank percentile: rank = ceil(p/100 * n), 1-based. Empty input returns None."""
    if not values:
        return None
    if not 0 < percentile <= 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(percentile * len(ordered) / 100)
    return ordered[rank - 1]


def median(values: Sequence[Decimal]) -> Optional[Decimal]:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal(2)
