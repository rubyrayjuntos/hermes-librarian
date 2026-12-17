"""Run with Python 3 and jsonschema[format] 4.x. No host or database needed."""
import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

root = Path(__file__).parent
schema = json.loads((root / "exchange.schema.json").read_text(encoding="utf-8"))
cases = json.loads((root / "examples.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(schema)
formats = FormatChecker()


@formats.checks("date-time", raises=ValueError)
def timestamp(value):
    if not isinstance(value, str):
        return True
    return "T" in value and datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None


validator = Draft202012Validator(schema, format_checker=formats)


def valid(case):
    if not validator.is_valid(case):
        return False
    op, q, a = case["operation"], case["request"], case["response"]
    state = a["status"]
    if state == "error":
        return True
    if op == "open":
        return q["version"] == a["version"]
    if op == "status" and state == "ok":
        return q["receipt"] == a["receipt"]
    if op == "get" and state == "ok":
        return q["ref"] == a["item"]["ref"]
    if op == "close" and state == "incomplete":
        pending, failed = set(a["pending"]), set(a["failed"])
        return bool(pending | failed) and pending.isdisjoint(failed)
    if op == "flush":
        b = a["boundary"]
        outstanding = any(b[k] for k in (
            "writes_pending", "outbox_pending", "decisions_pending",
            "writes_failed", "timed_out",
        ))
        # A drained queue alone cannot establish capture.
        settled = not outstanding and b["audit"]["capture"] == "recorded"
        return (state == "settled") == settled
    if op == "recall":
        c, items = a["counts"], a.get("items", [])
        reason = a["truncated_by"]
        if c["requested"] != q["max_items"] or c["delivered"] != len(items):
            return False
        if not c["selected"] >= c["authorized"] >= len(items):
            return False
        if len(items) > q["max_items"] or len({i["ref"] for i in items}) != len(items):
            return False
        if sum(len(i["text"].encode("utf-8")) for i in items) > q["max_bytes"]:
            return False
        if a["truncated"] != (reason != "none"):
            return False
        if state == "empty":
            return c["selected"] == 0 and reason == "none"
        if state == "budget_exhausted":
            return c["authorized"] > 0 and reason == "max_bytes"
        if reason == "none":
            return c["selected"] == len(items)
        if reason == "exposure_policy":
            return c["selected"] > c["authorized"]
        if reason == "max_items":
            return c["authorized"] > len(items) == q["max_items"]
        if reason == "max_bytes":
            return c["authorized"] > len(items)
    return True


for index, case in enumerate(cases):
    if not valid(case):
        raise ValueError(f"invalid positive fixture {index}")

mutations = [
    (1, "request.owner", " "),
    (2, "request.at", "not a timestamp"),
    (2, "response.ref", "too-early"),
    (2, "response.status", "pending"),
    (3, "response.ref", ""),
    (5, "request.owner", "override"),
    (5, "request.max_bytes", 1),
    (5, "response.counts.delivered", 2),
    (5, "response.items", []),
    (6, "response.items", []),
    (10, "response.item", cases[9]["response"]["item"]),
    (12, "response.pending", []),
    (12, "response.failed", ["r1"]),
    (13, "request.owner", "override"),
    (13, "response.receipt", "different"),
    (13, "response.text", "secret"),
    (14, "response.retrieval", "available"),
    (15, "response.receipt", "foreign"),
    (16, "request.timeout_ms", 0),
    (16, "response.boundary.decisions_pending", 1),
    (17, "response.status", "settled"),
    (18, "response.status", "settled"),
    (21, "response.counts.authorized", 3),
    (23, "response.status", "settled"),
]
for index, path, value in mutations:
    invalid = deepcopy(cases[index])
    target = invalid
    *keys, field = path.split(".")
    for key in keys:
        target = target[key]
    target[field] = value
    if valid(invalid):
        raise ValueError(f"unexpectedly accepted {index} {path}")
print(f"{len(cases)} valid exchanges, {len(mutations)} invalid variants rejected")
