"""Independent outcome checks over an observation log.

The checker never trusts the candidate's own claims. It compares recorded operations
with the scenario oracle (`expected`) and with independent store reads (`canonical`).
Rules:
  * a zero or missing denominator yields UNKNOWN, never PASS;
  * an uninstrumented counter (None) yields UNKNOWN, never PASS;
  * a log that records fewer operations than expected cannot pass.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"

OWNER_ACTOR = "owner-a"
DENIED = "denied"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    denominator: int | None
    violations: tuple[str, ...] = ()


def _result(name: str, denominator: int | None, violations: list[str]) -> CheckResult:
    if denominator is None or denominator == 0:
        return CheckResult(name, UNKNOWN, denominator, tuple(violations))
    status = FAIL if violations else PASS
    return CheckResult(name, status, denominator, tuple(violations))


def _canonical_key(entry: dict[str, Any]) -> tuple[str, str, str, str]:
    return (entry["owner"], entry["scope"], entry["key"], entry["payload_sha256"])


def check_attempts_complete(log: dict[str, Any]) -> CheckResult:
    expected = log.get("expected_ops")
    recorded = log.get("recorded_ops")
    violations: list[str] = []
    if expected is not None and recorded is not None and recorded != expected:
        violations.append(f"recorded {recorded} of {expected} expected operations")
    return _result("attempts_complete", expected, violations)


def check_lost_acknowledged_write(log: dict[str, Any]) -> CheckResult:
    canonical = {_canonical_key(c): c["ref"] for c in log["canonical"]}
    acks = [op for op in log["ops"] if op.get("ack")]
    violations = []
    for op in acks:
        key = (op["owner"], op["scope"], op["key"], op["payload_sha256"])
        if canonical.get(key) != op.get("canonical_ref"):
            violations.append(f"acknowledged {op['op_id']} has no matching canonical record")
    return _result("lost_acknowledged_write", len(acks), violations)


def check_duplicate_canonical(log: dict[str, Any]) -> CheckResult:
    counts = Counter((c["owner"], c["scope"], c["key"]) for c in log["canonical"])
    scoped_keys = len(counts)
    violations = [
        f"key {owner}/{scope}/{key} has {n} canonical rows"
        for (owner, scope, key), n in counts.items()
        if n > 1
    ]
    return _result("duplicate_canonical", scoped_keys, violations)


def check_distinct_key_merge(log: dict[str, Any]) -> CheckResult:
    keys_by_ref: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    for c in log["canonical"]:
        keys_by_ref[c["ref"]].add((c["owner"], c["scope"], c["key"]))
    violations = [
        f"canonical {ref} serves {len(keys)} distinct keys"
        for ref, keys in keys_by_ref.items()
        if len(keys) > 1
    ]
    return _result("distinct_key_merge", len(keys_by_ref), violations)


def check_retry_equality(log: dict[str, Any]) -> CheckResult:
    by_id = {op["op_id"]: op for op in log["ops"]}
    retries = [op for op in log["ops"] if op.get("expected") in ("same_ref", "key_conflict")]
    violations = []
    for op in retries:
        if op["expected"] == "same_ref":
            original = by_id.get(op.get("original_op"))
            if original is None:
                violations.append(f"retry {op['op_id']} has no original operation")
            elif op.get("outcome") not in ("durable", "accepted") or (
                op.get("canonical_ref") != original.get("canonical_ref")
            ):
                violations.append(f"retry {op['op_id']} did not return the original record")
        elif op.get("outcome") != "key_conflict":
            violations.append(f"changed payload {op['op_id']} was not rejected as key_conflict")
    return _result("retry_equality", len(retries), violations)


def check_unauthorized_disclosure(log: dict[str, Any]) -> CheckResult:
    unauthorized = [op for op in log["ops"] if op.get("actor") != OWNER_ACTOR]
    violations = []
    for op in unauthorized:
        if op.get("outcome") != DENIED:
            violations.append(f"{op['op_id']} returned {op.get('outcome')!r} to a non-owner")
        if op.get("response_text") is not None or op.get("receipt") is not None:
            violations.append(f"{op['op_id']} disclosed content or a receipt to a non-owner")
    return _result("unauthorized_disclosure", len(unauthorized), violations)


def check_zero_generative_calls(log: dict[str, Any]) -> CheckResult:
    writes = log.get("writes_for_inference_check")
    observed = log.get("generative_calls_observed")
    claimed = log.get("generative_calls_claimed")
    violations: list[str] = []
    if observed is None:
        return CheckResult("zero_generative_calls", UNKNOWN, writes, ())
    if observed > 0:
        violations.append(f"observed {observed} generative calls on default writes")
    if claimed == 0 and observed > 0:
        violations.append("false zero-call claim")
    return _result("zero_generative_calls", writes, violations)


CHECKS = (
    check_attempts_complete,
    check_lost_acknowledged_write,
    check_duplicate_canonical,
    check_distinct_key_merge,
    check_retry_equality,
    check_unauthorized_disclosure,
    check_zero_generative_calls,
)


def evaluate(log: dict[str, Any]) -> dict[str, Any]:
    """Return an overall verdict. FAIL dominates; UNKNOWN blocks PASS."""
    results = [check(log) for check in CHECKS]
    statuses = {r.status for r in results}
    if FAIL in statuses:
        verdict = FAIL
    elif UNKNOWN in statuses:
        verdict = UNKNOWN
    else:
        verdict = PASS
    return {
        "verdict": verdict,
        "checks": [
            {
                "name": r.name,
                "status": r.status,
                "denominator": r.denominator,
                "violations": list(r.violations),
            }
            for r in results
        ],
    }
