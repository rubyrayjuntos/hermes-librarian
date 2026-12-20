"""Pure validation and reporting contracts for planner benchmarks."""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any

PROFILES = {"retrieval", "rapid", "full"}
CHECKPOINT_POLICIES = {"fresh", "compatible_reuse", "auto"}
RAPID_SIZES = {1, 10, 30}
ARM_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
NOT_MEASURED = "not_measured"


def validate_execution_manifest(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("execution_manifest must be an object")
    manifest = deepcopy(value)
    manifest.pop("configuration_sha256", None)
    required_strings = ("baseline_revision", "candidate_revision", "answer_model", "judge_model")
    for key in required_strings:
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f"{key} must be a non-empty string")
    profile = manifest.get("profile")
    if profile not in PROFILES:
        raise ValueError("profile must be retrieval, rapid, or full")
    qids = manifest.get("question_ids")
    if not isinstance(qids, list) or not qids:
        raise ValueError("question_ids must be a non-empty explicit list")
    if any(not isinstance(qid, str) or not qid.strip() for qid in qids):
        raise ValueError("question_ids must contain non-empty strings")
    if len(qids) != len(set(qids)):
        raise ValueError("question_ids must be unique")
    if len(qids) > 500:
        raise ValueError("question_ids cannot exceed the 500-question frozen corpus")
    if profile == "full" and len(qids) != 500:
        raise ValueError("full profile requires all 500 frozen question_ids")
    if profile == "rapid" and len(qids) not in RAPID_SIZES:
        raise ValueError("rapid profile requires exactly 1, 10, or 30 question_ids")
    arms = manifest.get("retrieval_arms")
    if not isinstance(arms, list) or not arms:
        raise ValueError("retrieval_arms must be a non-empty explicit list")
    if any(not isinstance(arm, str) or not ARM_RE.fullmatch(arm) for arm in arms):
        raise ValueError("retrieval_arms contains an invalid arm name")
    if len(arms) != len(set(arms)):
        raise ValueError("retrieval_arms must be unique")
    if manifest.get("checkpoint_policy") not in CHECKPOINT_POLICIES:
        raise ValueError("checkpoint_policy must be fresh, compatible_reuse, or auto")
    spend = manifest.get("max_spend_usd")
    if isinstance(spend, bool) or not isinstance(spend, (int, float)) or spend < 0:
        raise ValueError("max_spend_usd must be a non-negative number")
    timeout = manifest.get("timeout_seconds")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 30 <= timeout <= 86_400:
        raise ValueError("timeout_seconds must be an integer from 30 to 86400")
    if profile == "retrieval" and spend != 0:
        raise ValueError("retrieval profile must set max_spend_usd to 0")
    if profile in {"rapid", "full"} and spend <= 0:
        raise ValueError("rapid and full profiles require a positive max_spend_usd")
    if profile in {"rapid", "full"} and manifest["answer_model"] == manifest["judge_model"]:
        raise ValueError("answer_model and judge_model must be independent")
    if profile == "full" and manifest.get("release_gate_authorized") is not True:
        raise ValueError("full profile requires release_gate_authorized=true")
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest["configuration_sha256"] = hashlib.sha256(canonical).hexdigest()
    return manifest


def select_questions(dataset: Any, question_ids: list[str]) -> list[dict[str, Any]]:
    if not isinstance(dataset, list):
        raise ValueError("dataset must be a list")
    by_id: dict[str, dict[str, Any]] = {}
    for row in dataset:
        if not isinstance(row, dict):
            raise ValueError("dataset rows must be objects")
        qid = row.get("question_id")
        if not isinstance(qid, str) or not qid:
            raise ValueError("dataset row has an invalid question_id")
        if qid in by_id:
            raise ValueError(f"dataset contains duplicate question_id {qid!r}")
        by_id[qid] = row
    missing = [qid for qid in question_ids if qid not in by_id]
    if missing:
        raise ValueError(f"question_ids not found in frozen dataset: {', '.join(missing)}")
    return [by_id[qid] for qid in question_ids]


def result_skeleton(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "run_id": None,
        "status": "not_run",
        "evidence_class": "exploratory",
        "execution_manifest": deepcopy(manifest),
        "revisions": {}, "environment": {}, "dataset": {}, "checkpoint": {},
        "models": {}, "property_test_gate": {}, "ingestion": {}, "inference": {},
        "pgvector": {}, "graph": {}, "retrieval": {}, "answer_evaluation": {},
        "comparison": {}, "resources": {}, "cost": {}, "limitations": [],
        "artifacts": [], "cleanup": {},
    }


def validate_result_contract(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError("benchmark result must be an object")
    expected = result_skeleton({})
    missing = [key for key in expected if key not in result]
    if missing:
        raise ValueError(f"benchmark result is missing sections: {', '.join(missing)}")
    if result["schema_version"] != "1.0" or result["evidence_class"] != "exploratory":
        raise ValueError("unsupported schema_version or evidence_class")
    if not isinstance(result["limitations"], list) or not isinstance(result["artifacts"], list):
        raise ValueError("limitations and artifacts must be lists")
    evaluation = result["answer_evaluation"]
    if evaluation:
        counts = [evaluation.get(k) for k in ("correct", "incorrect", "failed", "unjudged", "total")]
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in counts):
            raise ValueError("answer evaluation counts must be non-negative integers")
        if sum(counts[:4]) != counts[4]:
            raise ValueError("answer evaluation counts do not reconcile with total")
    return result
