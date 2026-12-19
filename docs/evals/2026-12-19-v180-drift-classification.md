# v1.8.0 drift classification (D1, #312/#319/#321)

Date: 2026-12-19. Baseline: v1.8.0 (`2ab4b34`, frozen benchmark
baseline per #310). Compared against main `b669100` (PR #311 merge):
124 commits past the tag; 16 `src/`+`sql/` files changed,
+2438/−104.

## Artifact re-verification (#321)

Committed LongMemEval-S artifacts reproduce offline, no DB/API key:

```
cd docs/evals/longmemeval/500_run/scripts
python3 lme_publish_results.py check ../artifacts/committed/results/2026-12-15-gap-ladder-span_w400_f8_uncut.json
# ok: 403/500 recomputed from rows
python3 lme_publish_results.py check ../artifacts/committed/results/2026-12-08-sprint3-baseline.json --against ../artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json --arm baseline
# ok: 331/500 recomputed from rows
```

## Retrieval defaults unchanged

At head: `tiered_injection=True`, `full_span_cap=8`,
`span_chars=400`, `retrieval_mode="vector"`,
`extract_mode="rules_only"`. Config diff since the tag adds only
`decision_log: bool = False`. Guard test:
`test_defaults_are_eight_spans_of_400`.

## Classification of changed files

### Off-by-default

- `src/hermes_librarian/decision_log.py`, migrations V28–V30,
  provider decision-log hooks: `decision_log` defaults False,
  async fail-open. Tests:
  `test_decision_log_is_off_by_default`,
  `test_prefetch_output_is_identical_with_log_off_on_or_broken`.
  The breaker was never benchmarked; soak remains Production
  scope (OC-PROD-3).

### Behavior-preserving

- `src/castellan/*`: open/close lifecycle only, unwired into the
  provider path; claims no operation conformance.
- `src/hermes_librarian/metrics.py`: pure stewardship metrics, no
  hot-path caller.
- `provider_helpers.src_ref()` helper, `yaml_text.py` quoted-key
  regex, store remove-count return, queue/outbox logging.

### Drift — maintainer dispositioned 2026-12-19 (#319)

1. **Correct semantics changed.** Multi-match
   `replace_memory_entries` now refuses (`rejected`) instead of
   rewriting every match; `present` instead of a possible crash.
   Deliberate custody fix, test-covered, observable on the write
   path. **Approved/accepted by maintainer.**
2. **Tool outputs gained fields** (`src`/`m`/`latency_ms`/
   `n_targets`). Injection bytes proven identical, so benchmark
   numbers are untouched, but memory tool responses are not
   byte-identical to v1.8.0. **Approved/accepted by maintainer.**
   D4 parity is therefore injection-byte parity plus these
   accepted tool-field additions, not full tool-response byte
   identity.
3. **Version still 1.8.0 on main.** Known; resolved by the D1
   version release-prep across all version sites (#320).

## Verdict

No drift on the benchmarked retrieval/injection path. Two
intentional adjacent changes accepted and recorded above. D1
criteria (#326) verdict is the maintainer's at the candidate SHA.
