"""Sprint 7: the adaptive_sessions sweep arm for the judged run (no database)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import eval_sweep_arms as arms  # noqa: E402


def test_adaptive_sessions_arm_is_registered_and_changes_only_adaptive_settings():
    arm = arms.SWEEP_ARMS["adaptive_sessions"]
    base = arms.BASELINE_ARM
    assert (arm.adaptive_k, arm.adaptive_k_rule) == (True, "sessions")
    for field in ("vector_k", "injection_cap", "retrieval_mode", "tiered_injection", "min_similarity",
                  "quantity_aggregate", "lexical_arm", "recency_rrf"):
        assert getattr(arm, field) == getattr(base, field), field
    assert "adaptive_sessions" in arms.ARM_ORDER


def test_existing_arms_keep_adaptive_off():
    for name, arm in arms.SWEEP_ARMS.items():
        if name != "adaptive_sessions":
            assert arm.adaptive_k is False, name


def test_apply_arm_sets_the_config():
    cfg = SimpleNamespace(max_tokens=1200)
    arms.apply_arm(cfg, arms.SWEEP_ARMS["adaptive_sessions"])
    assert cfg.adaptive_k is True and cfg.adaptive_k_rule == "sessions" and cfg.adaptive_k_max == 48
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
