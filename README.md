<img width="2048" height="1152" alt="castellan_mem_banner" src="docs/assets/castellan-banner.jpg" />

**Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance.

# Castellan-mem

**Durable. Accountable. Yours.**

Persistent memory for [Hermes Agent](https://github.com/nousresearch/hermes-agent), becoming an independent memory core. Today it is installed as the `hermes-librarian` plugin (provider name `hermes-librarian`, package `hermes-librarian`). License MIT.

Unofficial plugin for Hermes Agent. Not affiliated with or endorsed by Nous Research.

**v1.9.0** (`pyproject.toml`, `src/hermes_librarian/plugin.yaml`) is the current tag, for a single local operator. The Castellan MVP was accepted on 2026-12-22 (#350/#351); the Castellan-mem 2.0.0 Beta is planned and its sprint has not started ([Sprint AD #378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378)) and is not released. Postgres, pgvector, and Apache AGE share one database. Every bind in the install path is loopback (`127.0.0.1`). Production-scale rows (fleet deploys, auth off loopback, a human-judged golden set in CI) stay open in [`RELEASE_CRITERIA.md`](RELEASE_CRITERIA.md).

[Vision](VISION.md) · [KPI tracker](VISION_TRACKER.md) · [Roadmap](ROADMAP.md#outcome-map) · [Decisions](docs/decisions/README.md) · [Governance](GOVERNANCE.md) · [Contribute](CONTRIBUTING.md)

## Castellan-mem and the 2.0.0 Beta

The memory core is independent of Hermes ([ADR-001](docs/decisions/ADR-001-independent-memory-core.md)). The planned product is castellan-mem (the complete memory core), castellan-api (a thin functional interface that exposes everything the core can do) and castellan-adapter-hermes (the Hermes adapter). Adapters identify the caller, and the core decides what that caller may do. The 2.0.0 Beta is tracked in [Sprint AD #378](https://github.com/rubyrayjuntos/hermes-librarian/issues/378), with workstreams for the [Hermes adapter #353](https://github.com/rubyrayjuntos/hermes-librarian/issues/353), [evaluation #381](https://github.com/rubyrayjuntos/hermes-librarian/issues/381), [standalone distribution #382](https://github.com/rubyrayjuntos/hermes-librarian/issues/382), [one installer and CLI #383](https://github.com/rubyrayjuntos/hermes-librarian/issues/383), [session end separate from shutdown #387](https://github.com/rubyrayjuntos/hermes-librarian/issues/387), [remote-embedding compatibility #388](https://github.com/rubyrayjuntos/hermes-librarian/issues/388) and [product naming #389](https://github.com/rubyrayjuntos/hermes-librarian/issues/389). Until the Beta ships, the install steps below are the supported path.

The core package is `castellan-mem` and its Python import name is `castellan_mem` (Ray, 2026-12-23). The code on `main` still imports as `castellan`; the change is Beta work in [#382](https://github.com/rubyrayjuntos/hermes-librarian/issues/382).

Still undecided, and not settled by this README:

- whether the API takes only memory input and output, or also control operations;
- whether Castellan uses its own database or shares one (a proposal that it uses its own database is under review in #382);
- who supplies Postgres;
- whether the current `hermes_librarian` plugin keeps shipping.

The GitHub repository has not been renamed, so links keep the `rubyrayjuntos/hermes-librarian` URL.

## What it is

Castellan-mem gives Hermes Agent long-term memory that stays on your machine. It stores each conversation turn in one local Postgres database (pgvector for vectors, Apache AGE for the graph), embeds the text in-process, and before each reply injects the most relevant past turns into the prompt as a small `<memory>` block. Rules extract facts (claims) in a background worker, off the prompt path. Every service binds to loopback (`127.0.0.1`).

You need Python 3.11+, Docker, and Hermes Agent. The installer starts the database container (Postgres + pgvector + AGE) for you. The short version:

```bash
python3 -m venv ~/hermes-librarian-cli
. ~/hermes-librarian-cli/bin/activate
pip install "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.9.0"
hermes-librarian-install --yes
hermes-librarian-verify --require-embed
hermes chat
```

The full steps, including what the installer changes and how to uninstall, are in [Quick start](#Quick-Start). What changed in each release is in [`CHANGELOG.md`](CHANGELOG.md).

**Trust boundary.** Owner isolation is enforced on active memory retrieval, direct fetch, claims, and deletion paths. The optional local inspector's legacy manifold uses shared topology and may exhibit cross-owner path and score influence; it is not used on the prompt path. Multi-tenant deployment is unsupported. The Librarian is built for one trusted operator: one local database, services on loopback only. Ingested documents and the legacy noun graph are shared by every owner, including across chats in `session` mode. The inspector on `127.0.0.1:7890` shows all owners and has no login; its only guard is that it binds to loopback, so do not expose it. Deleting turns does not yet remove their weight from the legacy noun graph, so a delete is not complete erasure there (ISO-F3). Anyone with the database password can read everything. Details and test evidence: [`HERMES_MEMORY_SPEC.md` §11](docs/specs/HERMES_MEMORY_SPEC.md#11-isolation-matrix-and-trust-boundary).

## When to choose it

By default, storing a turn and extracting facts require no generative LLM calls. Semantic retrieval uses local embedding inference. Recalled excerpts enter the prompt sent to your configured agent model. Optional remote embedding and extraction settings can send additional data to their configured endpoints.

The accuracy cost of that choice is small. On LongMemEval-S (500 questions, `gpt-4o` judge) the current default scores 0.738 with a `gpt-4o` reader and 0.806 with `claude-sonnet-5` ([`2026-12-15-gap-ladder.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json), rungs `span_w400_f8_gpt4o` and `span_w400_f8_uncut`). With `gpt-4o`, Zep reports 71.2%, Mastra RAG 80.05%, and Mastra observational memory (which calls an LLM on every conversation) 84.23%; those are their own runs, and one 500-question run carries about ±4 points, so read 0.738 as close to Zep's self-reported 71.2%, not ahead. Every number, its cost and how it was measured are in [`docs/evals/longmemeval/RESULTS.md`](docs/evals/longmemeval/RESULTS.md). The cost we report is measured on our side only; we have not measured other systems' costs, so we make no "cheaper than X" claim.

## Quick start

<a id="Quick-Start"></a>

Today's install path is the wheel built from the `v1.9.0` tag, then `hermes-librarian-install`. That command is the single front door (#138). It brings up the installed database on `127.0.0.1:5452` / `hermes_memory_installed`, then installs this package into `~/.hermes/hermes-librarian/venv` and wires the setup skill through `skills.external_dirs`. Nothing is published to PyPI. A push of a `v*` tag runs the `release` job in `.github/workflows/ci.yml` after lint, property, integration, `wheel (clean venv)`, `schema (fresh AGE)`, and `release gate (static)`. The release job checks the tag against `pyproject.toml` and `CHANGELOG.md`, then attaches the `dist/*.whl` from the clean-venv job to the GitHub Release. It does not publish that wheel to a package index.

### Prerequisites

- Python 3.11+ (`requires-python` in `pyproject.toml`)
- Docker, with the daemon running, and Docker Compose v2 (`docker compose version` works). The Debian/Ubuntu `docker.io` package does not include Compose; install `docker-compose` or the Compose plugin too
- Permission to run `docker` without `sudo` (on Linux, your user is in the `docker` group)
- Hermes Agent on `PATH` (`hermes`), with a chat model already configured whose context window is at least 64K tokens (Hermes Agent rejects smaller windows)

### Install

```bash
python3 -m venv ~/hermes-librarian-cli
. ~/hermes-librarian-cli/bin/activate
pip install "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.9.0"
hermes-librarian-install --yes
```

The virtual environment keeps the install clear of the "externally managed" error (PEP 668) that Debian, Ubuntu and other distributions raise for `pip install` into the system Python. Keep it active (`~/hermes-librarian-cli/bin` on `PATH`) for every later `hermes-librarian-*` command, including uninstall; in a new shell, run `. ~/hermes-librarian-cli/bin/activate` again.

`pip install git+…` builds a wheel. From that install, `hermes-librarian-install` is the bundled path (`src/hermes_librarian/bundled.py`): it does not need a clone, and it does not symlink the plugin at a checkout. With `--yes` it:

1. Pins the commit recorded when the wheel was built.
2. Writes `~/.hermes/.env`. The database is `127.0.0.1:5452` / `hermes_memory_installed`. If `HERMES_PG_PASSWORD` is unset, it generates a password and stores it there.
3. Copies the provider into `~/.hermes/plugins/hermes-librarian` and stamps `.hermes-librarian-version`.
4. Saves the current `plugins.enabled` and `plugins.disabled` lists to `~/.hermes/hermes-librarian-plugins-before.json` (plugin names only), enables the `hermes-librarian` plugin, disables the `pgvector` plugin, and runs `hermes memory setup hermes-librarian` for the default profile and the `librarian` profile.
5. Starts the installed Postgres container from `docker/Dockerfile` (`apache/age:release_PG17_1.6.0` plus pgvector) and applies `sql/migrations`.
6. After that database is up, installs this package into `~/.hermes/hermes-librarian/venv` with the dependencies the wheel declares. `fastembed` has no apt package, and this step does not pass `--break-system-packages`. It copies the setup skill and adds `~/.hermes/hermes-librarian/skills` to `skills.external_dirs`. Running the command again does not add that entry twice.
7. Starts the inspector on `127.0.0.1:7890`, warms the in-process embedder, runs `hermes-librarian-verify`, and restarts the Hermes gateway when `hermes` is on `PATH`.

The Hermes Librarian runs locally after a one-time model download: the first warm of the embedder downloads the ONNX model (about 550 MB, measured on a clean Debian 13 install; stored in `$TMPDIR/fastembed_cache`, usually `/tmp/fastembed_cache`), and tiktoken downloads its `cl100k_base` encoding (about 1.7 MB) the first time it is imported. The installer prints a warning and continues if that download fails; the first recall retries it.

A clone is a different path. `hermes-librarian-install` from a checkout pins `origin/main` (never the implicit `v0.1.0` tag, never your uncommitted tree) and refuses the dev database on `:5450` / `hermes_memory` unless you pass `--reuse-dsn`. Plugin users should use the `pip install` line above.

The old command names `hermes-memory-install`, `hermes-memory-uninstall` and the other `hermes-memory-*` commands still work as aliases and print a rename warning.

### Check, then chat

```bash
hermes-librarian-verify --require-embed
hermes chat
```

Exit code 0 from verify means the layers it checks passed. Say a few concrete facts in chat. Rules extraction stores claims in the background. The next answer still comes from vector search, not from the graph.

### Upgrade

**Back up your memories first. The upgrade does not do this for you.** It backs up `config.yaml`, but not the database. One command copies the database to a file in your home folder:

```bash
docker exec hermes-memory-postgres-installed pg_dump -U hermes -Fc hermes_memory_installed > ~/hermes-librarian-backup-$(date +%Y%m%d-%H%M%S).dump
```

Restoring that file is manual, and no automated test covers a restore of the installed database yet. A plain `pg_restore` leaves the Apache AGE graph pointing at the wrong schema id. [`docs/ops/restore_eval_dump_fixups.psql`](docs/ops/restore_eval_dump_fixups.psql) repairs that. It was written for eval databases, so check its usage notes before you run it.

Upgrade with one command, whether you installed v1.8.0 or an earlier release that used the `hybrid-age` name:

```bash
. ~/hermes-librarian-cli/bin/activate   # installed with v1.7.x? use ~/hermes-memory-cli
pip install "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.9.0"
hermes-librarian-upgrade
```

`hermes-librarian-upgrade` runs the installer for this build. When it finds an install made before v1.8.0, it first moves that install to The Hermes Librarian names:

- It backs up each `config.yaml` beside itself (`config.yaml.hermes-librarian-backup-<time>`, mode 0600) before changing it, and keeps your comments.
- It installs the plugin at `~/.hermes/plugins/hermes-librarian` and switches `memory.provider` from `hybrid-age` to `hermes-librarian`.
- It renames the `hybrid_age:` config block to `hermes_librarian:`.
- It adds `HERMES_LIBRARIAN_*` variables next to your existing `HYBRID_AGE_*` variables, with the same values. The old variables stay, and no value is printed.
- It keeps `~/.hermes/plugins/hybrid-age` as a real copy of the new build (not a symlink), so a profile that still names `hybrid-age` keeps loading.
- It moves the setup skill, the install folder and the install record to their new names.

Running the upgrade again changes nothing more. To see what the name migration would change without changing anything, run `hermes-librarian-upgrade --dry-run`.

Your stored memories stay in the same database (`hermes_memory_installed` on `127.0.0.1:5452`). Restart the Hermes gateway afterwards (`hermes gateway restart`) so running sessions load the new build.

If you do not upgrade, nothing breaks: `hybrid-age`, the `HYBRID_AGE_*` variables and the `hybrid_age:` block are still read, with a one-time deprecation warning, and the old `hermes-memory-*` commands still work and print a rename warning. This replaces the old `hermes-memory-upgrade`, which failed from a `pip install` (finding F8, #194).

### Uninstall

These are alternatives. Run one of them. `--force` only skips the confirmation prompt. Without `--keep-db`, uninstall appends `--volumes` to the installed Compose shutdown (`src/hermes_librarian/uninstall_cli.py`) and the database volume is deleted with the memories in it.

Keep the database:

```bash
hermes-librarian-uninstall --force --keep-db
```

Delete the database volume as well:

```bash
hermes-librarian-uninstall --force
```

Both variants put `plugins.enabled` and `plugins.disabled` back to the lists saved before the first install. If there is no saved list (installed before this was recorded), uninstall removes only `hermes-librarian` and `hybrid-age` from `plugins.enabled` and `pgvector` from `plugins.disabled`. A full uninstall also removes `~/.hermes/compose/hermes-memory-installed.yml` and the empty `~/.hermes/hermes-librarian/` folder; `--keep-db` keeps the compose file with the database.

Uninstall does not remove:

- the Docker images `hermes-memory-postgres:local` and `apache/age:release_PG17_1.6.0` (`docker image rm hermes-memory-postgres:local apache/age:release_PG17_1.6.0`)
- the downloaded models in `$TMPDIR/fastembed_cache` and tiktoken's encoding in `$TMPDIR/data-gym-cache`
- the `hermes-librarian` package and its commands in the virtual environment you installed them into (`rm -rf ~/hermes-librarian-cli`, or `pip uninstall hermes-librarian` while it is active)
- comments in `~/.hermes/config.yaml`: install and uninstall rewrite that file, so its comments are lost

## Read next

- **[PRINCIPLES.md](PRINCIPLES.md)** — seven principles: accessible, purposeful compute, owned, inspectable, optional complexity, evidence, and a community voice.
- **[ROADMAP.md](ROADMAP.md)** — the public plan: the accepted Castellan MVP, the Castellan-mem 2.0.0 Beta workstreams, and the outcome map. Earlier sprint detail is kept in the archive.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — how to set up, test, and open a pull request. The maintainer merges.
- **[docs/README.md](docs/README.md)** — map of the spec, the pane contract, and the archive.
- **[docs/evals/longmemeval/RESULTS.md](docs/evals/longmemeval/RESULTS.md)** — LongMemEval-S scores, their setup, and how to recompute them.
- **[docs/evals/README.md](docs/evals/README.md)** — the tiered-injection rounds, with every figure taken from a file in the repo.

Issues that are a good first change use the label `good first issue`. Broader help uses `help wanted`. Both labels already exist on the repository.

## What v1.7.0 actually does

Answering is vector retrieval. The graph is not on the prompt path.

Before Hermes answers, prefetch embeds the query and runs a pgvector search (`HermesLibrarianMemoryProvider._aprefetch` in `src/hermes_librarian/provider.py`). The rendered block is built from those hits. The same function sets the graph-path list to empty, because the renderer does not read graph paths. Apache AGE is still written (session and turn structure, nouns, mentions) and you can browse it, but a graph walk does not choose the text in the prompt.

The default prompt block is a `<memory>` fence with `<grounded>` and `<unconfirmed>` bins, plus short `<pointer>` lines when tiered injection is on (`format_span_injection` in `src/hermes_librarian/provider_helpers.py`). Claim rows in Postgres can annotate a hit that vector search already returned (a superseded note, or a live-claim count used while packing). That annotation is a SQL overlay on the vector hits (`Store.span_overlays`). It does not pull extra turns in from the graph.

`retrieval_mode: hybrid` is the switch that puts grounded claim facts on the prompt. `retrieval_mode: shadow` computes that comparison in the background and leaves the prompt on the vector block. The default is `vector`.

### On by default in v1.7.0

These are the `HermesLibrarianConfig` defaults in `src/hermes_librarian/config.py`. `hermes-librarian-install` writes `vector_k`, `min_similarity`, `max_tokens`, the embed model, and the graph name. It does not write the flags below, so a normal install keeps these defaults.

| Behavior | Default |
|---|---|
| Retrieval that answers | `retrieval_mode: vector` |
| Tiered injection | `tiered_injection: true` — up to 8 full spans (`full_span_cap`) of 400 characters each (`span_chars`, the window around the query match), 15 pointers (`pointer_cap`), pointer budget 300, inside the injection cap. `full_span_cap: 4` with `span_chars: 600` restores the earlier rendering |
| Agent tools | `memory_get` and `memory_search`, registered only while tiered injection is on. Per-turn cap `memory_tool_calls_per_turn` 5 |
| Span window | `span_window: match` — a full span in the prefetch block and in `memory_search` results (since v1.7.1) is the window around the best query match, not the start of the turn (#179). `span_window: head` restores the earlier rendering |
| Recall-first packing | In vector mode, prefetch and `memory_search` keep the top `vector_k` hits by score instead of dropping hits under `min_similarity` (#176) |
| Embeddings | In-process fastembed / ONNX, stamp `nomic-embed-text`, 768-d (`src/hermes_librarian/embed.py`). Ollama is not required |
| Claim extraction | `extract_mode: rules_only`. Rules run on a background worker, off the prompt path |
| Whose memory | `memory_scope: shared` — one memory per Hermes profile. `session` isolates each chat's turns, entries and claims; documents and the noun graph stay shared ([trust boundary](#what-it-is)) |
| Where it listens | Installed database `127.0.0.1:5452` / `hermes_memory_installed`. Inspector API `127.0.0.1:7890` |

Stored text is redacted before it enters the memory block (passwords, tokens, phone numbers, emails) in `_span_tag` / `_redact_secrets`.

The setup schema field for `tiered_injection` still says default false and "Off until Gate G8" (`CONFIG_SCHEMA_FIELDS` in `config.py`). The running default when the key is absent is true, and `tests/test_tiered_injection_gating.py` locks that. Set `tiered_injection: false` in `~/.hermes/config.yaml` for the old unlimited full-span block and no memory tools.

There is one walker score, in `src/hermes_librarian/walk.py`:

`beam_score = (0.4 * sim + 0.4 * (src_align * tgt_align) * prov_boost + 0.2 * decay) * (magnitude / 8)`

Default answering does not call it. The pane's mention-edge view calls the same function with similarity and alignment at zero, so the drawn weight is the decay and magnitude term (`src/hermes_librarian/graph_view.py`). That is the same function, used for display.

### Opt-in, off by default

| Switch | What changes |
|---|---|
| `retrieval_mode: shadow` | Background hybrid comparison, logged, prompt unchanged. Needs `HERMES_LIBRARIAN_SHADOW_HMAC_KEY` (or the older `HYBRID_AGE_SHADOW_HMAC_KEY`; the installer writes one). Sample rate `shadow_sample_rate` 0.2 |
| `retrieval_mode: hybrid` | Serves grounded claim facts in the prompt |
| `extract_mode: rules_then_model` | Model fallback for eligible user turns the rules did not cover. Needs `HERMES_LIBRARIAN_EXTRACT_URL` and `HERMES_LIBRARIAN_EXTRACT_MODEL` (or the older `HYBRID_AGE_*` names). Batches of 8, or after 600 s idle, or 1800 s from the batch's first turn, or when the session closes (`src/hermes_librarian/store_jobs.py`). The worker does not block the reply |
| `extract_assistant_replies: true` | Assistant replies may add claims. Those claims stay unconfirmed |
| `HERMES_LIBRARIAN_EMBED_URL` (or `HYBRID_AGE_EMBED_URL`) | HTTP embeddings instead of the in-process model. Same 768-d stamp |
| `hermes-librarian-ingest <path>` | Index a source tree. Unchanged files are skipped on a re-run (`src/hermes_librarian/ingest.py`) |

`extract_key` is optional for a local endpoint. The installer's `--yes` path leaves the embed URL empty so a leftover Ollama URL in the environment is not kept.

### Experimental

| Piece | State in v1.7.0 |
|---|---|
| Work capture | `work_capture: false`. Tables exist for work items and events. Gate G5 has not flipped the default (`config.py`). Leave it off unless you are ready to inspect the rows |
| Visualizer | Install still starts a read-only inspector on `http://127.0.0.1:7890/api/librarian/pane` (fountain page) and `http://127.0.0.1:7890/api/librarian/explorer` (claims explorer). Open those in a browser. Do not attach them with `@url`. The in-Hermes Graph page is experimental and off by default. `GRAPH_EXPLORER_EXPERIMENTAL` is false (`desktop-plugins/graph-explorer/plugin.js` and `src/hermes_librarian/graph_explorer_page.py`). The page embeds only after `localStorage.setItem('hermes.graphExplorerExperimental', '1')` and a reload. With the flag off, pinning `desktop-plugins/graph-explorer/` shows a notice and does not embed the inspector. Hermes blocks `127.0.0.1` on the `@url` accessor, and the plugin does not bypass that guard. The embed stays experimental. Neither page is on the path that answers. |

Recall works with the inspector closed.

## Compute-aware memory

The direction is local-first. Do the deterministic step first, and call a model only where that step is not enough. Embeddings already run in-process. Facts are extracted by rules unless you opt into a model. A general LLM stays off the prompt path. Later sprints on the roadmap add small task-specific models (a router, a tagger, a reranker) beside the rules, still local, still off until a recorded comparison says otherwise. Answering stays vector retrieval until that comparison is in the repo.

That split is [principle 2](PRINCIPLES.md) (computational proportionality). Accessibility and efficiency — calls, cost, memory, CPU-only, offline, latency, throughput, and bytes that leave the machine — are a release metric in [docs/evals/accessibility-and-efficiency.md](docs/evals/accessibility-and-efficiency.md). That table records each figure with its source file; a figure with no file stays not measured yet.

## Configuration

`hermes-librarian-install` writes the `hermes_librarian:` block in `~/.hermes/config.yaml`. (Older installs that you have not upgraded keep a `hybrid_age:` block, which is still read.) Knobs it does not write keep the dataclass defaults.

| Key | Default when unset | Role |
|---|---|---|
| `dsn_env` | `HERMES_LIBRARIAN_DSN` (older installs: `HYBRID_AGE_DSN`) | Env var holding the Postgres DSN. Missing after dotenv raises; there is no silent fallback to `:5450` |
| `embed_model` | `nomic-embed-text` | 768-d stamp |
| `embed_url_env` | `HERMES_LIBRARIAN_EMBED_URL` (older installs: `HYBRID_AGE_EMBED_URL`) | Empty means in-process fastembed |
| `graph` | `hermes_knowledge` | AGE graph name |
| `vector_k` | `12` | Nearest neighbors fetched per prefetch |
| `min_similarity` | `0.58` | Cosine floor for hybrid-mode seeds. Vector-mode prefetch and `memory_search` do not drop hits under it: the top `vector_k` hits are packed by score into the cap (recall-first packing, 2026-12-14) |
| `max_tokens` | `1200` | Budget input. The injection cap is `int(min(max_tokens, 1200) * 0.9)` (`src/hermes_librarian/tokens.py`), so 1080 at the default |
| `prefetch_timeout_s` | `2` | Prefetch deadline, seconds. A timeout returns an empty block |
| `retrieval_mode` | `vector` | `vector`, `shadow`, or `hybrid` |
| `extract_mode` | `rules_only` | or `rules_then_model` |
| `tiered_injection` | `true` | See the schema-field caveat above |
| `full_span_cap` | `8` | Full spans rendered before the rest go to pointers (#185, was 4) |
| `span_chars` | `400` | Characters per full span, the window around the query match (#185, was 600). `full_span_cap: 4` with `span_chars: 600` restores the earlier rendering |
| `span_window` | `match` | `match` centres a full span on the best query match; `head` renders the start of the turn (#179) |
| `neighbor_radius` | `1` | Sprint 9 session window, off at 1 (#178) |
| `neighbor_source` | `sql` | `sql` or `flower`; used only with `neighbor_radius` above 1 (#178) |
| `pointer_promote` | `false` | Sprint 9, off (#178) |
| `memory_scope` | `shared` | or `session` |
| `extract_assistant_replies` | `false` | |
| `work_capture` | `false` | Experimental |

## Developers

```bash
git clone https://github.com/rubyrayjuntos/hermes-librarian.git
cd hermes-librarian
cp .env.example .env   # set HERMES_PG_PASSWORD
docker compose up -d   # 127.0.0.1:5450 / hermes_memory
pip install -e '.[dev]'
```

| | Host | Database | Started by |
|---|---|---|---|
| Development | `127.0.0.1:5450` | `hermes_memory` | `docker compose up -d` |
| Installed plugin | `127.0.0.1:5452` | `hermes_memory_installed` | `hermes-librarian-install` |

```bash
pytest tests/property -q
pytest -q
pytest tests/integration -q -m integration --override-ini="addopts="
python scripts/release_gate.py
```

`pytest -q` already excludes integration (`addopts` in `pyproject.toml`). Integration needs the compose stack. Property tests do not. Branch names, review, and migration rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Known issues

Checked against the issue tracker on 2026-12-03:

- [#118](https://github.com/rubyrayjuntos/hermes-librarian/issues/118) is fixed in #133. Graph string values are bound as an agtype map. The issue is closed.
- [#119](https://github.com/rubyrayjuntos/hermes-librarian/issues/119) (open): under a heavy write burst, a memory write can be dropped with a WARNING when the queue and the durable outbox fallback are both saturated.
- [#125](https://github.com/rubyrayjuntos/hermes-librarian/issues/125): the passport-isolation property test failed because its fake embedder had no batch method, so no graph edges were written. The test fake is fixed and the xfail removed; there was no user-facing impact.
- [#123](https://github.com/rubyrayjuntos/hermes-librarian/issues/123) is fixed in v1.0.1. The per-turn noun lookup is scoped to the current turn's slugs (`candidate_label_slugs` in `src/hermes_librarian/extract_nouns.py`, `Store.fetch_noun_labels_for_slugs`).

## Measured so far

Tiered injection is the default because the T8.4c round met the criteria recorded in [`docs/evals/t84c_final_report.json`](docs/evals/t84c_final_report.json). The tables, the earlier null round, and the LongMemEval dry run live in [`docs/evals/README.md`](docs/evals/README.md). LongMemEval-S (500 questions) on the reused V25 eval database: today's default (8 spans × 400 chars) scores 0.806 (403/500) with `claude-sonnet-5` and 0.738 (369/500) with `gpt-4o`, judged by gpt-4o ([`2026-12-15-gap-ladder.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json); all numbers and caveats in [`docs/evals/longmemeval/RESULTS.md`](docs/evals/longmemeval/RESULTS.md)). The earlier Sprint 3 baseline was 0.662 (331/500), judged by gpt-4o and by gpt-4o-mini, answer model claude-sonnet-5 ([`docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)). The opt-in `quantity_aggregate` exit is in [`2026-12-12-sprint4c-quantity-exit.json`](docs/evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json). Set `tiered_injection: false` to opt out of tiering.

## License

MIT © 2026 The Hermes Librarian Authors.
