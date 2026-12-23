---
name: "Agent job"
about: "One job for one agent: about one pull request, one page, proven by tests or logs."
title: ""
labels: ""
---

<!--
Keep this to about one page, in plain words, with a plain title and no codes.
Say what, not how. Replace every comment; leave no placeholders. The standing
rules are in AGENTS.md ("Standing rules for every job"); do not repeat them.
Longer requirements go in docs/specs/fragments/, linked from here.

After creating this issue, set:
- Type: Task, attached as a sub-issue of its parent when it has one (the
  sub-issue link drives the parent card's progress bar)
- Milestone and planning status (Backlog until ready and claimed)
- Assignee, once claimed or when it is the next unblocked step
- Spec ID, Spec URL, and Primary KPI fields, matching the parent
- A work: label, plus an area: or routing label when an existing one fits.
-->

## Goal

<!-- One or two sentences: what is true when this is done. -->

## Context & pointers

<!--
- Service: which part, language and database.
- Today: what happens now. For a bug: exact error, steps, and the commit it
  regressed after, if known.
- Code: real paths, checked in the repository.
- Existing tests to follow: real paths.
-->

## Decisions already made

<!-- Two or three lines, so the agent does not reopen something settled. -->

## Depends on

<!--
Hard prerequisites, also set as native "blocked by" relationships. Write
"Nothing." when there is none. Do not hand off a job that still waits on a
decision.
-->

## Scope

<!--
- Allowed break: any compatibility this job may break on purpose, or "none".
- Do not touch: paths, released migrations, ports or behavior.
-->

## Rules that must always hold

<!--
Numbered, each one testable. For memory behavior include one allowed and one
refused case.
-->

## Proof of completion

<!--
Checkboxes. Each names its proof and where to find it: a named test, a log, or
the CI run on the exact final commit. A written statement is not proof.
- [ ] Rules: a named Hypothesis test for each, its file, the smallest number of
      generated cases, and the command that shows them.
- [ ] Real data and a real disposable database: the named test. If anything is
      synthetic or mocked, one line saying why.
- [ ] The tests catch the problem: they fail without the change and pass with it.
- [ ] Nothing else broke: the CI run on the final commit.
Name who authorizes any run over real conversation data or a model endpoint,
before it happens. Keep private text out of artifacts.
-->

## Stop & escalate if

<!--
Conditions that end the job with a question instead of a guess. If the work
reveals another issue, follow GOVERNANCE.md "Spawning an issue while working".
-->

## Handoff

<!--
Final commit, CI run link, the logs named above, files changed and why, and
anything not proven.
-->

## Piece

<!--
Which part of the project this issue belongs to, using the pieces in
docs/map.yml: ingest, transform, save, retrieve, prompt-inject, api,
stewardship, inspection, adapter (Hermes adapter), installer,
packaging-and-release, evaluation, tests, governance, whole-project.
Write "unsure" if none fits; triage can set it.
-->
