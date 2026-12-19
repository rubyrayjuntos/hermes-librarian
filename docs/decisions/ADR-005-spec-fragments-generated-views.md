# ADR-005 — Ticket-sized spec fragments with generated views

**Status** · Proposed

**Owner** · Ray Swan (maintainer decision); drafted by Boone at Ray's request

**Date** · 2026-12-19

**Related work** · Governance issue
[#289](https://github.com/rubyrayjuntos/hermes-librarian/issues/289); spawn
protocol PR #288; ATIF evaluation #287; traceability chain in
[GOVERNANCE.md](../../GOVERNANCE.md)

## Context and evidence

Specifications today live in monoliths (`docs/specs/HERMES_MEMORY_SPEC.md`
NOW contracts, `persistent-memory-spec.md`, `docs/PANE_INTERACTION_SPEC.md`)
while work is tracked as ticket-sized Deliverables/Tasks carrying Spec ID,
Spec URL and Primary KPI fields. The seams show:

- A reader looking for a feature's specification must know which monolith
  section or which issue holds it; neither is discoverable from the other.
- Currency relies on diligence. The 2026-12-18 docs audit found drift
  (stale snapshots, unmeasured KPIs, roadmap lag) precisely where a human
  had to remember to reconcile a second place.
- Issue bodies are not versioned with the code and are not reviewed in PR
  diffs, so authoring specs inside issues would trade one drift source for
  another.

Maintainer requirements (2026-12-19): specs individual to tickets with just
enough context; linking assembles a doc/spec ecosystem on the fly; readers
never click through individual issues to find a feature's specification; no
duplicated work and no manual follow-up to keep the overall system current.

## Decision and boundaries

**Authoring.** One fragment file per ticket-sized contract:
`docs/specs/fragments/<SPEC-ID>.md`. A fragment carries the durable
contract — statement, allowed and prohibited examples, failure behavior —
plus trace frontmatter (`spec_id`, `title`, `status`, `vision_outcome`,
`primary_kpi`, `roadmap_objective`, `issues`, `release_rows`, `supersedes`,
`superseded_by`). The issue that spawns it carries scope, acceptance and
evidence, and links to the fragment through its Spec ID/Spec URL fields; the
fragment links back through `issues`. Neither duplicates the other. A
missing-requirement spawn creates the fragment stub in the same motion as
the Spec issue (see the spawn protocol, PR #288).

**Reading.** Views are generated, never hand-edited:
`scripts/spec_index.py` assembles `docs/specs/INDEX.md` (all fragments
grouped by KPI and status) and a traceability matrix (vision → KPI → spec
→ issues → release rows) from frontmatter. Per-feature assembled pages are
a later projection of the same data. A reader starts at the index or a
feature page, never at an issue list.

**Currency.** The generator's `--check` mode validates the ecosystem:
required frontmatter, ID uniqueness and filename agreement, status values,
KPI/outcome shapes, supersession targets resolving, linked issues present.
`--check --json` emits a machine-readable anomaly report with stable codes
for CI and for the repo-rules agent that traverses the repository looking
for anomalies. Checks start in shadow mode (report-only) and become gates
only by maintainer decision. A PR that changes behavior governed by a
fragment touches the fragment in the same PR or declares no contract
change; the spec change is part of the change, not a follow-up.

**Boundaries.** RELEASE_CRITERIA.md remains the only Open/Met table;
fragments reference release rows, they do not restate status. ADRs remain
the decision record; fragments state the resulting contract. Vision,
tracker and roadmap keep their layers in the authority stack. Archived and
working-note documents stay non-authoritative.

**Migration.** Incremental, no flag day. New Spec issues create fragments
from adoption. Monolith sections are carved into fragments only when a
ticket touches them; until then the generated index lists fragments
alongside the monoliths. A monolith section that has been carved out is
replaced by a pointer to the fragment, never kept as a second copy.

## Alternatives and consequences

- **Issue-as-spec + harvest.** Rejected: unversioned, unreviewed in diffs,
  extraction fragile, reader still starts from issues.
- **Monoliths with better discipline.** Rejected: this is the status quo
  that produced the drift; discipline does not scale with agent-authored
  work.
- **Wiki as spec home.** Rejected: binding status lives in the repository;
  wiki is human how-tos only.
- **Consequences.** More, smaller files; frontmatter discipline becomes
  load-bearing (mitigated by `--check`); generated views must be trusted
  and never hand-patched (mitigated by regeneration check). Cost is one
  small stdlib-only generator and its tests. Reversible: fragments are
  plain Markdown; abandoning generation leaves readable specs.

## Verification and rollback

- `tests/test_spec_index.py` covers frontmatter parsing, validation anomaly
  codes, duplicate IDs, supersession resolution, and index/matrix
  generation.
- Shadow-mode `--check --json` run in CI or by the repo-rules agent;
  anomalies filed as classified issues, not fixed silently.
- Rollback: delete the generator and generated views; fragments remain as
  ordinary spec documents and monoliths are untouched until carved.

## Disposition and reconsideration

Proposed 2026-12-19. Maintainer acceptance, rejection or amendment is
recorded here and in the decision register, with date and review link.
Revisit if fragment count or frontmatter burden makes authoring heavier
than the monolith, or if a structured issue-form system supersedes
frontmatter as the trace source.
