---
name: "Deliverable"
about: "A milestone outcome with acceptance criteria and evidence for release review."
title: ""
labels: ""
---

<!--
After creating this issue, set:
- Type: Deliverable
- Sprint milestone when assigned to a sprint (the Deliverable adopts the
  sprint timebox; Task sub-issues inherit the milestone) and planning
  status (Backlog until ready and claimed). Board visibility comes from
  sprint assignment.
- Assignee, once claimed
- Spec ID, Spec URL, and Primary KPI fields. A release-gate deliverable that
  spans criteria rows may omit Spec ID and Primary KPI when Spec URL points
  at the gate and this body says it is the gate.
- A work: label, plus an area: or routing label when an existing one fits.
Keep this issue open until the maintainer accepts the evidence. Partial work
references it with Refs, not Closes.
-->

## Sprint

<!-- Sprint name, start and end dates once assigned, or "Backlog". -->

## Release criteria issue

<!-- Linked criteria issue naming RELEASE_CRITERIA rows, evidence required
and candidate-SHA rule. PR approval is review against it. -->

## Met when

<!-- One sentence: the acceptance condition a reviewer can check. -->

## In scope

## Out of scope

## Depends on

<!--
Hard prerequisites as native "blocked by" relationships, linked here too.
Say explicitly when a relationship is coordination, not a blocker.
Write "No hard dependency" when there is none.
-->

## Evidence

<!--
Exact artifact paths, tested commit SHA, CI run, and the criteria row to
update. User-facing behavior needs human-observed level-6 evidence; name who
observes and who accepts. Artifacts stay redacted: no private conversation
text. If a filename carries a date, it is the run date.
-->

## Sub-tasks

<!--
Required before this Deliverable leaves Backlog: break it into jobs of about
one pull request each and list them here in dependency order, marked ready or
with what they wait on. A ready job becomes a Task sub-issue with the Agent
job form, inheriting this issue's milestone, labels and trace fields. The
sub-issues give the board card its progress bar.
-->

## Discoveries

<!--
Instructions for whoever works this issue when another issue turns out to be
needed. Defaults: follow GOVERNANCE.md "Spawning an issue while working" —
classify, file the matching type, link correctly, finish the creation
checklist, comment here. Override below where this issue needs stricter
handling, for example:
- Defects found here: file as Bug, link blocked-by only if they block Met when.
- Missing/ambiguous requirement: stop, file Spec/Governance, wait for decision.
- Feature ideas: file as Feature, reference only, keep working.
- Security: private process in SECURITY.md, never a public issue.
-->

## Piece

<!--
Which part of the project this issue belongs to, using the pieces in
docs/map.yml: ingest, transform, save, retrieve, prompt-inject, api,
stewardship, inspection, adapter (Hermes adapter), installer,
packaging-and-release, evaluation, tests, governance, whole-project.
Write "unsure" if none fits; triage can set it.
-->
