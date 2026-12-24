# Contributing to Castellan-mem

Thanks for your interest in contributing.

## Start here

Select all applicable [PR types](docs/ops/pr-validation.md) and identify affected guarantees. This classification guides review. Current CI still runs independently of the selections.

[Governance](GOVERNANCE.md) explains who decides, what evidence to supply and how to challenge a decision. Use the [ADR template](docs/decisions/TEMPLATE.md) for architectural changes.

For a new feature, start with the [vision](VISION.md), select a [KPI](VISION_TRACKER.md), then link the [roadmap objective](ROADMAP.md#outcome-map) in the issue. If nothing fits, propose a change to the vision or measurement in Discussions before scheduling implementation. Maintainers can help contributors map a real-world problem. Record the baseline or a measurement plan, success condition and tradeoffs before marking feature work ready. Link the resulting evidence and update the tracker when measured. Bugs and documentation corrections can follow their existing paths.

The public plan is [`ROADMAP.md`](ROADMAP.md). Start with its current direction and outcome map, then follow the linked issue; date forecasts are not active commitments unless revalidated there. Use [Ready for implementation](#ready-for-implementation) before coding and [Review and closure](#review-and-closure) after implementation. The principles are [`PRINCIPLES.md`](PRINCIPLES.md). Ray merges pull requests.

The extension contract is the [module manifest](docs/superpowers/specs/2026-12-04-module-manifest-contract.md). Copy [`modules/reference`](modules/reference/README.md) instead of editing the core. Every module has `enabled: false` until its own benchmark says otherwise. The loader refuses an unknown field. Do not invent resource or data-exposure numbers; write `not measured yet`. Module install and the doctor run only on a throwaway `*_eval` database. Ports 5450 and 5452 are refused.

The [readiness rule](ROADMAP.md#readiness) decides when this project actively invites module authors. Writing a doc or opening an issue is not that invitation. This page does not recruit.

Design talk belongs in [GitHub Discussions](https://github.com/rubyrayjuntos/hermes-librarian/discussions). Bugs and tasks belong in issues. That is the channel for now. RFCs come later, once there are contributors. Milestone delivery is tracked on the GitHub project board (Project 6 for MVP Beta); the board tracks status and dependencies, but it does not override `ROADMAP.md` or the binding rows in `RELEASE_CRITERIA.md`.

Do not file a second roadmap. [`ROADMAP.md`](ROADMAP.md) is the plan. Binding Open/Met rows live only in [`RELEASE_CRITERIA.md`](RELEASE_CRITERIA.md). The old sprint board is sprint scratch, kept in [`docs/archive/plans/board.md`](docs/archive/plans/board.md). A pane or other user-facing pull request needs a [`DEFINITION_OF_DONE.md`](DEFINITION_OF_DONE.md) level-6 artifact.

## Principles

The module flag is `enabled` in the module manifest, default `false`. Tests that migrate a module use a throwaway `*_eval` database and do not connect to port 5450 or 5452. Owner-isolation is a separate Sprint 1 item.

1. **Intelligence should be accessible.** Useful memory runs on a machine the person already has.
2. **Computation should be purposeful.** SQL, deterministic code, lexical search, embeddings, and the graph before a general-purpose LLM.
3. **Memory belongs to its owner.** One owner's delete does not remove another owner's rows. `tests/integration/test_owner_delete_isolation.py` locks that.
4. **Intelligence should be inspectable.** A derived row points at its evidence.
5. **Complexity should be optional.** The core answers with every optional module off.
6. **Claims need evidence.** A number without a source file is not a result. Where there is no measurement, write **not measured yet**.
7. **The community has a voice.** Discussions for design. Issues for bugs and tasks.

## Rules for every change

- **Module flag defaults off.** The flag is `enabled` on the manifest entry. `ManifestModule.enabled` defaults to `False` in `src/hermes_librarian/librarian_install.py`. New behavior merges dark. Turning it on waits for that module's benchmark file, and the flip is its own commit. If the manifest loader renames the field, that pull request updates this paragraph.
- **`*_eval` for evals. `hermes_test` for integration tests.** Do not use port 5450. Do not write `hermes_memory_installed` on port 5452, and do not point pytest or an eval at it. Do not pass `--reuse-dsn`.
- **Tests first.** Write the failing test, then the change. Property tests need no database: `pytest tests/property -q`.
- **Migrations take the next free V number.** `ls sql/migrations/V*.sql` and add one past the highest file. On this tree the highest file is `V30`, so the next file is `V31` until another pull request takes it. `V4` and `V5` were never used. Do not fill those holes. Re-check the directory at merge. The SQL is idempotent (`IF NOT EXISTS`, advisory locks, `CREATE OR REPLACE`). `sql/init/` is first-boot compose only.
- **No raw text in shadow tables.** A derived or shadow row stores a short summary plus a hash, and the ids it came from. `retrieval_shadow.query_key` is a 16-byte hash, not the query (`sql/migrations/V20__retrieval_shadow.sql`). `work_event` stores `summary` and `content_hash`, not the raw tool output (`sql/migrations/V23__work_memory.sql`). Do not paste turn text into an eval JSON.
- **Ray merges.** Do not push to `main` on `rubyrayjuntos/hermes-librarian`. Do not move tags. A red required check blocks merge.

## Local setup

The plugin install and the test server are different databases.

### Plugin install, the front door

`hermes-librarian-install` is the install command. From a clone it pins `origin/main` (not the uncommitted tree, and not the old `v0.1.0` tag). It refuses the database on `:5450` / `hermes_memory` unless `--reuse-dsn` is passed. Do not pass that flag. With `--yes` it brings up `127.0.0.1:5452` / `hermes_memory_installed` and writes the Hermes home (`~/.hermes`). Do not hand-edit those files, and do not print the password it stores.

```bash
git clone https://github.com/rubyrayjuntos/hermes-librarian.git
cd hermes-memory
python3 -m pip install -e '.[dev]'
hermes-librarian-install --yes
```

That install runs the pinned `origin/main`, so it does not load the branch you are editing. The branch under test is the editable install plus pytest, against `hermes_test` below. `--ref HEAD` installs a local commit, and it is still the database on port 5452. Tests do not use that database.

`docker compose up` in this repo publishes port **5450** and database `hermes_memory`. Do not use that port. Do not start that compose file for tests or for an install.

### Test database

The integration job in `.github/workflows/ci.yml` builds `docker/Dockerfile` and starts it as database `hermes_test` on port 5432. Use that shape. The published port must not be 5450 or 5452.

```bash
docker build -t hermes-memory-postgres:ci -f docker/Dockerfile .
docker run -d --name hermes-pg-test \
  -e POSTGRES_USER=hermes \
  -e POSTGRES_PASSWORD="$HERMES_PG_PASSWORD" \
  -e POSTGRES_DB=hermes_test \
  -p 127.0.0.1:5432:5432 \
  hermes-memory-postgres:ci
```

Set `HERMES_PG_PASSWORD` in the environment for that shell. Do not commit it, and do not copy it from `~/.hermes`.

Python 3.11 or newer. Dependencies are in `pyproject.toml`.

## Running tests

```bash
export PGPASSWORD="$HERMES_PG_PASSWORD"
pytest tests/property -q
pytest -q
pytest tests/integration -q -m integration --override-ini="addopts=" --migrate \
  --dsn "postgres://hermes:{pg_password}@127.0.0.1:5432/hermes_test"
```

`{pg_password}` is replaced from `HERMES_PG_PASSWORD` before asyncpg or psycopg connects. The password stays out of the command line. `PGPASSWORD` is the same value for `psql`. Do not echo either one.

`pytest -q` already excludes integration (`addopts` in `pyproject.toml`). Property tests must pass. Integration tests must pass when the change touches store, ingest, migrations, or deletion. `hermes-memory-verify` is the pipeline smoke check. It is not a reason to point at port 5452.

If the password is rejected, use another throwaway `hermes_test` container and pass `--dsn`. Do not change credentials on a shared database.

## Eval harness and accessibility metrics

Accuracy figures that already exist are recorded in [docs/evals/README.md](docs/evals/README.md), each one cited from its JSON. Accessibility and efficiency (LLM calls, cost, RAM, VRAM, CPU-only, offline, latency, throughput, bytes that leave the machine, per-module gain) are specified in [docs/evals/accessibility-and-efficiency.md](docs/evals/accessibility-and-efficiency.md). That table records each figure with its source file, and a metric with no file stays **not measured yet**; what remains unmeasured is egress and offline behavior for the answer call, the judge call and ingest. Do not fill them in from memory.

Run the harness on an `*_eval` database on the throwaway server:

```bash
export PGPASSWORD="$HERMES_PG_PASSWORD"
python scripts/eval_memory.py \
  --dsn "postgres://hermes:{pg_password}@127.0.0.1:5432/hermes_memory_eval" \
  --json
```

The harness fills `{pg_password}` from `HERMES_PG_PASSWORD` before it connects. Do not put the password in the command, and do not echo it.

`scripts/eval_memory.py` refuses port 5450. It refuses a database name unless `_eval` sits on a word boundary, or the name contains `hermes_release_gate_`. `hermes_memory_eval` is accepted. `hermes_memory_eval_longmemeval_500` is rejected by that check today, because `_` is a word character. The script does not yet refuse port 5452. Do not use 5452 anyway. Create `hermes_memory_eval` on the throwaway server, not on the installed instance.

The JSON includes prefetch latency (`latency_ms`), ingest throughput (`ingest.turns_per_s`, `ingest.drain_seconds`), recall, and a leakage count. It does not include LLM calls, dollar cost, peak RAM, peak VRAM, a CPU-only pass, an offline pass, bytes sent off the machine, or a per-module accuracy gain. Report those as **not measured yet**.

To report a run: commit the JSON under `docs/evals/`, name the machine from the accessibility plan (or write **not measured yet** for a machine that did not run), and cite the file. Do not paste raw turn text. Measure the baseline configuration in that plan first, then one optional module at a time. The module flag stays off until that file shows no named category regressed.

## Labels

Issues carry a `work:` label for the kind of work, an `area:` label when an existing one fits, and routing labels such as `governance` or `needs: maintainer review` where they apply. Do not invent a new label on a single issue to fill a gap; propose taxonomy changes separately so filtering stays meaningful. `good first issue` and `help wanted` are contributor-routing labels with the narrower rules below.

`good first issue` fits when all of these are true:

- The change is one file or one test, and a spec or a roadmap item already names the outcome.
- It does not flip a default, add a migration, or change the installer.
- Done is visible from the test, with no write to `hermes_memory_installed` and no use of port 5450 or 5452.

`help wanted` fits a change that already has a spec and is larger than that, and still does not need the installed database or a secret.

Neither label belongs on an issue that asks for a write to the installed database, a change to `~/.hermes`, or a printed credential. Applying a label is a maintainer action. This section does not ask anyone to take an issue.

## Project management: Deliverables and Tasks

Milestone work is tracked as two issue types. A **Deliverable** is a milestone outcome with acceptance criteria and evidence for release review; it closes only when the maintainer accepts that evidence. A **Task** is a specific piece of work. When a Task is part of a Deliverable, attach it as a sub-issue of that Deliverable instead of leaving the relationship in prose.

Every Deliverable and milestone Task carries the same metadata, so the board can be filtered and audited:

- Issue type (`Deliverable` or `Task`), milestone, and planning status.
- An assignee once the work is claimed or is the next unblocked step. Unassigned Backlog work is not yet claimed.
- `Spec ID`, `Spec URL`, and `Primary KPI` issue fields. The one exception is a release-gate Deliverable that spans criteria rows: it may omit `Spec ID` and `Primary KPI` when its `Spec URL` points at the gate (for example the Beta entry bar) and the issue body says it is the gate.
- A `work:` label, plus an `area:` or routing label when an existing one fits.

Use the Deliverable form for an outcome and the [Agent job form](.github/ISSUE_TEMPLATE/agent-job.md) for a Task. A Deliverable states **Met when** (the acceptance condition), **In scope**, **Out of scope**, **Depends on**, and **Evidence**. An agent job states its goal, limits, rules and **Proof of completion** on about one page. Evidence names the exact artifact paths, the tested commit SHA, the CI run, and the criteria row to update. If an artifact filename carries a date, it is the date of the run; rename it if the run slips instead of backdating evidence. A Deliverable also lists its sub-Tasks.

**Decompose every Deliverable into Task sub-issues before it leaves Backlog.**
Each job, about one pull request, becomes a Task sub-issue with its own goal,
scope, proof and dependencies — not a checkbox in the Deliverable body. Write a
job's full ticket only when it is ready to hand off; until then the Deliverable
lists it with what it waits on.
That is what gives the board card its sub-issue progress bar (for example
0/4, 0%), and it is how progress is read at a glance: a Deliverable card
without a progress bar is not yet decomposed and is not ready. Sub-Tasks
inherit the Deliverable's milestone, labels and trace fields (Spec ID, Spec
URL, Primary KPI, or the documented gate exemption), sit in Backlog until
claimed, and are listed in the Deliverable's Sub-tasks section in dependency
order. Closing a sub-Task records its evidence; the Deliverable itself still
closes only on maintainer acceptance of the whole.

Dependencies are native **blocked by** relationships, not only links in the body. Say explicitly whether a relationship is a hard prerequisite or coordination that does not block starting. Pull requests record hard prerequisites, base branch and merge order, and the tested commit SHA in the template's dependency section; a stacked pull request names the branch it must merge after.

Status means: **Backlog** (not yet ready or claimed), **Todo** (ready, owned, and the next step is clear), **In progress**, **In review** (evidence or a pull request is awaiting review), and **Done**. There is no Blocked status; a blocked issue keeps its status, carries the native blocked-by relationship, and gets a comment naming what it waits on. Reference a Deliverable with `Refs #123` for partial work; use `Closes #123` only when the pull request completes the acceptance condition, and keep the Deliverable open until the maintainer accepts the evidence.

Human gates name their approver in the issue: who authorizes a run over real conversation data or a model endpoint, who observes user-facing behavior for level-6 evidence, and who records the release decision. Authorization comes before the run, and artifacts stay redacted — no private conversation text on GitHub.

Open issues that touch a milestone criterion but sit outside the milestone get an explicit in-scope or out-of-scope decision, linked from the Deliverable they affect. Silence is not a scope decision.

For MVP Beta, Project 6 is the delivery board and the release gate is manual: every Deliverable is accepted against the same candidate SHA, every criteria row is mapped to its evidence at that SHA, and the final decision and remaining gaps are recorded in the release-gate Deliverable and on Project 6 before tagging. The automated release script does not check this gate.

### Spawning an issue from work in progress

When work on an issue reveals that another issue is needed — a defect, a
missing or ambiguous requirement, doc drift, a feature idea, an open
question — follow the spawn protocol in
[GOVERNANCE.md](GOVERNANCE.md#spawning-an-issue-while-working): check for
duplicates and the security route first, classify, create the matching issue
type from its template, link it correctly (sub-issue only for decomposed
acceptance items; otherwise blocked-by or mutual reference), and finish the
creation checklist (type, labels, trace fields or recorded exemption,
classification with evidence, status, origin comment, gate scope decision,
named next step) before considering the spawn done. An issue with an open
implementing/deciding PR is In progress, not Backlog; when that PR merges
and acceptance is met, the issue closes (Done) — closing keyword when merge
alone completes it, otherwise `Refs` and a manual close after the check. The originating issue's
**Discoveries** section (**Stop & escalate if** in an agent job) may give stricter per-issue instructions; follow
those where they apply. Continue the origin issue unless the spawn blocks
its acceptance condition — then mark it blocked and say what it waits on.
Do not expand the origin issue's scope silently, and do not implement around
a missing requirement.

### Sprints

Sprints, the sprint board, Deliverable timeboxes, release criteria issues
and criteria-based PR approval are governed by
[GOVERNANCE.md](GOVERNANCE.md#sprints). Current sprint: Sprint 1 (MVP), 2026-12-19 to 2027-01-02. [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) controls scope and MVP-AC-01–11, with [contract, inventory and source evidence](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md). D1–D6 are #312–#317. D4 verifies standalone API parity; #353 new Hermes adapter/cutover is post-MVP. Keep legacy provider operational. Review inventory before API design; no existing functionality reduction, new integration or paid benchmark. Release status remains in RELEASE_CRITERIA.md; MVP acceptance and Beta publication require separate maintainer decisions.

## Migration and DDL

Beyond the next-free-V rule above:

- Every Cypher statement runs inside a SAVEPOINT. A failed statement rolls back to the savepoint and does not poison the transaction.
- AGE 1.6 has no `ON CREATE SET` / `ON MATCH SET`. MERGE on the key, then `SET`. Keep the merge key out of the SET map.
- Batch MERGEs (at least 50 per transaction).
- Vertex ids that cross into JavaScript are strings (bigint precision).
- Build HNSW indexes after a bulk load, not before.
- Dynamic SQL identifiers go through `psycopg.sql.Identifier`. Do not concatenate identifiers into Cypher or SQL.

## Project structure

| Path | Purpose |
|------|---------|
| `src/hermes_librarian/provider.py` | `HermesLibrarianMemoryProvider` |
| `src/hermes_librarian/config.py` | Config resolution: yaml, then env, then defaults |
| `src/hermes_librarian/librarian_install.py` | Install front door, including `ManifestModule` |
| `src/hermes_librarian/embed.py` | Embeddings. In-process fastembed by default. 768 dimensions. |
| `src/hermes_librarian/store.py` | SQL and Cypher. Savepoints on Cypher writes. |
| `src/hermes_librarian/ingest.py` | Document and codebase indexing |
| `sql/migrations/V*.sql` | Live schema. Idempotent. |
| `sql/init/` | First-boot compose only. |
| `docker/Dockerfile` | AGE PG17 1.6 plus pgvector. Tests and the installer use this image. |
| `docs/contributing/adding-a-module.md` | How to add a module without editing the core |
| `docs/superpowers/specs/2026-12-04-module-manifest-contract.md` | Manifest field list |
| `modules/reference/` | Reference module. Lands with `cursor/manifest-loader`. Not in this tree yet. |
| `docs/` | Map in [`docs/README.md`](docs/README.md) |
| `docs/map.yml` | Every document with its piece, type and state. Add a new document here in the same change. |
| `docs/archive/` | Finished, superseded or rejected documents. Pointer stubs are not left at old paths. |

Where a new document goes is set by "Where documents go" in [AGENTS.md](AGENTS.md). A document under `docs/superpowers/` is current unless `docs/map.yml` says otherwise; new documents do not go there.

`docker-compose.yml` publishes `127.0.0.1:5450`. That port is out of scope for tests and for the install.

## Branch flow

`main` on `rubyrayjuntos/hermes-librarian` is the branch Ray merges into. Contributors do not push it.

Work is claimed on GitHub issues: assign the issue and move it to Todo or In progress when you start. Name the criteria row in the pull request when the change touches one (for current MVP, cite `MVP-AC-01`–`MVP-AC-11` and CAP IDs; legacy IDs refer to historical evidence). Interface sketches in [`docs/archive/plans/v0.1.md`](docs/archive/plans/v0.1.md) are historical. Live contracts are the code and `HERMES_MEMORY_SPEC.md` §2–4.

`main` is the only durable branch. Every other branch is throwaway: one branch per pull request, named `<type>/<issue>-<slug>` (for example `fix/245-turn-attribution`, `docs/262-beta-gate`), branched from current `main`, and deleted when its pull request merges. Agents follow the same rule — no long-lived agent branches, no stacking work for a second issue onto a merged branch, and no pushing `stash/*`, `local-sync/*`, or snapshot branches. Work that is not on `main` is not done; if a branch holds unique unmerged work, it gets a pull request or an issue recording what is unique and why, before anyone deletes it.

Deletion is automatic. The [`branch-cleanup`](.github/workflows/branch-cleanup.yml) workflow purges the head branch when a same-repository pull request merges, after re-verifying the merge, the head SHA, and that no open pull request still uses the branch. Enable **Settings → General → Pull Requests → Automatically delete head branches** as well; whichever fires first wins and the other is a no-op. The weekly sweep (Mondays 09:00 UTC) is the backstop for squash merges and branches the merge-time purge leaves behind: it deletes branches reachable from `main` or matching a merged pull request's head, and only reports stale unmerged branches — those are never auto-deleted. Unmerged `wip/*` is exempt from the sweep, along with `release/*`, `gh-pages`, protected branches, and any branch with an open pull request; a merged `wip/*` head is purged like any other throwaway. A scheduled sweep only reports unless the repository variable `BRANCH_CLEANUP_DELETE` is `true`; deletion also runs when someone starts the workflow manually with **delete** enabled.

External contributors use a fork:

```bash
gh repo fork rubyrayjuntos/hermes-librarian --clone
git remote add upstream https://github.com/rubyrayjuntos/hermes-librarian.git

git fetch --all --prune
git checkout main && git pull --ff-only upstream main
git checkout -b fix/my-thing
```

Push the feature branch to the fork and open a pull request against `upstream` `main`. Updating the fork's own `main` after `git pull upstream` is fine. Pushing that history to `rubyrayjuntos/hermes-librarian` `main` is not. `git push origin main` in the fork snippet is the fork, and only after you have checked that `origin` is the fork.

Do not push `stash/*`, `local-sync/*`, or snapshot branches. If the pull request is behind, rebase onto `upstream/main`.

## Pull requests

1. Fork, branch from `main`, write the test first.
2. Property tests pass. Integration tests pass when the change touches the database.
3. Fill in the pull request template. No secrets in the description. See [SECURITY.md](SECURITY.md).
4. Ray merges. The merged head branch is purged automatically at merge time; the weekly sweep above removes anything left behind.

## Code style

- Python 3.11+
- Type hints preferred
- The write path stays non-blocking (queue plus a background task)
- Do not block the agent loop

## Known limitations

- Pattern extraction in `legacy/scripts/graph_extractor.py` misses entities the regex does not match. That script is not the shipped path.
- AGE has no `ON CREATE SET` / `ON MATCH SET`. Use MERGE, then SET.
- `interval '%s hours'` becomes 1 hour in psycopg. Use `%s * interval '1 hour'`.

See [docs/age-quirks.md](docs/age-quirks.md).

## License

By contributing, you agree your contributions will be licensed under MIT.

## Ready for implementation

Start with one canonical GitHub issue. Record rationale, scope, exclusions, dependencies, acceptance checks and the evidence destination. Include an allowed and a withheld example for memory changes. Follow [governance](GOVERNANCE.md) and [cumulative risk checks](docs/ops/pr-validation.md).

| Primary purpose | Required record |
|---|---|
| Feature | Vision outcome (V1–V6), KPI, feature request, explicit review decision and roadmap objective before coding |
| Existing commitment | Approved decision or roadmap item and scoped issue. Reopen review if behavior exceeds that approval. |
| Defect | The accepted requirement it violates (spec/criteria ID), affected KPI and release row, expected and observed behavior, impact, reproduction or investigation plan, and a regression test. No requirement covering it means missing requirement: decision record first, per [governance](GOVERNANCE.md). |
| Engineering improvement | Justification, verification and unchanged product behavior |

For every changed invariant cite a Hypothesis property or justify an alternative, such as a restart or concurrency test. Pure properties must run offline without a database. Keep database properties in the isolated integration tier. Include deliberate examples for boundary cases. Generator frequencies diagnose reach, never correctness. Disclose post-hoc floors and version sensitivity.

## Review and closure

Use the PR template. An editorial fix can use no KPI claim, manual verification and short reasons for irrelevant fields. Keep risk selections cumulative. Describe reversal in the summary. For each KPI use accumulated for supporting evidence only, measured for a complete defined measurement and achieved for a measured result meeting its target. Record denominators, units, failures and exclusions. Update VISION_TRACKER.md for measured or achieved rows. For accumulated evidence cite an existing tracker entry and justify no change or update the tracker. Keep performance and stewardship separate.

Before merge link discoveries to issues or document reason and revisit trigger. Separate observed symptoms from inferred causes and retain reproducible probes for causal claims. Name affected release gates and document unresolved checks. Reviewers verify evidence and approval independently. After merge record the revision, disposition, remaining checks and evidence links on the issue. Reconcile roadmap and tracker when results arrive. Keep unresolved work visible.
