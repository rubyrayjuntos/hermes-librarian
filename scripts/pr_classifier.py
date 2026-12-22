#!/usr/bin/env python3
"""PR change classifier for the ``governance: PR classifier`` required check.

Implements the routing rules in docs/ops/pr-validation.md in shadow mode:
the classification is reported (job summary) while the full CI suite keeps
running unconditionally on every PR, so no check is made conditional here.

Stdlib only. The classifier inspects the base-to-head changed-file list via
``git diff --name-status`` (both sides of renames, deleted paths included).
It never installs or imports repository code. The job that runs it holds a
read-only token (contents: read) and no secrets.

Exit status: 0 when a classification is established. Non-zero only when the
diff cannot be established for a pull request (empty diff or git error);
unknown paths classify as Unknown + full verification rather than failing,
because the unconditional full suite already covers them. For non-PR events
(push to main, tags, schedule) an unestablishable diff reports success with
a stated reason: the required context only gates pull requests.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field

EDITORIAL = "Editorial"
GOVERNANCE = "Governance"
CONTRACT = "Contract"
RUNTIME = "Runtime"
INTEGRITY = "Integrity"
EVALUATION = "Evaluation"
DELIVERY = "Delivery"
UNKNOWN = "Unknown"

CATEGORY_ORDER = (
    EDITORIAL,
    GOVERNANCE,
    CONTRACT,
    RUNTIME,
    INTEGRITY,
    EVALUATION,
    DELIVERY,
    UNKNOWN,
)

# Categories whose obligations are the full PR suite (docs/ops/pr-validation.md).
FULL_SUITE_CATEGORIES = frozenset({RUNTIME, INTEGRITY, DELIVERY, UNKNOWN})

FULL_SUITE_CHECKS = (
    "ruff + mypy",
    "property tests (py3.11)",
    "property tests (py3.12)",
    "integration (pgvector service)",
    "wheel (clean venv)",
    "schema (fresh AGE)",
    "release gate (static)",
    "install lifecycle (fresh)",
    "install lifecycle (upgrade)",
)

CATEGORY_CHECKS = {
    EDITORIAL: ("links, anchors, Markdown structure (proposed; not yet a job)",),
    GOVERNANCE: (
        "editorial checks",
        "template metadata and cross-document consistency",
        "maintainer review of changed commitments",
    ),
    CONTRACT: ("contract example and negative-case validation",),
    RUNTIME: FULL_SUITE_CHECKS,
    INTEGRITY: FULL_SUITE_CHECKS
    + ("independent negative tests, restart/recovery checks, human review",),
    EVALUATION: ("fixture provenance and reproduction validation",),
    DELIVERY: FULL_SUITE_CHECKS + ("workflow permission and fork-boundary review",),
    UNKNOWN: FULL_SUITE_CHECKS,
}

EXECUTABLE_SUFFIXES = frozenset(
    {".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
     ".rb", ".pl", ".ps1", ".bat", ".cmd"}
)
PROSE_SUFFIXES = frozenset({".md", ".rst", ".txt"})
KNOWN_SUFFIXES = EXECUTABLE_SUFFIXES | PROSE_SUFFIXES | frozenset(
    {".json", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".sql", ".html",
     ".css", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".lock",
     ".gitignore", ".gitattributes", ".editorconfig"}
)
KNOWN_TOP_LEVEL = frozenset(
    {"docs", "src", "tests", "scripts", "sql", "docker", "ui", "modules",
     "skills", "example", "data", "desktop-plugins", "launch", "legacy",
     "sandbox", ".github"}
)
KNOWN_ROOT_FILES = frozenset(
    {"README.md", "CHANGELOG.md", "GOVERNANCE.md", "VISION.md",
     "VISION_TRACKER.md", "PRINCIPLES.md", "RELEASE_CRITERIA.md",
     "DEFINITION_OF_DONE.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md",
     "SECURITY.md", "RELEASING.md", "ROADMAP.md", "LICENSE", "AGENTS.md",
     "pyproject.toml", "setup.py", "MANIFEST.in", "requirements.txt",
     "docker-compose.yml", "hermes_build_info.py", "opencode.json",
     ".gitignore", ".gitattributes", ".editorconfig"}
)
GOVERNANCE_ROOT_FILES = frozenset(
    {"GOVERNANCE.md", "VISION.md", "VISION_TRACKER.md", "PRINCIPLES.md",
     "RELEASE_CRITERIA.md", "DEFINITION_OF_DONE.md", "CONTRIBUTING.md",
     "CODE_OF_CONDUCT.md", "SECURITY.md", "ROADMAP.md", "AGENTS.md"}
)
DELIVERY_ROOT_FILES = frozenset(
    {"README.md", "CHANGELOG.md", "RELEASING.md", "pyproject.toml",
     "setup.py", "MANIFEST.in", "requirements.txt", "docker-compose.yml",
     "hermes_build_info.py"}
)
INTEGRITY_MARKERS = (
    "migration", "owner", "erasure", "purge", "deletion", "decision_log",
    "evidence", "schema", "backup", "restore", "privacy",
)
EVALUATION_MARKERS = ("eval", "benchmark", "bench", "longmemeval", "lme_")
CONTRACT_MARKERS = ("contract", "schema", "spec", "hm-00", "api")


@dataclass(frozen=True)
class Change:
    status: str
    path: str
    old_path: str | None = None

    @property
    def paths(self) -> tuple[str, ...]:
        """Both sides of a rename/copy; the deleted path for deletions."""
        if self.old_path:
            return (self.old_path, self.path)
        return (self.path,)


@dataclass
class Classification:
    categories: set[str] = field(default_factory=set)
    full_suite: bool = False
    reasons: list[str] = field(default_factory=list)

    @property
    def ordered_categories(self) -> list[str]:
        return [c for c in CATEGORY_ORDER if c in self.categories]

    @property
    def required_checks(self) -> list[str]:
        checks: list[str] = []
        for category in self.ordered_categories:
            for check in CATEGORY_CHECKS[category]:
                if check not in checks:
                    checks.append(check)
        if self.full_suite:
            for check in FULL_SUITE_CHECKS:
                if check not in checks:
                    checks.append(check)
        return checks


def _suffix(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    if name.startswith(".") and name.count(".") == 1:
        return name
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _is_executable(path: str) -> bool:
    return _suffix(path) in EXECUTABLE_SUFFIXES


def classify_path(path: str) -> tuple[set[str], bool, str]:
    """Classify one path. Returns (categories, requires_full_suite, reason)."""
    lower = path.lower()
    suffix = _suffix(path)
    top = path.split("/", 1)[0]
    executable = _is_executable(path)

    if "/" not in path and path not in KNOWN_ROOT_FILES:
        return {UNKNOWN}, True, "unknown root file; full verification"
    if "/" in path and top not in KNOWN_TOP_LEVEL:
        return {UNKNOWN}, True, f"unknown top-level path {top!r}; full verification"
    if suffix and suffix not in KNOWN_SUFFIXES and suffix != ".in":
        return {UNKNOWN}, True, f"unknown file type {suffix!r}; full verification"

    categories: set[str] = set()
    reasons: list[str] = []

    # Delivery: workflows, packaging, install/release machinery, routing policy.
    if (
        path in DELIVERY_ROOT_FILES
        or top == "docker"
        or path.startswith(".github/workflows/")
        or path.startswith(".github/requirements/")
        or path == "scripts/pr_classifier.py"
        or path == "scripts/branch_protection.json"
        or path == "docs/ops/pr-validation.md"
        or (top == "scripts" and any(m in lower for m in ("ci_", "release", "install")))
    ):
        categories.add(DELIVERY)
        reasons.append("delivery/packaging/workflow path")

    # Governance: commitments, templates, decision records.
    if (
        path in GOVERNANCE_ROOT_FILES
        or path.startswith(".github/ISSUE_TEMPLATE/")
        or "governance" in lower
        or lower.startswith("docs/decisions/")
        or "/adr" in lower
        or "acceptance" in lower
    ):
        categories.add(GOVERNANCE)
        reasons.append("governance/commitment path")

    # Integrity: ownership, persistence, erasure, migrations, evidence.
    if top == "sql" or suffix == ".sql" or any(m in lower for m in INTEGRITY_MARKERS):
        categories.add(INTEGRITY)
        reasons.append("integrity-sensitive path (ownership/persistence/migration/evidence)")

    # Evaluation: benchmark harness, data, scoring.
    if top == "data" or any(m in lower for m in EVALUATION_MARKERS):
        categories.add(EVALUATION)
        reasons.append("evaluation/benchmark path")

    # Contract: public API, schemas, compatibility fixtures, spec examples.
    if top == "docs" and (suffix in {".json", ".yaml", ".yml"}
                          or any(m in lower for m in CONTRACT_MARKERS)):
        categories.add(CONTRACT)
        reasons.append("contract/spec path under docs")

    # Runtime: code and tests anywhere; executables under docs also land here
    # so they can never take a prose shortcut.
    if executable or top in {"src", "tests", "ui", "modules"}:
        categories.add(RUNTIME)
        reasons.append("executable/code path")

    # Editorial: prose that is not governance/delivery.
    if suffix in PROSE_SUFFIXES and not categories:
        categories.add(EDITORIAL)
        reasons.append("prose-only path")

    if not categories:
        return {UNKNOWN}, True, "no routing rule matched; full verification"

    full = bool(categories & FULL_SUITE_CATEGORIES) or executable
    if EVALUATION in categories and executable:
        full = True
    return categories, full, "; ".join(reasons)


def classify(changes: list[Change]) -> Classification:
    result = Classification()
    for change in changes:
        for path in change.paths:
            categories, full, reason = classify_path(path)
            result.categories |= categories
            result.full_suite = result.full_suite or full
            label = f"{change.status} {path}"
            if change.old_path and path == change.path:
                label = f"{change.status} {change.old_path} -> {path}"
            result.reasons.append(
                f"{label}: {', '.join(c for c in CATEGORY_ORDER if c in categories)}"
                f"{' + full suite' if full else ''} ({reason})"
            )
    return result


def parse_name_status_z(output: str) -> list[Change]:
    """Parse ``git diff --name-status -z`` output (renames carry two paths)."""
    fields = [f for f in output.split("\0") if f]
    changes: list[Change] = []
    i = 0
    while i < len(fields):
        status = fields[i]
        i += 1
        if status[:1] in {"R", "C"}:
            old_path, path = fields[i], fields[i + 1]
            i += 2
            changes.append(Change(status=status, path=path, old_path=old_path))
        else:
            changes.append(Change(status=status, path=fields[i]))
            i += 1
    return changes


def git_changes(base: str, head: str, *, three_dot: bool) -> list[Change]:
    rev = f"{base}...{head}" if three_dot else f"{base}..{head}"
    proc = subprocess.run(
        ["git", "diff", "--name-status", "-z", "--find-renames", rev],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff {rev} failed: {proc.stderr.strip()}")
    return parse_name_status_z(proc.stdout)


def render_summary(classification: Classification, changes: list[Change],
                   note: str | None = None) -> str:
    lines = ["## governance: PR classifier", ""]
    if note:
        lines += [note, ""]
    if changes:
        categories = ", ".join(classification.ordered_categories) or "none"
        lines += [
            f"**Classification:** {categories}"
            f"{' + full suite' if classification.full_suite else ''}",
            "",
            "| Change | Classification |",
            "|---|---|",
        ]
        for reason in classification.reasons:
            path_part, _, rest = reason.partition(": ")
            safe_path = path_part.replace("|", "\\|").replace("`", "'")
            safe_rest = rest.replace("|", "\\|")
            lines.append(f"| `{safe_path}` | {safe_rest} |")
        lines += ["", "**Required checks:**"]
        lines += [f"- {check}" for check in classification.required_checks]
        lines += [
            "",
            "**Omitted checks:** none. Shadow mode: the full CI suite runs "
            "unconditionally on every PR (docs/ops/pr-validation.md); this "
            "classification reports obligations, it does not make any "
            "existing check conditional.",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default=os.environ.get("GITHUB_SHA", "HEAD"))
    args = parser.parse_args(argv)

    is_pr = args.event == "pull_request"
    summary = ""
    try:
        if not args.base or set(args.base) == {"0"}:
            raise RuntimeError("no base revision available for this event")
        changes = git_changes(args.base, args.head, three_dot=is_pr)
    except (RuntimeError, subprocess.SubprocessError) as exc:
        if is_pr:
            summary = render_summary(
                Classification(), [],
                note=f"**Blocking:** could not establish the PR diff ({exc}). "
                     "Unknown coverage requires full verification or a block "
                     "(docs/ops/pr-validation.md routing rule 2).",
            )
            print(summary)
            _write_step_summary(summary)
            return 1
        summary = render_summary(
            Classification(), [],
            note=f"No PR diff to classify for event {args.event or 'unknown'!r} "
                 f"({exc}). The required context only gates pull requests; "
                 "the full suite runs unconditionally on this event.",
        )
        print(summary)
        _write_step_summary(summary)
        return 0

    if not changes:
        if is_pr:
            summary = render_summary(
                Classification(), [],
                note="**Blocking:** empty base-to-head diff on a pull request; "
                     "coverage cannot be established.",
            )
            print(summary)
            _write_step_summary(summary)
            return 1
        summary = render_summary(
            Classification(), [],
            note="Empty diff for this event; nothing to classify. The full "
                 "suite runs unconditionally.",
        )
        print(summary)
        _write_step_summary(summary)
        return 0

    classification = classify(changes)
    summary = render_summary(classification, changes)
    print(summary)
    _write_step_summary(summary)
    return 0


def _write_step_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)


if __name__ == "__main__":
    sys.exit(main())
