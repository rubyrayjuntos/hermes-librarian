"""Launch gate 6: workflows that spend model credits stay closed to outsiders and forks.

Static checks on .github/workflows. They read the workflow files only.
"""
from __future__ import annotations

from pathlib import Path

import yaml

_WF = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((_WF / name).read_text())


def _triggers(wf: dict) -> dict:
    # PyYAML reads the bare key ``on`` as boolean True.
    on = wf.get("on", wf.get(True))
    return on if isinstance(on, dict) else {on: None}


def test_no_workflow_uses_pull_request_target():
    for path in sorted(_WF.glob("*.yml")):
        assert "pull_request_target" not in _triggers(_load(path.name)), path.name


def test_triage_bot_needs_a_maintainer_or_the_agent_triage_label():
    cond = " ".join(_load("opencode-triage.yml")["jobs"]["triage"]["if"].split())
    assert "author_association == 'OWNER'" in cond
    assert "author_association == 'MEMBER'" in cond
    assert "author_association == 'COLLABORATOR'" in cond
    assert "github.event.action == 'labeled'" in cond
    assert "github.event.label.name == 'agent-triage'" in cond


def test_autofix_workflow_run_path_requires_same_repository():
    cond = " ".join(_load("pr-review-autofix.yml")["jobs"]["autofix"]["if"].split())
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in cond


def test_autofix_review_and_comment_paths_require_trusted_actor():
    cond = " ".join(_load("pr-review-autofix.yml")["jobs"]["autofix"]["if"].split())
    assert 'contains(fromJSON(\'["OWNER","MEMBER","COLLABORATOR"]\')' in cond
    assert "author_association" in cond


def test_autofix_skips_fork_prs_before_the_model_step():
    steps = _load("pr-review-autofix.yml")["jobs"]["autofix"]["steps"]
    validate = next(i for i, s in enumerate(steps) if s.get("id") == "validate")
    model = next(i for i, s in enumerate(steps) if "opencode" in str(s.get("uses", "")))
    assert validate < model
    run = steps[validate]["run"]
    assert "isCrossRepository" in run
    assert 'if [ "$IS_FORK" = "true" ]' in run
    assert "proceed=true" in run.split('if [ "$IS_FORK" = "true" ]')[1]
    assert steps[model]["if"].strip().startswith("${{ steps.validate.outputs.proceed == 'true'")


def test_command_bot_requires_maintainer_association():
    cond = _load("opencode-command.yml")["jobs"]["command"]["if"]
    for role in ("OWNER", "MEMBER", "COLLABORATOR"):
        assert f"author_association == '{role}'" in cond


def test_bugfix_bot_requires_a_maintainer_applied_label():
    assert "github.event.label.name == 'agent-fix'" in _load("opencode-bugfix.yml")["jobs"]["bugfix"]["if"]


def test_pr_review_runs_on_pull_request_without_secrets_for_forks():
    assert set(_triggers(_load("opencode-pr-review.yml"))) == {"pull_request"}
