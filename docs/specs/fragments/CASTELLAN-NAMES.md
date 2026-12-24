---
spec_id: CASTELLAN-NAMES
title: Moving product names without losing data
status: proposed
vision_outcome: V1
primary_kpi: K3 · Knowledge continuity
roadmap_objective: Core and local service
issues: [389, 378]
release_rows: [BETA-06]
supersedes: []
superseded_by:
---

# CASTELLAN-NAMES — Moving product names without losing data

Some old names hold identity or data. A search-and-replace on them would break existing installs. **Decided** means Ray decided it; **proposed** still needs his answer.

## Contract

- Active product names move to Castellan and `castellan-mem`. Each active name is migrated, kept for a stated reason, or shown as blocked.
- Hermes names stay where they really mean Hermes: the adapter and the compatibility path. Published history is not rewritten.
- A name change never changes a stored memory, owner, source or receipt, and never migrates a database only for branding.
- The GitHub repository rename comes last, with Ray's separate authorization (decided). It must keep the same repository identity, history, issues and releases, and every known consumer is checked by reading it back.

### Names that hold identity or data

Line references are to v1.9.0.

| Name | Where | Rule |
|---|---|---|
| Decision log key: `HERMES_LIBRARIAN_DECISION_KEY` and the file `hermes-librarian/decision_log.key` under the Hermes home | `src/castellan/_decision_log.py:201-210` | An upgrade must still find it. Otherwise earlier owner pseudonyms can no longer be linked. |
| Decision log lock: `LOCK_NAMESPACE = "hermes_librarian:decision:"` | `_decision_log.py:92` | Never changes. Old and new versions writing to one database must share it. |
| Decision log principal: default `"hermes"`, part of the hashed record | `_decision_log.py:126`, `:567` | Existing rows are never rewritten. Only new rows may use a new default. |
| Work-event key: `HERMES_LIBRARIAN_WORK_EVENT_HMAC_KEY`, and the older `HYBRID_AGE_WORK_EVENT_HMAC_KEY` | `src/hermes_librarian/hmac_keys.py` | Losing or changing it makes stored content hashes incomparable. |
| Environment variables: `HYBRID_AGE_*` and `HERMES_LIBRARIAN_*` | current plugin | Both older sets keep working, with a documented order in which they win. |
| Database defaults: user `hermes`, database `hermes_test`, graph `hermes_knowledge` | `src/castellan/config.py:59-62` | New installs may use new defaults. Existing databases and graphs keep their names. |

### Upgrades

- Two starting points are covered: the tagged v1.9.0, and an older `hybrid-age` install whose migrations end at V27 and which has no `decision_log` table. The second is proposed.
- Each is upgraded, set up again, rolled back and restored from a backup into a different disposable database.
- *Undecided:* how an existing database gets past the core's safety guard. `src/castellan/config.py:17-18` refuses ports 5450 and 5452 and the databases `hermes_memory` and `hermes_memory_installed`. The guard stays for development and tests.

## Examples

- Allowed: an upgraded install finds its old key file, and new decisions extend the same chain.
- Prohibited: a rename writes a new key because the old file name is no longer read.

## Failure behavior

An interrupted, corrupt or incompatible upgrade leaves the data recoverable, writes no duplicates and touches no other profile. A backup file alone is not proof of a restore; the restored database must answer through the public API with the same content, owners and references.

## Evidence

Upgrade, rollback and restore runs on disposable databases, with row counts and hashes compared before and after. Any package whose bytes change after a rename is checked again. Feeds BETA-06.
