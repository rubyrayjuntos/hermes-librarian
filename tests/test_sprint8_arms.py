"""Sprint 8: the noise-floor repeat arm and the similarity-floor arm (no database)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import eval_sweep_arms as arms  # noqa: E402

FIELDS = ("vector_k", "injection_cap", "retrieval_mode", "tiered_injection", "min_similarity",
          "quantity_aggregate", "lexical_arm", "recency_rrf", "adaptive_k")


def test_noise_repeat_arm_is_the_flag_off_baseline_exactly():
    arm = arms.SWEEP_ARMS["noise_repeat"]
    for field in FIELDS:
        assert getattr(arm, field) == getattr(arms.BASELINE_ARM, field), field
    assert arm.namespace != arms.BASELINE_ARM.namespace
    assert "noise_repeat" in arms.ARM_ORDER


def test_apply_noise_repeat_leaves_the_baseline_config():
    cfg = SimpleNamespace(max_tokens=1200)
    arms.apply_arm(cfg, arms.SWEEP_ARMS["noise_repeat"])
    assert (cfg.vector_k, cfg.min_similarity, cfg.retrieval_mode, cfg.tiered_injection) == (12, 0.58, "vector", True)
    assert cfg.adaptive_k is False and cfg.lexical_arm is False and cfg.quantity_aggregate is False
    assert cfg.max_tokens == 1200


def test_floor_arm_changes_only_min_similarity_and_is_off_by_default():
    arm = arms.SWEEP_ARMS["floor_k12_f45"]
    assert arm.min_similarity == 0.45 and arm.vector_k == 12
    for field in FIELDS:
        if field != "min_similarity":
            assert getattr(arm, field) == getattr(arms.BASELINE_ARM, field), field
    from hermes_librarian.config import HermesLibrarianConfig
    assert HermesLibrarianConfig().min_similarity == 0.58 and HermesLibrarianConfig().vector_k == 12
