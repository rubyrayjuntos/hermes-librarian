"""VRAM measurement helper: a prefetch measurement must start from an empty artifact dir.

The exit runner resumes: if the phase trace already holds all 500 questions it runs
nothing and never loads the embedder. Reusing one artifact dir made three of four
VRAM runs measure an idle GPU (Sprint 4c, 2026-12-13).
"""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts/measure_prefetch_vram.py"


def _load():
    spec = importlib.util.spec_from_file_location("measure_prefetch_vram", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_fresh_artifact_dir_is_accepted(tmp_path):
    m = _load()
    m.require_fresh_artifact_dir(tmp_path / "new")
    empty = tmp_path / "empty"
    empty.mkdir()
    m.require_fresh_artifact_dir(empty)


def test_an_artifact_dir_that_already_holds_a_phase_trace_is_refused(tmp_path):
    m = _load()
    traces = tmp_path / "lme_traces"
    traces.mkdir()
    (traces / "quantity_off_pre.jsonl").write_text('{"question_id": "x"}\n')
    with pytest.raises(SystemExit):
        m.require_fresh_artifact_dir(tmp_path)


def test_peak_uses_only_the_measured_pid():
    m = _load()
    rows = ["111, python3, 1100", "222, other, 3000", "111, python3, 1090", "111, [No data], 1104"]
    assert m.peak_for_pid(rows, 111) == 1104
    assert m.peak_for_pid([], 111) == 0
