# Spec fragments

One file per ticket-sized contract: `<SPEC-ID>.md`, authored with just
enough context and linked both ways to its issue(s). Readers start at the
generated [specification index](../INDEX.md), never by clicking through
issues. See [ADR-005](../../decisions/ADR-005-spec-fragments-generated-views.md)
and GOVERNANCE.md "Spec fragments and generated views".

Copy `TEMPLATE.md` to start a fragment. Validate and regenerate with:

```bash
python scripts/spec_index.py --check          # human report
python scripts/spec_index.py --check --json   # machine-readable anomalies
python scripts/spec_index.py                  # regenerate ../INDEX.md
```

Generated views are never hand-edited. Monolith specs are carved into
fragments incrementally when a ticket touches them; the carved section is
replaced by a pointer, never kept as a second copy.
