"""Acceptance fixtures from docs/ops/pr-validation.md for the PR classifier.

The classifier is stdlib-only and loaded by path; it must never import the
package it classifies.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "pr_classifier", _ROOT / "scripts" / "pr_classifier.py"
)
assert _SPEC is not None and _SPEC.loader is not None
pr_classifier = importlib.util.module_from_spec(_SPEC)
sys.modules["pr_classifier"] = pr_classifier
_SPEC.loader.exec_module(pr_classifier)

Change = pr_classifier.Change
classify = pr_classifier.classify


def _classify(*paths: str):
    return classify([Change(status="M", path=p) for p in paths])


def test_guide_typo_only_is_editorial():
    result = _classify("docs/guide/getting-started.md")
    assert result.ordered_categories == ["Editorial"]
    assert result.full_suite is False


def test_template_plus_governance_guide_is_governance():
    result = _classify(".github/ISSUE_TEMPLATE/feature_request.md", "GOVERNANCE.md")
    assert result.ordered_categories == ["Governance"]
    assert result.full_suite is False


def test_json_contract_examples_only_is_contract():
    result = _classify("docs/contracts/memory-core/examples/remember.json")
    assert result.ordered_categories == ["Contract"]
    assert result.full_suite is False


def test_executable_under_docs_is_contract_plus_full_suite():
    result = _classify("docs/specs/hm-00b/validate.py")
    assert "Contract" in result.categories
    assert result.full_suite is True


def test_readme_install_pin_plus_changelog_is_delivery_plus_full_suite():
    result = _classify("README.md", "CHANGELOG.md")
    assert result.ordered_categories == ["Delivery"]
    assert result.full_suite is True


def test_owner_filter_plus_benchmark_is_integrity_runtime_evaluation():
    result = _classify("src/hermes_librarian/owner_filter.py", "scripts/benchmark.py")
    assert {"Integrity", "Runtime", "Evaluation"} <= result.categories
    assert result.full_suite is True


def test_rename_migration_into_docs_is_integrity_plus_full_suite():
    result = classify([
        Change(status="R100", path="docs/001_init.sql",
               old_path="sql/migrations/001_init.sql")
    ])
    assert "Integrity" in result.categories
    assert result.full_suite is True
    # Both sides of the rename are inspected and reported.
    assert any("sql/migrations/001_init.sql" in r for r in result.reasons)


def test_workflow_change_is_delivery_plus_full_suite():
    result = _classify(".github/workflows/ci.yml")
    assert result.ordered_categories == ["Delivery"]
    assert result.full_suite is True


def test_routing_policy_code_is_delivery_plus_full_suite():
    result = _classify("scripts/pr_classifier.py")
    assert "Delivery" in result.categories
    assert result.full_suite is True


def test_unknown_path_requires_full_verification():
    result = _classify("mystery/file.xyz")
    assert result.ordered_categories == ["Unknown"]
    assert result.full_suite is True


def test_deleted_path_is_classified():
    result = classify([Change(status="D", path="sql/migrations/002_old.sql")])
    assert "Integrity" in result.categories
    assert result.full_suite is True


def test_obligations_accumulate_across_categories():
    result = _classify("docs/guide/intro.md", "src/castellan/storage.py")
    assert {"Editorial", "Runtime"} <= result.categories
    assert result.full_suite is True


def test_parse_name_status_z_handles_renames_and_deletes():
    output = "M\0docs/a.md\0R100\0sql/migrations/1.sql\0docs/1.sql\0D\0src/old.py\0"
    changes = pr_classifier.parse_name_status_z(output)
    assert [(c.status, c.path, c.old_path) for c in changes] == [
        ("M", "docs/a.md", None),
        ("R100", "docs/1.sql", "sql/migrations/1.sql"),
        ("D", "src/old.py", None),
    ]


def test_empty_pr_diff_blocks(monkeypatch, tmp_path):
    monkeypatch.setattr(pr_classifier, "git_changes", lambda *a, **k: [])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert pr_classifier.main(
        ["--event", "pull_request", "--base", "abc", "--head", "def"]
    ) == 1


def test_unestablishable_pr_diff_blocks(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("git diff failed")

    monkeypatch.setattr(pr_classifier, "git_changes", boom)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert pr_classifier.main(
        ["--event", "pull_request", "--base", "abc", "--head", "def"]
    ) == 1


@pytest.mark.parametrize("event", ["push", "schedule", ""])
def test_non_pr_event_without_base_succeeds_with_reason(event, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert pr_classifier.main(["--event", event, "--base", "", "--head", "def"]) == 0
    assert "only gates pull requests" in capsys.readouterr().out


def test_summary_reports_categories_checks_and_no_omissions():
    changes = [Change(status="M", path="src/castellan/storage.py")]
    summary = pr_classifier.render_summary(classify(changes), changes)
    assert "Runtime" in summary
    assert "integration (pgvector service)" in summary
    assert "Omitted checks:** none" in summary


def test_ci_workflow_has_classifier_job_with_exact_required_name():
    workflow = yaml.safe_load((_ROOT / ".github" / "workflows" / "ci.yml").read_text())
    job = workflow["jobs"]["pr_classifier"]
    assert job["name"] == "governance: PR classifier"
    assert job["permissions"] == {"contents": "read"}
    steps = job["steps"]
    checkout = next(s for s in steps if "actions/checkout" in str(s.get("uses", "")))
    assert checkout["with"]["fetch-depth"] == 0
    run = "\n".join(str(s.get("run", "")) for s in steps)
    assert "scripts/pr_classifier.py" in run
    # The classifier job must not install or import PR code.
    assert "pip install" not in run
    assert "setup-python" not in str(steps)
