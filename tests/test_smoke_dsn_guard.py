"""live_dsn target guard for the integration smoke (no database).

Root cause of the test_verify_pipeline failures on 2026-12-13: the smoke fixture took
HYBRID_AGE_DSN whenever it connected, ignoring PG_DSN_HERMES_TEST. A shell that had
sourced an eval env pointed it at the 500-question *_eval database, so the verify CLI ran
there: provider init applied V26-V27 to a 241k-turn database, outlasted its 8 s init
timeout, and verify reported "conversations rows count=0". The smoke now only uses a
HYBRID_AGE_DSN that targets hermes_test, and prefers PG_DSN_HERMES_TEST.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SMOKE = Path(__file__).resolve().parent / "integration" / "test_smoke.py"


def _mod():
    spec = importlib.util.spec_from_file_location("smoke_under_test", SMOKE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


EVAL = "postgres://hermes:x@127.0.0.1:5453/hermes_memory_eval_lme500_v25"
TEST = "postgres://hermes:x@127.0.0.1:5481/hermes_test"
CI = "postgres://hermes:x@localhost:5432/hermes_test"


def test_eval_hybrid_dsn_is_ignored_in_favor_of_pg_dsn_hermes_test():
    assert _mod()._env_test_dsn({"HYBRID_AGE_DSN": EVAL, "PG_DSN_HERMES_TEST": TEST}) == TEST


def test_pg_dsn_hermes_test_wins_over_a_hermes_test_hybrid_dsn():
    assert _mod()._env_test_dsn({"HYBRID_AGE_DSN": CI, "PG_DSN_HERMES_TEST": TEST}) == TEST


def test_ci_hybrid_dsn_on_hermes_test_still_used():
    assert _mod()._env_test_dsn({"HYBRID_AGE_DSN": CI}) == CI


def test_non_test_targets_are_never_returned():
    m = _mod()
    assert m._env_test_dsn({"HYBRID_AGE_DSN": EVAL}) is None
    assert m._env_test_dsn({"PG_DSN_HERMES_TEST": EVAL}) is None
    assert m._env_test_dsn({}) is None
