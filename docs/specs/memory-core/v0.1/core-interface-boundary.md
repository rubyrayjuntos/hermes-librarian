# castellan-mem · core and CLI boundary · v0.1

**Status** · Decided by Ray (maintainer), 2026-12-17. Supersedes the v0.1 draft of this document.
**Principle** · The core is a Python library and nothing else. It reads no environment variables, no `.env` files, no home directory, and no Hermes files. Everything that touches the machine belongs to the CLI.
**Baseline** · Classification from `c64047e` with the rename applied on `castellan-mem/rename-distribution`. Marker counts include comments and docstrings, so they are upper bounds.

---

## 0. Architecture

Two parts, one direction of dependency.

| Part | What it is | Owns |
|---|---|---|
| **Core library** (`hermes_librarian` package today, `castellan` for the embedded API) | Python library. Storage, retrieval, ingestion, claims, graph, and the `open / remember / recall / get / status / flush / close` API. | Schema and migrations as SQL resources. Behavior. Nothing else. |
| **CLI** (`castellan_hermes` package today; name of the CLI package is open, B-D2) | Installs and runs the Docker container (Postgres 17 + AGE + pgvector), applies migrations, resolves configuration, and wires consumers. | `.env` and environment resolution, `~/.hermes` and other host paths, the container lifecycle, the Hermes plugin folder and entry point, install records, and the dev-stack refusal policy. |

Consumers (the Hermes plugin today; MCP or Python callers later) are wired by the CLI and depend on the core API. The core never imports a consumer or the CLI.

Configuration flow: the CLI resolves every value once, builds a `CoreConfig`, and passes it into the core. Core functions receive the value they need as an argument. There is no module-level read of the environment or of a path.

---

## 1. Module classification

Markers searched: `.hermes`, `HERMES_HOME`, `hermes_agent`, `agent.` imports, `register_memory_provider`, `MemoryProvider`, `plugin.yaml`, the Hermes CLI names, and `hybrid-age` / `HYBRID_AGE` strings.

| Class | Rule | Modules |
|---|---|---|
| **Core, no markers** | Stays in core. Nothing to change. | 61 modules, including all of `src/castellan/` and the store, graph, retrieval, and claim modules. |
| **Core, reads the environment or home** | Stays in core. Every read is replaced by a `CoreConfig` argument, and the CLI supplies the value. | `embed.py` (model cache and `HERMES_HOME`), `decision_log.py` (key file), `ingest.py` (state cache, `HERMES_HOME`, `HERMES_PG_PASSWORD`), `graph_server.py` (pid path), `graph_view.py` and `module_view.py` (`HERMES_MEMORY_*`), `config.py` (see §3), `verify.py`, `loadgen.py`, `backfill.py`, `graph_runtime.py`, `hmac_keys.py`, `schema_guard.py`. |
| **Core, pre-1.8.0 legacy** | Removed. No backward compatibility. | `legacy_names.py` (removed on `castellan-mem/cutover`); `HYBRID_AGE_*` fallbacks; `hybrid_age:` block reads. |
| **CLI, consumer adapter** | Leaves core. Depends on the core API only. | `provider.py` (Hermes plugin class), `__init__.py` (`register`), `plugin.yaml`, `plugin_lists.py`, `config_cleanup.py`. |
| **CLI, installer** | Leaves core. Deferred, but the location is fixed. | `install_cli.py`, `uninstall_cli.py`, `upgrade_cli.py`, `migrate_cli.py`, `rename_migration.py`, `librarian_install.py`, `install_state.py`, `preinstall.py`. |
| **Decide** | Needs your call. | `bench/cli.py` (benchmarks the Hermes provider; may belong to the CLI or be retargeted at the API). |

Console scripts and entry points follow their modules: the CLI owns the `hermes-librarian-*` commands and the `hermes_agent.memory_providers` entry point.

---

## 2. Core configuration object

`CoreConfig` extends `CastellanConfig` (`src/castellan/config.py`). The CLI builds it. The core never builds it from the environment.

| Field | Type | Purpose | Today's source to replace |
|---|---|---|---|
| `dsn` | `SecretStr` | Postgres connection string. Required. | `HERMES_LIBRARIAN_DSN` lookup (CLI) |
| `state_dir` | `Path` | Keys and persistent local state (decision-log key) | `~/.hermes/...` in `decision_log.py` |
| `cache_dir` | `Path` | Model and ingest caches | `HERMES_HOME` / `~/.hermes/cache` in `embed.py`, `ingest.py` |
| `embed` | `EmbedConfig` | Model name, dimension, optional HTTP endpoint | Env reads in `embed.py` |
| `open_timeout_s`, `close_timeout_s` | `float` | Existing lifecycle timeouts | Unchanged |

Rules:
- No field has a default that reads the environment or the home directory. A missing required value fails at construction.
- Identity (`owner`, `agent_identity`) is a per-call argument on the API, never configuration, and never read from a file.
- The pid path, install records, and every other host path are CLI concerns, passed to the core only where the core needs them.

---

## 3. `config.py` split

