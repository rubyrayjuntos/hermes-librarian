# Architecture — Retired

**Controlling MVP scope (maintainer-approved 2026-12-21):** [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310) defines the sprint, MVP-AC-01–11; the [version-controlled contract](../docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) and companion inventory/evidence hydrate it. `RELEASE_CRITERIA.md` owns acceptance status. The independent castellan-mem preserves all existing memory functionality (including embedding, ingestion, graph construction, retrieval, packing, evidence rendering, durability, stewardship and optional paths). castellan-api is the thin authorized functional port covering the complete core inventory, not a fixed operation count. Existing adapters translate host context, place/deliver authorized output and own no memory logic; host-only envelopes are adapter concerns. No new integrations, network transport, schema redesign or algorithm changes. This is the approved target, not evidence of implementation or release acceptance.

> **Retired.** Preserved in [`docs/archive/superseded/architecture.md`](archive/superseded/architecture.md).
>
> This file described a machine that does not exist (`queue_prefetch`, a pre-warmed prefetch cache). It is **retired**.
>
> - Narrative / NOW contracts: [`docs/specs/HERMES_MEMORY_SPEC.md`](specs/HERMES_MEMORY_SPEC.md)
> - Release row status: [`RELEASE_CRITERIA.md`](../RELEASE_CRITERIA.md)
>
> Do not quote this path as current architecture.
