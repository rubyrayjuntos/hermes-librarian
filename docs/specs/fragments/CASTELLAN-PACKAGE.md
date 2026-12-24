---
spec_id: CASTELLAN-PACKAGE
title: Core package, database ownership, access and release files
status: proposed
vision_outcome: V1
primary_kpi: K1 · Application independence
roadmap_objective: Core and local service
issues: [382, 378, 353, 383]
release_rows: [BETA-03, BETA-08]
supersedes: []
superseded_by:
---

# CASTELLAN-PACKAGE — Core package, database ownership, access and release files

**Decided** means Ray decided it on or before 2026-12-23. **Proposed** still needs his answer. Status of the work lives in [RELEASE_CRITERIA.md](../../../RELEASE_CRITERIA.md).

## Contract

### Package (decided)

- The core installs as `castellan-mem` and imports as `castellan_mem`. This replaces "retain the `castellan` import" in [HM-00B](HM-00B.md), because OpenStack's `castellan` package on PyPI already uses that name.
- One repository builds a core wheel, a core source package and a separate, optional Hermes adapter package. Their files and namespaces never overlap.
- The core has no Hermes dependency or registration. Its package carries its migrations, licenses and other runtime files.
- Installing or building a package never prompts, and never changes a host application or a database.
- Adding an adapter to a compatible core never reinstalls the core or recreates the database.
- *Proposed:* no `castellan` alias is installed, because that would bring the clash back.

### Database (decided)

- The core owns its database. One core command creates, upgrades and checks it, using the migrations in the package. Installers and adapters use that command and never create or change tables.
- Repeating the command changes nothing. Missing Postgres extensions fail with a message naming them.
- Opening Castellan never changes the database. With migrations missing it refuses to open and says how to upgrade. Upgrading is a separate step so the owner can back up first.
- Released migrations stay byte-identical.
- *Proposed:* Castellan gets its own database. It may share a Postgres server, but some table names are generic enough to clash inside a shared database.
- *Undecided:* who supplies Postgres.

### Access (decided)

- The API exposes every public core operation and decides nothing about access. Adapters are the promoted interface.
- An adapter proves who the caller is and passes that identity on. The core decides on every call, and there are no grants by default.
- A new adapter, other than the Hermes adapter, starts with memory input and output only. Permanent deletion and maintenance stay off until the owner turns them on for that adapter.
- The Hermes adapter supports everything the current plugin does through Hermes, working on first install with no owner action, including note add, replace and remove ([CASTELLAN-INTERFACES](CASTELLAN-INTERFACES.md)). Note removal keeps its own permission in the core. For Hermes it is on from the start, and the owner can turn it off. Deleting conversation history was never offered through Hermes and stays off for the adapter.
- Removing a saved note needs its own permission, separate from adding and replacing.
- The owner's choices for each adapter are saved and apply again after a restart. *Undecided:* where they are saved.
- *Proposed:* replacing a note is on by default, although it overwrites the old text and keeps no copy.
- *Proposed:* the starting set also includes opening and closing the handle, `flush` and session end, because an adapter needs them and none deletes memory.
- Grants do not stop hostile code in the same Python process. That would need a separate service, which is left until after the beta.

### Release files (decided)

- Every approved version tag, not only major versions, attaches the core wheel, core source package, Hermes adapter and checksums to the GitHub Release.
- The files published to PyPI are the same files that were tested and attached. Nothing is rebuilt.
- Each file is traceable to its commit, version and SHA-256. A missing, mismatched, expired or failed check blocks publication.
- No workflow creates a tag. Publishing needs Ray's separate authorization.
- PyPI Trusted Publishing is preferred, so no long-lived PyPI token is stored. The upload is rehearsed on TestPyPI first.
- If `castellan-mem` lists the adapter as an optional dependency, the adapter is published on PyPI too, because PyPI rejects dependencies that point to direct URLs.
- A PyPI version cannot be uploaded twice. Any fix after 2.0.0 is uploaded ships as 2.0.1 or later.
- The README and package description say that 2.0.0 is a beta, because pip treats it as a normal release.

## Examples

- Allowed: on a machine without Hermes, install the core wheel, run the database command on an empty disposable database, open Castellan, save and find a note, restart, and find it again.
- Allowed: a caller with the add permission adds a note.
- Prohibited: that caller removes a note without the removal permission. The Hermes adapter is granted that permission when it is set up.
- Prohibited: an adapter runs a migration, or an install step edits a Hermes profile during a core-only install.

## Failure behavior

- A missing, corrupt or incompatible package, extension or migration fails with a clear message and leaves the database unchanged.
- A refused operation changes nothing and is reported as refused.
- A failed rehearsal is never reported as a release.

## Evidence

- The core is tested from the installed wheel and from a wheel built from the source package, outside a checkout, on the supported Python versions.
- Someone other than the author reproduces the clean install and restart.
- Feeds BETA-03 and BETA-08.
