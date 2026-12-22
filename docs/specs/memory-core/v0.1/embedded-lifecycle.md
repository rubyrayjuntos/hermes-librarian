# HM-00C · Embedded Castellan lifecycle (provisional)

**Approved MVP lifecycle amendment:** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) requires complete host-independent core, session and turn lifecycle, configuration and typed outcomes; [CAP mapping](../../../reports/castellan-capability-parity.md). Existing v0.1 exchange schema remains a historical draft, not an operation-count constraint; no silent schema redesign. #353 Hermes adapter and cutover occur only after independent API acceptance. Existing provider remains operational.

**Status** · Implemented on branch `hm-00c/castellan-embedded-lifecycle` for review · 16 December 2026
**Scope** · Open and close only. Governing decisions: [ADR-001](../../../decisions/ADR-001-independent-memory-core.md), [ADR-002](../../../decisions/ADR-002-memory-custody.md), [ADR-003](../../../decisions/ADR-003-identity-and-authority.md). Contract: [README](README.md).

Historical HM-00C slice, not a current implementation inventory. Current main at `ae0ab346` includes provisional D2 recall/get/remember in addition to lifecycle, requires V30 and still imports Hermes dependencies; no independence or full API acceptance is claimed. [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) supersedes any fixed operation-count gate.

The original slice did not claim conformance to the seven-operation draft. At the recorded slice SHA it implemented no `remember`, `status`, `recall`, `get`, `flush` or memory operation, and advertises no capabilities. The only protected call on that historical handle was `revalidate`, a lifecycle probe.

## Public interface (`castellan`)

```python
policy = AuthorityPolicy()                       # trusted host object, one per process
caller = policy.issue_subject("app-one")         # trusted host call; the only way to get a Subject
policy.grant(caller, owner="owner-a", scope="notes", actions=["open"])

config = CastellanConfig.from_environment(os.environ, database="hermes_test", port=5432)

async with open_castellan(config=config, policy=policy, caller=caller, version="0.1",
                          principal="my-tool", owner="owner-a", scope="notes") as handle:
    await handle.revalidate(caller)              # re-checks current authority; raises if revoked
```

| Name | Role |
|---|---|
| `AuthorityPolicy` | Trusted in-memory grant table with a monotonic `revision`. `grant`, `revoke`, `authorize`, `reauthorize`. |
| `Subject` | Credential minted only by `issue_subject`. A caller-built `Subject` is rejected. |
| `AccessContext` | Frozen record bound to a handle at open: subject, principal label, owner, scope, action, grant id, policy id, revision. |
| `CastellanConfig` | Explicit, frozen configuration. Only the credential is read from an explicit mapping. |
| `SecretStr` | Redacts `repr`, `str`, `format`; refuses pickling. |
| `open_castellan` | Async context manager. Exiting invalidates the handle and releases every connection. |
| `CastellanHandle` | Opaque. Exposes `version`, `principal`, `owner`, `scope`, `is_open`, `revalidate(caller)`. |
| `REQUIRED_MIGRATION_VERSIONS` | Explicit required schema set (V1–V29 at historical slice; V30 on audited main). |

Errors (`castellan.errors`): `InvalidRequest`, `UnsupportedVersion`, `ConfigError`, `AccessDenied`, `AccessRevoked(AccessDenied)`, `HandleClosed`, `StorageUnavailable`, `SchemaNotReady`. Messages are fixed text and carry no credential, DSN or raw driver message.

## Decisions

### 1. Schema verification
- The core requires the complete repository migration set, written out explicitly in `schema.py`. A property test asserts equality with `sql/migrations`.
- The set is V1–V29. The brief said "through V26"; the repository head is V29 (V27–V29 were already on `main`), so the core requires V29.
- The Hermes consumer list `CONSUMER_HEAD_VERSIONS` is unchanged, and a test pins its value. The core check is stricter; the plugin's compatibility semantics are not.
- Open reads `migration_history` once, uses `missing_versions` (existing helper), then calls the existing `Store.require_embed_version_columns`. It does not call `require_schema_head`, because that uses the disk-or-consumer selector that differs between clones and installs.
- Open never calls `apply_pending_migrations` or spawns a process. A test patches both to fail and checks they are not called.
- Missing history, or any missing required version, raises `SchemaNotReady` and releases the pool.

