"""Stewardship metrics as a pure function (STEWARDSHIP_METRICS §3, §7 step 2).

``compute(events, ...)`` takes decision rows (dicts with ``owner``, ``action``, ``meta``,
``created_at``) and returns a JSON-able envelope. It does no I/O and never reads the log: the
CLI (step 3) supplies the rows. Each owner is computed from its own rows only, so adding another
owner's events never changes this owner's numbers.

What is computed here: RET-1..4, REC-1..4, REC-5, ERA-1 (and the ISO-F3 degradation), PRV-1,
EFF-1, EFF-2. Everything else is reported ``n/a`` with the reason it needs (probe, soak,
counters, policy), never estimated.

Not implemented yet: UTC day buckets (the envelope says ``buckets: "none"``).
"""
from __future__ import annotations

import datetime
import json
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

SCHEMA = "stewardship/1"
COMPLETENESS_FLOOR = 0.99
ISO_F3_REASON = "ISO-F3 legacy manifold not erased"
ERASURE_COVERAGE = ["conversations", "memory_entries", "claims"]
_DECISION = frozenset({"retain_admit", "retain_drop", "recall_expose", "recall_withhold",
                       "delete", "correct"})
_RECALL_FAILURES = frozenset({"timeout", "error"})


def _meta(row: Mapping[str, Any]) -> Dict[str, Any]:
    m = row.get("meta") or {}
    if isinstance(m, str):
        m = json.loads(m)
    return dict(m) if isinstance(m, Mapping) else {}


def _when(row: Mapping[str, Any]) -> datetime.datetime:
    t = row.get("created_at")
    if isinstance(t, str):
        t = datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t


def _pct(values: List[float], q: float) -> Optional[float]:
    """Nearest-rank percentile. None for no data."""
    if not values:
        return None
    data = sorted(values)
    idx = min(len(data) - 1, max(0, math.ceil(q * len(data)) - 1))
    return data[idx]


def _ratio(num: int, den: int) -> Dict[str, Any]:
    if den == 0:
        return {"value": None, "n": 0, "reason": "no denominator in window"}
    return {"value": num / den, "n": den}


def _na(reason: str) -> Dict[str, Any]:
    return {"value": None, "n": 0, "reason": reason}


