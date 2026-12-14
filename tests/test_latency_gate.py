"""Latency gates are only meaningful on a quiet host (no database).

2026-12-13: tests/integration/test_quantity_span.py::test_aggregate_p95_over_a_seeded_10k_turn_owner
(spec §3.4: aggregate p95 <= 40 ms at 10k turns) passes at 23-28 ms on an idle machine and fails
at 85-98 ms (3 of 3 runs) when 16 busy loops share the CPUs, and a calibration scan on the same
server slows 2-3x in step. The gate cannot tell a slower statement from a busier host. It now
measures host CPU busy time right after the loop (the test's own work is finished by then): over
the threshold, a miss is inconclusive (skip with the number), under it, a miss is a failure.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parent / "integration" / "latency_gate.py"


def _mod():
    spec = importlib.util.spec_from_file_location("latency_gate_under_test", PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


A = "cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 1 1 1 1 0 0 0 0 0\n"


def test_busy_fraction_from_two_proc_stat_samples():
    m = _mod()
    # 200 ticks passed: 100 idle+iowait, 100 busy (user 60 + system 40)
    b = "cpu  160 0 90 880 70 0 0 0 0 0\ncpu0 9 9 9 9 9 0 0 0 0 0\n"
    assert m.busy_fraction(A, b) == 0.5


def test_busy_fraction_idle_and_degenerate():
    m = _mod()
    assert m.busy_fraction(A, A) is None
    idle = "cpu  100 0 50 1000 150 0 0 0 0 0\n"
    assert m.busy_fraction(A, idle) == 0.0


def test_verdict_pass_when_under_limit_regardless_of_load():
    m = _mod()
    assert m.verdict(27.0, 40.0, busy=0.9) == "pass"
    assert m.verdict(27.0, 40.0, busy=None) == "pass"


def test_verdict_over_limit_on_quiet_host_fails():
    m = _mod()
    assert m.verdict(85.0, 40.0, busy=0.05) == "fail"


def test_verdict_over_limit_on_busy_host_is_inconclusive():
    m = _mod()
    assert m.verdict(85.0, 40.0, busy=0.9) == "inconclusive"


def test_verdict_over_limit_with_unknown_load_fails():
    m = _mod()  # no /proc/stat (not Linux): keep the gate strict
    assert m.verdict(85.0, 40.0, busy=None) == "fail"


def test_busy_threshold_is_half_the_cpu():
    assert _mod().BUSY_THRESHOLD == 0.5
