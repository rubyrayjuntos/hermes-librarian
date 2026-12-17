# castellan-mem · core and interface boundary · v0.1

**Status** · Proposed. Reviewer: Ray (maintainer).
**Principle** · The castellan-mem core is agnostic of any consumer. Hermes, MCP, and Python callers are interfaces. An interface depends on the core. The core never depends on an interface.
**Baseline** · Classification from `c64047e` with the rename applied on `castellan-mem/rename-distribution`. Marker counts include comments and docstrings, so they are upper bounds.

---

## 1. Module classification

Markers searched: `.hermes`, `HERMES_HOME`, `hermes_agent`, `agent.` imports, `register_memory_provider`, `MemoryProvider`, `plugin.yaml`, the Hermes CLI names, and `hybrid-age` / `HYBRID_AGE` strings.

| Class | Rule | Modules |
|---|---|---|
| **Core, no markers** | Stays in core. Nothing to change. | 61 modules, including all of `src/castellan/` and the store, graph, retrieval, and claim modules. |
| **Fix in place** | Stays in core. Replace Hermes path computation with a value from `CoreConfig`. | `embed.py` (model cache), `decision_log.py` (key file), `ingest.py` (state cache), `graph_server.py` (pid path), `config.py` (see §3), `verify.py`, `module_manifest.py`, `schema_guard.py`, `hmac_keys.py`, `write_outcome.py`, `about_concepts.py` (comment only). |
| **Move to interface** | Leaves core. Depends on the core API only. | `provider.py` (Hermes plugin class), `__init__.py` (`register`), `plugin_lists.py`, `config_cleanup.py`, `legacy_names.py`. |
| **Move to installer** | Leaves core with the installer. Deferred, but the location is fixed now. | `install_cli.py`, `uninstall_cli.py`, `upgrade_cli.py`, `migrate_cli.py`, `rename_migration.py`, `librarian_install.py`, `install_state.py`, `preinstall.py`. |
| **Decide** | Needs your call. | `bench/cli.py` (benchmarks the Hermes provider; may belong with the interface or be re-targeted at the API). |

Console scripts and entry points follow their modules. The `hermes-librarian-*` commands, and the `hermes_agent.memory_providers` entry point, move to the Hermes interface package.

---

## 2. Core configuration object

The core accepts configuration from its caller. It does not read `~/.hermes`, `HERMES_HOME`, `.env` files, or Hermes `config.yaml` itself. Environment reading is only in an interface's `from_environment()`.

`CoreConfig` extends the existing `CastellanConfig` (`src/castellan/config.py`). Fields to confirm against that file:

| Field | Type | Purpose | Replaces |
|---|---|---|---|
| `dsn` | `SecretStr` | Postgres connection string. Required. | `HERMES_LIBRARIAN_DSN` / `HYBRID_AGE_DSN` lookup, which moves to the interface |
| `state_dir` | `Path` | Keys and persistent local state (decision-log key) | `~/.hermes/...` paths in `decision_log.py` |
| `cache_dir` | `Path` | Model and ingest caches | `HERMES_HOME` / `~/.hermes/cache` in `embed.py`, `ingest.py` |
| `embed` | `EmbedConfig` | Model name, dimension, optional HTTP endpoint | Env reads in `embed.py` |
| `open_timeout_s`, `close_timeout_s` | `float` | Existing lifecycle timeouts | Unchanged |

Rules:

- No field has a default that reads the environment or the home directory. A missing required value fails at construction.
- Identity (`owner`, `agent_identity`) is a per-call argument on the API, not configuration. It is never read from a file.
- `pid` paths and install records are the interface's concern. `graph_server.py` receives its pid path as an argument.

---

## 3. `config.py` split

| Part | Destination |
|---|---|
| DSN parsing, validation, redaction, and the schema-version check | Core `CoreConfig` |
| Reading `~/.hermes/config.yaml`, the `hermes_librarian:` block, the legacy `hybrid_age:` block, `~/.hermes/.env`, and the profile `.env` | Hermes interface |
| Dev-stack refusal logic (port 5450 and `hermes_memory`) | Installer. It is operational policy, not core behavior. |

---

## 4. Compatibility during the move

Moved modules keep their names. Callers that import them by old path would break, so each moved module leaves a shim at its old path for one release.

- `hermes_librarian.provider` → re-exports from the Hermes interface package.
- `hermes_librarian.install_cli` and the other installer modules → re-export from the installer location.
- The `hermes-librarian` entry point and console commands keep working through the shim.

Shims are removed in a later batch, after the interface package is the only path in use. This matches "little disruption."

Decision needed: whether the shims live in the core package (which would keep a Hermes name in core) or in a separate compatibility package.

---

## 5. Verification gates

| Gate | Check | Pass condition |
|---|---|---|
| **G1. Clean import** | In an environment without Hermes Agent, `import castellan` and `from castellan import open_castellan` | Succeeds, and `hermes_librarian.provider` is not loaded. |
| **G2. Marker scan** | Scan every core module for the markers in §1 | Zero matches, except the explicit legacy-alias list, which lives in the interface package. |
| **G3. Core API test** | Run the core test suite | Same pass count as before the move. |
| **G4. Interface test** | Run the Hermes adapter tests against the core API | Same pass count as before the move. |
| **G5. Shim test** | Import each old path | Works, and emits a deprecation warning. |
| **G6. Behavior unchanged** | Same write and recall on one snapshot, before and after each move | Same rows and same rendered text. |

Each move is a separate commit. Each commit must pass G1 to G6 for the modules it touches.

---

## 6. Open decisions

| ID | Decision | Recommendation |
|---|---|---|
| B-D1 | Shim location: core package or a separate compatibility package | Separate, so core carries no Hermes names. |
| B-D2 | Name of the interface package (for example `castellan-mem-hermes`) | Decide before the first move. |
| B-D3 | `bench/cli.py` placement | Interface, unless the benchmark can target the API directly. |
| B-D4 | Legacy `HYBRID_AGE_DSN` and `hybrid-age` alias | Keep in the interface package only, until installs are migrated. |

---

## 7. Evidence

- Classification and marker counts: `c64047e`, with the distribution rename applied on this branch.
- Not verified here: each module's behavior after a move (no move is made yet), and the exact fields of `CastellanConfig` (to confirm when `CoreConfig` is written).
- Static review only. No tests were run for this document.