### 2. Embedded authority
- A grant is `(subject, owner, scope, actions)`. `grant`/`revoke` mutate the policy and bump `revision`; `authorize` and `reauthorize` never do.
- `open` authorizes before any storage access. Missing grant, owner mismatch, scope mismatch, a principal label alone and a forged subject all return the same `access denied` message.
- Each protected call re-reads grant state. Revocation therefore applies to the next protected call without closing the handle. Exiting the context always cleans up, and cleanup never consults the policy.
- The access context is a frozen dataclass; the handle exposes no setter.

### 3. Configuration
- `CastellanConfig` is explicit. The only environment read is `CASTELLAN_PG_PASSWORD` from a mapping the caller supplies. `os.environ` and the mapping are not mutated.
- The module does not import `hermes_librarian.config`, so `~/.hermes`, `HERMES_HOME`, `.env` files and `HERMES_PG_PASSWORD` are never read. The Hermes path is unchanged.
- Refused: ports 5450 and 5452, databases `hermes_memory` and `hermes_memory_installed` (per CONTRIBUTING), empty credentials.
- The password is passed to `asyncpg.create_pool` as a keyword, never embedded in a DSN string.

### 4. Caller binding
- Caller identifiers (subject id, principal label, owner, scope) carry no authority. Authority comes only from a `Subject` that the policy issued, verified against its private token.
- A handle is bound to the subject that opened it. `revalidate(other)` is denied, which covers a copied handle presented by another caller.
- Hermes session identity (`resolve_agent_identity`) is not used.

### 5. Async boundary
- Async-first, on `asyncpg` through the existing `Store`. No private event loop and no synchronous facade.
- Cleanup is deterministic: `async with` closes the pool within `close_timeout_s` (`pool.close()`, then `terminate()` on timeout). Open is bounded by `open_timeout_s`.

## Verification

Commands (all run from the repository root, against the disposable container described below):

```bash
pytest tests/property/test_castellan_*.py tests/test_castellan_imports.py -q
pytest tests/integration/test_castellan_lifecycle.py -m integration --override-ini="addopts=" --migrate --dsn "postgres://hermes:{pg_password}@127.0.0.1:5432/hermes_test"
pytest -q                                     # full non-integration suite
pytest tests/integration -m integration --override-ini="addopts=" --migrate --dsn ...   # full integration suite
```

Database: a fresh `apache/age:release_PG17_1.6.0` + pgvector container on `127.0.0.1:5432`, database `hermes_test`, pre-migrated with `scripts/migrate.py` (27 files, V1–V29). Before use the database was checked to contain only `hermes_test` and `postgres`.

Image build note: the sandbox proxy re-signs TLS and the base image does not trust its CA, so the build used a local copy of `docker/Dockerfile` that adds an apt CA setting first. The repository Dockerfile is unchanged.

## Limits

- An embedded caller shares the host trust boundary. In-process objects can be copied. This does not defend against privileged host code.
- Grants and revocations live only in memory. There is no persistent grant store, no administration interface, and no delegation issuance.
- Standalone service mode (ADR-003) is not implemented. Single-store, single-operator use only.
- Open does not verify a required migration whose `migration_history` row is present but corrupt; it checks presence only, as the existing helper does.
- If `create_pool` is cancelled by the open deadline, asyncpg may hold partially created connections that this code cannot reach. Connections are released on every failure after the pool is returned. This residual is not measured.
- K1 restart persistence, K4 cross-owner isolation, and every write, recall and custody guarantee remain unmeasured here.
