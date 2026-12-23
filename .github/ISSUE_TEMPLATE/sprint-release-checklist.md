---
name: "Sprint release checklist"
about: "Checks that have to be true before a v* tag. Filling this in does not create the tag."
title: "[release]: "
labels: ""
---

Run `python scripts/release_check.py --mode pre-tag --version <version>` (or the Release check workflow, which does not create a tag) on the commit you intend to tag. The script enforces the machine-checkable release checks; the MVP Beta project gate below is a separate manual review.

## Seven checks

- [ ] Version strings equal the tag minus the leading `v`
- [ ] `CHANGELOG.md` has a `## [<version>]` section naming every pull request merged since the previous tag, except the pull request whose merge or squash commit is the release commit. Any other omission is an explicit `--exclude-pr`
- [ ] Required check runs are green on that commit: `ruff + mypy`, `property tests (py3.11)`, `property tests (py3.12)`, `integration (pgvector service)`, `wheel (clean venv)`, `schema (fresh AGE)`, `release gate (static)`. The GitHub Release job and the nightly ollama e2e are not gates
- [ ] `pytest tests/test_release_wording.py` passes
- [ ] `README.md` names `hermes-librarian-install` as the front door, and its pin equals the tag
- [ ] Pre-tag: the `v*` ref does not already exist. Tag push: the ref points at this commit and was not moved
- [ ] Defaults are unchanged unless `DEFAULTS` in `scripts/release_check.py` was edited on purpose: `retrieval_mode` vector, `extract_mode` rules_only, `tiered_injection` true, `GRAPH_EXPLORER_EXPERIMENTAL` false

## MVP Beta project gate — Project 6 (manual; not checked by the release script)

Complete this section when the release is the MVP Beta milestone, tracked on Project 6. This review is separate from the automated version and CI checks above. Name the maintainer recording the decision in the release-gate deliverable.

- [ ] All `Deliverable` issues in the MVP milestone are accepted against the same candidate SHA; evidence and CI links are recorded on each issue
- [ ] Related `Task` issues are complete, every native **blocked by** relationship is resolved, and all required PRs are merged to the candidate branch
- [ ] Every MVP criteria row is mapped to its evidence and Open/Met status at the candidate SHA, including rows accepted earlier; no row rests on a stale snapshot
- [ ] Open issues that touch an MVP criterion but sit outside the milestone have a recorded in-scope or out-of-scope decision
- [ ] The final Beta decision and remaining gaps are recorded in the release-gate deliverable and on Project 6 before tagging

## Version files

These must all equal the version. Leave historical text alone (`--previous-tag` in `.github/workflows/ci.yml`, older changelog sections, and the "What v1.0.1 already does" example in the manifest contract).

- [ ] `pyproject.toml` `[project].version`
- [ ] `src/hermes_librarian/__init__.py` `__version__`
- [ ] `src/hermes_librarian/plugin.yaml` `version`
- [ ] `version:` in `skills/hermes-librarian/SKILL.md`
- [ ] `version:` in `skills/hermes-librarian-setup/SKILL.md`
- [ ] `ui/graph-explorer/package.json`
- [ ] `ui/graph-explorer/package-lock.json` root `version` and `packages[""].version`
- [ ] `README.md` current-tag sentence and the pip pin
- [ ] `RELEASE_CRITERIA.md` sentence naming the package version

## Changelog pull requests

Previous tag:

Pull requests merged since that tag, and where each is named in the changelog:

- 
- 

Excluded with `--exclude-pr` (blank if none):

## Wording

- [ ] `pytest tests/test_release_wording.py`

## README pin

- [ ] `hermes-librarian-install` is the front door
- [ ] The pin is `git+https://github.com/rubyrayjuntos/hermes-librarian@v<version>`

## Tag protection

- [ ] Ray: protect `v*` tags with a tag ruleset (Settings > Rules > Rulesets)

## Piece

<!--
Which part of the project this issue belongs to, using the pieces in
docs/map.yml: ingest, transform, save, retrieve, prompt-inject, api,
stewardship, inspection, adapter (Hermes adapter), installer,
packaging-and-release, evaluation, tests, governance, whole-project.
Write "unsure" if none fits; triage can set it.
-->
