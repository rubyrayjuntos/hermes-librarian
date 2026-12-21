"""Release wording regressions, including the controlling Castellan MVP (#310)."""
from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _package_version() -> str:
    with (_ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def test_upgrade_cli_help_targets_package_version():
    version = _package_version()
    proc = subprocess.run(
        [sys.executable, "-m", "hermes_librarian.upgrade_cli", "--help"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert f"to {version}." in proc.stdout
    assert "to 0.1.0" not in proc.stdout


def test_librarian_skills_and_graph_explorer_match_package_version():
    version = _package_version()
    for rel in ("skills/hermes-librarian/SKILL.md", "skills/hermes-librarian-setup/SKILL.md"):
        front = (_ROOT / rel).read_text().split("---", 2)[1]
        assert f"\nversion: {version}\n" in front, rel
    pkg = json.loads((_ROOT / "ui/graph-explorer/package.json").read_text())
    lock = json.loads((_ROOT / "ui/graph-explorer/package-lock.json").read_text())
    assert pkg["version"] == version
    assert lock["version"] == version
    assert lock["packages"][""]["version"] == version


def test_release_criteria_does_not_call_current_tree_alpha_or_closed_mvp():
    text = (_ROOT / "RELEASE_CRITERIA.md").read_text()
    # #310 replaced the historical D/RQ/OC Beta bar with eleven binding
    # Castellan criteria. Check the active section, not archived evidence.
    intro, rest = text.split("## Binding MVP acceptance status", 1)
    binding = rest.split("\n## ", 1)[0]
    assert "0.9.0" not in intro
    assert "Alpha, local trust" not in intro
    assert "closes the MVP" not in intro
    assert "remain Alpha" not in binding
    assert "#310" in intro
    assert f"The package on this tree is `pyproject.toml` `{_package_version()}`." in intro
    assert "All 11 criteria must be Met at one candidate SHA" in binding
    assert "Ray's explicit acceptance" in binding
    assert "Beta publication is a separate maintainer decision" in binding

    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in binding.splitlines()
        if line.startswith("|") and not line.startswith(("| ID |", "|---"))
    ]
    assert [row[0] for row in rows] == [f"MVP-AC-{i:02d}" for i in range(1, 12)]
    for row in rows:
        assert len(row) == 5
        status = row[-1]
        state = status.split(" — ", 1)[0].strip("*")
        assert state in {"Open", "Met"}
        if state == "Met":
            # Future legitimate Met verdicts are allowed, but a status alone
            # or an explicitly unassessed row is not acceptance evidence.
            assert " — " in status and "not assessed" not in status.lower()

    # The old pane gates still exist as historical evidence, not active rows.
    assert "OC-MVP-3" not in binding and "OC-MVP-4" not in binding
    assert "## Legacy criterion dispositions" in text
    assert "OC-MVP-3" in text and "OC-MVP-4" in text


def test_readme_names_the_ci_release_job_not_a_cd_workflow():
    guide = (_ROOT / "README.md").read_text()
    guide = guide.split("## Quick start", 1)[1].split("### Prerequisites", 1)[0]
    assert "CD workflow" not in guide
    assert ".github/workflows/ci.yml" in guide
    assert "release" in guide
