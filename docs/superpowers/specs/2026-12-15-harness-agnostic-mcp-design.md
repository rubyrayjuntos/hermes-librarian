# Harness-agnostic hermes-memory (MCP server) — design spec

- **Status:** proposal. Nothing in this file is built. Nothing here changes a default.
- **Date:** 2026-12-15
- **Owner:** Ray
- **Scope of this PR:** this file, plus one pointer row in `docs/README.md` and one
  pointer line in `HERMES_MEMORY_SPEC.md` §7. This file is the single place the design
  lives; the other two only link here.

## 0. Gate before any build (read first)

`docs/specs/HERMES_MEMORY_SPEC.md` §7 calls an MCP release "Phase 2" and says it is
scoped only after Phase 1 is Production-complete in `RELEASE_CRITERIA.md`. §10 lists
"Building Phase 2 (MCP) ... before Phase 1 clears Production" as an explicit MVP non-goal.
`OC-MVP-3` and `OC-MVP-4` are still Open on the last snapshot.

Writing this spec does not break that rule. **Building it does**, unless Ray amends §10.
The MVP in §7 is designed so that amending is low-risk (an optional extra, no change to
`provider.py`, no change to the Hermes plugin), but the decision is Ray's, recorded in
§10 of the governing spec, not here.

## 1. Why

hermes-memory today is a Hermes memory-provider plugin (an unofficial, third-party
plugin, not a Hermes component). Its retrieval and write path are not Hermes-specific;
only the way it is called is. Other agent harnesses (Claude Code, Codex-style CLIs,
IDE agents, custom loops) can call an MCP server, and some can run hooks. Making the
same memory reachable from them widens who can use it without forking the retrieval code.

One correction to a common assumption: the ~1080-token injection cap is **hermes-memory's
own** constant (`tokens.py`: `INJECTION_HARD_CAP = 1200` × `TOKENIZER_SLACK = 0.90`), not
a Hermes limit. Leaving Hermes does not remove it. It is a tuned budget that the
LongMemEval numbers were measured under; changing it is a separate, measured decision.

## 2. What the Hermes coupling actually is (read from code, `main` at c267022)

| Coupling point | Where | Hermes-specific? |
|---|---|---|
| Base class | `provider.py`: `from agent.memory_provider import MemoryProvider`, falls back to `object` outside Hermes | No (already runs without Hermes in tests and in the LongMemEval scripts) |
| Registration | `__init__.py: register(ctx)`; entry point `hermes_agent.memory_providers`; `plugin.yaml` | Yes, but only the entry point |
| Lifecycle calls | `initialize(session_id, **kwargs)`, `prefetch(query)`, `sync_turn(user, assistant, ...)`, `on_session_end(messages)`, `shutdown()` | Shape is generic; Hermes is just the caller |
| Tools | `get_tool_schemas()` / `handle_tool_call()` for `memory_search`, `memory_get` (on when `tiered_injection`, default true) | Schema is JSON-schema, harness-neutral |
| Per-turn tool budget | `on_turn_start()` resets `memory_tool_calls_per_turn` | Needs a turn signal; MCP has none (see §5.4) |
| Identity | `resolve_agent_identity(memory_scope, kwargs)` reads `gateway_session_key`, `agent_identity`, `hermes_home` | Hermes-flavoured inputs; an explicit `agent_identity` already wins |
| Config | `load_config()` loads dotenv (incl. `~/.hermes/.env`) then yaml | Hermes-flavoured paths; env vars work anywhere |
| Subagent writes | `agent_context != "primary"` disables writes | Generic idea, Hermes key name |
| Query enrichment | `_enrich_query` appends recent topics/turns tracked by `sync_turn` | Generic, but only works if the caller pushes turns |

The provider already owns a private event loop on a daemon thread and exposes **sync**
methods that never raise on the read path. That is the property that makes it wrappable.

## 3. What "integrated module" means (the contract)

hermes-memory is an **integrated module** of a harness when the harness, or something
acting for it, drives this contract. The contract is the provider's existing public
method set; adapters translate a harness's events into these calls and nothing else.

