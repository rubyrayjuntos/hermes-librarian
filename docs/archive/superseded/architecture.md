# Architecture — retired

**Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](../../reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Core owns resource, session and turn lifecycle with typed outcome/config/authority contracts. The new Hermes adapter and host cutover are separate post-MVP initiative #353; legacy provider remains operational, and MVP verifies existing memory behavior independently through the API. Host-only registration/translation/placement is deferred; all underlying memory functions remain mandatory. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance.

The paragraph above was copied from the retired pointer that used to sit at the top of docs/ when that pointer was removed (2026-12-23).

This file described a machine that does not exist (`queue_prefetch`, a
pre-warmed prefetch cache). It is **retired**.

- Narrative / NOW contracts: [`docs/specs/HERMES_MEMORY_SPEC.md`](../../specs/HERMES_MEMORY_SPEC.md)
- Release row status: [`RELEASE_CRITERIA.md`](../../../RELEASE_CRITERIA.md)

Do not quote this path as current architecture.
