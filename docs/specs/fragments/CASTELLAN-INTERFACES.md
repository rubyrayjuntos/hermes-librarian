---
spec_id: CASTELLAN-INTERFACES
title: Hermes adapter and the single installer
status: proposed
vision_outcome: V1
primary_kpi: K3 · Knowledge continuity
roadmap_objective: Core and local service
issues: [353, 383, 387]
release_rows: [BETA-04, BETA-05]
supersedes: []
superseded_by:
---

# CASTELLAN-INTERFACES — Hermes adapter and the single installer

**Decided** means Ray decided it on or before 2026-12-23. **Proposed** still needs his answer. Access rules are in [CASTELLAN-PACKAGE](CASTELLAN-PACKAGE.md); session end is in [HM-00B](HM-00B.md).

## Contract

### Hermes adapter (decided)

- It is a separate package of new code outside `src/castellan`. Building it changes neither the core nor the current `hermes_librarian` plugin. *Undecided:* its folder and package path.
- It uses only the public API. It opens no database connection and contains no database driver, SQL, ranking or rendering code. It returns the evidence the core rendered.
- Profile, owner and session come from trusted Hermes context, never from message text.
- Every `MemoryProvider` hook, both memory tools and every configured mode has a mapping or a stated reason to skip it. That includes session switches while Hermes is running (`/new`, `/resume`, `/branch`, compression), which arrive through `on_session_switch`.
- The per-turn memory tool quota keeps its current limit and reset.
- One conversation turn is captured once.
- Session end and closing the core are different operations.
- While note removal is off, a note removed in Hermes stays in Castellan. The adapter reports the refusal and never says the note was removed.

### What choosing Hermes installs (decided)

For each Hermes profile the user selects:

1. The plugin folder, under that profile's `plugins/`.
2. The core and adapter packages, in the Python environment Hermes runs in.
3. `memory.provider` in that profile's config. The previous value is saved and restored on removal.
4. The connection settings, in that profile's `.env`. Secret values are never printed.

Other profiles stay byte-identical. The adapter owns these steps and the core sets up the database. During development a small script runs the same steps against a test profile and a throwaway database. It refuses a live profile or database, is never documented for users, and is deleted once the installer runs the steps itself.

### Installer (decided)

- There is one installer. Its first question is which interface the user wants, and it lists only interfaces that work. Each choice has a non-interactive form.
- Every choice first installs the core and sets up the database through the core's command.
- **Python** is the core-only choice. It sets up an identity and starting permissions like any other interface, and changes no host application.
- **Hermes** runs the adapter's own steps, not a second copy of them.
- MCP and other interfaces are offered once they are built. None is part of the beta.
- The owner can turn on permanent deletion or maintenance for one interface. Both are off unless chosen.
- Adding an interface later reuses the installed core and database.
- *Undecided:* the exact command names, flags, aliases, error codes and order in which settings win.

### Documentation

- The README, API and command reference, install, upgrade, rollback and removal guides change in the same pull request as the behavior they describe.
- Every published command is run against the finished candidate. Until the release exists, documents say that publication is pending.

## Examples

- Allowed: a user installs core-only, adds Hermes later, and keeps every memory, owner and setting.
- Allowed: the owner turns on note removal for Hermes; a note removed in Hermes is then removed in Castellan.
- Prohibited: a failed or repeated install leaves two registrations, duplicate rows or an edited unrelated profile.

## Failure behavior

- An ambiguous choice, no terminal, an unavailable or incompatible package, or an interrupted step stops with a clear error and no secret in the output.
- An incompatible existing core is never replaced silently.
- A failed install can be repeated or rolled back without losing data.

### Known core gaps

Found by reading v1.9.0. An adapter cannot fix them, and must not work around them. Ray decides whether each is fixed in the core or accepted.

- **Fact extraction does not run.** Recording a turn queues extraction jobs, but no public API starts the worker that processes them.
- **Follow-up questions lose context.** The current plugin adds recent topics and turns to the recall query; public `prefetch` always passes them empty.
- **Non-default settings are not public.** Recall, ingest and stewardship settings use private types, so an adapter gets the defaults.

## Evidence

- An end-to-end test in an isolated Hermes with a throwaway database and a scripted local model: install, talk, restart, recall, use both tools, switch sessions, remove the adapter, and confirm the previous provider is back.
- A person watches the installed commands run (level 6 in [DEFINITION_OF_DONE.md](../../../DEFINITION_OF_DONE.md)).
- Someone other than the author accepts the installed adapter using the actual packages.
- Feeds BETA-04 and BETA-05.
