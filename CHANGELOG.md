# Changelog

All notable changes to this project will be documented in this file.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/).

## [Unreleased]

### Fixed
- **Removing one note no longer deletes every note in the list.** When Hermes removes a saved note, it tells the memory provider with an empty text and puts the removed note in the details (the full note as previous_content, plus the short search text as old_text). The Hermes plugin and the Castellan core looked only at the empty text, so the delete matched every note of that owner and list. Now a removal deletes only the note whose text equals previous_content. If only the search text is present, it deletes only when exactly one note contains it; with no match or several matches it deletes nothing and logs how many matched, never the text. A caller that passes the note text directly keeps the earlier substring behavior, except that empty or whitespace-only text now deletes nothing, including in the store function itself, so removal requests queued before the upgrade and replayed afterwards cannot wipe a list. Other owners and the other list are never touched.

## [1.9.0] - 2026-12-22

**The Castellan MVP release.** The sprint contract (#310) redefined the product as castellan-mem (the standalone memory core) + castellan-api (a thin, capability-derived functional interface) + castellan-adapter (per-endpoint shims; Hermes is the current adapter, and its cutover is post-MVP work). The maintainer accepted the MVP on 2026-12-22, with acceptance recorded on the D6 issues (#350, #351), after the extraction below reached paired proto-benchmark parity with the legacy provider: 500/500 exact retrieval matches at $0 of paid evaluation. v1.8.0 remains the frozen benchmark baseline; no new LongMemEval run was made for this release, and the existing totals (403/500, 331/500, 369/500) were re-verified offline from the committed artifacts instead. The version sites were set to 1.9.0 in #330, and RELEASE_CRITERIA was rewritten for the Castellan MVP bar in #379 (D6-T2, #348).

Release scope: #212, #213, #214, #215, #216, #217, #218, #219, #221, #222, #223, #235, #236, #237, #238, #239, #240, #241, #244, #246, #247, #248, #249, #252, #256, #257, #267, #268, #285, #286, #290, #292, #301, #311, #313, #322, #324, #329, #330, #331, #332, #333, #334, #343, #348, #352, #354, #355, #356, #357, #358, #359, #360, #361, #362, #363, #364, #365, #366, #367, #368, #369, #370, #371, #372, #373, #374, #375, #376, #377 and #379, merged after v1.8.0. Eight of these numbers (#235, #313, #322, #324, #331, #333, #334, #348) are the tracking issues the work was done under; the rest are pull requests.

### Added (Castellan core extraction, D3)
- **The memory core is now a standalone `castellan` package**, extracted from the Hermes provider under #334 with function bodies preserved, differential property tests against the legacy implementation, and matched real-store integration tests at every step. Foundations: embedded open and storage boundary (#358), the standalone embedding engine (#360), model-stamped vector storage and ANN (#361), and the warm-up lifecycle (#362).
- **Retrieval extraction:** token budgeting and evidence rendering (#363), lexical/recency fusion and adaptive retrieval (#364), the hybrid claim store and MMR (#365) with `retrieve_hybrid` orchestration (#366), and quantity routing and aggregates (#367, #368).
- **Prefetch and indexing extraction:** prefetch assembly and configuration binding, CAP-032 (#370), and the document indexing pipeline, CAP-025 (#371).
- **Write-path extraction:** the ingestion write path with its stages inline (#373) and the extraction jobs cluster — worker, publish, model client and work capture (#374).
- **Stewardship and graph extraction:** decision capture, maintenance operations and close (#375), and graph expansion, memory tool semantics, inspection and modules (#376).
- **Acceptance evidence (PR 7, #377):** a core boundary audit, a standalone lifecycle test, frozen-fixture byte parity through the public API, the B/B coverage matrix, and the offline LongMemEval artifact check wired in as a script and test.

### Added (Castellan API, D2)
- **Capability-derived API contract** proposed in #355 (under #313), with the first castellan-api operations and a shared packer in #332.
- **Real-store conformance foundation** in #356, built for the conformance suite tracked in #322.
- **API binding:** semantic prefetch and embedding-on-remember bound to the Castellan API in #372, covering the D2-T3 exposure work in #324. The remember-path embedding work was tracked in #333; its receipt-table remainder was dispositioned at D5 as a documented limitation and stays open as sprint-eligible backlog.

### Added (benchmark tooling)
- **Standalone rapid proto-benchmark CLI** with MLflow tracking (#359). By maintainer ruling this zero-cost benchmark is the validation proxy for this release in place of a new paid LongMemEval run.

### Changed (MVP contract, governance and CI)
- **MVP contract:** the Castellan MVP shape was adopted and the v1.8.0 benchmark baseline frozen in #311; sprint scope, acceptance and capability preservation were reconciled in #352; the capability and lifecycle inventory was independently reconciled in #354 (under #343); sprint-contract document drift was reconciled in #357 (under #331); and the D1 drift classification with artifact re-verification against v1.8.0 landed in #329.
- **Governance and delivery workflow:** the memory-core decision, stewardship baselines and community governance were adopted in #216; a dependency-aware delivery workflow in #267; the traceability authority stack and issue classification in #268; Deliverable decomposition into Task sub-issues required in #285; the two-week sprint system, with the Deliverable as sprint unit, in #301; spec fragments with generated views (ADR-005) in #290; an issue spawn protocol for agents in #292; PR types and risk-based CI routing proposed in #218; GOV-13 evidence reconciliation in #236; GOV-14/15/18 PR routing, readiness definitions and invariant evidence in #237; advisory feature intake automation in #241; roadmap status and issue handoff clarified in #240; and the information fidelity policy recorded in #239.
- **Design baselines:** the HEAMS stewardship comparison spec, proposed and not built (#214); HM-00B core custody, authority and deployment boundaries (#217); the HM-00D.1 Hermes behavioral characterization baseline (#223); the HM-00E.1a offline custody protocol and harness (#238; its review is tracked in #235); the Castellan-mem banner (#219); and the LME RUNBOOK corrected to the current `full_span_cap` default of 8 (#221).
- **CI:** the governance PR classifier status is now reported and the pgvector image build's apt SSL error is fixed (#369); throwaway branch heads are purged when their pull request merges (#286).

### Added (decision log and stewardship follow-ups)
- **Write protection, Batch 1** (#244): the first Castellan-mem batch protecting writes.
- **Isolation matrix and owner-leakage property suite**, with the README trust boundary (#213).
- **Decision log evidence barrier** (#246): sequence numbers, gap detection and a `barrier()` evidence point; **durable gap state** via audit control rows (#247); **`m` on every row**, bounded `src`, `latency_ms` and `n_targets` on delete (#248); and an **explicit gap acknowledgement** audit row (#249).
- **M1 completion and V30** (#252), the **stewardship consolidation** — correct-refuses ambiguity, span-ref `src`, `metrics.compute` (#256), and the **cancellation sweep** with a 10 ms floor (#257).

### Added (HM-00C, #222)
- **Castellan Core embedded lifecycle (provisional).** New `castellan` package: explicit configuration, an in-memory authority policy with grants and revisions, and async open/close on the existing `Store`. Open verifies the full V1–V29 migration set and never applies migrations. No memory operations and no contract conformance are claimed. See `docs/specs/memory-core/v0.1/embedded-lifecycle.md`.

### Added (decision log follow-up, still off by default, #215)
- **Owners are pseudonymized at capture.** With the log on, `owner` and `scope_id` hold a keyed hash (install key outside the database, per-owner salt in the new V29 `decision_log_owner_salt` table) and rows carry `key_version` 1. Deleting an owner's salt makes their rows unlinkable while the chain still verifies. If the key can't be loaded, the log stays off rather than store raw owners.
- **`meta` is an allowlist**: fixed keys, and strings only from fixed values; anything else is dropped and counted (`meta_dropped`).
- Events discarded when the circuit breaker trips are now counted (`discarded_on_trip`), and a lock that could deadlock on a trip from inside `emit` is now re-entrant.

### Added
- **Decision log stub (off by default, #212).** V28 adds `decision_log`, an append-only, hash-chained, per-owner record of what was stored, recalled, dropped, corrected and deleted: ids, counts and reason codes only, never memory content or query text. Turn it on with `decision_log: true` (or `HERMES_LIBRARIAN_DECISION_LOG=on`); turn it off the same way. When on, hooks never block or fail recall: they drop entries into a bounded queue, a background writer appends them on its own connection, and a circuit breaker switches logging off for the process if drops, writer errors, lag, hook time or table size cross their limits. Recall output is identical with the log on, off or broken. V28 is additive only: older releases still start on an upgraded database, and rollback is dropping the one table. Each row also reserves a scope envelope (tenant, subject, owner, scope kind and id, chain partition, event id, key version, anchor epoch); this release writes only a single local tenant and personal scope, and has no tenant logic. This is plumbing for later audit, sync and opt-in research features, which are not built yet (`OC-PROD-3`).

## [1.8.0] - 2026-12-17

**The rename release.** The plugin is now **The Hermes Librarian** everywhere: package `hermes-librarian`, provider id and plugin directory `hermes-librarian`, and the GitHub repository `rubyrayjuntos/hermes-librarian`. This release also fixes all ten findings (F1 to F10) from the automated install/uninstall lifecycle test, adds a working upgrade command, and hardens the CI supply chain. Retrieval, ranking and defaults are unchanged from v1.7.2, so the published LongMemEval-S scores still apply.

Unofficial plugin for Hermes Agent. Not affiliated with or endorsed by Nous Research.

Release scope: #200, #201, #202, #203, #205, #206, #207, #208, #209 and #210, merged after v1.7.2.

### Upgrading from v1.7.x or earlier (read this first)
- **Back up the database first** (#206). The upgrade backs up `config.yaml` but not your memories: `docker exec hermes-memory-postgres-installed pg_dump -U hermes -Fc hermes_memory_installed > ~/hermes-librarian-backup-$(date +%Y%m%d-%H%M%S).dump`. Restoring is manual; see the README Upgrade section.
- **Then upgrade with one command.** Activate the virtual environment you installed the CLI into (the v1.7.2 README used `~/hermes-memory-cli`), then:
  ```bash
  pip install "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.8.0"
  hermes-librarian-upgrade          # --dry-run shows the name migration first
  hermes gateway restart            # if you run the Hermes gateway
  ```
  `hermes-librarian-install --yes` does the same. Running either again changes nothing more.
- **What the upgrade renames.** `memory.provider: hybrid-age` becomes `hermes-librarian`; the `hybrid_age:` config block becomes `hermes_librarian:`; `HERMES_LIBRARIAN_*` variables are added beside your `HYBRID_AGE_*` ones with the same values; the plugin moves to `~/.hermes/plugins/hermes-librarian`; the setup skill, install folder and install record move to their new names. Each `config.yaml` is backed up beside itself first (mode 0600).
- **What does not change.** Your memories stay in the same database (`hermes_memory_installed` on `127.0.0.1:5452`). Docker image, container and volume names, database names and the schema are unchanged. No new migration (latest is still V27, byte-identical to v1.7.2).
- **Old names keep working, with a warning.** `hybrid-age` is still a registered provider id, `HYBRID_AGE_*` and `hybrid_age:` are still read with a one-time deprecation warning, the `hermes-memory-*` commands are aliases that print a rename warning, `import hermes_memory` works through a shim package, and `~/.hermes/plugins/hybrid-age` is kept as a real copy of the new build so a profile that still names it keeps loading. These aliases are deprecated; plan to switch to the new names.
- **Old GitHub URLs redirect.** Existing `pip install git+https://...` lines and clones that use the old repository name keep working; update a clone with `git remote set-url origin https://github.com/rubyrayjuntos/hermes-librarian.git`.
- **Breaking: `hermes-librarian-upgrade` no longer moves data between databases.** The old `hermes-memory-upgrade --from-dsn/--to-dsn` failed from a `pip install` anyway (F8, #194); it now exits with a pointer to `hermes-librarian-migrate`.
- **Known limit for older installs:** uninstall can restore your previous `memory.provider` (F1) and your own values for installer-managed keys (F6) only if the install recorded them, which starts with this release. An install made before v1.8.0 that you uninstall without re-running the v1.8.0 installer still gets `memory.provider: built-in`.

### Changed
- **One name everywhere (#202):** distribution and import package `hermes-librarian` / `hermes_librarian`; provider id, plugin directory, entry point and `plugin.yaml` name `hermes-librarian`; config block `hermes_librarian:`; env prefix `HERMES_LIBRARIAN_*`; commands `hermes-librarian-*`; skills `hermes-librarian` and `hermes-librarian-setup`; install record `hermes-librarian-install.json`. A fresh install writes only the new names and sets `memory.provider: hermes-librarian`.
- **GitHub repository renamed (#207):** now `rubyrayjuntos/hermes-librarian`. Repo links in the docs, skills, installer messages and scripts use the new name. The README and RESULTS.md no longer say the repository is still `hermes-memory` (#210), and the README's developer setup now changes into the `hermes-librarian` clone folder.
- **README Upgrade section (#202, #206):** the upgrade route above, with the database backup step first.

### Added
- **`hermes-librarian-upgrade` (#202; fixes F8, #194):** upgrades an existing install and, when it finds a pre-1.8.0 `hybrid-age` install, moves it to the new names as described above. `--dry-run` shows the migration without changing anything.
- **Compatibility layer (#202):** the provider id, env, config, command and import aliases listed above.
- **Launch posting workflow (#201):** `.github/workflows/launch.yml` and `scripts/launch/launch_post.py` render and, only when the repository variable `LAUNCH_LIVE` is `true`, post announcement copy from `launch/`. Dry run by default; every file in `launch/` ships with `enabled: false`. Maintainer tooling only; it does not change the plugin.

### Fixed
- **Uninstall restores your `memory.provider` (F1, #205):** before the first install (and before the rename migration) the installer records each config's `memory.provider`. Uninstall restores it while the value is still ours, removes the key if it was absent, and leaves a provider you changed later alone.
- **Install no longer starts a gateway you never ran (F10, #205):** install runs `hermes gateway status` and restarts the gateway only if one is running; otherwise it prints a hint to restart later.
- **Install from a Release wheel (F2, #209):** the installer accepts a `.whl` that pip recorded as a `file:` URL, and says what to do when that file is gone.
- **Full uninstall removes what install created (F5, #209):** the `librarian` profile (kept if you edited its `SOUL.md` or `config.yaml` or put your own data in it), the empty `profiles/`, `plugins/` and `run/` folders it created, and the Postgres image if it was not there before. `--keep-db` keeps the image and profile.
- **Uninstall restores your own values (F6, #209):** before the first install, the installer records any values you already had for the keys it manages (mode 0600 `hermes-librarian-preinstall.json`); uninstall puts them back.
- **Config comments survive (F7, #202, #209):** install, upgrade and uninstall edit `config.yaml` line by line, and comments and layout are put back after `hermes memory setup` rewrites the file. The installer no longer runs `hermes config set plugins.enabled` (memory providers load through `memory.provider`).
- **Embedding model cache (F9, #209):** the fastembed model is cached under `~/.hermes/hermes-librarian/models` instead of `$TMPDIR` or `~/.cache/huggingface`, so a reboot does not trigger a new download, and full uninstall removes it.
- **Uninstall cleans up after the rename (#202):** removes both the new and the pre-1.8.0 plugin and skill directories, config blocks, env names, state files and the config backups written by the rename migration, and restores the saved plugin lists.
- **LongMemEval export accepts new runs (#208):** `lme_publish_results.py export` refused every run made since #184 because the harness writes `quantity_aggregate_routes` as a list. The manifest check now accepts short lists of short one-line scalars; nested objects, long strings and long lists are still refused. Eval tooling only.

### Tests and CI
- **Install lifecycle CI with no known findings (#205, #209):** the `install lifecycle (fresh)` and `install lifecycle (upgrade)` jobs install the way a user does, uninstall, and compare `~/.hermes` with the baseline. `KNOWN_FINDINGS` in `scripts/ci_install_lifecycle.py` is now empty; any new difference fails CI. The upgrade scenario starts from a v1.6.0 install.
- **Migration immutability (#202):** a test keeps V27 byte-identical to v1.7.2 so upgrades pass the checksum check.

### Security
- **Supply-chain hardening (#200):** every GitHub Action in `.github/workflows` is pinned to a full commit SHA with a version comment, and the Docker images are pinned by multi-arch index digest (`apache/age:release_PG17_1.6.0`, and `edoburu/pgbouncer:v1.23.0-p1`, which replaces the `1.23.0` tag that Docker Hub does not have). The tag release check installs only pytest from the hash-pinned `.github/requirements/release.txt` (`--require-hashes`) with a read-only token; only the publish job gets `contents: write`. `pr-review-autofix.yml` passes the workflow_run branch name through `env:`. `tests/test_workflow_fork_gates.py` checks all of this. Private vulnerability reporting is enabled.
- **opencode action pinned to github-v1.2.28 (#203)** (`17b79f4`): v1.2.25 nested `actions/cache@v4` by tag, so the `review` and autofix jobs failed once SHA pinning was required. v1.2.28 nests `actions/cache@0057852` (v4.3.0) and is otherwise identical. `tests/test_workflow_fork_gates.py` allows only composites whose nested actions were checked.

### Not in this release
- The decision log, scopes and evidence pack are design work only; they are not built and will come in a later release.

## [1.7.2] - 2026-12-15

Patch release. v1.7.1 was tagged, but its GitHub Release was not published: the release check found pull requests merged after v1.7.0 missing from the v1.7.1 changelog section (#186, #187, #189, #190). The v1.7.1 tag is not moved; v1.7.2 ships the same code plus the changes below.

### Fixed
- **Offline tiktoken no longer breaks the import (#196, #197, F3; contributed by @seuthootDev):** when `tiktoken.get_encoding("cl100k_base")` cannot download the encoding (offline or firewalled), `hermes_librarian.tokens` logs one warning and uses the character estimate (`len // 4`) instead of raising. `tests/test_install_failure_paths.py::test_tokens_import_survives_an_offline_tiktoken` is no longer `xfail`.
- **Uninstall restores the Hermes plugin lists (#198):** install saved nothing about `plugins.enabled` and `plugins.disabled`, which `hermes config set` replaces, so after uninstall `plugins.enabled` still listed `hybrid-age` and `plugins.disabled` still listed `pgvector`. Install now saves both lists (plugin names only) to `~/.hermes/hermes-memory-plugins-before.json` before changing them, and both uninstall variants restore them. Without that file, uninstall removes only those two entries. A full uninstall also removes `~/.hermes/compose/hermes-memory-installed.yml`, and both variants remove `~/.hermes/hermes-memory/` when empty.
- **Postgres image build over HTTPS (#198):** `docker/Dockerfile` installs `ca-certificates` and switches the PGDG apt source to HTTPS, so the build does not need plain HTTP.

### Changed
- **README install steps (#198):** install into a virtual environment (`python3 -m venv ~/hermes-memory-cli`) because `pip install` into the system Python fails with PEP 668 on Debian and Ubuntu; prerequisites now name Docker Compose v2, permission to run `docker` without `sudo`, and a chat model with a context window of at least 64K tokens. The first-run embedder download is about 550 MB (measured on a clean Debian 13 install), not about 100 MB; tiktoken's encoding is about 1.7 MB. The uninstall section lists what uninstall leaves (Docker images, model caches, the pip-installed commands, lost `config.yaml` comments) and how to remove the CLI.
- **Launch hygiene (#192):** `SECURITY.md` notes what old git history holds (no live credential; history is not rewritten, by choice); the README says hermes-memory runs locally after a one-time model download; `tests/test_workflow_fork_gates.py` locks the fork gates on the issue and review workflows. Docs and tests only.
- **Per-question LongMemEval verdicts (#195):** one result file per gap-ladder rung under `docs/evals/longmemeval/500_run/artifacts/committed/results/`, so the headline scores 0.806 (403/500, `span_w400_f8_uncut`) and 0.738 (369/500, `span_w400_f8_gpt4o`) can be recomputed. Data only.

### Included from v1.7.1 (tagged, no GitHub Release)
- **`memory_search` follows `span_chars` and `span_window` (#191):** see [1.7.1] below.
- **Docs and tests merged after v1.7.0 and before v1.7.1:** RESULTS.md says hermes-memory is an unofficial Hermes plugin (#186); harness-agnostic MCP design spec, a proposal and not built (#187); pre-announcement cleanup of the package description, a stale Ollama note and leftover personal strings, plus the autofix fork gate (#189); automated install/uninstall lifecycle test, plan and findings (#190).

## [1.7.1] - 2026-12-15

### Fixed
- **`memory_search` follows `span_chars` and `span_window`:** the tool rendered each full span as the first 600 characters of the turn, ignoring the v1.7.0 defaults (`span_chars: 400`, `span_window: match`). It now passes the same `span_chars` and match-window settings to `format_span_injection` as the prefetch block, so its spans are the `span_chars`-long window around the best query match (`span_window: head` gives the first `span_chars` characters). No new flag. The published LongMemEval-S scores are unchanged: they measured the injected prefetch block, not the tool. Regression tests: `tests/test_memory_search_span_window.py`.

## [1.7.0] - 2026-12-15

Release scope: #176, #177, #178, #179, #180, #181, #182, #183, #184 and #185, merged after v1.6.0 (`bd8d101`).

### Release scope
- **Upgrade:** no new migration since v1.6.0 (latest is V27). `hermes-memory-install` writes the same `hybrid_age:` keys as before; the span settings below are not written, so an install keeps the new defaults.
- **Defaults changed:** `span_window` is `match` (#179); `full_span_cap` is 8 and the new `span_chars` is 400 (#185). `span_window: head`, or `full_span_cap: 4` with `span_chars: 600`, restores the earlier rendering. `quantity_aggregate`, `lexical_arm`, `recency_rrf`, `question_routing`, `hybrid_excerpts`, `adaptive_k`, `neighbor_radius`, `neighbor_source` and `pointer_promote` stay at their off defaults.
- **LongMemEval-S:** today's default scores 0.782 (391/500) with the 500-token answer limit and 0.806 (403/500) without it, against 0.716 (358/500) and 0.730 (365/500) for the previous default; paired +0.066 [+0.036, +0.094] and +0.076 [+0.048, +0.106]. With a `gpt-4o` reader, 0.738 (369/500), the like-for-like comparison with Zep's self-published 71.2%. Source: [`2026-12-15-gap-ladder.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json); details in [`docs/evals/longmemeval/RESULTS.md`](docs/evals/longmemeval/RESULTS.md).

### Changed
- **Default changed (Ray, 2026-12-15): 8 full spans of 400 characters** (`full_span_cap: 8`, new `span_chars: 400`) instead of 4 of 600, inside the same 1080-token cap. Judged on LongMemEval-S (500 questions, Sonnet 5 reader, `gpt-4o-2024-08-06` judge, gap ladder rungs `main` and `span_w400_f8`): 391/500 vs 358/500, paired +0.066 [95% CI +0.036, +0.094], no question type down; with Sonnet's 500-token answer limit lifted 403/500 vs 365/500, +0.076 [+0.048, +0.106] (single-session-assistant 47 → 45, every other type level or up); with a `gpt-4o` reader 369/500 vs 345/500. The free proxy rule had rejected this arm on answers outside the window (6 lost, 36 gained); the judged run overturned it. Abstention 28/30 (was 30/30). Source: [`2026-12-15-gap-ladder.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json); all 500 blocks of the shipped defaults are byte-identical to the judged arm (`verification`). `full_span_cap: 4` and `span_chars: 600` restore the earlier rendering (byte-identical, tested).
- **Default changed (Ray, 2026-12-14: "you choose the best defaults, but I will be suspicious of neither"): `span_window` now defaults to `match`; `span_window: head` restores the first-600-character rendering. `neighbor_radius`, `neighbor_source`, `pointer_promote` and the other off-by-default flags stay off. combo_sqlk2_window was not chosen because single-session-assistant turn recall falls 0.8036 -> 0.7321 and single-session-user 0.9688 -> 0.9453; pointer_promote was not chosen (mean turn recall 0.7354 -> 0.6653) ([`2026-12-14-sprint9-packer-flower-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json), `phases`). Decision 30 free half holds for match_window: `injected_but_wrong_gold_alternates` is 0 by construction (it renders no aggregate line or current/previous block, the same reading as the adaptive_k judged summary), and per-type mean turn recall is unchanged with 0 questions down in every type: knowledge-update 0.8194, multi-session 0.6743, single-session-assistant 0.8036, single-session-preference 0.7444, single-session-user 0.9688, temporal-reasoning 0.6033 (same file, `phases.match_window.completeness_by_type` and `turn_recall_moves_by_type`). The answer falls inside the rendered window for 10 of the 12 past-window questions (2 at base); across all 500, 9 questions gain the answer in a rendered window and 0 lose it (same file, `phases.match_window`). **The judged-run half of Decision 30 is NOT run** (no paid judged run exists; no credits spent). It needs a cheap judged run on the 141 of 500 questions whose injected bytes change (traces sprint9_base vs sprint9_match_window), estimated at about $0.58-$0.59 (derived: $0.004147 per question from 2026-12-13-sprint7-adaptive-gap-judged.json, $0.493555/119; $0.004172 from 2026-12-13-sprint7-adaptive-sessions-judged.json, $0.642539/154) once Ray adds credits.

### Added
- **Free reranker check** `lme_rerank_exit.py`: a local MiniLM-L6 cross-encoder (fastembed, no LLM) sorts the top 48 vector candidates; vector top-N vs reranked top-6/8 replayed offline with a rule fixed before the run (spec [2026-12-15 reranked deeper pool](docs/superpowers/specs/2026-12-15-rerank-deeper-pool-design.md)). Not run; no runtime change.
- **Gap ladder runner** `lme_gap_ladder.py`: six rungs (no memory, main, cap 4000, oracle, and main/oracle with a `gpt-4o` reader), each changing one decision, with paired deltas fixed before any run (spec [2026-12-15 gap ladder](docs/superpowers/specs/2026-12-15-gap-ladder-design.md)) and a "Where the gap comes from" table on [RESULTS.md](docs/evals/longmemeval/RESULTS.md). Paid commands refuse without `--confirm-spend` and stop at `--max-usd`; `run-schedule` runs eight steps in priority order inside Ray's $14.92 budget (stops at $14.42), including an 8-spans-at-400 experiment rung and a quantity-aggregate stack that reuses verdicts for byte-identical blocks. Not run; no runtime change.
- **Eval-only span-width arm** `lme_span_width_exit.py`: 300-character full-span windows with 4, 6 or 8 full spans against main, inside the same 1080 cap, with a rule fixed before the run (spec [2026-12-15 span width](docs/archive/superpowers/specs/2026-12-15-span-width-design.md)). Round 1: no arm passes; 8 spans at 300 characters put every gold turn in spans for +59 net questions (mean turn recall 0.735 -> 0.836) but push 11 answers out of the window (limit 2) ([`2026-12-15-span-width-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-span-width-exit.json)). Round 2 arms (400/450 characters, 6 or 8 spans, same rule) added, not run. No runtime change.
- **Free candidate-recall tool** `lme_session_diversity.py` (`probe` the served vector search once on the eval database, then `score` candidate-selection policies offline). Its first use rejected session-diverse candidates: capping a session at 2 or 3 of the 12 candidates loses gold turns on 107 / 58 questions (mean turn recall 0.847 -> 0.671 / 0.757), so no flag shipped (spec [2026-12-15 session diversity](docs/archive/superpowers/specs/2026-12-15-session-diversity-design.md)). No runtime change.

### Fixed
- **Packer reserve slice at raised caps** (Sprint 9 Phase A; spec [2026-12-14 packer vs flower](docs/superpowers/specs/2026-12-14-sprint9-packer-flower-design.md)): the reserve slice is now sized from at most the served 1080-token cap, so a raised budget no longer fills every full-span slot in rank order and drops grounded spans to pointers. No served change (served cap <= 1080). Regression test tests/test_packer_reserve_budget_invariance.py.

### Added
- **Sprint 9 flags, all default off:** neighbor_radius (1), neighbor_source (sql; flower walks the Session/Turn NEXT edges with read-only SQL over the AGE label tables, owner-scoped), pointer_promote (false), span_window (head; match centres a full span on the best query match). No migration.
- Sprint 9 free runner lme_sprint9_exit.py (arms, combos, Cypher probe, Phase A crowding check) and its aggregate JSON [docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json).

### Changed
- **Recall-first packing** (Ray, 2026-12-14; spec [2026-12-14 recall-first packing](docs/superpowers/specs/2026-12-14-recall-first-packing-design.md)): in vector mode, prefetch and `memory_search` no longer drop hits under `min_similarity`. The owner-scoped, secret-filtered top `vector_k` hits are packed by score into the 1080-token cap by the existing #168 packer. `retrieval_mode: hybrid` keeps the floor on its seeds; `min_similarity` (default 0.58) now applies there only. No new config option, no flag. Free exit over 500 questions: every gold session in the spans 353 → 381 (coverage 0.706 → 0.762; with pointers 0.77 → 0.858), mean turn recall 0.6992 → 0.7354 with 28 up and 0 down, empty blocks 16 → 0, over_cap 0, foreign-owner turns 0, prefetch p95 0.0932 → 0.1326 s (`variants`, [`2026-12-14-recall-first-packing-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-recall-first-packing-exit.json)). Answer accuracy not measured.

### Added
- **Sprint 8b free cap sweep** (`lme_cap_sweep_exit.py`, [`2026-12-14-sprint8b-cap-sweep-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint8b-cap-sweep-exit.json)), retrieval only, no model calls, on recall-first main. The cap was raised only inside the eval process. Every gold session in the spans: 381 at the served 1080 cap (byte-identical on 500/500 to the recall-first exit), 392 at 2000, and 448 at 4000. Over cap 0 and foreign-owner turns 0 in every phase. Raising the cap is not monotonic: span turn recall goes down on 32 questions at 2000 and 29 at 4000 versus 1080 (`phases.*.turn_recall_spans_down_vs_off`). No default changes.
- **Sprint 8b reader triage** (`lme_reader_triage.py`, [`2026-12-14-sprint8b-reader-triage.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint8b-reader-triage.json)), trace and gold only. It covers the 24 questions where the evidence was in the block but the answer was still wrong. The top cause is `answer_past_600_char_span_window`: 12 of 24, all single-session-assistant. A full span renders only the first 600 characters of a turn, and the answer lies past that point. Ids, categories and counts only.
- Free exit runner `lme_recall_first_exit.py` (variants old_main, a_score, b_tier, c_floor45; decision rule fixed before the run) and its aggregate JSON (ids, hashes and numbers only).
- Sprint 8 eval tooling: failure analysis, noise floor and similarity-floor ladder runners with their committed JSONs.

## [1.6.0] - 2026-12-13

Sprint 7 (#174, ROADMAP item 8): adaptive candidate depth behind `adaptive_k: false` (default **off**, pinned by `release_check`). `vector_k` 12, `min_similarity` 0.58 and the 1080 cap are unchanged. No migration. With the flag off, prefetch is byte-identical on 500/500 to the Sprint 6 flag-off trace (`phases.off.main_trace_identical`, [`2026-12-13-sprint7-adaptive-k-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-k-exit.json)). Exit not claimed. Judged on Ray's go (sessions arm only, the 154 questions it changed, cheap judge): 96 to 99 correct, 3 wrong-to-right, 0 right-to-wrong, no question-type drop, `injected_but_wrong_gold_alternates` 0, spend 0.642539 USD ([`2026-12-13-sprint7-adaptive-sessions-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-sessions-judged.json)). Gap arm, judged the same way on its 119 changed questions (Ray's go, 9:55 PM CT): 78 to 78 correct, 1 wrong-to-right, 1 right-to-wrong, no question-type drop, `injected_but_wrong_gold_alternates` 0, spend 0.493555 USD ([`2026-12-13-sprint7-adaptive-gap-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-gap-judged.json)). No default changes.

### Release scope
- **Upgrade:** no new migration since v1.5.0 (latest is V27).
- **Defaults:** `adaptive_k` defaults **off**, pinned by `release_check`, as are `question_routing`, `hybrid_excerpts`, `quantity_aggregate`, `lexical_arm` and `recency_rrf`.

### Added
- **`adaptive_k`**, `adaptive_k_max` (48), `adaptive_k_rule` (`gap` or `sessions`) (spec [2026-12-13 adaptive k](docs/superpowers/specs/2026-12-13-adaptive-k-design.md) v0.2): one owner-scoped vector query for `adaptive_k_max` hits; a stop rule picks a depth past `vector_k`; hits past `vector_k` are a secret-filtered tail rendered only as one-line pointers, packed after every span and neighbor from the leftover pointer budget, so the spans of a block equal flag off. Inert in `retrieval_mode: hybrid`. `provider.last_adaptive` holds the rule, depth and tail count only. Free exit: coverage with pointers 0.77 off, 0.786 gap, 0.8 sessions; span-id sets changed 0/500 in both arms; over_cap 0; foreign-owner turns 0 (`phases`).
- Exit runner `lme_adaptive_exit.py` and the aggregate exit JSON (ids, hashes and numbers only).
- `adaptive_sessions` and `adaptive_gap` sweep arms in `scripts/eval_sweep_arms.py` and the aggregate-only judged summary `lme_adaptive_judged_summary.py`.

### Fixed
- Integration smoke: the `live_dsn` fixture no longer falls back to starting docker compose on 5450; with no `hermes_test` DSN the live tests skip with a reason.
- `test_aggregate_p95_over_a_seeded_10k_turn_owner` (40 ms gate): reproduced failing at 85–98 ms under CPU load (23–28 ms idle). A miss is now inconclusive (skip) when the host is over 50% CPU busy right after the loop, and a failure on a quiet host.
- Integration smoke (`tests/integration/test_smoke.py`): the `live_dsn` fixture took any reachable `HYBRID_AGE_DSN` and ignored `PG_DSN_HERMES_TEST`, so a shell with an eval env ran `test_verify_pipeline` (which writes, and migrates on init) against the `*_eval` database; on a V25 copy, init applied V26–V27, outlasted its 8 s timeout, and verify failed with "conversations rows count=0". It now uses `PG_DSN_HERMES_TEST`, then `HYBRID_AGE_DSN`, each only when it targets `hermes_test`.

### Not run
- The 10k-turn latency cell.

## [1.5.0] - 2026-12-13

Sprint 6 (#172, ROADMAP item 7): question-type routing and the hybrid repair, behind flags that default **off**: `question_routing: false`, `hybrid_excerpts: false`. `quantity_aggregate`, `lexical_arm` and `recency_rrf` stay **off**. No migration. With every flag off, prefetch is byte-identical to main 8a2584e on 500/500 (`phases.off.main_8a2584e_identical`, [`2026-12-13-sprint6-routing-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-routing-exit.json)). The Sprint 6 exit is not claimed: judged accuracy is not run.

### Release scope
- **Upgrade:** no new migration since v1.4.0 (latest is V27).
- **Also since v1.4.0:** the G5 live-eval harness and its owner-free report (#170, `scripts/eval_work_capture.py`), and the Hermes Librarian design system with the Graph Explorer on design tokens (#171). Neither changes retrieval defaults.
- **Defaults:** `question_routing` and `hybrid_excerpts` default **off**, pinned by `release_check`, as are `quantity_aggregate`, `lexical_arm` and `recency_rrf`.

### Added
- **`question_routing`** (spec [2026-12-13 question-type routing](docs/superpowers/specs/2026-12-13-question-type-routing-design.md) §3): prefetch classifies the question with the existing keyword router. `count`, `sum` and `date_diff` add the owner-scoped lexical arm (`lexical_match: all`); `latest` renders the current grounded claim and its previous interval (`<supersession>`, `<fact status="current">` then `status="previous"`) ahead of the excerpts, carved from the cap; `lookup` keeps today's bytes. `provider.last_route` holds the route name only. Free exit: 436/436 router-lookup questions byte-identical to flag off, 1 routed injection changed, over_cap 0, foreign-owner turns 0, router p95 0.276 ms, lexical p95 4.969 ms (`phases.routing`).
- **`hybrid_excerpts`**: in `retrieval_mode: hybrid` the facts block (at most a third of the cap) goes ahead of the vector excerpts instead of replacing them. Diagnosis: the hybrid path rendered `format_facts` only and dropped every vector excerpt; reproduced free at gold_session_coverage 0.012, mean_turn_recall 0.0031 (`phases.hybrid_before`), the Sprint 3 hybrid numbers. With the flag on: 0.718 and 0.6881, against 0.706 and 0.6992 flag off (`phases.hybrid_fixed`).
- **Hybrid fourth list**: `retrieve_hybrid(..., lexical_turn_ids=)`; with `lexical_arm` on in hybrid mode, the claims the lexical turns support are a fourth RRF list (`phases.hybrid_fourth`: 0.716, 0.6881).
- `Store.current_and_previous_claims`: owner-scoped read of current functional claims and their previous interval.
- Frozen route label file [`route_labels_500.json`](docs/evals/longmemeval/500_run/route_labels_500.json) (question_id and route only, rubric `sprint6-route-rubric-v1`), `scripts/route_agreement.py` (agreement 353/500 = 0.706, confusion matrix, per-route precision and recall, `agreement`), and the exit runner `lme_routing_exit.py`.
- Route label file v2 [`route_labels_500_v2.json`](docs/evals/longmemeval/500_run/route_labels_500_v2.json) (rubric `sprint6-route-rubric-v2`): the frozen v1 file with Ray's 9 rulings of 2026-12-13; v1 is unchanged. Agreement on v2 is 362/500 = 0.724, against 353/500 = 0.706 on v1 (`agree`, [`2026-12-13-sprint6-route-agreement-v2.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-route-agreement-v2.json)). The remaining gap is mostly the keyword router's narrow `count` and `date_diff` patterns, later router-widening work, not a label problem.

### Not run
- Judged accuracy for `question_routing` and `hybrid_excerpts` (paid; estimate in spec §6). No route or flag joins the defaults under decision 30.

## [1.4.0] - 2026-12-13

Sprint 5 (#167): an opt-in lexical arm and recency as its own RRF list (ROADMAP item 6), behind flags that default **off**: `lexical_arm: false`, `lexical_match: all`, `recency_rrf: false`. Also in this release: the post-v1.3.0 doc hygiene (#166) and the packer real-token-budget fix (#168). `quantity_aggregate` stays **off**. With both Sprint 5 flags off, before the packer fix, prefetch was byte-identical to the Sprint 3 reference on 500/500 (`phases.off.reference_identical`, [`2026-12-13-sprint5-lexical-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-exit.json)); after the packer fix, flag off is 495/500 byte-identical, and the other 5 blocks differ only by being brought inside the cap (`rerun_after_rebase.flag_off`, [`2026-12-13-packer-real-token-budget.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-packer-real-token-budget.json)).

### Release scope
- **Upgrade:** V27 (`V27__content_tsv.sql`) is a new migration and runs on upgrade from v1.3.0 (V26 also runs on databases that do not have it yet). It builds the GIN index `idx_conversations_content_tsv` on `conversations` and does not rewrite the table. The build took 44,022 ms on the reused eval database with 241,342 conversations, and the index was 58 MB (`extra.v27_build_ms_on_eval_db`, `extra.v27_index_size`, [`2026-12-13-sprint5-lexical-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-exit.json)). Build time on other databases is not measured yet. Nothing reads the index unless `lexical_arm` is on.
- **Defaults:** `lexical_arm`, `recency_rrf` and `quantity_aggregate` default **off**; `lexical_match` defaults to `all`. `release_check` pins the new defaults.
- **Doc hygiene after v1.3.0 (#166):** the ROADMAP Sprint 4 exit status now describes the shipped state (dark module in v1.3.0, flag off 500/500 byte-identical, judged 331 → 335 with no type drops, decision 30 met for every default route, extraction-limited recall deferred to Sprint 8/10, full exit intentionally not claimed, `quantity_aggregate` stays off), and stale "not tagged", "dormant" and "Current" Dec-11 wording in the Sprint 4 sections is corrected. The `quantity_aggregate_routes` comment in `config.py` no longer says latest is excluded (decision 34). Comment and docs only; no behavior change.
- **Sprint 5 (ROADMAP item 6), behind flags that default off:** migration V27 adds an expression GIN index for Postgres full-text search on `conversations.content` (no table rewrite). `lexical_arm: true` RRF-fuses an owner-scoped `ts_rank_cd` list with the vector seeds (k=60, no weighted sum); lexical hits skip `min_similarity` but not the secret filter. `lexical_match` is `all` (default, `plainto_tsquery`) or `any`. `recency_rrf: true` adds one more RRF list, newest first. With either flag on the block is re-packed under the cap by `count_tokens` (Sprint 5's provider-side re-pack; the packer fix in this release, #168, moves that into `format_span_injection` for every path). Both flags off: prefetch is byte-identical to the Sprint 3 reference on 500/500 (`phases.off.reference_identical`, [`2026-12-13-sprint5-lexical-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-exit.json)). Free exit run in the same file: `lexical_arm` (all) changes 35 injections, turn recall up 3 / down 0, lexical p95 5.48 ms; `any` p95 142.0 ms; `recency_rrf` turn recall up 27 / down 68. Judged on the 35 changed questions (gpt-4o-mini judge, $0.154632): flag off 29/35, flag on 28/35, knowledge-update 12/13 → 10/13 ([`2026-12-13-sprint5-lexical-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)), so `lexical_arm` stays off under decision 30 (a judged run must show no question-type drop against flag off). The sweep harness gains `lexical_arm` and `recency_rrf` arms. Current-and-previous rendering (spec §3.3) is not built.
- **Packer budgets with the real token count (flag off included).** `format_span_injection` priced every tag at `len(tag)//4 + 20` tokens, so dense text (CJK, digits, code) could overrun the cap: 5 of 500 LongMemEval blocks were over the 1080-token cap, max 1741 (`result.over_cap_before`, `result.max_injected_tokens_before`). It now measures the whole rendered block with `count_tokens`, the measure the cap uses. A block that already fits is returned untouched; an over-cap block is re-packed under the largest packing budget whose real count fits, and if even the strongest span is too long it is shortened rather than dropped. This covers prefetch (tiered or not, with or without the aggregate line) and `memory_search`. It is now the one budget mechanism: Sprint 5's provider-side re-pack (`_fit_block_to_cap`, flags on only) is removed. Result over 500 questions, flag off, eval database ([`2026-12-13-packer-real-token-budget.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-packer-real-token-budget.json)): over the cap 5 → 0 (max 1741 → 1069 tokens); the 495 blocks that were under the cap are byte-identical (`under_cap_before_identical_after`, 495/495); the 5 over-cap blocks changed and nothing else (`changed_blocks`), with gold-session coverage unchanged (353/500 all gold sessions injected before and after, `completeness_before`, `completeness_after`) and turn recall unchanged (0.6992). **So flag-off prefetch is no longer byte-identical to the Sprint 3 reference on all 500: it is 495/500, and the other 5 differ only by being brought inside the cap.** Re-run after rebasing onto main with Sprint 5 (#167): same flag-off result (`rerun_after_rebase.flag_off`). With `lexical_arm` on, 0/500 blocks are over the cap; 499/500 are byte-identical to the Sprint 5 lexical run, and one block (1568498a, 720 → 908 tokens) keeps one more span than Sprint 5's stricter flags-on re-pack (`rerun_after_rebase.lexical_arm_on`). Because the 5 over-cap blocks now pack the same way with the flag on or off, `lexical_arm` changes 30 injections instead of 35 (`rerun_after_rebase.lexical_arm_changed_vs_flag_off`). Judged accuracy on the changed blocks is not run (paid).

### Not built
- Current-and-previous rendering for knowledge-update (spec 2026-12-03 §3.3) is not built and rides forward.
- A separate fourth list inside `retrieve_hybrid` is not built. In hybrid mode, `retrieve_hybrid` receives the fused seeds.
- Judged accuracy for `lexical_match: any`, for `recency_rrf`, and for the 5 blocks changed by the packer fix is not run.

## [1.3.0] - 2026-12-13

Sprint 4 (#161, #162, #163, #164): typed quantity facts and SQL aggregate injection, behind a flag that defaults **off**: `quantity_aggregate: false`. With the flag off, prefetch output is byte-identical to the Sprint 3 reference on all 500 LongMemEval questions (`phases.off_pre` and `phases.off_post`, 500/500, in [`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)). When the flag is on, the default `quantity_aggregate_routes` is `[date_diff, count, sum_money, sum_duration, latest]` (spec decision 34, amending 26). The full Sprint 4 exit is **not** claimed.

### Release scope
- **Sprint 4 (#161):** V26 `quantity_span` rows, rules extraction, and the SQL aggregate in prefetch. The judged all-routes run regressed multi-session (19/32 → 16/32), so only date_diff injected at that point ([`2026-12-11-sprint4-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json)).
- **Sprint 4b (#162, #163):** rules v2 precision pass; count and sum misses inject nothing instead of a wrong total. Judged 4b run plus the d851d5ba re-judge: combined 65 flag off 41/65, flag on 44/65, no type drops ([`2026-12-12-sprint4b-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json)).
- **Sprint 4c (#164):** latest and date_diff precision fixes, the gold-alternates scorer, the approved re-judges, decisions 30–35, and the accessibility measurements ([`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)).
- **Defaults:** `quantity_aggregate` stays **off**. `quantity_aggregate_routes` defaults to `[date_diff, count, sum_money, sum_duration, latest]`; flag off never reads the routes.
- **Decision 30 (precision bar, Ray, 2026-12-13):** a route may sit in the default routes only when `injected_but_wrong_gold_alternates` is 0 for that route and a judged run shows no question-type drop against flag off. `quantity_aggregate` stays off until the broader Sprint 4 exit.
- **Decision 31:** the Sprint 3 V25 baseline (0.662, 331/500, [`2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)) stands in for the never-finished v1.0.1 500 JSON.
- **Decision 32:** the judged 500 on the V25 build (0.662) closes Sprint 1 S1; the `v1.0.2` pin is waived.
- **Decision 33 (descoped):** Sprint 3 arms `vector_k_24`, `cap_2000`, `cap_4000` and `combined_k48` are descoped and stay not run.
- **Decision 34:** latest joined the default routes after it passed both halves of decision 30.
- **Decision 35 (descoped):** Sprint 1's test on an 8–16 GB machine is descoped and stays not run.
- **Exact SQL match, all routes on** (strict / gold-alternates, `injected_but_wrong_gold_alternates`): date_diff 13/16 (0), count 2/7 / 3/7 (0), sum_money 8/15 (0), sum_duration 3/17 / 4/17 (0), latest 3/9 (0) (`aggregate_routes` in [`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)). count and sum_duration recall is limited by extraction.
- **Judged accuracy, all 500, flag off → on with the default routes:** 331 → 335, no question type drops (`all_500_total` in [`2026-12-13-sprint4c-latest-rejudge.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-latest-rejudge.json)).
- **Accessibility measurements (retrieval only):** peak VRAM on the T1000, default env, 3 fresh runs: runner process peak 1100, 1100 and 1136 MiB; CPU-only device 7 MiB ([`2026-12-13-sprint1-retrieval-vram-rerun.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json)). CPU-only retrieval: 500/500 byte-identical to the judged baseline ([`2026-12-13-sprint1-cpu-only-retrieval.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-cpu-only-retrieval.json)). Offline: 2 runs of the flag-off prefetch over 500 questions with the network cut off, exit 0, 0 error lines, 500/500 byte-identical. Egress: 0 non-loopback bytes in those runs ([`2026-12-13-sprint1-offline-egress.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-offline-egress.json)). Egress and offline behavior for the answer call, the judge call and ingest are not measured yet.
- **Also since v1.2.1:** #159 and #160, two `pr-review-autofix` workflow fixes.
- **Not claimed:** the full Sprint 4 exit. `v1.3.0` is not tagged by this commit.

### Development record (Sprint 4, 4b and 4c notes as written; later bullets supersede earlier defaults)

Sprint 4 (**partial**: typed quantity facts, date_diff-only aggregate injection; ROADMAP item 5), behind a new flag that defaults **off**: `quantity_aggregate: false`. With the flag off, prefetch output is byte-identical to the Sprint 3 reference on all 500 LongMemEval questions (`off_pre.byte_identical_to_reference` 500/500 in [`2026-12-11-sprint4-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json)). Defaults are unchanged: `retrieval_mode` vector, `vector_k` 12, injection cap 1080, `min_similarity` 0.58, `tiered_injection` true.

### Changed
- **Default `quantity_aggregate_routes`: `["date_diff"]` → `["date_diff", "count", "sum_money", "sum_duration"]`** (Ray's decision, 2026-12-12; spec decision 26, which amends decision 16). The `quantity_aggregate` flag itself stays default **off**, so nothing changes unless it is turned on. `latest` stays excluded. Evidence: fresh 15 count/sum 14/15 flag on against 13/15 flag off, combined 65 44/65 against 41/65, no question type drops (`judged_accuracy_flag_on.fresh_judged_4b`, `combined_65`) in [`2026-12-12-sprint4b-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json). The full Sprint 4 exit is **not** claimed: `latest` stays excluded from the default and is still 2/9 exact with 2 injected-but-wrong (`aggregate_routes.latest`). Declared in `HermesLibrarianConfig.quantity_aggregate_routes`, the `CONFIG_SCHEMA_FIELDS` default, and the provider's fallback; `plugin.yaml` lists no config defaults. The Sprint 4 eval arm `quantity_aggregate` now names `("date_diff",)` explicitly so it keeps the routes it was judged with. Tests: `test_quantity_aggregate_routes_default_to_the_4b_routes_without_latest`, `test_quantity_aggregate_stays_off_by_default_with_the_new_routes`, `test_quantity_aggregate_routes_schema_default_matches_the_config_default`, `test_quantity_aggregate_routes_default_when_config_yaml_does_not_set_them`, `test_count_and_sum_routes_inject_by_default_when_the_flag_is_on`, `test_latest_route_stays_off_by_default_and_matches_flag_off`, `test_routes_limited_to_date_diff_issue_no_aggregate_and_match_flag_off`, `test_flag_off_matches_a_provider_without_the_route_setting`. Flag off never reads the routes, so flag-off output is unchanged (unit tests above; no eval DB run).

### Added
- **Typed quantity rows (V26).** Migration `V26__quantity_span.sql` adds the owner-scoped `quantity_span` table: one event row per counted, priced or timed mention, with `count_value`, `amount`, `unit` (`count`, `usd`, `hour`, `minute`, `day`, `week`), `currency`, `event_date`, a summary of at most 160 characters and its SHA-256 (no raw turn text). The unique key includes the span and the slice offset, with `NULLS NOT DISTINCT`, so two separate "$15 on coffee" events stay two rows (`tests/integration/test_quantity_span.py::test_two_distinct_15_dollar_events_do_not_collapse`). `claims` gains `amount`, `unit` and `currency`, and the verbs `amount_is` and `count_is` are seeded for state quantities ("my budget is $500", "I have 3 bikes").
- **Rules extraction, no model per turn** (`src/hermes_librarian/quantities.py`, `store_quantities.py`). With the flag on, the rules publish writes quantity rows for user turns. Versioned separately as `QUANTITY_RULES_VERSION = "1"` with extractor `rules_quantity`, so the existing claim `RULES_VERSION` does not change. Bounds ("over $1,000", "at least"), negated, modal, question (unless the number sits in a first-person past clause), rate ("a week", "$20 apiece" with no quantity) and relative ("ago") numbers abstain. Approximations ("around 70 hours") are stored as stated. A unit price with a stated quantity ("sold 20 at $7.5 each") is one total.
- **SQL aggregate in prefetch.** A keyword router (count, sum, date_diff, latest, else lookup) runs owner-scoped SQL and puts one `<aggregate .../>` line at the top of the memory block. The line comes out of the 1080 cap; the cap does not grow. A miss reports `value="none" note="no stored quantity"` and never a zero. Router errors and timeouts fall back to today's block. Aggregate SQL p95 1.29 ms over 65 calls (gate 40 ms), from the exit JSON.
- **`scripts/quantity_backfill.py`**: rules backfill for an eval database only. It refuses ports 5450 and 5452 and any database name without an `_eval` segment, and writes counts-only JSON.
- **Exit runner** `docs/evals/longmemeval/500_run/scripts/lme_quantity_exit.py` (free, no model calls) and a `quantity_aggregate` arm in `scripts/eval_sweep_arms.py` for the paid judged run.

### Decisions you can override
- A bare `$` is USD.
- "once", "twice", "three times" make one row with `count_value` 1, 2 or 3, not that many rows.
- The flag gates both the write path and the read path, and it defaults off. Spec 3.4 said the router ships on; the ROADMAP says the flag stays off until the exit file shows no category regression. The judged all-routes run regressed multi-session (19/32 → 16/32), so only date_diff injects.
- Item match is token overlap with naive singular/plural, not `pg_trgm`.
- The router was tightened after the first 500-question pass, as spec 3.4 allows: it routed 255 questions with 3 exact SQL matches (local trace `sprint4-eval/artifacts/lme_traces/quantity_on.v1router.jsonl`, not committed). Comparisons ("how much more", "save"), rates, "ago", "most recent", month and year units, and distinct-thing counts now go to lookup. `count` needs "how many times". "How long" needs a total cue and reports in the largest stored unit. `date_diff` needs two named events.

### Sprint 4c (free, no model calls; [`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json))
- **latest** takes a newer attached count from a later turn and holds back on an ambiguous one (spec decision 27): 2/9 exact with 2 injected-but-wrong → 3/9 with 0. Still not in the default routes.
- **date_diff** holds back a same-turn or 0-day gap, reports weeks as whole weeks, and dates an event from the best dated sentence naming it, keeping "St."-style abbreviations inside the sentence (spec decision 28): 9/16 exact with 7 injected-but-wrong → 13/16 with 0.
- **Exit scorer**: `sql_match_gold_alternates` beside the strict metric (spec decision 29). count 3/7 and sum_duration 4/17, both with 0 wrong under it (strict: 2/7 and 3/17, 1 wrong each, both gold-format cases).
- count 2/7 and sum_duration 3/17 strict exact are unchanged; the misses have no matching quantity rows (extraction recall), and those questions hold back.
- Flag off: `off_pre` and `off_post` byte-identical to the Sprint 3 reference on 500/500.
- Re-judge of the 7 date_diff questions whose bytes changed in 4c (Ray approved, 2026-12-13; arm `quantity_aggregate_4b`): flag off 2/7, flag on 4/7, 2 gained (08f4fc43, gpt4_7a0daae1), 0 lost. All 500 by type, flag off → on: knowledge-update 64 → 64, multi-session 73 → 74, single-session-assistant 38 → 38, single-session-preference 20 → 20, single-session-user 64 → 64, temporal-reasoning 72 → 75; total 331 → 335 (7 fresh, 24 carried from earlier judged traces with identical `injected_sha256`, 469 derived by byte identity with flag off). No type drops, so date_diff passes both halves of decision 30, and no category drops against the Sprint 3 V25 baseline (decision 31). Spend $0.033538 answer + $0.0050925 judge = $0.0386305 (caps $0.05 / $0.02). Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-date-diff-rejudge.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-date-diff-rejudge.json).
- **Default `quantity_aggregate_routes` now includes `latest`** (spec decision 34, amending 26). Re-judge of latest question 89941a93 (Ray approved, 2026-12-13; arm `quantity_aggregate_4c` = default routes plus latest; injected bytes equal the 4c exit trace): flag off correct, flag on correct (aggregate 4). With latest enabled, all 500 by type, flag off → on: knowledge-update 64 → 64, multi-session 73 → 74, single-session-assistant 38 → 38, single-session-preference 20 → 20, single-session-user 64 → 64, temporal-reasoning 72 → 75; total 331 → 335 (1 fresh, 33 carried from earlier judged traces with identical `injected_sha256`, 466 derived by byte identity with flag off). latest has 0 `injected_but_wrong_gold_alternates` and no type drops, so it passes both halves of decision 30. Spend $0.004546 answer + $0.0005425 judge = $0.0050885 (caps $0.02 / $0.01). Source: [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-latest-rejudge.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint4c-latest-rejudge.json). `quantity_aggregate` stays default **off**; flag off never reads the routes. `QUANTITY_RULES_VERSION` stays "2" (extraction unchanged). Tests updated test-first: `test_quantity_aggregate_routes_default_to_the_4c_routes_with_latest`, `test_latest_route_injects_by_default_when_the_flag_is_on`, `test_latest_route_can_still_be_excluded_by_config`. New eval arm `quantity_aggregate_4c` (defaults plus latest).
- **Sprint 1 retrieval peak VRAM (free):** four runs of the flag-off prefetch over 500 questions on the T1000; one used the GPU (process peak 1100 MiB, device 1107 MiB), three stayed at the idle 7 MiB, so peak VRAM is **not established** ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram.json)).
- **8–16 GB machine test, decision 35, ruled by Ray (Dec 13, 2026):** Sprint 1's test on an 8–16 GB machine is descoped from the exit and stays not run. Docs only.
- **Sprint 1 retrieval peak VRAM, root cause and re-measure (free):** the earlier inconsistent runs came from the exit runner resuming a finished trace (`500 done, 0 to run`) in a reused artifact dir. With a fresh dir per run, 3 runs used the GPU: runner process peak 1100–1136 MiB, device 1107–1143 MiB; 2 CPU-only runs stayed at 7 MiB ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-retrieval-vram-rerun.json)). New helper `docs/evals/longmemeval/500_run/scripts/measure_prefetch_vram.py` refuses a used artifact dir and counts only the runner's PID.
- **Stale accessibility status lines fixed (docs only):** the ROADMAP honesty log and other blanket "not measured yet" claims about the accessibility metrics (ROADMAP, CONTRIBUTING, docs/README, docs/evals/README, docs/contributing/adding-a-module, the LongMemEval 500_run README, and the accessibility plan's zero-extra-LLM-call section) now say the table in `docs/evals/accessibility-and-efficiency.md` records each figure with its source file; what remains unmeasured is egress and offline behavior for the answer call, the judge call and ingest. Full exit not claimed.
- **Offline functionality and bytes sent off the machine (free):** the flag-off prefetch over all 500 questions ran twice with the network cut off (`unshare -rn`, eval Postgres reached over a Unix socket via socat, embedding model local): exit 0, 0 error lines, 500/500 injected blocks byte-identical to the Sprint 3 reference, and 0 non-loopback bytes in the namespace's `/proc/net/dev`. Retrieval only; not the answer call, judge call or ingest ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-offline-egress.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint1-offline-egress.json)). New helper `docs/evals/longmemeval/500_run/scripts/measure_offline_egress.py` (tests first). The two accessibility rows are filled; full exit not claimed.
- **Accessibility metrics table filled** from existing artifacts ([`docs/evals/accessibility-and-efficiency.md`](docs/evals/accessibility-and-efficiency.md)); missing numbers stay not measured yet.
- **Sprint 1 re-run, spec decision 32, ruled by Ray (2026-12-13):** the judged 500 on the V25 build (0.662) closes S1; the `v1.0.2` pin is waived. Docs only.
- **Sprint 3 arms, spec decision 33, ruled by Ray (2026-12-13):** `vector_k_24`, `cap_2000`, `cap_4000` and `combined_k48` are descoped and stay not run. Docs only.
- **Precision bar, spec decision 30, adopted by Ray as written (2026-12-13):** a route may sit in the default `quantity_aggregate_routes` only when, on the reused V25 eval, (1) `injected_but_wrong_gold_alternates` is 0 for that route and (2) a judged run shows no question-type drop against flag off. Held-backs are safe; half (1) uses the gold-alternates scorer, not the strict first-number scorer. `quantity_aggregate` stays off until the broader Sprint 4 exit. Decision 26's default list stays; decision 30 is the gate for adding routes, including `latest`. At `b6514e0` every route meets half (1); half (2) was open for the 7 changed date_diff questions and is met after the 2026-12-13 re-judge (below). Docs only.
- **Comparison file, spec decision 31, adopted by Ray (2026-12-13):** the Sprint 3 V25 baseline (0.662, 331/500, [`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)) stands in for the never-finished v1.0.1 500 JSON in ROADMAP item 5's "no category drops" exit clause. Docs only.
- Tracked `docs/evals/longmemeval/500_run/scripts/run_sweeps_v25.sh`: the Sprint 3 sweeps script resolves the repo root with git instead of the unset `REPO_ROOT_FOR_SUMMARY`.

### Scope at HEAD
- Exact SQL match, all routes on (strict): date_diff 13/16, count 2/7, sum_money 8/15, sum_duration 3/17, latest 3/9 (`aggregate_routes` in the 4c exit JSON). The 9/65 date_diff-only figure is the Sprint 4 file.

### Only date_diff injects (after the judged run)
- **`quantity_aggregate_routes`** (default `["date_diff"]`). With `quantity_aggregate` on, only the listed routes add an `<aggregate/>` line; count, sum and latest keep today's prefetch bytes. Their router, SQL and rows stay in place, so listing them (for example `[date_diff, sum]`) turns them back on. The judged run had found sum_duration 10 -> 8 and sum_money 12 -> 11 correct. Tests: `test_quantity_aggregate_routes_defaults_to_date_diff_only`, `test_quantity_aggregate_routes_reads_from_yaml_and_drops_unknown`, `test_quantity_aggregate_routes_reads_a_comma_string`, `test_disabled_routes_issue_no_aggregate_and_match_flag_off` (4 questions), `test_date_diff_still_injects_by_default_when_the_flag_is_on`, `test_enabling_count_route_restores_its_line`.
- **Free verification** (exit JSON, `judged_accuracy_flag_on.derivation`): of the 65 changed questions, the 49 non-date_diff questions are byte-identical to flag off (49/49), and the 16 date_diff questions are byte-identical to the judged flag-on run at 08a2589 (16/16). With the flag on, 16 of 500 questions now change, all date_diff. Flag off before backfill is still 500/500 byte-identical to the Sprint 3 reference; retrieval completeness is unchanged (353/500).
- **Derived judged result, derived from existing judgments via the 49/49 + 16/16 byte-identity checks, not a fresh judged run:** flag on **43/65** against 41/65 flag off on the same 65 questions (2 gained, 0 lost). By type, flag off then derived flag on: knowledge-update 7/9 then 7/9, multi-session 19/32 then 19/32, single-session-assistant 1/1 then 1/1, single-session-user 2/3 then 2/3, temporal-reasoning 12/20 then 14/20. No category drops.

### Sprint 4b (ROADMAP item 5b): rules v2 precision pass (steps 1 to 3 done; no judged drop)
All numbers from [`2026-12-12-sprint4b-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json). "Before" is `previous_run` in the same file: the Sprint 4 all-routes run, f4c74d1. The default stays `quantity_aggregate_routes: [date_diff]` until a judged run shows no question type dropping.
- **Inject nothing rather than a wrong total.** `select_rows` in `quantities.py` keeps a row only when its item words or summary hold two of a named item's words (one for a one-word item). A trailing "for X" or "at X" phrase is context and never counts as a match ("cashback at the store" no longer sums the grocery spend). A count or sum abstains when one named item ("A and B") has no row, or when a total over several things ("in total", "combined", "across all") rests on one row. A count, sum or latest miss now injects nothing (flag-off bytes) instead of the `no stored quantity` line; a date_diff miss keeps the line. Tests: `test_select_rows_*` (5), `test_a_sum_miss_injects_nothing_and_matches_flag_off`, `test_a_two_item_total_abstains_when_one_item_has_no_rows`, `test_a_row_naming_only_the_context_is_not_summed`.
- **Dedupe.** Running totals are ordered by the stated date before the session time. An event with the same value and item as the kept running total collapses into it. "last time" is a recap cue.
- **Rules v2 (`QUANTITY_RULES_VERSION = "2"`), event rows only; state claims keep v1 rules.** "used to", "each time" and "can" make a number a habit or a plan, not an event. "in the last six weeks" is a window, not a duration. Router: "exceed" questions go to lookup, and "total number of days" is a duration sum. Eval backfill: 5,540 event rows (5,809 before). State claims unchanged: 124 current.
- **Per-kind sum routes.** `quantity_aggregate_routes` also accepts `sum_money` and `sum_duration`; `sum` still enables both.
- **Exact SQL match per route, before → after** (`previous_run.aggregate_routes` → `aggregate_routes`). Injected-but-wrong is a nonempty aggregate that does not match gold. count 1/7 → 2/7 (injected-but-wrong 3 → 1). sum_money 6/16 → 7/15 (8 → 1; 8/15 and 0 after the follow-up below). sum_duration 1/17 → 3/17 (11 → 1). latest 2/9 → 2/9 (2 → 2). date_diff 9/16 unchanged. Route membership moved by one question each way: "total number of days" now routes to duration, and "exceed my target" goes to lookup. The 3 remaining count/sum misses: one money total that is missing two events, one "10-12 hours" stored as 12, and one "twice" answer that the gold parser cannot score.
- **Flag off** is 500/500 byte-identical to the Sprint 3 reference (`phases.off_post`). Under the proposed arm (`proposed_arm.trace_check`), all 436 lookup and 9 latest questions inject the flag-off bytes. All 16 date_diff questions inject the bytes of the judged Sprint 4 date_diff run. 15 count/sum questions change: 9 had bytes identical to the judged Sprint 4 all-routes run and 6 had new bytes at that commit; after the inflection follow-up it is 8 and 7 (d851d5ba changed).
- **Eval harness.** New `quantity_aggregate_4b` arm (routes date_diff, count, sum_money, sum_duration). New `lme_quantity_exit.py run --routes`. The summary now reports `injected_but_wrong` per route.
- **Judged run (step 3), run 2026-12-12 on Ray's go: no question type dropped.** All 15 count/sum questions whose injection changed were answered and judged fresh under `quantity_aggregate_4b` (answer model claude-sonnet-5, judge gpt-4o-2024-08-06; `judged_accuracy_flag_on.fresh_judged_4b`). Flag off 13/15, flag on 13/15: 0 gained, 0 lost; by type (flag off → on) multi-session 7/8 → 7/8, knowledge-update 3/4 → 3/4, single-session-user 2/2 → 2/2, temporal-reasoning 1/1 → 1/1. The 9 questions whose bytes equal the Sprint 4 all-routes judged run judge the same (9/9). The other 6 are the new-bytes questions; b5ef892d and ef9cf60a, two of the three Sprint 4 losses, now judge correct. The third, e831120c, now abstains (flag-off bytes). **Combined 65** (`judged_accuracy_flag_on.combined_65`): flag off 41/65, flag on 43/65; 15 count/sum are fresh-judged, 16 date_diff are derived from the Sprint 4 judged run (bytes equal 16/16), 34 lookup and latest are derived from the Sprint 3 judgment (bytes equal 34/34). All +2 come from date_diff; count/sum is neutral. Spend $0.067908 (answer $0.060948, judge $0.00696; `fresh_judged_4b.spend`). The default stays `[date_diff]` pending Ray's decision.
- **Follow-up (free): one-word items match inflected forms.** A question item of one content word ("raise") now also matches "raises", "raised", "raising" in a row's item or summary, in `select_rows` and in the candidate SQL (`quantities.inflections`, `quantities.candidate_tokens`). Items of two or more words keep exact forms. The broad version, which inflected every item, added wrong totals on sum_duration questions like "driving ... destinations combined" and "playing games" and is rejected (spec decision 24). Extraction is unchanged, so `QUANTITY_RULES_VERSION` stays "2". Tests: `test_inflections_of_a_verb_stem`, `test_a_one_word_item_matches_its_inflected_forms`, `test_a_multi_word_item_keeps_exact_forms`, `test_a_one_word_item_does_not_match_a_different_word_that_shares_letters`, `test_the_questions_the_broad_inflection_got_wrong_have_multi_word_items`, `test_a_one_word_item_sums_inflected_mentions_through_the_candidate_query`. Free exit rerun ([`2026-12-12-sprint4b-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json), `inflection_followup.before` → `aggregate_routes`): of the 39 count/sum questions exactly one aggregate value changes, d851d5ba, from $2,500 to the gold $3,750. sum_money exact 7/15 → 8/15, injected-but-wrong 1 → 0. count 2/7, sum_duration 3/17, latest 2/9 and date_diff 9/16 are unchanged. Flag off is 500/500 byte-identical to the Sprint 3 reference in both `phases.off_pre` and `phases.off_post`. d851d5ba is the only question whose injected hash differs from the judged run (`inflection_followup.injected_hash_differs_from_judged_run`).
- **Re-judge of d851d5ba, run 2026-12-12 on Ray's yes** ([`2026-12-12-sprint4b-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4b-quantity-exit.json), `inflection_followup.rejudge_run`). One question, arm `quantity_aggregate_4b`, answer model claude-sonnet-5, judge gpt-4o-2024-08-06. Its injected hash `5d8057c9…` equals the post-fix exit trace, and the other 14 fresh-judged count/sum questions keep their judged hashes. Verdict: flag off wrong, flag on wrong with the 2,500 injection, **flag on correct with the 3,750 injection**. **Fresh 15 count/sum** (`judged_accuracy_flag_on.fresh_judged_4b`): flag off 13/15, flag on 14/15 (was 13/15); gained d851d5ba, lost none; still wrong both sides: 618f13b2. By type (flag off → on): multi-session 7/8 → 8/8, knowledge-update 3/4 → 3/4, single-session-user 2/2 → 2/2, temporal-reasoning 1/1 → 1/1. **Combined 65** (`combined_65`): flag off 41/65, flag on 44/65 (was 43/65); 15 fresh (14 from the first 4b run, d851d5ba re-judged) and 50 derived (16 date_diff from the Sprint 4 judged run, 34 lookup/latest from the Sprint 3 judgment, by byte identity); fresh 15 is 13/15 → 14/15, derived 50 is 28/50 → 30/50. By type: multi-session 19/32 → 20/32, temporal-reasoning 12/20 → 14/20, knowledge-update 7/9 → 7/9, single-session-user 2/3 → 2/3, single-session-assistant 1/1 → 1/1. No type drops, so the bar is met. Re-judge spend $0.006708 (answer $0.005898, judge $0.00081; caps $0.02 and $0.01); total 4b judged spend $0.074616 (`fresh_judged_4b.spend`). The default routes stay `[date_diff]` until Ray decides.

### Follow-up fixes (after review)
- **Double counting.** V26 `quantity_span.mention` (`event`, `recap`, `running_total`) is set by the rules. At aggregate time (`collapse_restatements` in `quantities.py`): the latest running total of a unit ("six times now", "so far", "a total of") replaces earlier rows of that unit, and later plain events add to it; a recap ("recently", "like I said", "remember") or a mention with the same explicit date, with the same unit, value and item, collapses into the kept event. Two plain undated mentions still count twice (`test_two_distinct_15_dollar_events_do_not_collapse`). Rows are never deleted for this. Tests: `test_restated_event_across_sessions_counts_once`, `test_running_total_counts_take_the_latest`, `test_a_recap_of_the_same_item_and_amount_collapses_into_the_event`, `test_same_explicit_date_same_amount_same_item_is_one_event`, `test_two_plain_identical_events_both_count`, `test_running_totals_keep_the_latest_and_later_events_only`.
- **Sparse rules.** Approximations stored; first-person past clause inside a question; "a week and a half", "two and a half weeks", "half an hour"; unit price times a stated quantity; the item borrows earlier clauses and the previous sentence; generic verbs ("remember", "costed") dropped from items; "last Tuesday" dates; wider state counts ("I've got 1250 followers", "I'm now at 600 followers", "reached 500 followers"). The item match also accepts two shared summary tokens.
- **date_diff from the named turns.** The router keeps the two event phrases; prefetch embeds them and `Store.date_diff_from_turns` takes, per phrase, the owner-scoped nearest user turns (top 12) and the one that names the event, then reads a date phrase in that sentence or the turn timestamp. Turn text is read in memory only. Falls back to quantity rows without an embedder. Tests: `test_date_diff_reads_turn_dates_when_the_turns_carry_no_number`, `test_event_date_from_turn`, `test_date_diff_embeds_the_two_event_phrases_and_reads_turn_dates`.
- **Harness.** `lme_generate_tiered.py --qids-file` answers only listed question ids; the exit runner times `date_diff` and embeds the previous run's counts (`previous_run`).

### Exit numbers (all from [`2026-12-11-sprint4-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-11-sprint4-quantity-exit.json); "before" is `previous_run` in the same file, commit cf9d596)
- Rules backfill of `hermes_memory_eval_lme500_v25` only: event rows 4,629 before, 5,809 after; turns with quantities 3,822 before, 4,766 after; state claims written 79 before, 137 after (124 current). 117,756 user turns scanned, 21.3 s.
- Flag off before backfill: 500/500 byte-identical to the Sprint 3 reference. Retrieval completeness is unchanged in every phase: 353/500 all gold sessions injected, coverage 0.706, mean session recall 0.8316, mean turn recall 0.6992.
- All-routes exact SQL match (review-fix run, **not HEAD**; `previous_run.aggregate_routes`): routed 65 (count 7, sum_money 16, sum_duration 17, date_diff 16, latest 9). Before then after the review fixes: sum_money 3/16 then 6/16, count 0/7 then 1/7, sum_duration 0/17 then 1/17, date_diff 0/16 then 9/16, latest 0/9 then 2/9; total 3/65 then 19/65.
- **At HEAD (date_diff-only injection), exact SQL match is 9/65 routed questions, all date_diff (9/16)** (top-level `aggregate_routes`). Dormant routes, all-routes figures: count 1/7, sum_duration 1/17, sum_money 6/16, latest 2/9.
- Aggregate statement p95 5.81 ms over 65 calls (date_diff p95 6.54 ms, two ANN queries; others under 1.6 ms); gate 40 ms.
- Flag-off Sprint 3 judged correct on the 65 changed questions: 41/65 (knowledge-update 7/9, multi-session 19/32, single-session-assistant 1/1, single-session-user 2/3, temporal-reasoning 12/20).
- Judged answer accuracy, **all routes injecting** (08a2589, approved by Ray, card t331s1225): **40/65** on the 65 changed questions, against **41/65** flag off (Sprint 3 gpt-4o judgments). Paired: 2 gained, 3 lost. By type, flag off then flag on: knowledge-update 7/9 then 7/9, multi-session 19/32 then 16/32 (**regression**), single-session-assistant 1/1 then 1/1, single-session-user 2/3 then 2/3, temporal-reasoning 12/20 then 14/20. By route: date_diff 9 then 11, sum_duration 10 then 8, sum_money 12 then 11, count 5 then 5, latest 5 then 5. Two flag-on answers were empty after 5 attempts and are scored wrong; both were already wrong flag off. Spend from the ledgers: answer $0.28783 (65 calls, `anthropic/claude-sonnet-5`), judge $0.036775 (63 calls, `openai/gpt-4o-2024-08-06`), total **$0.324605**. The flag stays off.

## [1.2.1] - 2026-12-10

Sprints 2 and 3, shipped together. Sprint 2 (the modules page, #147) was planned as `v1.2.0`; no `v1.2.0` tag was cut, so Sprint 2 ships in this `v1.2.1` tag with Sprint 3. Defaults for `retrieval_mode` (`vector`), `extract_mode` (`rules_only`), and `tiered_injection` (true) are unchanged, `vector_k` stays 12, the injection cap stays 1080, `min_similarity` stays 0.58, and `GRAPH_EXPLORER_EXPERIMENTAL` stays false. The LongMemEval-S 500 baseline on the V25 eval database is **0.662 (331/500)**, judged by `openai/gpt-4o-2024-08-06` ([`2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)). Judged by `openai/gpt-4o-mini`, the baseline is 0.662 (331/500), `vector_k_48` is 0.664 (332/500) and `hybrid` is 0.070 (35/500) ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)). `vector_k_24`, `cap_2000`, `cap_4000` and `combined_k48` are **not run**.

### Added
- **#147 — Sprint 2 modules page reads the module manifest (item V).** `GET /api/librarian/modules` loads `modules/*/manifest.yaml` through `hermes_librarian.module_manifest.load_manifest`, quotes `resources`, `external_inference` and `data_exposure` from the manifest, and counts rows (read-only `count(*)`) in each enabled module's own table. Manifest errors are returned, never replaced by fixture numbers; the labelled fixture stays behind `HERMES_MEMORY_MODULES_FIXTURE=1`. The Graph Explorer Modules tab renders a panel only for enabled modules. Tests: `tests/test_module_view.py` and the `*_eval` integration test `tests/test_module_view_rows.py`. Design: `docs/superpowers/specs/2026-12-04-sprint2-modules-visualizer-design.md`.
- **#149 — fast LongMemEval ingest path (eval harness only).** Fixes an undefined `DATASET_PATH` crash in `lme_full_ingest.py`. Adds a resumable embedding cache keyed by a hash of the model and payload (no text stored, gitignored), `--shards K --shard-index i` with per-shard checkpoints and `--merge-shards K`, per-stage profiling (`--profile`), and an extraction drain gate (no live extract jobs and no grounded claim missing `fact_vec`). No `src/` changes.
- **#150 — CPU-only live embeds in shard mode, GPU cache build step, and drain diagnostics (eval harness only).** `--live-embed-device {cpu,auto}` defaults to `cpu` when `--shards` is above 1, and shards require `--embed-cache`. Adds a cache coverage preflight, per-question drain, queue and extraction wait timings, failure reason codes, and an early `extraction_stuck` failure when the missing-vector count stops changing.
- **#151 — shared GPU embed server, live-embed memo, and CUDA/CPU parity check (arm C3, eval harness only).** A shared GPU embed server serves the live embeds of the sharded ingest, a live-embed memo avoids repeat embeds, and a parity check compares CUDA and CPU vectors. The RUNBOOK gains arm C3.
- **#155 — Sprint 3 fixed retrieval sweep arms (harness only, no default changes).** `scripts/eval_sweep_arms.py` holds the arm table and the per-arm summary writer; `lme_generate_tiered.py --arm` and `lme_judge.py --arm` run one arm answer-only against the ingested eval database. Arms, one factor from the `tiered_on` baseline (`vector_k` 12, injection cap 1080, `retrieval_mode` vector, `min_similarity` 0.58): `vector_k_24`, `vector_k_48`, `cap_2000`, `cap_4000`, `hybrid` (skipped and recorded when the database has 0 claims rows), and `combined_k48`. `tiered_off` is the existing condition. Each arm has its own trace, judge file and spend-cap ledger. `python -m scripts.eval_sweep_arms summarize` writes one JSON with gold-session coverage, accuracy by question type, tokens, prefetch p50/p95 and cost, or `not measured yet`. Cap arms above 1200 raise `INJECTION_HARD_CAP` inside the harness process only. Tests: `tests/test_eval_sweep_arms.py` (no network, no database, no dataset text). No accuracy or dollar figure is claimed.
- **#156 — Empty answer replies no longer stop the 500-run, and the judge model is selectable (harness only).** `lme_openrouter_client.py` retries an empty reply (HTTP 200 with `content: null`, `""` or no choices) within its bounded attempts and then returns a marked empty result instead of raising. The generators record the question as a failed answer (`answer_failed: true`, `answer_error`), the judge records it wrong without spending a judge call, and the sweep summary counts it in `answer_failed` and scores it wrong. `lme_judge.py --judge-model` / `LME_JUDGE_MODEL` choose the judge (default `openai/gpt-4o-2024-08-06`); a non-default judge writes `lme_judged/<namespace>__judge-<slug>.jsonl`. `eval_sweep_arms summarize --judge-file-model` reads those files. Tests: `tests/test_lme_empty_reply_judge_model.py`.

### Fixed
- **#152 — Per-turn writes slowed down as the graph grew (sequential scans).** Migration `V25__age_hot_path_indexes.sql` indexes what each turn write runs: an `id(v)` expression index on every AGE vertex label (the edge MERGE endpoint lookup, which read every row of `Turn` and `Session` per edge), `start_id` / `end_id` / `id` on every edge label (`NEXT`, `IN_SESSION` and `ABOUT` had none), a partial `durable_job (kind, attempts)` index for `job_claim`'s fail-out update, and `conversations (agent_identity, session_id, ts, id)`. It creates the runtime labels when missing and ANALYZEs every label table. `docs/ops/v25_explain_hot_path.psql` (read-only EXPLAIN) and `docs/ops/v25_indexes_concurrently.psql` (the same indexes with `CONCURRENTLY`, for an eval database only) are included. A clean full C3 rerun with V25 from the first question finished in `TIME_FULL_C3_V25 real=7402.552` s (~2 h 3 m, 121.6 to 122.6 ms per landed turn). That is the ingest timing baseline; see `docs/evals/longmemeval/500_run/RUNBOOK.md`.
- **#155 — Setup schema showed `tiered_injection` default `false`.** `CONFIG_SCHEMA_FIELDS` now says `true`, the dataclass default since Gate G8 (2026-11-25). Test: `tests/test_config_tiered_schema_default.py`. The stale "Off (default)" comment in the tiered-off branch of `prefetch` in `provider.py` is not touched here.

### Changed
- **#153 — Docs: full C3 LongMemEval ingest results.** `docs/evals/longmemeval/500_run/RUNBOOK.md` gains a section with the measured numbers from the full 500-question C3 ingest on the T1000:
  - 500/500 questions, `failed_count` 0 on all four shards.
  - `real=41889.71` s, about 11.6 h.
  - 690.2 to 697.8 ms per landed turn per shard.
  - VRAM flat at 1107 MiB; embed server `failed_texts` 0.
  - Cache build: 186,601 texts, plus the manual recovery from a CUDA OOM.

  The run is mixed pre/post V25: the indexes were built concurrently at about question 96 to 100, and ms/turn fell from as much as 1,934 to about 161. The section also covers EXPLAIN timings before and after, why the 8-question profile could not predict scaling, and the open items. Every number cites its source file on Ray's machine. Only summary numbers are committed. A later clean V25 rerun replaced the "target not demonstrated" note; see the entry below.
- **#154 — Docs: clean V25 LongMemEval ingest is the timing baseline.** `docs/evals/longmemeval/500_run/RUNBOOK.md` gains a section for the 2026-12-05 clean full C3 run on a fresh `hermes_memory_eval_lme500_v25` database, with V25 in place from the first question:
  - 500/500 questions, `failed_count` 0, shards exit 0.
  - `TIME_FULL_C3_V25 real=7402.552` s, about 2 h 3 m (about 5.7× shorter than the mixed run's `real=41889.71` s).
  - 121.6 to 122.6 ms per landed turn per shard; `graph_flower` 65.12 to 65.91 ms/turn (down from 632.9 to 640.4).
  - VRAM 1107 MiB; embed server 142,633 requests, `failed_texts` 0; cache `missing` 0.
  - Per-question ms/turn still grows with database size (first-eight mean 79.5–82.9, last-eight mean 160.5–162.4).
  - Empty-dump sha256 `5bc7076f9a2eb0299bf1c820677495c4264920ba588fbb46d14d82a2f3c8c797`; database size after ingest 8,858 MB.

  The launch recipe now sets `HERMES_HOME` to an empty directory so `~/.hermes/config.yaml` cannot point the harness at production (the harness refused port 5452 before any connection), adds the CUDA library directories to `LD_LIBRARY_PATH` for the embed server only, and launches long jobs with `nohup setsid`. Ray accepted the ~2 h 3 m result as the ingest timing baseline. QA and accuracy on this ingest are not measured yet. Every number cites its source file on Ray's machine. `ROADMAP.md` records the baseline and marks the 2 h ingest target met.
- **#157 — Docs: Sprint 2 and Sprint 3 wrap-up.** Commits the Sprint 3 baseline (judged by `openai/gpt-4o-2024-08-06` and by `openai/gpt-4o-mini`) and the `vector_k_48` / `hybrid` sweep summary (gpt-4o-mini judged) under `docs/evals/longmemeval/500_run/artifacts/committed/`: [`2026-12-08-sprint3-sweeps-mini-baseline.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json) and [`2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json). Updates the Sprint 2 and Sprint 3 statuses and the honesty log in `ROADMAP.md`. Only summary numbers are committed. No default, `src/`, or version change.


## [1.1.0] - 2026-12-04

Sprint 1 (Horizon II, the platform). Defaults for `retrieval_mode` (`vector`), `extract_mode` (`rules_only`), and `tiered_injection` (true) are unchanged, and `GRAPH_EXPLORER_EXPERIMENTAL` stays false. Every new module ships turned off: `enabled` defaults to false. **The LongMemEval-S 500 re-run on v1.0.2 has not been run** (it needs Ray's Quadro T1000 and about 20 hours of ingest). The harness and runbook are in this release; a finished accuracy score is **not run**, and every accessibility metric (peak RAM, peak VRAM, call counts) is **not measured yet**. The target date for v1.1.0 was Tue 22 Dec 2026. It is cut early because the three lanes were green and reviewed.

### Added
- **#146 — module manifest loader and the default-off reference module.** `src/hermes_librarian/module_manifest.py` reads the field contract in `docs/superpowers/specs/2026-12-04-module-manifest-contract.md`. `modules/reference` is the copyable reference module, with `enabled: false`. `hermes-memory-doctor` (`src/hermes_librarian/module_doctor.py`) prints RAM, VRAM, and what leaves the machine from the manifest, and reports drift when an applied module table is missing. The reference table is `modules/reference/migrations/V1__reference_note.sql`. It is applied only when the module is enabled, recorded in `migration_history` as `module:reference:V1`, and is not in the core `sql/migrations` chain, so a core migrate with the module off creates no `reference_note` table. Resource figures are not measured yet.
- **#145 — answer-only eval harness and v1.0.2 LongMemEval re-run prep.** `scripts/eval_answer_only.py` refuses ports 5450 and 5452 and any database that is not an `*_eval` database, checks the landing gate (`embedding IS NOT NULL`) before any answer call, and uses `min_similarity` 0.58 for the baseline. `scripts/eval_rerun.py`, `docs/evals/longmemeval/500_run/RUNBOOK.md`, and a pinned `config.json` (v1.0.2, database `hermes_memory_eval_lme500_v102`) prepare the re-run on Ray's machine. Committed artifacts hold judgments, metrics, and traces with turn ids, hashes and summaries, never raw haystack text. A manual live-smoke workflow (`.github/workflows/eval-live-smoke.yml`) calls no hosted model. The 500-question re-run was not executed: its result is **not run**.
- **#144 — release check.** `scripts/release_check.py` refuses a `v*` release unless the version sites match, `CHANGELOG.md` names every merged pull request since the previous tag, the seven required check runs are green on the commit, `tests/test_release_wording.py` passes, the README front door and pin match, the tag does not already exist (or was not moved), and the default flags are unchanged. A `v*` tag push runs it before the GitHub Release step, and the **Release check** workflow (`.github/workflows/release.yml`, `workflow_dispatch`) runs it in `pre-tag` mode without creating a tag. Adds `RELEASING.md`, a sprint-release checklist issue template, and CODEOWNERS entries for the release files.
- **#143 — owner-isolation test and contributor onboarding.** `tests/integration/test_owner_delete_isolation.py` plants two owners in one session and checks that owner B's delete leaves owner A's rows. No cross-owner delete turned up. `CONTRIBUTING.md` and `docs/contributing/adding-a-module.md` say how to add a module without editing the core.

### Changed
- **#142 — docs.** Records v1.0.2 and the Sprint 1 work order in `ROADMAP.md`.
- **#146 / #145 — wheel and static release gate.** The wheel bundles `modules/reference` (`setup.py`) and installs the `hermes-memory-doctor` entry point (`pyproject.toml`). `scripts/release_gate.py` stages `modules`, `RELEASING.md` and `.gitignore` so the static gate sees them.

## [1.0.2] - 2026-12-04

Patch on top of 1.0.1. Defaults for `retrieval_mode`, `extract_mode`, and `tiered_injection` are unchanged. No finished LongMemEval-S 500 score is in this release.

### Added
- **#130 — public roadmap and gap-area specs.** `ROADMAP.md` is the release train. Design notes cover typed quantities, an answer-only retrieval ablation, lexical and temporal retrieval, docs-as-memory, a competitor comparison, and Phase 2 small models. LOE figures are estimates. MEM-8 numbers stay Ray's in-progress pass, not a finished score.
- **#131 — free release CI.** Jobs `wheel (clean venv)`, `schema (fresh AGE)` (migrations from zero, upgrade from tag `v1.0.1`, and rollback), and `release gate (static)` run on pull requests, pushes to `main`, and `v*` tags. The `release` job attaches `dist/*.whl` from the clean-venv job. It does not publish to a package index.
- **#137 — LongMemEval-S harness.** `docs/evals/longmemeval/500_run/` runs 500 questions in four conditions on an `*_eval` database. Ingest stamps each turn with the benchmark haystack date via `sync_turn(captured_at=)`. The snapshot committed with that PR is in progress (`no_memory` 500/500, `full_context` stopped at its spend cap at 35/50, tiered conditions partial). Those partial figures live in that directory's README and are not a finished 500 score.
- **#138 — `hermes-memory-install` is the single front door.** After the installed database is up, it installs the package into `~/.hermes/hermes-memory/venv` using the wheel's declared dependencies (no apt package for `fastembed`, and no `--break-system-packages`) and wires the setup skill through `skills.external_dirs`. A second run does not duplicate that entry. `hermes-memory-uninstall --force` still deletes the database volume; `--force --keep-db` keeps it, and both remove the venv and skill wiring. `hermes-librarian-install` and `hermes-librarian-uninstall` are aliases of those two commands.
- **#139 — weekly branch cleanup.** `.github/workflows/branch-cleanup.yml` reports merged remote branches. Deletion runs only on a manual dispatch that asks for it, or when `BRANCH_CLEANUP_DELETE` is true. `wip/*`, `release/*`, `gh-pages`, protected branches, open pull requests, `main`, and tags are not removed.
- **#140 — principles, module manifest contract, and accessibility metrics.** `PRINCIPLES.md` states seven principles. `docs/superpowers/specs/2026-12-04-module-manifest-contract.md` is the field list; the loader does not read it yet. `docs/evals/accessibility-and-efficiency.md` names the metrics a later run must record. Every metric on that page is not measured yet. The roadmap gains three horizons and a readiness rule, and pulls the reference module and contributor onboarding into Sprint 1. Dates do not move.

### Changed
- **#132 — release wording.** `RELEASE_CRITERIA.md` no longer says `v1.0.0` closed the MVP bar or that the tree is still Alpha `0.9.0`. `OC-MVP-3` and `OC-MVP-4` stay Open. The README names the CI `release` job rather than a CD workflow. Upgrade help, the librarian skills, and `ui/graph-explorer` follow `pyproject.toml`.
- **#136 — docs pass.** The README quickstart, the default / opt-in / experimental feature list, and the description of answering as vector retrieval with the graph off the prompt path. Roadmap and contributing are linked from the top. Tiered-injection tables moved to `docs/evals/README.md` with the same figures and the same JSON sources. `CONTRIBUTING.md` points at `ROADMAP.md` and at the existing `good first issue` / `help wanted` labels.
- Uninstall commands are separate alternatives, with an explicit warning that `--force` without `--keep-db` deletes the database volume.
- **#135 — Graph Explorer inside Hermes is experimental and off by default.** The sidebar page (`desktop-plugins/graph-explorer/`) loads a notice and does not embed `http://127.0.0.1:7890/api/librarian/explorer`. Hermes blocks that address on the `@url` accessor (`Blocked: URL targets a private or internal network address`). This change does not relax that guard. Opt in with `localStorage.setItem('hermes.graphExplorerExperimental', '1')`. The browser inspector is unchanged. `GRAPH_EXPLORER_EXPERIMENTAL` stays false.

### Fixed
- **#133 / #118 — graph text containing `$` is bound as an agtype map** instead of dollar-quoted interpolation. The issue is closed.
- **#134 — cold-start prefetch.** The first prefetch after `initialize` no longer spends `prefetch_timeout_s` (still 2s) on a cold ONNX embedder load or a first database touch. Init starts the embedder load alongside database setup, then warms one pool connection and one vector probe before returning. A timed-out prefetch is logged and counted (`prefetch_timeouts`, `last_prefetch_outcome="timeout"`) instead of looking like an empty recall. Warm-up timings are logged as `embed_s`, `db_s`, and `blocked_s`. The 2.0–3.3 s and 0.13–0.49 s cold-start figures stay Ray's 1 Dec 2026 traces. They are not a file in this repo.

## [1.0.1] - 2026-11-28

### Fixed
- **#123 — the per-turn noun label lookup scanned the entire `noun` table.**
  `fetch_noun_labels()` ran an unscoped `SELECT label FROM noun` on every
  turn, so cost grew with total nouns stored, not with the current turn.
  Replaced with `candidate_label_slugs()` (computes the current turn's
  candidate slugs with no DB access) + `Store.fetch_noun_labels_for_slugs()`
  (`WHERE slug = ANY($1)`, backed by a new `idx_noun_slug` index). A
  20-question growth check after the fix, ingested into one continuously
  growing database (14,576 noun rows by the end), showed a flat
  seconds-per-turn curve (mean 301.6ms, stdev 14.6ms, weak r=0.45 vs.
  cumulative rows) — the fix holds as the table grows.
  - `noun.slug` (migration `V24__noun_label_slug_index.sql`) is a plain
    column, not SQL-`GENERATED`: Python's `_slug()` and Postgres's `lower()`
    diverge on some non-ASCII input (Turkish dotted capital `İ` lowercases
    to two codepoints in Python, one in Postgres), so the authoritative
    value is written once in Python on every `upsert_noun()` call, with a
    best-effort SQL backfill for rows that predate the migration.
- **`scripts/migrate.py` sorted migrations lexicographically, not numerically** -- "V10" sorted before "V2" as strings, so every double-digit migration ran before every single-digit one. Latent since V10 landed; didn't affect `v1.0.0` because no migration before V24 happened to depend on a table a single-digit migration created in a separate file, so either order produced the same end state. Exposed by V24 (`ALTER TABLE noun ...`), which depends on V9 (`CREATE TABLE noun ...`): CI caught it as `relation "noun" does not exist` on a fresh database. Fixed to sort by the numeric version. No hotfix needed for `v1.0.0`; already-installed databases have V1-V23 recorded and only run V24 under the corrected order.

## [1.0.0] - 2026-11-27

First public release. Covers everything on `main` since tag `v0.9.0`, including what
tag `v0.10.0` (`e55ac82`) pins. `v0.10.0` was a pin for the LongMemEval dry run, not a
release, and it has no changelog section of its own.

### Added
- **Tiered memory injection and agent fetch tools (Spec 8, #117).** The injected memory block
  now holds a capped number of full spans (`full_span_cap`, default 4) plus short pointer
  summaries (`pointer_cap` 15, `pointer_token_budget` 300). The agent gets two provider-scoped
  tools: `memory_get` (fetch full bodies by id) and `memory_search` (search memory directly).
  Per-turn limits: `memory_get_max_ids` 10, `memory_search_max_k` 10,
  `memory_tool_calls_per_turn` 5.
- **Graph layer: claims, extraction, shadow retrieval (#91).**
  - Owner-scoped claims built from evidence rows, with event-time timelines (V18).
  - A `durable_job` queue (V19), with rules and model extraction running on a worker off the
    prompt path.
  - A `retrieval_shadow` log (V20/V21) that compares RRF/MMR claim retrieval with a bounded
    2-hop walk against the served path, without changing the prompt.
- **Opt-in hybrid claim retrieval (#94):** `retrieval_mode: hybrid` serves grounded facts with
  cited supporting turns. The default stays `vector`.
- **Opt-in model claim extraction with batching and usage tracking (`f2a02a5`).**
  `extract_mode: rules_then_model` batches eligible user turns (8 turns, 10-minute idle,
  30 minutes from the first turn, or session close). `/api/health` reports pending jobs,
  model calls and token usage. The default stays `rules_only`.
- **Spec 3 model tier (#103, #105, #106):**
  - First-person grounding.
  - Same-session context loading.
  - `extract_model_schema` (`json_object` | `json_schema`).
  - Wider paraphrase cues and role normalization.
  - Content-free turns no longer enqueue model jobs.
- **Spec 4: assistant replies as unconfirmed claims (#108),** behind
  `extract_assistant_replies` (default `false`). Assistant-only facts stay `unconfirmed` and
  never become current on their own. Injected `<memory>` blocks are stripped before extraction.
- **Spec 5: work memory, EXPERIMENTAL (#109, #110):**
  - `work_item` / `work_artifact` / `work_event` tables (V23), behind `work_capture`
    (default `false`).
  - Keyed HMAC content hashes.
  - Fixed false positives in the verdict matcher, and synthetic rows are no longer picked as
    the "ask".
  - Nothing populates `work_artifact` yet (T5.5b). Gate G5, which decides whether this turns
    on by default, has not passed.
- **Spec 7: session-level task splitting for work capture (#115).** Uses rule-based boundaries
  with no model call. Each closed segment gets its own `extract_work` job. Marker-only
  segments merge into a neighbor, and status lookahead is added. Gate G7 decides whether
  production item extraction runs.
- **Claims Graph Explorer (#93):** a live storage inspector at
  `http://127.0.0.1:7890/api/librarian/explorer`, owner-scoped and read-only, with an optional
  Hermes Desktop sidebar pin (`desktop-plugins/graph-explorer/`).
- **Spec 0 golden-extraction eval harness (#95), plus Spec 1 paste segmentation with a
  `document` speaker and Spec 2 first-person functional rules (#96):**
  - First-person rules: `lives_in` / `based_in` / `works_for` / `role_is`.
  - Migration V22.
  - Golden-set precision went from 0.556 to 0.909 and recall from 0.455 to 0.909. Sources:
    `docs/evals/2026-11-17-golden-rules-only.json` (before) and
    `docs/evals/2026-11-17-spec1-2-merged-golden-rules-only.json` (after).
- Entities with alias equations and merges; a span deletion API that rebuilds what the spans
  supported.
- Health and verify report claims by status, job counts, drift repair, and the legacy
  migration check.
- Retrieval eval harness for the provider (`scripts/eval_memory.py`, #90).
- Durable write outbox (V16 `write_outbox`, V17 idempotency):
  - `sync_turn` / `on_memory_write` record each write before queuing it.
  - When the queue is full, the write is deferred to the outbox instead of dropped.
  - Leftover rows replay at start and every 30 s with `SKIP LOCKED` claims.
  - Replays carry `outbox_id`, so a turn is not written twice. (See Known issues: #119.)
- Harness metrics: entity coverage, cross-owner leakage, and a burst/shutdown/replay
  durability mode (`--durability N`).
- The resolved Postgres target is logged at startup with the password stripped (`redacted_dsn()`,
  #111).

### Changed
- **`tiered_injection` now defaults to `true`** (Spec 8, Gate G8 passed on T8.4c,
  `docs/evals/t84c_final_report.json`).
  - Both independent graders' 95% CIs on the paired multi-span accuracy delta exclude zero.
  - Win/loss favors "on" 11-1 and 13-0.
  - The 5 single-fact controls show zero regression.
  - The two earlier rounds are in the same file trail: T8.4 was null
    (`docs/evals/t84_final_graded_report.json`) and T8.4b was small
    (`docs/evals/t84b_final_graded_report.json`).
  - To get the old unlimited-full-span behavior back, set `tiered_injection: false` in a
    profile's config.
- `memory_get` / `memory_search` ids are source-qualified (#117 review):
  - A bare number is a conversation, `mem:<id>` is a memory entry, and `doc:<id>` is a doc
    chunk. `memory_get` fetches each one from its own owner-scoped table.
  - `memory_get` returns full bodies (redact the whole body, then window, then escape). When the
    output budget binds, it reports `truncated` with `next_offset` and lists `omitted` ids.
  - `memory_search` applies the real conversation role and the same uptake/claim overlays as
    prefetch.
- **Ingest embeds mentions in batches (#122).** A turn's mention labels go through one
  `embed_texts()` call instead of one `embed_text()` call per mention. On the 3 profiled
  LongMemEval questions this meant about 4.6× fewer embed calls and 1.3–1.8× less time in the
  embedding stage (`docs/evals/longmemeval/batching_fix_before_after.json`).
  - Total wall-clock per question did not improve in that measurement (average 0.95×). The
    eval database grew between passes, and the unscoped noun-label scan (#123) got slower as it
    grew.
  - Vectors match per-call embedding within 1e-4.
- **The local embedder is shared process-wide (#122).** In-process fastembed/ONNX embedders are
  cached by model, so creating several providers in one process no longer loads several copies
  of the model. HTTP-backed embedders are deliberately not shared, because they are bound to
  the event loop that created them.
- **Retrieval packing (#114):**
  - Similarity is now the primary sort key within a bin.
  - 30% of the token budget is reserved for the strongest matches across both bins.
  - The default `min_similarity` floor went from 0.55 to 0.58.
- Embeddings default to in-process fastembed/ONNX (`nomic-embed-text`, 768-d), and Ollama is
  no longer a prerequisite. `hermes-memory-install` warms the local model. Set
  `HYBRID_AGE_EMBED_URL` only if you want an HTTP override. When upgrading an install, remove
  any leftover `HYBRID_AGE_EMBED_URL=…11434…` from `.env` to switch off Ollama.
- Claims are owner-scoped and derived from evidence (`claim_evidence`).
  - `status` replaces `valid`, which is now a read-only mirror.
  - Contradictory statements resolve to the newer one.
  - Functional facts (lives in, works for, based in, …) keep an event-time history, and
    corrections restore the previous value.
- Rules extraction is stricter: `RULES_VERSION` 4, proper names must be mixed-case, and Title-Case
  `is` needs a proper-name subject. Markdown/code junk objects are rejected, and shell pastes
  count as code (#99, #100, #101).
- Write capture uses the `durable_job` table, and `write_outbox` is no longer written.
- Graph expansion is owner-scoped. A path is kept only if one of its provenance turns belongs
  to this memory owner, and its provenance is trimmed to those turns.
- `hermes-memory-verify --dsn` uses that DSN for the provider write path too.
- Local integration smoke tests honor pytest's explicit `--dsn` and reject targets outside the
  isolated `hermes_test` database.
- Extraction jobs convert captured ISO timestamps to timezone-aware datetimes before binding
  them to `timestamptz`.

### Security
- **Redaction hardening (#117).** While grading the T8.4 eval, two real secrets were found
  passing through the full-span render path: a password written in prose and a phone number.
  `_span_tag` (the Tier-1 / `memory_get` path) now redacts before escaping. New rules cover
  prose passwords, phone numbers and email addresses, and the JWT-shape and prose-password
  patterns were tightened against false positives. The leaked copies were scrubbed. Details:
  `docs/archive/hermes-memory-dev-spec.md` `8.5.1.
- Work-item summaries redact credentials before summarizing (#115).
- The legacy injection renderer now escapes stored content, so a span containing
  `</PAST_CONTEXT>` or a fake `<system>` block can no longer close the memory fence (#114).

### Known issues
- [#118](https://github.com/rubyrayjuntos/hermes-librarian/issues/118): content containing `$`
  fails to get a graph vertex. The failure is logged as a warning and not fatal; the
  conversation row still lands. Reproduced with a test (`xfail(strict=True)`, PR #120).
- [#119](https://github.com/rubyrayjuntos/hermes-librarian/issues/119): under heavy write pressure,
  when the outbox fallback also times out, `sync_turn()` can drop a write with only a WARNING
  log line. Reproduced with a test (`xfail(strict=True)`, PR #121).
- [#123](https://github.com/rubyrayjuntos/hermes-librarian/issues/123): every turn write reads the
  whole `noun` table, so ingest slows as the database grows.
- [#125](https://github.com/rubyrayjuntos/hermes-librarian/issues/125): `test_two_sessions_share_nouns_without_passport_bleed`
  (property test, hypothesis-driven) fails on a clean `main` checkout -- confirmed pre-existing,
  not a regression from any merged PR. The `observed_boosts == {0.0, 1.0}` assertion is too
  strict for some small hypothesis-shrunk examples (few labels/turns can legitimately produce
  zero 2-hop provenance-boosted edges). Marked `xfail` (not `strict`, since hypothesis-driven
  generation could legitimately XPASS by chance on some runs), PR #126.

## [0.9.0] - 2026-11-14

Pre-release for human-observed install testing. Not a public release.

### Added
- Install without a clone: the wheel bundles the install assets and records the commit it was built from. `pip install git+https://github.com/rubyrayjuntos/hermes-librarian@<tag-or-commit>`, then `hermes-memory-install`.
- Plugin manifest (`plugin.yaml`) declares dependencies; `hermes memory setup hybrid-age` admits them into Hermes's runtime.
- `hybrid_age.memory_scope` (default `shared`): one memory per profile across chat sessions; `session` restores per-chat isolation.
- Disposable release gate (`scripts/release_gate.py`) and an isolated live lifecycle (`--execute`).
- Fountain live inspector (`docs/graph/fountain.html`) via `hermes-memory-api` on `127.0.0.1:7890`.
- First-time install CLI (`hermes-memory-install`) plus upgrade / migrate / uninstall / backfill.
- Instrumented prefetch / injection cockpit and graph path expansion (#59).
- Write-outcome ledger (`WriteOutcome` / `WriteLedger`): drain records enqueue, embed, SQL turn, flower, nouns, mentions, and memory SQL; counts `dropped_writes`, `writes_failed`, `embed_null`, `graph_degraded`. Counters are process-local (restart zeros them); `record()` redacts `detail`. After insert B, `conversations.drain_status` is `complete` / `embed_null` / `graph_degraded` (V11). L1 insert failure still leaves no row. Live-shaped eval counts unpassported turns via the passport anti-join, not `drain_status`.

### Security
- Viz API CORS scoped to loopback/`null`; bind remains `127.0.0.1` (#61).
- Ingest transaction SAVEPOINT / batched MERGE hygiene (#62).
- Secrets/config hygiene: password leak fix, atomic config, `sql/example` (#63).
- Ghost kNN DoS caps and namespaced bridge keys (#60).

### Changed
- Documented clone-first wheel and provider discovery, recorded installation ownership, and safe uninstall behavior.
- CI is pip-only (no Poetry). Lint job runs ruff + mypy on extracted modules.
- Nightly job runs a real Ollama embed e2e (`hermes-memory-verify`), not a stub.
- Integration CI runs `test_verify_pipeline` and `test_bridge_symmetry` against `HYBRID_AGE_DSN`.
- P3/P4 property tests are live on `extract_nouns` (docs no longer claim they are skipped).
- Legacy Title-Case cosine linker lives in `about_concepts.py`; conversation writes use mentions + flower.
- Ingest boots like the provider: `apply_pending_migrations` then `Store.require_schema_head`.
- Viz API split: `graph_runtime` / `graph_http` / `graph_server` entrypoints.
- Librarian/pane health merges write-ledger counters into the Store health payload.
- Conversation drain stamps `drain_status` after insert B (`complete` / `embed_null` / `graph_degraded`). Live-shaped eval still uses the passport anti-join for `unpassported_count`, not this column. Prefetch still returns `""` for both empty recall and read failure; logs distinguish them (`prefetch empty recall` vs `prefetch failed`).
- Rewrote ABOUT recency integration as mentions + magnitude ranking (`test_expand_graph_stronger_mentions_ranks_first`); mentions decay stays in `store_expand` / walk tests.

### Fixed
- Uninstall: compose shutdown needs the interpolation variable; no longer calls a nonexistent `hermes restart`; `--keep-db` keeps the password its volume needs.
- Verify cleanup removes claim rows before synthetic conversations (RESTRICT foreign keys).
- Provider loads in the gateway (dependency admission) and no longer logs failed imports for CLI modules.
- Shared memory is owned per profile, so profiles on one database do not merge memories.
- Source distributions and checkout installs keep the pinned commit and dirty state.
- Prefetch fencing so Hermes sanitize keeps SEED/Path (#58).
- Graph search packing, live graph name, concept embed batching (#59 review).

## [0.1.0] - 2026-08-24

First tagged release. Six kanban cards ([docs/archive/plans/board.md](docs/archive/plans/board.md)).

### Added
- **C1 — Scaffold & consolidation:** `src/hermes_librarian/` package layout with
  `register(ctx)` entry point; dashboard HTML moved to `docs/dashboard/`;
  extraction prototypes parked under `legacy/scripts/`; dev extras.
- **C2 — Docker + schema + indexes:** thin Dockerfile over
  `apache/age:release_PG17_1.6.0` + pgvector (PG17 1.7.0 tag does not exist);
  docker compose stack on `127.0.0.1:5450` with healthcheck; `sql/init/*.sql`
  creating extensions, tables (extractor-ready columns), HNSW/GIN/BTREE indexes,
  and the `hermes_knowledge` graph on first boot.
- **C3 — Provider port:** `HermesLibrarianMemoryProvider` implementing the Hermes
  `MemoryProvider` ABC (`provider.py`, `config.py`, `embed.py`, `store.py`);
  config_schema powering `hermes memory setup hybrid-age`; installable via
  plugin dir or pip entry point `hermes_agent.memory_providers`.
- **C4 — Ingest port:** `hermes-memory-ingest` CLI — hash → chunk → embed →
  pgvector + batched AGE MERGEs + bridge rows; dedup (re-run = 0 new entities)
  and file-hash drift detection with per-codebase state files.
- **C5 — Verify harness & tests:** `hermes-memory-verify` end-to-end smoke-check
  CLI; Hypothesis property suite P1–P8 (18 passed / 1 skipped; P3/P4 deferred to
  v0.2); GitHub Actions CI — unit matrix, integration job, nightly stub.
- **C6 — Docs truth-pass:** README rewritten against reality, CONTRIBUTING
  updated (kanban flow, test requirements, DDL rules), architecture.md refreshed,
  AGE quirks extended, this changelog created.

### Notes
- Tested against Hermes Agent v0.20.x. MIT licensed.

## Document changelog

| Version | Created | Modified | Author | Notes |
|---|---|---|---|---|
| 1.1 | 2026-08-24 | 2026-11-13 | Codex | Record packaging and lifecycle contract documentation. |
| 1.2 | 2026-08-24 | 2026-11-14 | Claude | Put `[Unreleased]` above `[0.9.0]`; moved items already in tag `v0.9.0` into the 0.9.0 section; added eval harness and Phase 0 entries. |
| 1.3 | 2026-08-24 | 2026-11-14 | Codex | Record isolated explicit-DSN support for the integration smoke suite. |
