"""Protocol manifest validation and pass eligibility.

A run may pass only if every decision is decided, every required field is present,
the fixture hash matches the generator, and the runtime metadata is complete.
Incomplete manifests and pending decisions can be validated but never pass.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .generator import fixture_sha256

REQUIRED_TOP_LEVEL = (
    "protocol_version",
    "issue",
    "status",
    "candidates",
    "fixture",
    "concurrency",
    "repeats_per_cell",
    "warmups_per_run",
    "percentile",
    "decisions",
    "budgets",
    "cases",
    "fault_counts",
    "metadata_required",
)
REQUIRED_FIXTURE = ("seed", "writes", "byte_lanes", "owner", "scope", "fixture_sha256")
REQUIRED_DECISIONS = (
    "input_limits_and_retry_equality",
    "transaction_model",
    "receipt_and_retry_key_format",
    "retention",
    "authority_and_disclosure",
    "measurement_artifact_location",
    "deadlines",
)
REQUIRED_RUNTIME_METADATA = (
    "host",
    "database",
    "durability",
    "inference",
    "revision",
    "fixture_sha256",
)


def load_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_errors(manifest: dict[str, Any]) -> list[str]:
    errors = [f"missing top-level key: {k}" for k in REQUIRED_TOP_LEVEL if k not in manifest]
    if errors:
        return errors
    fixture = manifest["fixture"]
    errors += [f"missing fixture key: {k}" for k in REQUIRED_FIXTURE if k not in fixture]
    decisions = manifest["decisions"]
    errors += [f"missing decision: {d}" for d in REQUIRED_DECISIONS if d not in decisions]
    if "fixture_sha256" in fixture:
        expected = fixture_sha256(fixture["seed"], fixture["writes"])
        if fixture["fixture_sha256"] != expected:
            errors.append("fixture_sha256 does not match the generator for seed and writes")
    return errors


def pending_decisions(manifest: dict[str, Any]) -> list[str]:
    return [
        name
        for name, entry in manifest.get("decisions", {}).items()
        if entry.get("status") != "decided"
    ]


def pass_eligibility(manifest: dict[str, Any], runtime: dict[str, Any]) -> tuple[bool, list[str]]:
    """Return (eligible, reasons). Reasons are empty only when eligible."""
    reasons = manifest_errors(manifest)
    reasons += [f"decision pending: {d}" for d in pending_decisions(manifest)]
    reasons += [
        f"runtime metadata missing: {k}" for k in REQUIRED_RUNTIME_METADATA if not runtime.get(k)
    ]
    if runtime.get("fixture_sha256") and "fixture" in manifest:
        if runtime["fixture_sha256"] != manifest["fixture"].get("fixture_sha256"):
            reasons.append("runtime fixture hash differs from the manifest")
    return (not reasons, reasons)
