"""The tracked Sprint 3 sweeps script resolves the repo root itself (Sprint 4c parked fix)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts/run_sweeps_v25.sh"


def test_the_sweeps_script_no_longer_reads_an_unset_repo_root_variable():
    text = SCRIPT.read_text()
    assert 'cd "$REPO_ROOT_FOR_SUMMARY"' not in text
    assert 'REPO_ROOT="$(git -C "$HERE" rev-parse --show-toplevel)"' in text
    assert 'cd "$REPO_ROOT"' in text


def test_the_sweeps_script_refuses_a_database_without_eval_in_its_name():
    assert 'case "$EVAL_DB" in *_eval*)' in SCRIPT.read_text()


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not installed")
def test_the_sweeps_script_parses():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0
