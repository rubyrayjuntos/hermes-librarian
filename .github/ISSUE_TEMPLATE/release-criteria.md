---
name: "Release criteria"
about: "Per-Deliverable release criteria checklist linked to its Deliverable. PR approval is review against this issue."
title: ""
labels: ""
---

<!--
After creating this issue, set:
- Type: Task, as a sub-issue of its Deliverable (or linked when the
  Deliverable is a release gate spanning rows)
- Sprint milestone matching the Deliverable; planning status tracking the work
- Spec ID / Spec URL / Primary KPI inherited from the Deliverable
RELEASE_CRITERIA.md remains the only Open/Met table; this issue is the
per-Deliverable checklist pointing at it. It does not restate row status.
-->

## Deliverable

<!-- #123, sprint name and timebox. -->

## Rows in play

<!-- RELEASE_CRITERIA.md row IDs this Deliverable must move. -->

## Evidence required

<!-- Per row: artifact, observer/approver where human-observed, redaction. -->

## Candidate SHA rule

<!-- Evidence counts at the stated candidate SHA; a new candidate re-opens
rows whose evidence it invalidates. -->

## Verdict

<!-- Maintainer records rows Met / not Met with evidence links at PR
approval and sprint review. -->

## Piece

<!--
Which part of the project this issue belongs to, using the pieces in
docs/map.yml: ingest, transform, save, retrieve, prompt-inject, api,
stewardship, inspection, adapter (Hermes adapter), installer,
packaging-and-release, evaluation, tests, governance, whole-project.
Write "unsure" if none fits; triage can set it.
-->
