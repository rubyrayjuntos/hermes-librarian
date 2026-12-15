"""Launch gate 6: workflows that spend model credits stay closed to outsiders and forks.

Static checks on .github/workflows. They read the workflow files only.
"""
from __future__ import annotations

import re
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


# --- Supply-chain pinning (security hardening) ---------------------------------

_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")


def _uses_lines():
    for path in sorted(_WF.glob("*.yml")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            m = _USES.match(line)
            if m:
                yield path.name, n, m.group("ref"), m.group("rest")


def test_workflows_use_actions():
    assert list(_uses_lines())


def test_every_action_is_pinned_to_a_full_commit_sha_with_a_version_comment():
    for name, n, ref, rest in _uses_lines():
        if ref.startswith("./"):
            continue
        if ref.startswith("docker://"):
            assert re.search(r"@sha256:[0-9a-f]{64}$", ref), f"{name}:{n} {ref}"
            continue
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), f"{name}:{n} {ref}"
        assert re.match(r"\s+#\s*(?:[\w-]+-)?v\d", rest), f"{name}:{n} needs a '# vX.Y.Z' comment"


def test_autofix_reads_the_workflow_run_branch_through_env():
    steps = _load("pr-review-autofix.yml")["jobs"]["autofix"]["steps"]
    step = next(s for s in steps if s.get("id") == "pr")
    assert "github.event.workflow_run.head_branch" not in step["run"]
    assert step["env"]["HEAD_BRANCH"] == "${{ github.event.workflow_run.head_branch }}"
    assert 'BR="$HEAD_BRANCH"' in step["run"]


def test_no_run_step_interpolates_a_branch_or_title_from_the_event():
    risky = ("head_branch", "head_ref", ".title", ".body", "head_commit.message")
    for path in sorted(_WF.glob("*.yml")):
        for job in (_load(path.name).get("jobs") or {}).values():
            for step in job.get("steps", []):
                for expr in re.findall(r"\$\{\{(.*?)\}\}", step.get("run", "")):
                    assert not any(r in expr for r in risky), f"{path.name}: {expr.strip()}"


def test_release_check_installs_only_hash_pinned_requirements():
    req = (_WF.parent / "requirements" / "release.txt").read_text()
    assert "--hash=sha256:" in req
    for name in ("ci.yml", "release.yml"):
        for job_id, job in _load(name)["jobs"].items():
            if job_id not in {"release_check", "release", "pre_tag"}:
                continue
            runs = " ".join(s.get("run", "") for s in job.get("steps", []))
            assert "pip install -e" not in runs, f"{name}:{job_id}"
            assert '".[dev]"' not in runs, f"{name}:{job_id}"
            if "release_check.py" in runs:
                assert "--require-hashes -r .github/requirements/release.txt" in runs, f"{name}:{job_id}"


def test_only_the_publish_job_gets_contents_write():
    jobs = _load("ci.yml")["jobs"]
    writers = {j for j, job in jobs.items() if (job.get("permissions") or {}).get("contents") == "write"}
    assert writers == {"release"}
    publish = jobs["release"]
    assert "release_check" in publish["needs"]
    runs = " ".join(s.get("run", "") for s in publish["steps"])
    assert "pip install" not in runs
    assert not any("setup-python" in str(s.get("uses", "")) for s in publish["steps"])
    assert jobs["release_check"]["permissions"] == {"contents": "read", "checks": "read"}


def test_container_images_are_pinned_by_digest():
    root = _WF.parents[1]
    froms = [l for l in (root / "docker" / "Dockerfile").read_text().splitlines() if l.startswith("FROM ")]
    assert froms and all(re.search(r"@sha256:[0-9a-f]{64}\b", l) for l in froms), froms
    compose_file = root / "docker-compose.yml"
    if not compose_file.exists():
        # scripts/release_gate.py stages a copy without it; the CI unit jobs check it.
        return
    compose = yaml.safe_load(compose_file.read_text())
    for svc, spec in compose["services"].items():
        image = spec.get("image", "")
        if image.endswith(":local"):
            continue  # built locally from docker/Dockerfile
        assert re.search(r"@sha256:[0-9a-f]{64}$", image), f"{svc}: {image}"


# Composite actions run their own nested `uses:`. With "require SHA pinning" on,
# one unpinned nested action fails the whole job, so only composites whose
# action.yml was checked for SHA-pinned nested uses are allowed here.
_AUDITED_COMPOSITES = {
    # anomalyco/opencode github-v1.2.28: nested actions/cache@0057852... # v4.3.0
    "anomalyco/opencode/github": {"17b79f4e0c16dcff200b0417567ed22aeb2d7166"},
}
# github-v1.2.25 nests actions/cache@v4 (a tag), which SHA pinning rejects.
_REJECTED = {"a3b97d9090ccf4aa9ac32268486283e3131e36b4"}


def test_composite_actions_are_audited_for_pinned_nested_uses():
    seen = 0
    for name, n, ref, _rest in _uses_lines():
        action, _, sha = ref.partition("@")
        assert sha not in _REJECTED, f"{name}:{n} {ref}"
        if action in _AUDITED_COMPOSITES:
            seen += 1
            assert sha in _AUDITED_COMPOSITES[action], f"{name}:{n} {ref} not audited"
    assert seen
