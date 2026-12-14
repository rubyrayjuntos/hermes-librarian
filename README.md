<img width="2048" height="1152" alt="hermes_librarian_banner" src="https://github.com/user-attachments/assets/109ea41f-2787-443f-a815-18139f80da4c" />

# The Hermes Librarian

**Persistent memory for [Hermes Agent](https://github.com/nousresearch/hermes-agent).**
Unofficial community plugin, provider name `hybrid-age`. Package `hermes-memory`. License MIT.

**v1.6.0** (`pyproject.toml`, `src/hermes_memory/plugin.yaml`) is the current tag, for a single local operator. Postgres, pgvector, and Apache AGE share one database. Every bind in the install path is loopback (`127.0.0.1`). Production-scale rows (fleet deploys, auth off loopback, a human-judged golden set in CI) stay open in [`RELEASE_CRITERIA.md`](RELEASE_CRITERIA.md).

New in v1.6.0 (Sprint 7, #174, ROADMAP item 8): adaptive candidate depth behind `adaptive_k: false` (default **off**, pinned by `release_check`). With it on, one owner-scoped vector query asks for `adaptive_k_max` (48) hits, a stop rule (`gap` or `sessions`) picks a depth past `vector_k` (12), and the hits past `vector_k` become one-line pointers packed after every span and neighbor, so the spans of a block stay the flag-off spans. Free exit: gold-session coverage with pointers 0.77 flag off, 0.786 gap, 0.8 sessions, with over_cap 0 and other-owner turns 0 ([`2026-12-13-sprint7-adaptive-k-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-k-exit.json), `phases`). Judged with the cheap judge: sessions 96 to 99 correct on its 154 changed questions (+3, 0 right-to-wrong; [`2026-12-13-sprint7-adaptive-sessions-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-sessions-judged.json)), gap 78 to 78 on its 119 (1 right-to-wrong; [`2026-12-13-sprint7-adaptive-gap-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-gap-judged.json)). `adaptive_k` stays off, and the Sprint 7 exit is not claimed. Also in this release: the integration smoke test targets only `hermes_test` and no longer falls back to docker compose, and the 40 ms aggregate latency gate is a verdict only on a quiet host. No migration. `vector_k` 12, `min_similarity` 0.58 and the 1080 cap are unchanged.

New in v1.5.0 (Sprint 6, #172): question-type routing and a hybrid-retrieval repair, all behind flags that default **off**. With `question_routing` on, `count`, `sum` and `date_diff` questions add the owner-scoped lexical arm, `latest` questions add the current claim and its previous interval ahead of the excerpts, and `lookup` questions keep today's bytes (436/436 router-lookup questions byte-identical to flag off, `phases.routing.router_lookup_identical_to_off`, [`2026-12-13-sprint6-routing-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-routing-exit.json)). The hybrid path showed only grounded facts and dropped the vector excerpts (gold_session_coverage 0.012); with `hybrid_excerpts` on it keeps the excerpts under the facts (0.718, `phases.hybrid_before`, `phases.hybrid_fixed`, same file). Router agreement with the v2 route label file is 362/500 = 0.724 ([`2026-12-13-sprint6-route-agreement-v2.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint6-route-agreement-v2.json), `agree`). Judged accuracy is not run, so both flags stay off and the Sprint 6 exit is not claimed. `quantity_aggregate`, `lexical_arm` and `recency_rrf` stay off.

New in v1.4.0 (Sprint 5, #167, plus #166 and #168): migration V27 adds an expression GIN index on `conversations.content` for Postgres full-text search, and prefetch can RRF-fuse an owner-scoped lexical list (`lexical_arm`) and a recency list (`recency_rrf`) with the vector seeds. `lexical_arm`, `lexical_match` and `recency_rrf` all default **off**. On the 35 questions `lexical_arm` changed, judged accuracy went from 29/35 flag off to 28/35 flag on, with knowledge-update 12/13 → 10/13 ([`2026-12-13-sprint5-lexical-judged.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json), `flag_off_correct`, `flag_on_correct`, `by_type`), so `lexical_arm` stays off under decision 30. The packer now budgets with the real token count, so 0/500 flag-off blocks are over the 1080-token cap (was 5/500) and the other 495 blocks are byte-identical ([`2026-12-13-packer-real-token-budget.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-13-packer-real-token-budget.json), `rerun_after_rebase.flag_off`). `quantity_aggregate` stays off. Also since v1.3.0: post-release doc hygiene (#166).

## Read next

- **[PRINCIPLES.md](PRINCIPLES.md)** — seven principles: accessible, purposeful compute, owned, inspectable, optional complexity, evidence, and a community voice.
- **[ROADMAP.md](ROADMAP.md)** — the public plan. Sprint 0 was the v1.0.2 patch. Sprint 4 shipped in v1.3.0, with `quantity_aggregate` default off (the full Sprint 4 exit is not claimed). Sprint 5 shipped in v1.4.0 behind flags that default off. Sprint 6 shipped in v1.5.0 behind flags that default off. Sprint 7 ships in this v1.6.0 release behind `adaptive_k`, which defaults off. New behavior merges turned off until its own recorded comparison says to turn it on.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — how to set up, test, and open a pull request. The maintainer merges.
- **[docs/README.md](docs/README.md)** — map of the spec, the pane contract, and the archive.
- **[docs/evals/README.md](docs/evals/README.md)** — the tiered-injection rounds, with every figure taken from a file in the repo.

Issues that are a good first change use the label `good first issue`. Broader help uses `help wanted`. Both labels already exist on the repository. The roadmap also names `good-first-issue` and `help-wanted`; those hyphenated labels are not on the repository.

## What v1.6.0 actually does

Answering is vector retrieval. The graph is not on the prompt path.

Before Hermes answers, prefetch embeds the query and runs a pgvector search (`HybridAgeMemoryProvider._aprefetch` in `src/hermes_memory/provider.py`). The rendered block is built from those hits. The same function sets the graph-path list to empty, because the renderer does not read graph paths. Apache AGE is still written (session and turn structure, nouns, mentions) and you can browse it, but a graph walk does not choose the text in the prompt.

The default prompt block is a `<memory>` fence with `<grounded>` and `<unconfirmed>` bins, plus short `<pointer>` lines when tiered injection is on (`format_span_injection` in `src/hermes_memory/provider_helpers.py`). Claim rows in Postgres can annotate a hit that vector search already returned (a superseded note, or a live-claim count used while packing). That annotation is a SQL overlay on the vector hits (`Store.span_overlays`). It does not pull extra turns in from the graph.

`retrieval_mode: hybrid` is the switch that puts grounded claim facts on the prompt. `retrieval_mode: shadow` computes that comparison in the background and leaves the prompt on the vector block. The default is `vector`.

### On by default in v1.6.0

These are the `HybridAgeConfig` defaults in `src/hermes_memory/config.py`. `hermes-memory-install` writes `vector_k`, `min_similarity`, `max_tokens`, the embed model, and the graph name. It does not write the flags below, so a normal install keeps these defaults.

| Behavior | Default |
|---|---|
| Retrieval that answers | `retrieval_mode: vector` |
| Tiered injection | `tiered_injection: true` — up to 4 full spans (`full_span_cap`), 15 pointers (`pointer_cap`), pointer budget 300, inside the injection cap |
| Agent tools | `memory_get` and `memory_search`, registered only while tiered injection is on. Per-turn cap `memory_tool_calls_per_turn` 5 |
| Embeddings | In-process fastembed / ONNX, stamp `nomic-embed-text`, 768-d (`src/hermes_memory/embed.py`). Ollama is not required |
| Claim extraction | `extract_mode: rules_only`. Rules run on a background worker, off the prompt path |
| Whose memory | `memory_scope: shared` — one memory per Hermes profile. `session` isolates each chat |
| Where it listens | Installed database `127.0.0.1:5452` / `hermes_memory_installed`. Inspector API `127.0.0.1:7890` |

Stored text is redacted before it enters the memory block (passwords, tokens, phone numbers, emails) in `_span_tag` / `_redact_secrets`.

The setup schema field for `tiered_injection` still says default false and "Off until Gate G8" (`CONFIG_SCHEMA_FIELDS` in `config.py`). The running default when the key is absent is true, and `tests/test_tiered_injection_gating.py` locks that. Set `tiered_injection: false` in `~/.hermes/config.yaml` for the old unlimited full-span block and no memory tools.

There is one walker score, in `src/hermes_memory/walk.py`:

`beam_score = (0.4 * sim + 0.4 * (src_align * tgt_align) * prov_boost + 0.2 * decay) * (magnitude / 8)`

Default answering does not call it. The pane's mention-edge view calls the same function with similarity and alignment at zero, so the drawn weight is the decay and magnitude term (`src/hermes_memory/graph_view.py`). That is the same function, used for display.

### Opt-in, off by default

| Switch | What changes |
|---|---|
| `retrieval_mode: shadow` | Background hybrid comparison, logged, prompt unchanged. Needs `HYBRID_AGE_SHADOW_HMAC_KEY` (the installer writes one). Sample rate `shadow_sample_rate` 0.2 |
| `retrieval_mode: hybrid` | Serves grounded claim facts in the prompt |
| `extract_mode: rules_then_model` | Model fallback for eligible user turns the rules did not cover. Needs `HYBRID_AGE_EXTRACT_URL` and `HYBRID_AGE_EXTRACT_MODEL`. Batches of 8, or after 600 s idle, or 1800 s from the batch's first turn, or when the session closes (`src/hermes_memory/store_jobs.py`). The worker does not block the reply |
| `extract_assistant_replies: true` | Assistant replies may add claims. Those claims stay unconfirmed |
| `HYBRID_AGE_EMBED_URL` | HTTP embeddings instead of the in-process model. Same 768-d stamp |
| `hermes-memory-ingest <path>` | Index a source tree. Unchanged files are skipped on a re-run (`src/hermes_memory/ingest.py`) |

`extract_key` is optional for a local endpoint. The installer's `--yes` path leaves the embed URL empty so a leftover Ollama URL in the environment is not kept.

### Experimental

| Piece | State in v1.6.0 |
|---|---|
| Work capture | `work_capture: false`. Tables exist for work items and events. Gate G5 has not flipped the default (`config.py`). Leave it off unless you are ready to inspect the rows |
| Visualizer | Install still starts a read-only inspector on `http://127.0.0.1:7890/api/librarian/pane` (fountain page) and `http://127.0.0.1:7890/api/librarian/explorer` (claims explorer). Open those in a browser. Do not attach them with `@url`. The in-Hermes Graph page is experimental and off by default. `GRAPH_EXPLORER_EXPERIMENTAL` is false (`desktop-plugins/graph-explorer/plugin.js` and `src/hermes_memory/graph_explorer_page.py`). The page embeds only after `localStorage.setItem('hermes.graphExplorerExperimental', '1')` and a reload. With the flag off, pinning `desktop-plugins/graph-explorer/` shows a notice and does not embed the inspector. Hermes blocks `127.0.0.1` on the `@url` accessor, and the plugin does not bypass that guard. The embed stays experimental. Neither page is on the path that answers. |

Recall works with the inspector closed.

## Compute-aware memory

The direction is local-first. Do the deterministic step first, and call a model only where that step is not enough. Embeddings already run in-process. Facts are extracted by rules unless you opt into a model. A general LLM stays off the prompt path. Later sprints on the roadmap add small task-specific models (a router, a tagger, a reranker) beside the rules, still local, still off until a recorded comparison says otherwise. Answering stays vector retrieval until that comparison is in the repo.

That split is [principle 2](PRINCIPLES.md) (computational proportionality). Accessibility and efficiency — calls, cost, memory, CPU-only, offline, latency, throughput, and bytes that leave the machine — are a release metric in [docs/evals/accessibility-and-efficiency.md](docs/evals/accessibility-and-efficiency.md). That table records each figure with its source file; a figure with no file stays not measured yet.

## Quick start

<a id="Quick-Start"></a>

Today's install path is the wheel built from the `v1.6.0` tag, then `hermes-memory-install`. That command is the single front door (#138). It brings up the installed database on `127.0.0.1:5452` / `hermes_memory_installed`, then installs this package into `~/.hermes/hermes-memory/venv` and wires the setup skill through `skills.external_dirs`. Nothing is published to PyPI. A push of a `v*` tag runs the `release` job in `.github/workflows/ci.yml` after lint, property, integration, `wheel (clean venv)`, `schema (fresh AGE)`, and `release gate (static)`. The release job checks the tag against `pyproject.toml` and `CHANGELOG.md`, then attaches the `dist/*.whl` from the clean-venv job to the GitHub Release. It does not publish that wheel to a package index.

### Prerequisites

- Python 3.11+ (`requires-python` in `pyproject.toml`)
- Docker, with the daemon running
- Hermes Agent on `PATH` (`hermes`), with a chat model already configured

### Install

```bash
pip install "git+https://github.com/rubyrayjuntos/hermes-memory@v1.6.0"
hermes-memory-install --yes
```

`pip install git+…` builds a wheel. From that install, `hermes-memory-install` is the bundled path (`src/hermes_memory/bundled.py`): it does not need a clone, and it does not symlink the plugin at a checkout. With `--yes` it:

1. Pins the commit recorded when the wheel was built.
2. Writes `~/.hermes/.env`. The database is `127.0.0.1:5452` / `hermes_memory_installed`. If `HERMES_PG_PASSWORD` is unset, it generates a password and stores it there.
3. Copies the provider into `~/.hermes/plugins/hybrid-age` and stamps `.hermes-memory-version`.
4. Enables the `hybrid-age` plugin, disables the `pgvector` plugin, and runs `hermes memory setup hybrid-age` for the default profile and the `librarian` profile.
5. Starts the installed Postgres container from `docker/Dockerfile` (`apache/age:release_PG17_1.6.0` plus pgvector) and applies `sql/migrations`.
6. After that database is up, installs this package into `~/.hermes/hermes-memory/venv` with the dependencies the wheel declares. `fastembed` has no apt package, and this step does not pass `--break-system-packages`. It copies the setup skill and adds `~/.hermes/hermes-memory/skills` to `skills.external_dirs`. Running the command again does not add that entry twice.
7. Starts the inspector on `127.0.0.1:7890`, warms the in-process embedder, runs `hermes-memory-verify`, and restarts the Hermes gateway when `hermes` is on `PATH`.

The first warm of the embedder downloads the ONNX model (on the order of 100 MB). The installer prints a warning and continues if that download fails; the first recall retries it.

A clone is a different path. `hermes-memory-install` from a checkout pins `origin/main` (never the implicit `v0.1.0` tag, never your uncommitted tree) and refuses the dev database on `:5450` / `hermes_memory` unless you pass `--reuse-dsn`. Plugin users should use the `pip install` line above.

### Check, then chat

```bash
hermes-memory-verify --require-embed
hermes chat
```

Exit code 0 from verify means the layers it checks passed. Say a few concrete facts in chat. Rules extraction stores claims in the background. The next answer still comes from vector search, not from the graph.

### Uninstall

These are alternatives. Run one of them. `--force` only skips the confirmation prompt. Without `--keep-db`, uninstall appends `--volumes` to the installed Compose shutdown (`src/hermes_memory/uninstall_cli.py`) and the database volume is deleted with the memories in it.

Keep the database:

```bash
hermes-memory-uninstall --force --keep-db
```

Delete the database volume as well:

```bash
hermes-memory-uninstall --force
```

## Configuration

`hermes-memory-install` writes the `hybrid_age:` block in `~/.hermes/config.yaml`. Knobs it does not write keep the dataclass defaults.

| Key | Default when unset | Role |
|---|---|---|
| `dsn_env` | `HYBRID_AGE_DSN` | Env var holding the Postgres DSN. Missing after dotenv raises; there is no silent fallback to `:5450` |
| `embed_model` | `nomic-embed-text` | 768-d stamp |
| `embed_url_env` | `HYBRID_AGE_EMBED_URL` | Empty means in-process fastembed |
| `graph` | `hermes_knowledge` | AGE graph name |
| `vector_k` | `12` | Nearest neighbors fetched per prefetch |
| `min_similarity` | `0.58` | Cosine floor for hybrid-mode seeds. Vector-mode prefetch and `memory_search` do not drop hits under it: the top `vector_k` hits are packed by score into the cap (recall-first packing, 2026-12-14) |
| `max_tokens` | `1200` | Budget input. The injection cap is `int(min(max_tokens, 1200) * 0.9)` (`src/hermes_memory/tokens.py`), so 1080 at the default |
| `prefetch_timeout_s` | `2` | Prefetch deadline, seconds. A timeout returns an empty block |
| `retrieval_mode` | `vector` | `vector`, `shadow`, or `hybrid` |
| `extract_mode` | `rules_only` | or `rules_then_model` |
| `tiered_injection` | `true` | See the schema-field caveat above |
| `memory_scope` | `shared` | or `session` |
| `extract_assistant_replies` | `false` | |
| `work_capture` | `false` | Experimental |

## Developers

```bash
git clone https://github.com/rubyrayjuntos/hermes-memory.git
cd hermes-memory
cp .env.example .env   # set HERMES_PG_PASSWORD
docker compose up -d   # 127.0.0.1:5450 / hermes_memory
pip install -e '.[dev]'
```

| | Host | Database | Started by |
|---|---|---|---|
| Development | `127.0.0.1:5450` | `hermes_memory` | `docker compose up -d` |
| Installed plugin | `127.0.0.1:5452` | `hermes_memory_installed` | `hermes-memory-install` |

```bash
pytest tests/property -q
pytest -q
pytest tests/integration -q -m integration --override-ini="addopts="
python scripts/release_gate.py
```

`pytest -q` already excludes integration (`addopts` in `pyproject.toml`). Integration needs the compose stack. Property tests do not. Branch names, review, and migration rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Known issues

Checked against the issue tracker on 2026-12-03:

- [#118](https://github.com/rubyrayjuntos/hermes-memory/issues/118) is fixed in #133. Graph string values are bound as an agtype map. The issue is closed.
- [#119](https://github.com/rubyrayjuntos/hermes-memory/issues/119) (open): under a heavy write burst, a memory write can be dropped with a WARNING when the queue and the durable outbox fallback are both saturated.
- [#125](https://github.com/rubyrayjuntos/hermes-memory/issues/125) (open): a passport-isolation property test fails on a clean `main` checkout. The changelog records no known user-facing impact.
- [#123](https://github.com/rubyrayjuntos/hermes-memory/issues/123) is fixed in v1.0.1. The per-turn noun lookup is scoped to the current turn's slugs (`candidate_label_slugs` in `src/hermes_memory/extract_nouns.py`, `Store.fetch_noun_labels_for_slugs`).

## Measured so far

Tiered injection is the default because the T8.4c round met the criteria recorded in [`docs/evals/t84c_final_report.json`](docs/evals/t84c_final_report.json). The tables, the earlier null round, and the LongMemEval dry run live in [`docs/evals/README.md`](docs/evals/README.md). LongMemEval-S (500 questions) on the reused V25 eval database, Sprint 3 baseline: 0.662 (331/500), judged by gpt-4o and by gpt-4o-mini, answer model claude-sonnet-5 ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)). The opt-in `quantity_aggregate` exit is in [`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json). Set `tiered_injection: false` to opt out of tiering.

## License

MIT © 2026 The Hermes Librarian Authors.
