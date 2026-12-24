"""The agent job issue form keeps the sections agents and reviewers rely on."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"
SECTIONS = [
    "Goal",
    "Context & pointers",
    "Decisions already made",
    "Depends on",
    "Scope",
    "Rules that must always hold",
    "Proof of completion",
    "Stop & escalate if",
    "Handoff",
    "Piece",
]


def test_agent_job_form_has_the_approved_sections_in_order() -> None:
    text = (FORMS / "agent-job.md").read_text(encoding="utf-8")
    assert re.findall(r"^## (.+)$", text, flags=re.M) == SECTIONS


def test_agent_job_form_replaces_the_task_form() -> None:
    assert not (FORMS / "task.md").exists()
    text = (FORMS / "agent-job.md").read_text(encoding="utf-8")
    assert "- Type: Task" in text


def test_agent_rules_the_form_points_to_exist() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Standing rules for every job" in agents
