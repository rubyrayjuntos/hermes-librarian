"""HM-00E.1a offline harness tests (#235). Pure: no database, network or model.

Deterministic witnesses for generator lanes, input limits, checker verdicts and each
pilot tolerance at its exact boundary and one unit beyond.
"""

from __future__ import annotations

import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "evals" / "custody" / "harness"
MANIFEST = Path(__file__).resolve().parents[2] / "docs" / "evals" / "custody" / "manifest.v0.1.json"
sys.path.insert(0, str(HARNESS))

from custody_harness import budget  # noqa: E402
from custody_harness.checker import FAIL, PASS, UNKNOWN, evaluate  # noqa: E402
from custody_harness.fixtures import EXPECTED, scenario_logs  # noqa: E402
from custody_harness.generator import (  # noqa: E402
    BYTE_LANES,
    SUPPORTED_MAX_CODE_POINTS,
    build_text,
    fixture_sha256,
    generate_writes,
    text_of_code_points,
    within_supported_input,
)
from custody_harness.manifest import (  # noqa: E402
    load_manifest,
    manifest_errors,
    pass_eligibility,
    pending_decisions,
)

SEED = "hm00e1a-v0.1"
D = Decimal


# -- Generator: exact byte lanes, balance, determinism ---------------------------------


def test_generator_lanes_are_exact_and_split_evenly():
    writes = generate_writes(SEED, 1000)
    assert len(writes) == 1000
    assert sum(w["lane_bytes"] == 256 for w in writes) == 500
    assert sum(w["lane_bytes"] == 2048 for w in writes) == 500
    for w in writes:
        assert len(w["text"].encode("utf-8")) == w["lane_bytes"]


def test_generator_roles_balanced_within_each_lane():
    writes = generate_writes(SEED, 1000)
    for lane in BYTE_LANES:
        roles = [w["role"] for w in writes if w["lane_bytes"] == lane]
        assert roles.count("user") == roles.count("assistant") == 250


def test_generator_keys_and_texts_are_unique():
    writes = generate_writes(SEED, 200)
    assert len({w["key"] for w in writes}) == 200
    assert len({w["text"] for w in writes}) == 200


def test_generator_is_deterministic_and_fixture_hash_is_stable():
    assert generate_writes(SEED, 20) == generate_writes(SEED, 20)
    assert fixture_sha256(SEED, 1000) == fixture_sha256(SEED, 1000)
    assert fixture_sha256(SEED, 1000) != fixture_sha256("other-seed", 1000)


@pytest.mark.parametrize("writes", [0, -2, 3, 999])
def test_generator_rejects_counts_that_cannot_split_evenly(writes):
    with pytest.raises(ValueError):
        generate_writes(SEED, writes)


@pytest.mark.parametrize("lane", [255, 257, 2049])
def test_build_text_rejects_lengths_outside_declared_lanes(lane):
    with pytest.raises(ValueError):
        build_text(SEED, 0, lane)


# -- Input limit boundary: 7,999 / 8,000 accepted, 8,001 declined --------------------------


@pytest.mark.parametrize(
    "count, accepted",
    [
        (1, True),
        (7999, True),
        (SUPPORTED_MAX_CODE_POINTS, True),
        (SUPPORTED_MAX_CODE_POINTS + 1, False),
    ],
)
def test_supported_input_boundary_counts_code_points_not_bytes(count, accepted):
    text = text_of_code_points(count)  # multibyte: 2 bytes per code point
    assert within_supported_input(text) is accepted


def test_empty_input_is_not_supported():
    assert within_supported_input("") is False


# -- Manifest: pinned, complete, and unable to pass while decisions are pending -----------


def test_manifest_is_complete_and_pinned_to_the_generator():
    manifest = load_manifest(MANIFEST)
    assert manifest_errors(manifest) == []


def test_manifest_cannot_pass_while_decisions_are_pending():
    manifest = load_manifest(MANIFEST)
    pending = pending_decisions(manifest)
    assert "transaction_model" in pending and "retention" in pending
    eligible, reasons = pass_eligibility(
        manifest,
        {
            "host": "h",
            "database": "d",
            "durability": "x",
            "inference": "none",
            "revision": "r",
            "fixture_sha256": manifest["fixture"]["fixture_sha256"],
        },
    )
    assert eligible is False
    assert any(r.startswith("decision pending: transaction_model") for r in reasons)


def test_all_decided_with_complete_metadata_is_eligible():
    manifest = copy.deepcopy(load_manifest(MANIFEST))
    for entry in manifest["decisions"].values():
        entry["status"] = "decided"
    runtime = {
        "host": "h",
        "database": "d",
        "durability": "x",
        "inference": "none",
        "revision": "r",
        "fixture_sha256": manifest["fixture"]["fixture_sha256"],
    }
    assert pass_eligibility(manifest, runtime) == (True, [])


@pytest.mark.parametrize("missing", ["host", "durability", "fixture_sha256"])
def test_missing_runtime_metadata_blocks_pass(missing):
    manifest = copy.deepcopy(load_manifest(MANIFEST))
    for entry in manifest["decisions"].values():
        entry["status"] = "decided"
    runtime = {
        "host": "h",
        "database": "d",
        "durability": "x",
        "inference": "none",
        "revision": "r",
        "fixture_sha256": manifest["fixture"]["fixture_sha256"],
    }
    runtime.pop(missing)
    eligible, reasons = pass_eligibility(manifest, runtime)
    assert eligible is False and any(missing in r for r in reasons)