| Part | Destination |
|---|---|
| DSN parsing, validation, redaction, and the schema-version check | Core, as `CoreConfig` validation |
| Field table (`CONFIG_SCHEMA_FIELDS`) and env-name mapping (`HERMES_LIBRARIAN_*`) | CLI |
| Reading `~/.hermes/config.yaml`, the `hermes_librarian:` block, `~/.hermes/.env`, the profile `.env`, and the process environment | CLI |
| Loading dotenv files into `os.environ` (`load_dotenv_files`) | Removed. The CLI passes values explicitly. |
| Dev-stack refusal logic (port 5450 and `hermes_memory`) | CLI. It is operational policy, not core behavior. |

---

## 3A. Core version and schema contract

Proposed, decided by Ray in principle (2026-12-17). The core version is the only version the installer reads. The core owns the mapping from version to schema.

| Element | Where it lives | Rule |
|---|---|---|
| Core version | `__version__` in the core package | Read at runtime. Not duplicated in `pyproject.toml` at runtime. |
| Migration list | `REQUIRED_MIGRATION_VERSIONS` in `src/castellan/schema.py` | Explicit ordered tuple. Never a range (V4 and V5 do not exist). |
| Version map | `SCHEMA_BY_CORE_VERSION` in `src/castellan/schema.py` (new) | Maps each core version to the schema version it needs. Newest entry must equal `__version__`. |
| Install record | Database table written by the installer | Stores the core version and schema version applied. |
| Runtime check | `open()` | Compares the database record with the running core's map entry. Mismatch fails closed, naming both versions. |

Rules, enforced by tests:
1. The newest map entry equals `__version__`.
2. Every migration file under `sql/migrations/` appears in `REQUIRED_MIGRATION_VERSIONS` for some version.
3. Changing `REQUIRED_MIGRATION_VERSIONS` without adding a new map entry fails the test. A migration cannot ship under a version number that claims the old schema.

Decided by Ray (2026-12-17): the current core version is `1.8.0`. The first map entry is `1.8.0`.

---

## 4. Removal instead of compatibility

No shims. Moved modules keep their names only where their new location is final. Old import paths are not kept.

- Import paths for the consumer adapter and CLI change in one commit, and every caller is updated in the same commit.
- The `hybrid-age` provider id, `HYBRID_AGE_*` names, and `hybrid_age:` blocks are removed from the core. The CLI's one-time migration of pre-1.8.0 installs is a separate decision (§6, B-D1).

---

## 5. Verification gates

| Gate | Check | Pass condition |
|---|---|---|
| **G1. Clean import** | In an environment with no Hermes Agent, no `.env`, and no `~/.hermes`, import the core and call `open_castellan` with an explicit `CoreConfig` | Succeeds. No Hermes module is loaded. |
| **G2. Marker scan** | Scan every core module for the markers in §1 and for `os.environ`, `Path.home`, `expanduser`, and `HERMES_` | Zero matches in core. |
| **G3. Core API test** | Run the core test suite | Same pass count as the pre-cutover baseline, once fixtures build `CoreConfig`. |
| **G4. CLI and consumer test** | Run the CLI and Hermes adapter tests | Same pass count as before the move. |
| **G5. Behavior unchanged** | Same write and recall on one snapshot, before and after each move | Same rows and same rendered text. |

Each move is a separate commit. Each commit must pass the gates for the modules it touches.

---

## 6. Open decisions

| ID | Decision | Recommendation |
|---|---|---|
| B-D1 | Pre-1.8.0 migration tooling (`rename_migration`, `upgrade_cli`, and the legacy branches of install, uninstall, and config cleanup) | **Decided by Ray (2026-12-17): delete.** Executed in its own commit. `profile_roots` is needed by uninstall and moves out of the migration module first. |
| B-D2 | Package split | **Decided by Ray (2026-12-17): three packages.** `castellan-mem` (core library, with the API, schema resources, version map, and conformance suite), `castellan-mem-cli` (container, migrations, version record, upgrade orchestration; consumer-neutral), and `castellan-mem-hermes` (Hermes adapter; depends on the core and calls the CLI for setup). Adapters depend on the core, never on each other. |
| B-D3 | `bench/cli.py` placement | CLI, unless the benchmark can target the API directly. |
| B-D4 | Whether the Hermes adapter keeps a `hybrid-age` alias | No. Installs are not migrated, so the alias is removed with B-D1. |
| B-D5 | `migrate_cli` (`hermes-librarian-migrate`), a SQL migration runner separate from the rename migration | Open. The installer applies migrations under §3A, so this runner may be redundant. Decide before the CLI move. |
| B-D6 | Config move (environment, dotenv, and `~/.hermes` reads leave the core for the CLI) | **Approved by Ray (2026-12-17).** Executed in stages, each passing the default suite. |

---

## 7. Evidence

- Classification and marker counts: `c64047e`, with the distribution rename applied on this branch.
- Stage 1 done on `castellan-mem/cutover`: `legacy_names.py` removed, with its core and test consumers. The default suite on that commit is 2071 passed, 49 failed, and 6 collection errors. Those failures are config-loading tests and are the input to the next stage.
- Not verified: behavior after the config move. Integration tests have not been run since the container was stopped.
- Static review only for this document. No tests were run for this revision.