| Operation | Provider call | Guarantees (already true today unless marked) |
|---|---|---|
| open | `initialize(session_id, agent_identity=OWNER, agent_context=...)` | Idempotent. Failure leaves the provider unusable-but-safe, never raises past init. |
| recall | `prefetch(query, session_id=...)` → `str` | Sync. Never raises. Returns `""` on empty, timeout, or error. Output is a fenced block within the injection cap. Owner-scoped. |
| remember | `sync_turn(user, assistant, session_id=..., captured_at=...)` | Enqueue-only, non-blocking, bounded queue with drop counting. Writes are exactly-once per `op_id` (V17). Noise filtered. Ignored when not primary. |
| search / get | `handle_tool_call("memory_search" \| "memory_get", args)` | Owner-scoped; foreign or missing ids come back "not found". Arg bounds enforced. |
| end session | `on_session_end(messages)` | Drains the queue (≤5 s), flushes extraction batches. |
| close | `shutdown()` | Drains ≤5 s, closes pool. |

**Adapter rules.** An adapter:
1. never reimplements retrieval, packing, formatting or the cap;
2. never chooses the owner per call (owner is fixed when the adapter process starts, §5.1);
3. never makes a read path raise to the harness;
4. passes the harness's own session id through unchanged;
5. may add only transport framing (MCP result envelope, hook JSON envelope) around the
   provider's output, byte-for-byte otherwise.

Rule 5 is what lets the Hermes LongMemEval measurements carry over to push mode (§8).

## 4. The three integration modes

### 4.1 Push (harness hooks) — "auto-inject every turn"

The harness calls recall itself before every model turn and puts the block in context;
the model does not decide. This is how Hermes uses the plugin, and how every LongMemEval
number so far was measured.

