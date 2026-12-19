#!/usr/bin/env python3
"""Assemble and validate the spec-fragment ecosystem.

Fragments live in docs/specs/fragments/<SPEC-ID>.md with trace frontmatter.
This script generates reader views (index + traceability matrix) from that
frontmatter and validates the ecosystem, emitting machine-readable anomaly
reports for CI and repo-traversing agents. Stdlib only.

Usage:
    python scripts/spec_index.py [--fragments DIR] [--out FILE]
    python scripts/spec_index.py --check [--json] [--fragments DIR]

Exit codes: 0 = clean / generated; 1 = anomalies found in --check mode;
2 = usage or IO error. Shadow mode is a caller decision: run --check and
report without gating until the maintainer promotes it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_FIELDS = ("spec_id", "title", "status", "vision_outcome", "primary_kpi")
STATUSES = ("proposed", "accepted", "superseded", "rejected")
KPI_RE = re.compile(r"^K([1-9]|10)\b")
OUTCOME_RE = re.compile(r"^V[1-6]\b")
LIST_FIELDS = ("issues", "release_rows", "supersedes")


@dataclass
class Fragment:
    path: Path
    meta: dict = field(default_factory=dict)
    body: str = ""

    @property
    def spec_id(self) -> str:
        return str(self.meta.get("spec_id", "")).strip()


@dataclass
class Anomaly:
    code: str
    path: str
    message: str

    def as_dict(self) -> dict:
        return {"code": self.code, "path": self.path, "message": self.message}


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse the small YAML subset fragments use: scalars and inline lists."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    meta: dict = {}
    for line in text[4:end].splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            items = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
            meta[key] = items
        else:
            meta[key] = value.strip("'\"")
    return meta, text[end + 5 :]


def load_fragments(directory: Path) -> list[Fragment]:
    fragments = []
    if not directory.is_dir():
        return fragments
    for path in sorted(directory.glob("*.md")):
        if path.name in ("README.md", "TEMPLATE.md", "INDEX.md"):
            continue
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        fragments.append(Fragment(path=path, meta=meta, body=body))
    return fragments


def validate(fragments: list[Fragment]) -> list[Anomaly]:
    anomalies: list[Anomaly] = []
    by_id: dict[str, Fragment] = {}
    for frag in fragments:
        rel = frag.path.name
        for name in REQUIRED_FIELDS:
            if not str(frag.meta.get(name, "")).strip():
                anomalies.append(
                    Anomaly("missing-field", rel, f"required frontmatter field {name!r} is missing or empty")
                )
        sid = frag.spec_id
        if sid:
            if sid in by_id:
                anomalies.append(
                    Anomaly("duplicate-spec-id", rel, f"spec_id {sid!r} also used by {by_id[sid].path.name}")
                )
            else:
                by_id[sid] = frag
            if frag.path.stem != sid:
                anomalies.append(
                    Anomaly("filename-mismatch", rel, f"filename stem {frag.path.stem!r} != spec_id {sid!r}")
                )
        status = str(frag.meta.get("status", "")).strip()
        if status and status not in STATUSES:
            anomalies.append(
                Anomaly("bad-status", rel, f"status {status!r} not one of {', '.join(STATUSES)}")
            )
        kpi = str(frag.meta.get("primary_kpi", "")).strip()
        if kpi and not KPI_RE.match(kpi):
            anomalies.append(Anomaly("bad-kpi", rel, f"primary_kpi {kpi!r} does not start with K1-K10"))
        outcome = str(frag.meta.get("vision_outcome", "")).strip()
        if outcome and not OUTCOME_RE.match(outcome):
            anomalies.append(
                Anomaly("bad-vision-outcome", rel, f"vision_outcome {outcome!r} does not start with V1-V6")
            )
        issues = frag.meta.get("issues", [])
        if isinstance(issues, str):
            issues = [issues] if issues else []
        if not issues and not str(frag.meta.get("standalone_reason", "")).strip():
            anomalies.append(
                Anomaly("orphan-fragment", rel, "no linked issues and no standalone_reason")
            )
        for issue in issues:
            if not str(issue).strip().lstrip("#").isdigit():
                anomalies.append(Anomaly("bad-issue-ref", rel, f"issue reference {issue!r} is not a number"))
    for frag in fragments:
        rel = frag.path.name
        supersedes = frag.meta.get("supersedes", [])
        if isinstance(supersedes, str):
            supersedes = [supersedes] if supersedes else []
        for target in supersedes:
            if target not in by_id:
                anomalies.append(
                    Anomaly("dangling-supersedes", rel, f"supersedes {target!r} has no fragment")
                )
            elif str(by_id[target].meta.get("status", "")).strip() != "superseded":
                anomalies.append(
                    Anomaly(
                        "superseded-not-marked",
                        rel,
                        f"supersedes {target!r} but that fragment is not marked superseded",
                    )
                )
        replaced_by = str(frag.meta.get("superseded_by", "")).strip()
        if replaced_by and replaced_by not in by_id:
            anomalies.append(
                Anomaly("dangling-superseded-by", rel, f"superseded_by {replaced_by!r} has no fragment")
            )
        if str(frag.meta.get("status", "")).strip() == "superseded" and not replaced_by:
            anomalies.append(
                Anomaly("superseded-without-successor", rel, "status is superseded but superseded_by is empty")
            )
    return anomalies


def _cell(value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "—"
    return str(value).strip() or "—"


def render_index(fragments: list[Fragment]) -> str:
    lines = [
        "# Specification index",
        "",
        "<!-- Generated by scripts/spec_index.py from docs/specs/fragments/. Do not edit by hand. -->",
        "",
        "Ticket-sized spec fragments, assembled on the fly. Each fragment is the",
        "durable contract for its ticket(s); issues carry scope, acceptance and",
        "evidence. See ADR-005 and GOVERNANCE.md.",
        "",
    ]
    if not fragments:
        lines += [
            "No fragments yet. New Spec issues create fragments here; monolith",
            "specs (`HERMES_MEMORY_SPEC.md` and friends) are carved into",
            "fragments incrementally when a ticket touches them.",
            "",
        ]
    by_kpi: dict[str, list[Fragment]] = {}
    for frag in fragments:
        by_kpi.setdefault(_cell(frag.meta.get("primary_kpi")), []).append(frag)
    for kpi in sorted(by_kpi):
        lines += [f"## {kpi}", ""]
        for frag in sorted(by_kpi[kpi], key=lambda f: f.spec_id):
            lines.append(
                f"- [{frag.spec_id}](fragments/{frag.path.name}) — "
                f"{_cell(frag.meta.get('title'))} "
                f"({_cell(frag.meta.get('status'))}, {_cell(frag.meta.get('vision_outcome'))})"
            )
        lines.append("")
    lines += [
        "## Traceability matrix",
        "",
        "| Vision | KPI | Spec | Status | Issues | Release rows |",
        "|---|---|---|---|---|---|",
    ]
    for frag in sorted(fragments, key=lambda f: f.spec_id):
        lines.append(
            "| {vision} | {kpi} | [{sid}](fragments/{name}) | {status} | {issues} | {rows} |".format(
                vision=_cell(frag.meta.get("vision_outcome")),
                kpi=_cell(frag.meta.get("primary_kpi")),
                sid=frag.spec_id or frag.path.stem,
                name=frag.path.name,
                status=_cell(frag.meta.get("status")),
                issues=_cell(frag.meta.get("issues", [])),
                rows=_cell(frag.meta.get("release_rows", [])),
            )
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fragments", default="docs/specs/fragments", help="fragment directory")
    parser.add_argument("--out", default="docs/specs/INDEX.md", help="generated index path")
    parser.add_argument("--check", action="store_true", help="validate only; write nothing")
    parser.add_argument("--json", action="store_true", help="machine-readable report (with --check)")
    args = parser.parse_args(argv)

    directory = Path(args.fragments)
    fragments = load_fragments(directory)
    anomalies = validate(fragments)

    if args.check:
        if args.json:
            print(
                json.dumps(
                    {
                        "fragments": len(fragments),
                        "anomalies": [a.as_dict() for a in anomalies],
                        "ok": not anomalies,
                    },
                    indent=2,
                )
            )
        else:
            for anomaly in anomalies:
                print(f"{anomaly.code}: {anomaly.path}: {anomaly.message}")
            print(f"{len(fragments)} fragment(s), {len(anomalies)} anomaly(ies)")
        return 1 if anomalies else 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_index(fragments), encoding="utf-8")
    print(f"wrote {out} from {len(fragments)} fragment(s); {len(anomalies)} anomaly(ies) (run --check)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
