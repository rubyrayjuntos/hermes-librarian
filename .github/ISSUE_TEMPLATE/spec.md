---
name: "Spec"
about: "A specification or contract that needs drafting, review or approval — including a missing requirement discovered while working another issue."
title: ""
labels: ""
---

<!--
After creating this issue, set:
- Type: Spec
- Primary KPI field; Spec ID once a governing section is adopted (never
  invent one), Spec URL pointing at the draft or governing document
- Planning status (Backlog until ready and claimed)
- If spawned from another issue: native blocked-by from the origin when its
  implementation must wait for this decision, mutual references, and a
  comment on the origin per GOVERNANCE.md "Spawning an issue while working".
No implementation of the undecided behavior before the decision is recorded.
-->

## Spawned from

<!-- Origin issue and the evidence that no accepted requirement covers this,
or "not spawned". -->

## Question to decide

<!-- The behavior or contract that is currently unspecified. -->

## Options

<!-- Each option with its effect on provenance, privacy, cost and failure
behavior, plus an allowed and a prohibited example for memory changes. -->

## Decision needed from

<!-- Named maintainer/approver and what recorded form the decision takes:
ADR, spec amendment, or both. -->

## Evidence

<!-- What would prove the decided contract holds: tests, eval, criteria row. -->

## Piece

<!--
Which part of the project this issue belongs to, using the pieces in
docs/map.yml: ingest, transform, save, retrieve, prompt-inject, api,
stewardship, inspection, adapter (Hermes adapter), installer,
packaging-and-release, evaluation, tests, governance, whole-project.
Write "unsure" if none fits; triage can set it.
-->