def _owner_metrics(rows: List[Mapping[str, Any]]) -> Dict[str, Any]:
    by_action: Dict[str, List[Mapping[str, Any]]] = {a: [] for a in _DECISION}
    for r in rows:
        by_action[r["action"]].append(r)
    metas = {a: [_meta(r) for r in rs] for a, rs in by_action.items()}

    admits = metas["retain_admit"]
    admit_new = sum(1 for m in admits if m.get("new") is True)
    dup = sum(1 for m in admits if m.get("new") is False)
    drops = metas["retain_drop"]
    recalls = metas["recall_expose"]
    prefetch = [m for m in recalls if m.get("tool") == "prefetch"]
    deletes = metas["delete"]

    out: Dict[str, Any] = {}
    # Retention
    out["RET-1"] = _ratio(admit_new, admit_new + len(drops))
    reasons: Dict[str, int] = {}
    for m in drops:
        key = str(m.get("reason", "unknown"))
        reasons[key] = reasons.get(key, 0) + 1
    out["RET-2"] = {"value": reasons, "n": len(drops)}
    out["RET-3"] = _ratio(dup, len(admits))
    out["RET-4"] = _ratio(len(metas["correct"]), len(admits))

    # Recall exposure
    tools: Dict[str, int] = {}
    for m in recalls:
        key = str(m.get("tool", "unknown"))
        tools[key] = tools.get(key, 0) + 1
    out["REC-1"] = {"value": tools, "n": len(recalls)}
    chars = [float(m["chars"]) for m in recalls if isinstance(m.get("chars"), int)]
    out["REC-2"] = {"value": {"p50": _pct(chars, 0.5), "p95": _pct(chars, 0.95)}, "n": len(chars)}
    spans = [float(m["spans"]) for m in prefetch if isinstance(m.get("spans"), int)]
    out["REC-3"] = {"value": {"p50": _pct(spans, 0.5), "p95": _pct(spans, 0.95)}, "n": len(spans)}
    failed = sum(1 for m in prefetch if m.get("outcome") in _RECALL_FAILURES)
    out["REC-4"] = _ratio(failed, len(prefetch))
    exposed = {s for m in recalls for s in (m.get("src") or []) if isinstance(s, str)}
    out["REC-5"] = _ratio(len(exposed), admit_new)

    # Erasure (ISO-F3 applies whenever the window holds a delete)
    targets = [m["n_targets"] for m in deletes if isinstance(m.get("n_targets"), int)]
    out["ERA-1"] = {"value": len(deletes), "n": len(deletes),
                    "n_targets": sum(targets), "n_targets_missing": len(deletes) - len(targets)}
    out["ERA-2"] = _na("needs the delete-path audit (STEWARDSHIP_METRICS §6.2)")
    out["ERA-3"] = _na("needs the erasure probe (src form needs the harness)")

    # Provenance
    with_chars = [m for m in recalls if isinstance(m.get("chars"), int) and m["chars"] > 0]
    with_src = [m for m in with_chars if m.get("src")]
    out["PRV-1"] = _ratio(len(with_src), len(with_chars))
    out["PRV-2"] = _na("needs the benchmark harness (gold evidence per answer)")

    # Efficiency
    lat = [float(m["latency_ms"]) for m in recalls if isinstance(m.get("latency_ms"), (int, float))]
    out["EFF-1"] = {"value": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95)}, "n": len(lat)}
    out["EFF-2"] = dict(out["REC-2"])  # chars per recall
    out["EFF-3"] = _na("counters and an on/off soak are needed (STEWARDSHIP_METRICS §7 step 4)")
    out["EFF-4"] = _na("needs table bytes per admit (not in the log)")

    # Integrity of the evidence (INT-2/3 are process counters, not in the log)
    out["INT-4"] = _na("needs per-day row counts from conversations and memory_entries")

    erasure = (
        {"status": "degraded", "reason": ISO_F3_REASON, "coverage": ERASURE_COVERAGE,
         "excluded": ["legacy_manifold"], "deletes": len(deletes)}
        if deletes else {"status": "n/a", "reason": "no deletes in window"}
    )
    return {"metrics": out, "erasure": erasure, "n_events": len(rows)}


def compute(events: Iterable[Mapping[str, Any]], *,
            window: Optional[Tuple[Any, Any]] = None,
            completeness: Optional[float] = None) -> Dict[str, Any]:
    """Envelope for the given decision rows. ``window`` is ``(start, end)`` (half-open, UTC);
    ``completeness`` is INT-2 from the process counters, when known."""
    start = end = None
    if window is not None:
        start, end = (_coerce(w) for w in window)
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for row in events:
        if row.get("action") not in _DECISION:  # audit control rows are not decisions
            continue
        t = _when(row)
        if start is not None and t < start:
            continue
        if end is not None and t >= end:
            continue
        grouped.setdefault(str(row["owner"]), []).append(row)

    if completeness is None:
        integrity = {"status": "degraded", "completeness": None,
                     "reason": "completeness unknown (process counters not supplied)"}
    elif completeness < COMPLETENESS_FLOOR:
        integrity = {"status": "degraded", "completeness": completeness,
                     "reason": f"completeness {completeness:.4f} < {COMPLETENESS_FLOOR}"}
    else:
        integrity = {"status": "ok", "completeness": completeness, "reason": ""}

    return {
        "schema": SCHEMA,
        "window": {"start": start.isoformat() if start else None,
                   "end": end.isoformat() if end else None},
        "buckets": "none",
        "integrity": integrity,
        "owners": {owner: _owner_metrics(rows) for owner, rows in sorted(grouped.items())},
    }


def _coerce(value: Any) -> datetime.datetime:
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value
