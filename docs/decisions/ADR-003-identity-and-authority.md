# ADR-003 — Identity, ownership, authorization and delegated trust

**Accepted design · 16 December 2026 · Implementation pending**

Castellan-mem promises **Durable. Accountable. Yours.** A client with database credentials can bypass policy and receipts. A local installation also needs to work without a separate login or external identity service. These constraints lead to two deployment modes for [one core](ADR-001-independent-memory-core.md).

## Decision

Start with the embedded Python API. Use a standalone local service as the reference deployment when applications need independent grants. Keep the application and PostgreSQL in separate containers managed by one Compose project. Both modes use the same [operations](../specs/memory-core/v0.1/README.md), authorization checks and [custody rules](ADR-002-memory-custody.md).

```mermaid
flowchart TD
    subgraph Embedded
        H[Trusted host] --> E[Core in process]
        E --> D[(Local database)]
    end
    subgraph Standalone
        A[Hermes adapter] --> S[Local service]
        B[Other authorized client] --> S
        S --> K[Same core]
        K --> P[(Private PostgreSQL)]
        P --> V[Persistent volume]
    end
```

| Mode | Trust boundary | Consequence |
|---|---|---|
| Embedded | Single operator trusts the entire host process and its configuration. | No extra listener. Code with direct storage access can bypass checks. Receipts cover mediated operations only. |
| Standalone | The service authenticates each client and binds it to operator-approved grants. | Clients receive no database credentials, volume mounts or access to the private database network. Publish no database port. Keep transport local. Account for service availability and latency. |

Use one mode per store at a time. An embedded writer sharing the service database would defeat mediation. The machine administrator, container administrator and privileged maintenance tools remain trusted. Document maintenance outside receipt coverage. A volume preserves data across application replacement. Recovery still requires a tested backup.

## Who may act

1. The owner controls the collection independently of the client. The authenticated subject may act under a narrower grant. The v0.1 principal labels the integration. A label, owner ID, local address or opaque handle alone proves no authority.
2. In embedded mode bind the local operator through trusted host configuration. In service mode verify the client before opening a handle. Bind subject, integration, owner, scope, permitted actions, trust source, policy revision and any delegation reference in private immutable state. Never deserialize authority from tool arguments.
3. Check current policy and caller binding on every operation, including status, evidence, flush and close. Deny missing, expired, revoked, ambiguous or out-of-scope authority before protected access. Revoke handles before the next operation. Internal cleanup must still drain accepted work under core custody without exposing results to a revoked client.
4. A grant cannot exceed the delegator's scope. Deny ungranted actions by default. Keep export, administration, delegation issuance and erasure outside v0.1. Keep separate stores across trust domains until graph isolation is proven.
5. Bind privileged outcomes to protected, opaque subject, actor, owner and policy references. Keep credentials and memory text out of security events. Apply the same access checks to receipts and provenance. Return indistinguishable denials for hidden and absent records outside scope. Disclose evidence gaps to authorized reviewers.

## Consequences and limits

A shared application and database container couples upgrades and recovery. A mandatory service adds friction for trusted local use. Supporting two modes requires paired conformance tests and explicit disclosure of their different guarantees.

Before service exposure, review local transport authentication, grant storage, revocation during in-flight work and audit retention. Before portable import, decide how to verify ownership, protect and recover keys, and reauthorize destination clients. Restoring bytes confers no grant. External identity federation and hosted tenancy remain deferred.

Follow the [deployment checks](../../ROADMAP.md#core-and-local-service) and [authority measures](../../VISION_TRACKER.md#authority-checks). Existing release gates and the isolated synthetic MCP exception remain unchanged.