Example, Claude Code (hook facts checked against
<https://code.claude.com/docs/en/hooks>, 2026-12-15; re-check at build time):

| Harness event | Call | Notes |
|---|---|---|
| `UserPromptSubmit` | recall(prompt) → `hookSpecificOutput.additionalContext` | Default timeout 30 s; context capped at 10,000 chars (our ~1080-token block is ~4–5k chars). |
| `Stop` | remember(last user prompt, `last_assistant_message`) | `last_assistant_message` is provided; no transcript parsing needed. |
| `SessionEnd` | end_session | **All SessionEnd hooks share a 1.5 s budget**, so this must only signal; the drain runs in the long-lived server, not in the hook. |
| `SessionStart` (startup) | none in MVP | `mcp_tool` hooks are skipped at launch because MCP servers are not up yet. |

Hook processes are short-lived; the provider is not (`initialize` can take up to ~8 s DB
init plus up to 15 s embedder warm-up). So hooks must reach a **long-lived** process.
Claude Code's `mcp_tool` hook type calls a tool on an already-running MCP server, which
gives that for free: the hooks call the same server the model uses. MVP uses that.
Harnesses without `mcp_tool` hooks need a loopback daemon instead (Phase C, §7).

For `mcp_tool` hooks the tool must return one text item containing only the hook JSON
object, so hook calls go to small dedicated tools (`hook_user_prompt_submit`,
`hook_stop`, `hook_session_end`) that wrap recall/remember/end_session and add only the
envelope (rule 5). Their descriptions tell the model not to call them; calling them by
accident is harmless (recall is read-only; remember is the same write the model could do).

### 4.2 Pull (model-called tools) — "memory as tools"

The model sees tools and decides when to call them. Works in any MCP client, no hooks.

| Tool | Wraps | Args |
|---|---|---|
| `recall` | `prefetch` | `query: str` (required), `session_id: str` (optional) |
| `remember` | `sync_turn` | `user: str`, `assistant: str`, `session_id?`, `captured_at?` (ISO-8601) |
| `memory_search` | existing tool | unchanged schema from `get_tool_schemas()` |
| `memory_get` | existing tool | unchanged schema |

No tool takes an owner argument. `remember` is exposed so harnesses without hooks can
still write, but the model choosing to write is weaker than push or drain; §4.3 is the
recommended write path when hooks are absent.

**This mode is unmeasured.** See §8.

### 4.3 Timed batch drain — "ingest conversations later"

A separate process (CLI, run on a timer: cron, systemd timer, launchd) reads finished or
growing transcripts and writes them through `sync_turn(..., captured_at=...)`, exactly
the path `lme_full_ingest.py` uses today. It needs no harness cooperation beyond the
harness writing transcripts somewhere readable (Claude Code writes JSONL under
`~/.claude/projects/`; other harnesses: a per-harness reader).

Required properties:
- **Exactly-once across runs.** Each turn gets a deterministic `op_id`
  (`sha256(owner, source, harness_session_id, turn_ordinal, role)`), so re-running the
  drain, or a crash mid-run, never duplicates rows. The DB already enforces one row per
  `op_id` (`V17__outbox_idempotency.sql`, `uq_conversations_op_id`). Those indexes are
  **global, not per owner**, and `Store.insert_conversation` answers a conflict with the
  existing row's id without checking its owner, so the owner must be in the hash:
  without it, draining one transcript for two owners would silently store it for only
  the first. This needs one **additive**
  change: `sync_turn` accepts an optional keyword `op_id` (today `_enqueue_write` sets a
  random one with `setdefault`). Default behaviour unchanged.
- **Cursor.** Per transcript, the last drained turn ordinal is stored (a small table or a
  state file); a run resumes from it. A transcript that shrank or was rewritten is
  reported and skipped, not re-ingested.
- **Event time.** `captured_at` comes from the transcript's timestamps, not wall clock,
  so temporal retrieval is right (same reason as the LongMemEval ingest).
- **One write path per harness.** Do not run push `remember` (Stop hook) and the drain
  over the same harness: their `op_id`s differ, so the same turn would be stored twice.
  The adapter config names the write path (`write_path: hook | drain | tool`) and the
  drain refuses sources whose config says `hook`.

Drain is pure ingest; recall still needs push or pull.

## 5. Cross-cutting decisions

### 5.1 Owner identity
- One MCP server process = one owner. Set by `--owner` or `HERMES_MEMORY_OWNER`; passed
  as `agent_identity` to `initialize`. Default: refuse to start without one, so two
  unrelated projects never silently share memory. (Open question Q2.)
- The same owner string used by Hermes and by an MCP client on the same DB means they
  share memory. That is a feature (cross-harness memory) and is opt-in by naming.
- `session_id` is per call (hook passes the harness's session id; tools accept it
  optionally; default `mcp:<process uuid>`).

### 5.2 Event loop and concurrency
- The MCP Python SDK server is async; the provider's methods are sync and block up to
  `prefetch_timeout_s + 1`. Every provider call goes through a worker thread
  (`anyio.to_thread.run_sync`), never directly on the server loop.
- `initialize` runs in the background after the MCP handshake (clients have startup
  timeouts). Until it finishes, `recall` returns `""` and a `memory_status` field says
  `warming`; writes queue in memory up to the existing bound.
- stdio transport means one server per client session. Several concurrent sessions =
  several processes, pools and embedder loads (RAM/VRAM cost scales with sessions).
  Writes from several processes are safe (outbox owner is per process; `op_id` dedup).
  A shared daemon is Phase C.

### 5.3 stdout is the protocol
With stdio transport, anything printed to stdout corrupts the MCP stream. The server
must route all logging to stderr and fail a test if any import or warm-up path writes to
stdout (fastembed/ONNX progress output is the likely offender).

### 5.4 Per-turn tool budget
`memory_tool_calls_per_turn` relies on `on_turn_start`. In push mode the
`UserPromptSubmit` hook calls it. In pure pull mode there is no turn signal; MVP resets
the budget on each `recall` call and additionally applies a per-minute cap. (Open Q3.)

### 5.5 Subagents
Harness subagents must not write. Hooks pass `agent_context="subagent"` when the harness
says the event came from a subagent (Claude Code: `SubagentStop`, not `Stop`).

### 5.6 Untrusted memory content
Recalled text is stored user/assistant content and is untrusted. The existing fence
escaping and redaction in `format_injection` stay the only formatter (rule 1).

### 5.7 Packaging
- New optional extra `[mcp]` with the `mcp` SDK (current PyPI line is 2.x, Python ≥3.10;
  pin at build time). It must not go into `[project].dependencies`:
  `tests/test_bundled_install.py` requires those to equal `plugin.yaml`'s
  `pip_dependencies`, and Hermes users should not pull the MCP SDK.
- New console scripts: `hermes-memory-mcp` (server), `hermes-memory-drain` (Phase B).
- New module `src/hermes_librarian/mcp_server.py`; no edits to `provider.py` in the MVP.

## 6. Installer changes (`hermes-memory-install`, `-uninstall`, `-upgrade`)

### 6.1 What the installer does today (read from `install_cli.py`, `main` at c267022)

Prompts (all skipped by `--yes`): database password (or generated), `HYBRID_AGE_EMBED_URL`,
`HYBRID_AGE_EMBED_MODEL`, `HYBRID_AGE_GRAPH`. Then steps 1–7:

| Step | What it does | Hermes-only? |
|---|---|---|
| 1 | Resolve the pin (git ref or bundled build) | No |
| 1b | Copy the plugin into `~/.hermes/plugins/hybrid-age` and the librarian profile | **Yes** |
| 1c | Copy the `librarian-setup` skill | **Yes** |
| 2 | `pip install` the pinned tree | No |
| 3 | `hermes config set plugins.*` and `hermes memory setup hybrid-age` (returns 1 if it fails) | **Yes**, and it hard-fails with no `hermes` binary |
| 4 | Write the `hybrid_age:` block into `~/.hermes/config.yaml` | Hermes path, but `load_config` reads it for every caller |
| 5 / 5b / 5c | Docker Postgres on `:5452/hermes_memory_installed`, wait, migrate | No |
| front door | `install_plugin_skill_config` (librarian profile) | **Yes** |
| 6 / 6b | Start the graph API on 7890; warm the embedder | No |
| 7 | `hermes_librarian.verify` (drives the provider directly, no Hermes) | No |
| 7b | Restart the Hermes gateway | **Yes** |

State goes to `~/.hermes/hermes-memory-install.json` (`InstallState`, `schema_version` 1,
validator fails closed on unknown fields). Uninstall removes only paths that record says
it owns. `upgrade_cli.py` re-runs the `hermes config set` calls unconditionally.

### 6.2 The new first question

```
Where will hermes-memory run?
  1) Hermes plugin            (today's install, default)
  2) MCP server               (Claude Code or any MCP client)
  3) Both, sharing one memory
```

Flag form: `--target hermes|mcp|both`. **`--yes` with no `--target` means `hermes`**, so
every existing script, CI job and test that calls the installer behaves exactly as today.

Then, by target:

- **hermes**: steps exactly as today. Nothing else asked.
- **mcp**: skips 1b, 1c, 3, front door and 7b. It never calls the `hermes` binary.
  Step 2 installs with the `[mcp]` extra. New questions after the embed questions:
  1. *Memory owner name* (§5.1; default depends on Q2).
  2. *Which client?* Claude Code (register it) or Other (print the JSON config to
     paste). Registering runs `claude mcp add --scope user hermes-memory -- hermes-memory-mcp --owner <name>`
     only after a yes; with `--yes` it registers only when `--register claude-code`
     is also passed.
  3. *Auto-inject memory every turn?* (push, §4.1). Yes adds the three hook entries to
     `~/.claude/settings.json`; No leaves pull-only. Again, writing that file needs a
     yes, or `--hooks` with `--yes`.
  4. Phase B only: *Also ingest past transcripts on a timer?* (drain, §4.3) installs a
     user timer (systemd user unit or launchd agent), never a root service.
- **both**: the union. One database, and by default the MCP owner is set to the owner
  Hermes's shared scope uses (`profile_owner` → `default`), so the two share memory. The
  installer says that out loud and offers a separate owner instead.

Verify (step 7) gains an MCP check for `mcp` and `both`: start `hermes-memory-mcp` over
stdio, list tools, call `remember` then `recall` with a marker, and assert the marker
comes back, using a throwaway owner like the existing `c5-verify` layer.

### 6.3 Where config lives

Everything (env file, `hybrid_age:` block, install record, compose record) lives under
`~/.hermes/` today, and `load_config` reads from there. An MCP-only user would get a
`~/.hermes/` directory without having Hermes.

- **MVP:** keep `~/.hermes/` for both targets (no change to `load_config`, no migration;
  the folder name is the only cost). The installer tells MCP-only users it creates it.
- **Later, if wanted:** a neutral home (`~/.hermes-memory/`) that `load_config` checks
  first, with `~/.hermes/` as fallback. That changes where every existing install reads
  config, so it gets its own spec and a migration test. Not part of this work. (Q5)

### 6.4 Install record, uninstall, upgrade

- `InstallState` goes to `schema_version` 2 with `targets` (tuple of `hermes`/`mcp`) and
  `mcp_registrations` (what was added to which client file, with a fingerprint of each
  entry written). A v1 record reads as `targets=("hermes",)`. The fail-closed validator
  stays; it learns v2, it does not loosen for v1.
- **Uninstall** removes per recorded target: for `mcp`, it runs `claude mcp remove` (or
  says what to remove by hand) and deletes only the hook entries whose fingerprint still
  matches what it wrote. An entry the user edited is reported, not deleted. The
  "restart the gateway" line prints only when `hermes` was a target.
- **Upgrade** runs the `hermes config set` calls only when `hermes` is a recorded target.
- Adding a target later (`--target mcp` on a Hermes install) extends the record. It does
  not reinstall the database or regenerate the password.

## 7. Phases (MVP first)

| Phase | Ships | Touches `provider.py`? | Exit (evidence) |
|---|---|---|---|
| **A — MVP** | stdio MCP server: `recall`, `remember`, `memory_search`, `memory_get`, `memory_status`, plus `hook_*` tools; a documented Claude Code `settings.json` hooks example | No | CI green with the §9 property tests; a level-6 artifact (DEFINITION_OF_DONE) of one real Claude Code session where the hook injects a block and a later session recalls it; push-parity test (§8.1) green |
| **A2 — Installer** | `--target hermes\|mcp\|both` and the §6 questions; install record v2; uninstall and upgrade per target | No | Existing install tests pass unchanged; §9 installer properties green; one level-6 run of `--target mcp` on a machine without the `hermes` binary, transcript attached |
| **B — Batch drain** | `hermes-memory-drain` with Claude Code JSONL reader, cursor, deterministic `op_id` | Yes, one additive kwarg (`op_id`) on `sync_turn` | Drain-twice test: same row count; kill-mid-run test; one real transcript drained, artifact attached |
| **C — Shared daemon** | Streamable-HTTP transport on loopback, one process for many sessions, plus an HTTP hook endpoint for harnesses without `mcp_tool` hooks | No | Auth on loopback decided; owner-per-request design reviewed (this reopens §5.1) |
| **D — Pull benchmark** | §8.2 run | No | Committed JSON under `docs/evals/` |
| Later (not planned) | Extract a harness-neutral `MemoryEngine` from `provider.py` | Large refactor | Only if A–C show the provider class is the bottleneck. Not needed for A–C. |

The Hermes plugin keeps working unchanged in every phase: same entry point, same
`plugin.yaml`, same defaults. Phase B's kwarg is keyword-only with the old default.

Effort, rough: A about 2–4 days including tests; A2 about 2 days; B about 2 days; C about 3 days; D is
mostly run time and API cost.

## 8. Measuring push vs pull

What the existing numbers are: every LongMemEval score so far (0.662 Sprint 3 baseline;
the 2026-12-15 ladder, e.g. span_w400_f8 ≈ 0.78) was produced by
`lme_generate_tiered.py`, which calls `provider.prefetch(question)` with the **question
verbatim**, injects the result, and gives the reader **no tools**. So the numbers measure
"push with the user's own words as the query". They say nothing about pull.

### 8.1 Push mode: parity test, no paid run
If the hook calls recall with the user's prompt verbatim and rule 5 holds, push via MCP
is the same code path as the measured one. Prove it deterministically instead of
re-running the benchmark: on a fixture DB, for a fixed question set, assert
`hook_user_prompt_submit(q).additionalContext == provider.prefetch(q)` byte-for-byte.
That test is the claim "push mode inherits the LongMemEval numbers"; without it, it does
not.

Caveat to state wherever this is claimed: a real harness prompt is often not a clean
question (it can be "do it", "yes", a pasted log). LongMemEval questions are clean. The
parity test covers the code path, not that distribution shift.

### 8.2 Pull mode: new arm, needs a paid run
New generation arm `pull_tools` in the LongMemEval harness: same eval DB (answer-only, no
re-ingest), the reader is given `recall`/`memory_search`/`memory_get` and nothing is
pre-injected. Report, next to accuracy:
- call rate (share of questions where the model called any memory tool),
- query drift (the model's `recall` query vs the verbatim question; share identical),
- accuracy split by called / not called,
- tokens and cost per question.

Compare against `main` push on the **same** reader and judge. Run on a 200-question
stratified subset first. Rough cost: the Sonnet push run was $2.31 for 500 answers; a
tool loop at least doubles input tokens, so expect about $2–3 for 200 questions plus
judge. Fits the approved OpenRouter budget only if the ladder left room; needs Ray's OK
before running. Known confound from the ladder: Sonnet answers hitting the 500-token
output cap; run with the uncut setting.

Decision rule, written now so the result cannot move it: if `pull_tools` is more than
5 points below push on the subset, the docs recommend push (hooks) or push-equivalent
wherever the harness allows it, and pull is documented as the fallback with its measured
number, not the push number.

## 9. Property tests (hypothesis, `tests/property/`)

All run against fakes or the existing test DB fixtures; none need a model.

1. **Owner isolation across servers.** Two servers with different owners on one DB:
   for any generated turns written through either, `recall`/`memory_search`/`memory_get`
   on one never returns content or ids from the other.
2. **No owner injection.** For any tool arguments (including extra keys like `owner`,
   `agent_identity`), the owner used is the startup owner.
3. **Read path never raises.** For any query string (empty, huge, unicode, control
   chars) and any injected provider fault (timeout, DB error, not warmed), `recall` and
   `hook_user_prompt_submit` return a valid MCP result, never an MCP error.
4. **Cap holds.** For any stored corpus, the `recall` text is ≤ the injection token cap
   and the hook JSON is ≤ 10,000 chars.
5. **Push parity.** `hook_user_prompt_submit(q)` context == `prefetch(q)` for any `q` (§8.1).
6. **Arg bounds.** For any `k` and id list, out-of-range values are rejected with the
   same errors `handle_tool_call` gives today.
7. **Drain idempotence (B).** For any transcript and any interleaving of drain runs and
   crashes, the stored rows equal one clean drain.
8. **Drain op_ids are owner-scoped (B).** Draining the same transcript for two owners
   stores it once for each owner.
9. **Drain cursor monotonic (B).** The cursor never moves backwards; a rewritten
   transcript is reported, not re-ingested.
10. **Installer default unchanged.** `--yes` with no `--target` produces the same
    steps, files and record as today (v1 fields), for any combination of the old flags.
11. **MCP target never touches Hermes.** For `--target mcp`, no `hermes` subprocess is
    run and nothing is written under the plugin or skill dirs.
12. **Uninstall removes exactly what it owns.** For any set of targets installed in any
    order, uninstall leaves none of the recorded artifacts and changes nothing else,
    including hook entries the user edited afterwards.
13. **Record migration.** Any valid v1 record reads as a v2 record with
    `targets=("hermes",)`; any invalid record is still rejected without echoing values.
14. **stdout silence.** Importing and warming the server writes nothing to stdout.
15. **SessionEnd is a signal.** `hook_session_end` returns within 1 s whatever the queue depth.

## 10. Non-goals

- Any change to Hermes plugin behaviour or defaults.
- Changing the injection cap, `vector_k`, or retrieval because the caller changed.
- Multi-tenant hosting, remote network exposure, or auth beyond loopback.
- Claiming pull-mode accuracy before §8.2 has committed files.
- Writing per-harness readers beyond Claude Code in Phase B.
- Registering with clients other than Claude Code in the installer (others get printed config).

## 11. Open questions for Ray

- **Q1 — the gate (§0).** Amend `HERMES_MEMORY_SPEC.md` §10 to allow Phase A as an
  experimental optional extra before Phase 1 is Production, or keep waiting?
- **Q2 — default owner.** Refuse to start without `--owner` (proposed), or default to
  the same `default` owner Hermes's shared scope uses so memory is shared out of the box?
- **Q3 — pull-mode tool budget.** Reset per `recall` + per-minute cap (proposed), or
  no budget in pull mode?
- **Q4 — drain sources.** Claude Code JSONL only for Phase B, or a generic
  "one JSON object per turn" spool format first, which any harness can write?
- **Q5 — config home.** Keep `~/.hermes/` for MCP-only installs in the MVP (proposed), or
  build the neutral `~/.hermes-memory/` home first?