def test_incomplete_manifest_is_rejected():
    manifest = copy.deepcopy(load_manifest(MANIFEST))
    del manifest["budgets"]
    assert any("budgets" in e for e in manifest_errors(manifest))


def test_fixture_pin_mismatch_is_detected():
    manifest = copy.deepcopy(load_manifest(MANIFEST))
    manifest["fixture"]["seed"] = "tampered"
    assert any("fixture_sha256" in e for e in manifest_errors(manifest))


def test_manifest_reports_proposed_budgets_as_unapproved():
    manifest = load_manifest(MANIFEST)
    assert manifest["budgets"]["status"] == "proposed, not approved"


# -- Checker: clean log passes; each planted fault is caught by its own check -----------


@pytest.fixture(scope="module")
def logs():
    return scenario_logs("hm00e1a-test", 8)


def test_clean_log_passes_every_check(logs):
    result = evaluate(logs["clean"])
    assert result["verdict"] == PASS
    assert all(c["denominator"] for c in result["checks"])


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_each_scenario_gets_its_expected_verdict(logs, name):
    expected_verdict, responsible = EXPECTED[name]
    result = evaluate(logs[name])
    assert result["verdict"] == expected_verdict
    if responsible:
        failing = {c["name"] for c in result["checks"] if c["status"] != PASS}
        assert responsible in failing


def test_empty_log_is_unknown_never_pass(logs):
    assert evaluate(logs["empty_log"])["verdict"] == UNKNOWN


def test_zero_denominator_check_is_unknown_not_pass(logs):
    log = copy.deepcopy(logs["clean"])
    log["ops"] = [op for op in log["ops"] if op["actor"] == "owner-a"]
    log["recorded_ops"] = log["expected_ops"] = len(log["ops"])
    by_name = {c["name"]: c for c in evaluate(log)["checks"]}
    assert by_name["unauthorized_disclosure"]["status"] == UNKNOWN


# -- Budget boundaries: exactly at the limit passes, one unit beyond fails --------------


@pytest.mark.parametrize(
    "conc, at, beyond",
    [
        (1, D("5.000"), D("5.001")),
        (8, D("10.000"), D("10.001")),
    ],
)
def test_p95_added_latency_boundary(conc, at, beyond):
    assert budget.p95_added_latency(conc, at) == PASS
    assert budget.p95_added_latency(conc, beyond) == FAIL


def test_p95_rejects_undeclared_concurrency():
    with pytest.raises(ValueError):
        budget.p95_added_latency(4, D("1"))


def test_throughput_boundary_is_ninety_percent_of_control():
    assert budget.throughput_ratio(D("900"), D("1000")) == PASS
    assert budget.throughput_ratio(D("899.9"), D("1000")) == FAIL


def test_throughput_with_zero_control_is_unknown():
    assert budget.throughput_ratio(D("10"), D("0")) == UNKNOWN


def test_cpu_overhead_boundary():
    assert budget.cpu_overhead(D("0.100")) == PASS
    assert budget.cpu_overhead(D("0.101")) == FAIL


def test_retained_bytes_boundary_per_record():
    assert budget.retained_bytes_per_record(1024 * 100_000, 100_000) == PASS
    assert budget.retained_bytes_per_record(1024 * 100_000 + 1, 100_000) == FAIL


def test_retained_bytes_unknown_without_records():
    assert budget.retained_bytes_per_record(1024, 0) == UNKNOWN


def test_generative_requests_boundary_is_zero():
    assert budget.generative_requests_per_1000(0) == PASS
    assert budget.generative_requests_per_1000(1) == FAIL
    assert budget.generative_requests_per_1000(None) == UNKNOWN


# -- Percentiles and paired statistics ----------------------------------------------------


def test_nearest_rank_percentiles_on_known_values():
    values = [D(i) for i in range(1, 21)]  # 1..20
    assert budget.nearest_rank(values, 95) == D(19)
    assert budget.nearest_rank(values, 50) == D(10)
    assert budget.nearest_rank(values, 100) == D(20)
    assert budget.nearest_rank([], 95) is None


def test_nearest_rank_rejects_out_of_range_percentile():
    with pytest.raises(ValueError):
        budget.nearest_rank([D(1)], 0)


def test_median_odd_and_even():
    assert budget.median([D(3), D(1), D(2)]) == D(2)
    assert budget.median([D(4), D(1), D(2), D(3)]) == D("2.5")
    assert budget.median([]) is None


def test_manifest_budget_values_match_the_harness_constants():
    manifest = load_manifest(MANIFEST)
    assert manifest["budgets"]["p95_added_ack_latency_ms"] == {"1": "5", "8": "10"}
    assert budget.P95_ADDED_LIMIT_MS == {1: D("5"), 8: D("10")}
    assert manifest["budgets"]["retained_bytes_per_record_max"] == 1024
    assert budget.RETAINED_BYTES_PER_RECORD_MAX == D("1024")


def test_manifest_sample_output_is_current(logs):
    sample = Path(__file__).resolve().parents[2] / "docs" / "evals" / "custody" / "samples"
    report = json.loads((sample / "harness-selftest.json").read_text(encoding="utf-8"))
    assert report["all_caught"] is True
    assert set(report["scenarios"]) == set(EXPECTED)
