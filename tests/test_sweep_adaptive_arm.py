"""Sprint 7: the adaptive_sessions sweep arm for the judged run (no database)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import eval_sweep_arms as arms  # noqa: E402


@pytest.mark.parametrize("name,rule", [("adaptive_sessions", "sessions"), ("adaptive_gap", "gap")])
def test_adaptive_arms_are_registered_and_change_only_adaptive_settings(name, rule):
    arm = arms.SWEEP_ARMS[name]
    arm = arms.SWEEP_ARMS[name]
    base = arms.BASELINE_ARM
    assert (arm.adaptive_k, arm.adaptive_k_rule) == (True, rule)
    for field in ("vector_k", "injection_cap", "retrieval_mode", "tiered_injection", "min_similarity",
                  "quantity_aggregate", "lexical_arm", "recency_rrf"):
        assert getattr(arm, field) == getattr(base, field), field
    assert name in arms.ARM_ORDER


def test_existing_arms_keep_adaptive_off():
    for name, arm in arms.SWEEP_ARMS.items():
        if name not in ("adaptive_sessions", "adaptive_gap"):
            assert arm.adaptive_k is False, name


def test_apply_arm_sets_the_config():
    cfg = SimpleNamespace(max_tokens=1200)
    arms.apply_arm(cfg, arms.SWEEP_ARMS["adaptive_sessions"])
    assert cfg.adaptive_k is True and cfg.adaptive_k_rule == "sessions"
    gap = SimpleNamespace(max_tokens=1200)
    arms.apply_arm(gap, arms.SWEEP_ARMS["adaptive_gap"])
    assert gap.adaptive_k is True and gap.adaptive_k_rule == "gap" and gap.adaptive_k_max == 48 and cfg.adaptive_k_max == 48
    assert cfg.vector_k == 12 and cfg.min_similarity == 0.58


def test_config_records_carry_the_adaptive_settings():
    arm = arms.SWEEP_ARMS["adaptive_sessions"]
    rec = arm.config_record(full_span_cap=4, pointer_cap=15)
    assert rec["adaptive_k"] is True and rec["adaptive_k_rule"] == "sessions"
    cfg = SimpleNamespace(vector_k=12, max_tokens=1200, retrieval_mode="vector", tiered_injection=True,
                          min_similarity=0.58, full_span_cap=4, pointer_cap=15, adaptive_k=True,
                          adaptive_k_rule="sessions", adaptive_k_max=48)
    live = arms.config_record_from_cfg(cfg)
    assert live["adaptive_k"] is True and live["adaptive_k_rule"] == "sessions"
