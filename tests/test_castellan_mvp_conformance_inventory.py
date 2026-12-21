"""Static contract-plan checks for #322; NOT runtime capability evidence.

The HM-00B fragment and accepted ledger are the source of truth. These checks
detect dropped/duplicated groups when the contract is edited. Runtime bindings
below identify *partial* real-store coverage in this PR, not B passes. All
other groups remain pending until the actual approved public binding and
real comparator are available. Do not fill them with stubs, blanket xfails,
or generated results merely to make a denominator pass.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs/reports/castellan-capability-parity.md"
CONTRACT = ROOT / "docs/specs/fragments/HM-00B.md"
REAL = ROOT / "tests/integration/test_castellan_real_conformance.py"
REAL_TESTS = (
    "test_b42_real_examples_roundtrip_and_reopen",
    "test_b42_real_scope_and_grant_denials",
)

# Existing real-store binding is partial even for these cases: B-01/02 are
# provisional config/open, B-03 is owner/scope only (no session operation),
# B-42 is the historical lexical/receipt lane, not all failure/restart cases.
PARTIAL_BINDINGS = {
    "B-01": (REAL_TESTS[0],),
    "B-02": (REAL_TESTS[0],),
    "B-03": REAL_TESTS,
    "B-42": REAL_TESTS,
}
EXPECTED_B = {f"B-{i:02d}" for i in range(1, 46)}
EXPECTED_M = {f"M-{i:02d}" for i in range(1, 9)}
EXPECTED_CAP = {f"CAP-{i:03d}" for i in range(1, 60)}
EXTERNAL_CAP = {"CAP-051", "CAP-052", "CAP-053", "CAP-054", "CAP-056"}
PENDING_BINDINGS = EXPECTED_B - PARTIAL_BINDINGS.keys()


def _rows(text, pattern):
    """Return row cells, rejecting duplicate identifiers."""
    rows = {}
    for line in text.splitlines():
        if match := re.match(pattern, line):
            identifier = match[1]
            assert identifier not in rows, f"duplicate {identifier}"
            rows[identifier] = [cell.strip() for cell in line.strip("|").split("|")]
    return rows


def _ids(cell, prefix):
    width = 3 if prefix == "CAP" else 2
    return set(re.findall(rf"{prefix}-[0-9]{{{width}}}", cell))


def test_static_n_b_m_contract_accounting():
    ledger = LEDGER.read_text(encoding="utf-8")
    contract = CONTRACT.read_text(encoding="utf-8")
    ledger_caps = _rows(ledger, r"^\| (CAP-\d{3}) ·")
    ledger_b = _rows(ledger, r"^\| (B-\d{2}) \|")
    ledger_m = _rows(ledger, r"^\| (M-\d{2}) ·")
    design_caps = _rows(contract, r"^\| (CAP-\d{3}) ·")
    design_b = _rows(contract, r"^\| (B-\d{2}) \|")
    assert set(ledger_caps) == EXPECTED_CAP
    assert {cap for cap, cells in ledger_caps.items() if "External/mixed" in cells[1]} == EXTERNAL_CAP
    assert set(design_caps) == EXPECTED_CAP - EXTERNAL_CAP
    assert len(design_caps) == 54
    assert set(ledger_b) == set(design_b) == EXPECTED_B
    assert set(ledger_m) == EXPECTED_M

    for cap, cells in design_caps.items():
        expected = _ids(ledger_caps[cap][3], "B")
        assert expected, f"{cap} lacks a ledger case"
        assert _ids(cells[1], "B") == expected
        assert expected <= set(design_b)
    for case, cells in design_b.items():
        assert cells[2].strip(), f"{case} lacks an API allocation"
        assert _ids(cells[3], "CAP") == _ids(ledger_b[case][2], "CAP")
        assert ledger_b[case][4].strip(), f"{case} lacks source evidence"
        assert ledger_b[case][5].strip(), f"{case} lacks behavioral verification"


def test_static_runtime_binding_plan_is_explicit_and_real_tests_exist():
    assert not (PARTIAL_BINDINGS.keys() & PENDING_BINDINGS)
    assert set(PARTIAL_BINDINGS) | PENDING_BINDINGS == EXPECTED_B
    assert len(PARTIAL_BINDINGS) == 4
    assert len(PENDING_BINDINGS) == 41
    # This is existence/accounting only. It does not execute or pass any B case.
    tree = ast.parse(REAL.read_text(encoding="utf-8"))
    definitions = {
        node.name for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("test_")
    }
    assert set(REAL_TESTS) <= definitions
    assert {name for names in PARTIAL_BINDINGS.values() for name in names} == set(REAL_TESTS)
