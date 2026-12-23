---
name: "Task"
about: "A specific piece of work, usually a sub-issue of a Deliverable."
title: ""
labels: ""
---

<!--
After creating this issue, set:
- Type: Task, attached as a sub-issue of its parent Deliverable when it has one
  (milestone Tasks always have one; the sub-issue link drives the parent
  card's progress bar)
- Milestone and planning status (Backlog until ready and claimed)
- Assignee, once claimed or when it is the next unblocked step
- Spec ID, Spec URL, and Primary KPI fields, matching the parent Deliverable
- A work: label, plus an area: or routing label when an existing one fits.
-->

## Met when

<!-- One sentence: the condition a reviewer can check. -->

## Scope

## Depends on

<!--
Hard prerequisites as native "blocked by" relationships, linked here too.
Say explicitly when a relationship is coordination, not a blocker.
Write "No hard dependency" when there is none, and name what this task
unblocks.
-->

## Evidence

<!--
Exact artifact paths, tested commit SHA, and CI run. Name who authorizes any
run over real conversation data or a model endpoint before it happens, and
keep artifacts redacted: no private conversation text. If a filename carries
a date, it is the run date.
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
