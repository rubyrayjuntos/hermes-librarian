# ADR-002: Memory Custody, Operational Receipts, and Evidence Integrity

* **Status:** Accepted design by Ray Swan · [PR #217](https://github.com/rubyrayjuntos/hermes-librarian/pull/217) · Implementation and conformance pending
* **Date:** 2026-12-16
* **Owner:** Ray Swan (`@rubyrayjuntos`)
* **Related:**
  * [ADR-001](ADR-001-independent-memory-core.md) (Independent Memory Core & Experimental MCP Exception)
  * [HM-00B Memory Core Contract v0.1](../specs/memory-core/v0.1/README.md) (PR `#217`, commit `6693c9e`)
  * `HM-02` (`#119` write loss), `HM-03`/`HM-04` (`ISO-F1`–`ISO-F3` isolation & erasure), `HM-05` (`ISO-F4` fail-open default), `HM-08` (`OC-PROD-3` decision log)
  * [K1–K8](../../VISION_TRACKER.md)

## 1. Context

PR `#217` (`docs/specs/memory-core/v0.1/README.md`, commit `6693c9e`) proposes the v0.1 exchange contract for the independent memory core and explicitly leaves **three Decisions for review** before treating v0.1 as stable:

1. *Should an accepted pending write require a durable queue entry?* (Current draft permits volatile pending work with explicit uncertainty.)
2. *Should clients have a separate receipt lookup?* (Current draft requires replaying the original `remember` key and payload.)
3. *Should a host request token budgets?* (Current draft uses `max_items` / `max_bytes` and keeps tokenizer-specific packing in the adapter.)

Two additional sources—the **HEAMS Stewardship Comparison Implementation Plan** and the **prior-art stewardship review**—alongside the existing decision-log circuit breaker (`V28`/`V29`) resolve all three questions and introduce a **fourth architectural question**:

> *How does the memory system establish the reliability of its own testimony?*

Because the decision-log circuit breaker can intentionally disable logging and discard queued events to protect operational responsiveness, **a missing decision-log entry cannot establish that a memory operation never happened.** The contract must also prevent satisfying an accounting check from being confused with establishing the truth of a claim.

## 2. Core Architectural Principle

This ADR extends the project's existing evidence principle:

> **The confidence of a system's claim must be constrained by the quality, completeness, and independence of the evidence supporting it.**
>
> **The system must disclose material limitations in its ability to observe, record, verify, or reconstruct its own behavior.**

## 3. Resolution of PR `#217` Decisions for Review

| PR `#217` Question | v0.1 Draft (`6693c9e`) | ADR-002 Resolution |
|---|---|---|
| **1. Pending writes** | Permits volatile `pending` work with explicit uncertainty. | Require **durable custody** before returning `accepted`; never acknowledge acceptance for a volatile-only write. |
| **2. Receipt lookup** | Requires replaying `remember(handle, key, ...)` to resolve uncertainty. | Add an explicit `status(handle, receipt)` operation independent of replay and decision-log completeness. |
| **3. Recall budgets** | `max_items` and `max_bytes` (UTF-8 text bytes); tokenizer packing in adapter. | Retain `max_items`/`max_bytes` and adapter-side tokenizer packing; add **exposure-policy accounting** (`requested`, `selected`, `authorized`, `delivered`). |
| **4. Evidence reliability** *(new)* | Not separated from operational status. | Add independent **audit-health** and **evidence-qualification** reporting across six dimensions, plus explicit `flush(handle, timeout_ms)`. |

## 4. Decision

### 4.1 Durable Custody Lifecycle

An acknowledged acceptance of responsibility for a memory (`remember()`) **requires durable custody**. The contract must never conflate:

1. *I have received your information.* (`submitted`)
2. *I have safely retained your information.* (`accepted` / `persisted`)
3. *I can now retrieve your information.* (`indexed` / `available`)

| State | Promise to the Caller |
|---|---|
| `submitted` | A request has been received. |
| `accepted` | The system has durably assumed responsibility for processing it (e.g., via durable outbox). |
| `persisted` | The canonical memory record exists. |
| `indexed` | Required retrieval representations are ready. |
| `available` | The memory is eligible for authorized retrieval. |
| `declined` | A policy intentionally prevented retention. |
| `rejected` | The system could not accept responsibility (e.g., `capacity`, `key_conflict`). |
| `unconfirmed` | The outcome cannot yet be established. |

Asynchronous extraction remains decoupled from the durable-custody boundary and is reported separately.

### 4.2 Separation of Receipt, Decision Log, and Independent Verification

| Mechanism | Responsibility |
|---|---|
| **Operational receipt** | Establish the outcome of a particular request (`receipt`). |
| **Decision log** | Preserve an inspectable history of captured decisions. |
| **Independent verification** | Establish whether the resulting system behavior matches the claim. |

### 4.3 The Seven-Operation Core Contract (`HM-00B` v0.1 Amendment)

The five logical operations in PR `#217` (`open`, `remember`, `recall`, `get`, `close`) expand to **seven** by adding `status` and `flush`:

| Operation | Guarantee | Change vs. PR `#217` (`6693c9e`) |
|---|---|---|
| `open(version, principal, owner, scope)` | Validate nonblank identity and permission before memory access. Return opaque `handle`, exact `version`, and `capabilities`. | Retained |
| `remember(handle, key, source, origin, text, at)` | Bind retry `key` to owner and scope across sessions/restarts. Return `accepted` (durable custody) or `durable` with `receipt` (and `ref` when committed), or `declined` (policy), `rejected` (capacity or conflict) or `unconfirmed`. | **Revised:** durable custody required before acceptance |
| `status(handle, receipt)` | Look up the outcome of a prior operation by `receipt`, independently of payload replay or decision-log completeness. | **Added** |
| `recall(handle, query, max_items, max_bytes)` | Return authorized evidence in rank order with `policy`, UTF-8 byte limits, `truncated`, and budget/exposure accounting. Distinguish `empty`, `budget_exhausted`, and `unavailable`. | **Revised:** add exposure-policy accounting |
| `get(handle, ref)` | Re-check authorization. Missing, inaccessible, and removed references share `not_found`. | Retained |
| `flush(handle, timeout_ms)` | Establish a deterministic processing watermark without closing `handle`. Explicitly name guaranteed stages (excludes asynchronous extraction). | **Added** |
| `close(handle, timeout_ms)` | Stop accepting new work, drain until deadline, invalidate `handle`, and report `drained` or `incomplete` with disjoint `pending` and `failed` receipt IDs. | Retained |

#### Illustrative `status(handle, receipt)` Response

```json
{
  "status": "ok",
  "receipt": "r1",
  "operation": "remember",
  "custody": "durable",
  "persistence": "committed",
  "retrieval": "available",
  "extraction": "pending",
  "audit": {
    "capture": "unconfirmed",
    "chain_integrity": "valid",
    "coverage": "degraded"
  }
}
```

Receipts must be **owner-scoped**, **independently recoverable** after restart, **governed by an explicit retention policy** without unnecessarily retaining original memory content, and treated as **provider assertions** (stronger verification requires an independent state probe).

### 4.4 Three Independent Budgets for `recall()`

| Budget | Responsible Component | Purpose |
|---|---|---|
| **Computational budget** | Memory core | Limit processing, inference, and retrieval expenditure. |
| **Exposure budget** | Memory core & owner policy | Limit how much information may appropriately be disclosed (characters, spans, breadth). |
| **Context budget** | Host adapter | Respect the consuming application's context window and formatting constraints. |

**Invariant:** A host adapter may request *less* information than the core permits, but it **cannot expand** its authorization or exposure allowance.

`recall()` keeps `max_items` and `max_bytes` in the core and tokenizer-specific formatting in the adapter, while accounting for **requested**, **selected**, **authorized**, and **delivered** quantities.

### 4.5 Six Evidence Dimensions

| Dimension | Question |
|---|---|
| **Integrity** | Has the recorded history been altered? |
| **Completeness** | How much of the relevant history was captured? |
| **Coverage** | Which operational pathways were instrumented? |
| **Provenance** | Where did this assertion originate? |
| **Correctness** | Does independently observable state support it? |
| **Appropriateness** | Was the operation consistent with the owner's intentions and policies? |

Evaluation policies (such as degrading a report when completeness falls below $99\%$, is unknown, or encounters integrity failures) live in the **evaluation policy layer**, not hard-coded into every core operation.

## 5. Consequences

### Positive

* Resolves all three open review questions in `docs/specs/memory-core/v0.1/README.md` before v0.1 is locked.
* Prevents silent conflation of volatile acceptance and durable custody (`#119` / `HM-02`).
* Allows truthful reporting when the decision-log circuit breaker sheds events (`audit.capture: "unconfirmed"` alongside `persistence: "committed"`).
* Separates privacy/proportionality exposure policy from host context-window packing.

### Trade-offs & Costs

* Adds `status` and `flush` to `docs/specs/memory-core/v0.1/exchange.schema.json`, `examples.json`, and `validate.py`.
* Requires error-type separation between **processing failures** and **evidence failures**.
* Requires `ISO-F3` (erasure cleanup) and `ISO-F4` (fail-closed `agent_identity`) before advertising verified erasure or multi-owner safety.

## 6. Boundaries and verification

The seven operations belong in the first v0.1 draft before stabilization. The earlier five-operation [draft](https://github.com/rubyrayjuntos/hermes-librarian/blob/6693c9e916e57d149601b171be28335fb8fc3f7b/docs/specs/memory-core/v0.1/README.md) is historical. Existing providers do not acquire these guarantees by adopting the terminology.

**Receipt retention remains open.** Before enabling deletion, decide the expiry window, authorized lookup after removal and whether any minimal tombstone is permissible. Document retained fields and retry behavior. No tombstone receives a blanket exemption from erasure review.

**Exposure reporting.** The contract proposes an explicit policy truncation signal for authorized diagnostics only. Suppress counts and reasons that would reveal restricted records. A client must never learn that another owner's record exists through accounting metadata.

**Evidence and alternatives.** The [current outbox fallback](https://github.com/rubyrayjuntos/hermes-librarian/blob/6693c9e916e57d149601b171be28335fb8fc3f7b/src/hermes_librarian/provider.py#L566-L578) can leave work in memory only. The [breaker](https://github.com/rubyrayjuntos/hermes-librarian/blob/6693c9e916e57d149601b171be28335fb8fc3f7b/src/hermes_librarian/decision_log.py#L572-L589) protects service by discarding queued events. Volatile acceptance weakens restart guarantees, replay alone requires resubmitting content, and using the log as a receipt couples availability to optional telemetry. The [stewardship design](../archive/specs/HEAMS_STEWARDSHIP_COMPARISON.md) provides a separate evaluation policy.

**Verification and rollback.** Apply the [runtime checks](../specs/memory-core/v0.1/README.md#validation) before advertising conformance. If a guarantee fails, keep the existing provider path and withhold v0.1 capability claims. Revisit the design if recovery, confidentiality or measured costs invalidate the assumptions. No production migration is authorized here.
