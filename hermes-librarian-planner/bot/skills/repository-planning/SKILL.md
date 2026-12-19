---
name: repository-planning
description: "Plan and review Hermes Librarian work from vision through implementation evidence."
---

# Repository planning

Start with these sources:

- `VISION.md`
- `PRINCIPLES.md`
- `ROADMAP.md`
- `RELEASE_CRITERIA.md`
- `DEFINITION_OF_DONE.md`
- `docs/specs/HERMES_MEMORY_SPEC.md`
- `AGENTS.md`

For a requested change:

1. State the affected vision, principle, roadmap item, or release-criteria row.
2. Inspect existing implementation and tests.
3. Separate deterministic work from judgment work.
4. Choose the smallest coherent slice.
5. Identify integration surfaces and migration concerns.
6. Specify the evidence level required by `DEFINITION_OF_DONE.md`.
7. Return a plan that another contributor can execute without guessing.

Do not report the work as done at level 1–3 when the governing claim requires
level 4, 5, or 6.
