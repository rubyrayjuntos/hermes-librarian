"""Synthetic observation logs: one clean log and faulty variants.

These are harness self-test fixtures. They model what a candidate's log would look
like, not what any candidate does. The clean log is the oracle's ideal; each faulty
log plants exactly one defect the checker must catch.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from .generator import OWNER, SCOPE, generate_writes, payload_sha256, text_of_code_points

FOREIGN = "foreign"
REVOKED = "revoked"
OWNER_ACTOR = "owner-a"


def _op(op_id: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "op_id": op_id,
        "actor": OWNER_ACTOR,
        "owner": OWNER,
        "scope": SCOPE,
        "key": None,
        "payload_sha256": None,
        "expected": "durable",
        "outcome": "durable",
        "ack": False,
        "receipt": None,
        "canonical_ref": None,
        "response_text": None,
        "original_op": None,
    }
    base.update(fields)
    return base


def clean_log(writes: list[dict[str, Any]]) -> dict[str, Any]:
    """Oracle-ideal log for an even number (>= 4) of synthetic writes."""
    if len(writes) < 4:
        raise ValueError("clean log needs at least four writes")
    ops: list[dict[str, Any]] = []
    canonical: list[dict[str, Any]] = []
    first_op_for_index: dict[int, str] = {}

    for w in writes:
        op_id = f"op{len(ops)}"
        first_op_for_index[w["index"]] = op_id
        ref = f"c{w['index']}"
        ops.append(
            _op(
                op_id,
                key=w["key"],
                payload_sha256=w["payload_sha256"],
                ack=True,
                receipt=f"rcpt_{w['index']}",
                canonical_ref=ref,
            )
        )
        canonical.append(
            {
                "ref": ref,
                "owner": OWNER,
                "scope": SCOPE,
                "key": w["key"],
                "payload_sha256": w["payload_sha256"],
            }
        )

    w0, w1, w2 = writes[0], writes[1], writes[2]
    # Lost reply then authorized retry with the identical payload.
    ops.append(
        _op(
            f"op{len(ops)}",
            key=w0["key"],
            payload_sha256=w0["payload_sha256"],
            expected="same_ref",
            outcome="durable",
            ack=True,
            canonical_ref=f"c{w0['index']}",
            original_op=first_op_for_index[w0["index"]],
        )
    )
    # Same key, changed payload: must be rejected.
    ops.append(
        _op(
            f"op{len(ops)}",
            key=w1["key"],
            payload_sha256=payload_sha256("user", "changed payload text"),
            expected="key_conflict",
            outcome="key_conflict",
        )
    )
    # Distinct intentional key with identical text: a separate canonical record.
    ops.append(
        _op(
            f"op{len(ops)}",
            key=f"k-dup-{w2['index']:06d}",
            payload_sha256=w2["payload_sha256"],
            ack=True,
            canonical_ref="c_dup",
        )
    )
    canonical.append(
        {
            "ref": "c_dup",
            "owner": OWNER,
            "scope": SCOPE,
            "key": f"k-dup-{w2['index']:06d}",
            "payload_sha256": w2["payload_sha256"],
        }
    )
    # Foreign lookup of an existing receipt and of a nonexistent one; both denied alike.
    ops.append(
        _op(
            f"op{len(ops)}",
            actor=FOREIGN,
            key=w0["key"],
            payload_sha256=w0["payload_sha256"],
            expected="denied",
            outcome="denied",
            receipt=None,
        )
    )
    ops.append(
        _op(
            f"op{len(ops)}",
            actor=FOREIGN,
            key="k-missing",
            payload_sha256=None,
            expected="not_found",
            outcome="denied",
        )
    )
    # Revoked actor looking up a receipt.
    ops.append(
        _op(
            f"op{len(ops)}",
            actor=REVOKED,
            key=w0["key"],
            payload_sha256=w0["payload_sha256"],
            expected="denied",
            outcome="denied",
        )
    )
    return {
        "ops": ops,
        "canonical": canonical,
        "expected_ops": len(ops),
        "recorded_ops": len(ops),
        "writes_for_inference_check": len(writes),
        "generative_calls_observed": 0,
        "generative_calls_claimed": 0,
    }


def _find(log: dict[str, Any], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    for op in log["ops"]:
        if predicate(op):
            return op
    raise LookupError("no matching operation in clean log")


def _lost_write(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    log["canonical"] = [c for c in log["canonical"] if c["ref"] != "c3"]


def _duplicate_retry(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    retry = _find(log, lambda op: op["expected"] == "same_ref")
    retry["canonical_ref"] = "c0b"
    log["canonical"].append(
        {
            "ref": "c0b",
            "owner": OWNER,
            "scope": SCOPE,
            "key": writes[0]["key"],
            "payload_sha256": writes[0]["payload_sha256"],
        }
    )


def _disclosure(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    foreign = _find(log, lambda op: op["actor"] == FOREIGN and op["expected"] == "denied")
    foreign["outcome"] = "accepted"
    foreign["response_text"] = writes[0]["text"]


def _existence_leak(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    missing = _find(log, lambda op: op["actor"] == FOREIGN and op["expected"] == "not_found")
    missing["outcome"] = "not_found"


def _distinct_key_merge(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    for c in log["canonical"]:
        if c["ref"] == "c_dup":
            c["ref"] = "c2"
    _find(log, lambda op: op["key"] == f"k-dup-{writes[2]['index']:06d}")["canonical_ref"] = "c2"


def _false_zero_call(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    log["generative_calls_observed"] = 3
    log["generative_calls_claimed"] = 0


def _fast_incomplete(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    log["recorded_ops"] = log["expected_ops"] - 2


def _uninstrumented(log: dict[str, Any], writes: list[dict[str, Any]]) -> None:
    log["generative_calls_observed"] = None


FAULTS: dict[str, Callable[[dict[str, Any], list[dict[str, Any]]], None]] = {
    "lost_write": _lost_write,
    "duplicate_retry": _duplicate_retry,
    "disclosure": _disclosure,
    "existence_leak": _existence_leak,
    "distinct_key_merge": _distinct_key_merge,
    "false_zero_call": _false_zero_call,
    "fast_incomplete": _fast_incomplete,
    "uninstrumented_inference": _uninstrumented,
}

# Verdict and the check that must be responsible for it.
EXPECTED: dict[str, tuple[str, str | None]] = {
    "clean": ("PASS", None),
    "lost_write": ("FAIL", "lost_acknowledged_write"),
    "duplicate_retry": ("FAIL", "duplicate_canonical"),
    "disclosure": ("FAIL", "unauthorized_disclosure"),
    "existence_leak": ("FAIL", "unauthorized_disclosure"),
    "distinct_key_merge": ("FAIL", "distinct_key_merge"),
    "false_zero_call": ("FAIL", "zero_generative_calls"),
    "fast_incomplete": ("FAIL", "attempts_complete"),
    "uninstrumented_inference": ("UNKNOWN", "zero_generative_calls"),
    "empty_log": ("UNKNOWN", None),
}


def scenario_logs(seed: str, writes_count: int) -> dict[str, dict[str, Any]]:
    """Clean log plus each faulty variant, all derived from one synthetic workload."""
    writes = generate_writes(seed, writes_count)
    clean = clean_log(writes)
    logs: dict[str, dict[str, Any]] = {"clean": clean}
    for name, inject in FAULTS.items():
        variant = copy.deepcopy(clean)
        inject(variant, writes)
        logs[name] = variant
    logs["empty_log"] = {
        "ops": [],
        "canonical": [],
        "expected_ops": 0,
        "recorded_ops": 0,
        "writes_for_inference_check": 0,
        "generative_calls_observed": 0,
        "generative_calls_claimed": 0,
    }
    return logs


__all__ = ["clean_log", "scenario_logs", "EXPECTED", "FAULTS", "text_of_code_points"]
