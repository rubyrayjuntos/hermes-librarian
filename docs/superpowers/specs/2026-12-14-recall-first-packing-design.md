# Recall-first packing (2026-12-14)

Status: implemented on `feat/recall-first-packing`. Default behavior change, no flag.

## Why

The Sprint 8 failure analysis (`2026-12-14-sprint8-failure-analysis.json`) found that 12 of the 13 empty blocks
had no top-12 hit at or above `min_similarity` 0.58, and 33 wrong answers had a gold session in the top 12
that the floor deleted. The free floor ladder (`2026-12-14-sprint8-floor-ladder-exit.json`) showed every k from 12
to 48 identical at floors of 0.45 or lower: the 1080-token cap binds, not k. Ray (2026-12-14): stop
using `min_similarity` as a hard reject; retrieve the top-k, pack by score into the budget.

## Change

- `_aprefetch`, vector mode (and the served side of shadow mode): every owner-scoped top-k hit stays a
  candidate. Secret filtering is unchanged. Candidates are ordered by score and the existing packers
  (`_budget_seeds`, then the #168 real-token `format_span_injection`) decide what fits the 1080 cap. No new
  budget mechanism.
- `memory_search`: same; the k hits are returned by score, secret-filtered, owner-scoped.
- `retrieval_mode: hybrid`: unchanged. Its seeds keep the `min_similarity` floor until hybrid is unparked (pinned by `test_hybrid_mode_keeps_the_floor_on_its_seeds`). Pure score packing has no near-zero floor.
- `adaptive_k` (default off): unchanged and compatible. Ranks past `vector_k` are still a pointer-only tail
  packed after every top-k candidate.
- No new config option. `min_similarity` keeps its 0.58 default; it now applies to hybrid seeds only.

## Variants and decision rule (fixed before the run)

| Variant | What |
|---|---|
| old_main | current main: hits under 0.58 deleted |
| a_score | no floor, top-k packed by score |
| b_tier | 0.58 tier: a below-floor hit gets a full span only when it displaces no above-floor span, else a pointer |
| c_floor45 | reference: hard floor at 0.45 |

Candidates must have over_cap 0, foreign-owner turns 0, prefetch p95 at most 300 ms, and no question
whose span turn recall is lower than old_main. Best: most questions with every gold session in the
spans; ties go to a_score, then b_tier, then c_floor45 (deletes nothing, then fewest mechanisms).

## Result (free, 500 questions)

Source: `docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-recall-first-packing-exit.json`.

| Variant | All gold in spans | With pointers | Mean turn recall | Up / down vs old_main | Empty | Over cap | p95 s |
|---|---|---|---|---|---|---|---|
| old_main | 353 (0.706) | 385 (0.77) | 0.6992 | n/a | 16 | 0 | 0.0932 |
| a_score | 381 (0.762) | 429 (0.858) | 0.7354 | 28 / 0 | 0 | 0 | 0.1326 |
| b_tier | 370 (0.74) | 418 (0.836) | 0.7183 | 15 / 0 | 0 | 0 | 0.1201 |
| c_floor45 | 381 (0.762) | 429 (0.858) | 0.7354 | 28 / 0 | 0 | 0 | 0.1244 |

Selected: **a_score**. It ties c_floor45 on coverage and wins the pre-fixed tie-break because it
deletes no candidate. Its blocks are byte-identical on 500/500 to the morning ladder's k12_f00 trace.
Every-gold-in-spans against old_main: 29 gained, 1 lost (net +28); turn recall 28 up, 0 down. The one loss, gpt4_7a0daae1 (temporal-reasoning), is the bin rule: two newly kept below-floor user turns pack in the grounded bin ahead of the unconfirmed assistant turn that held the second gold session, so that turn moves from a full span to a pointer (all gold still in spans or pointers; its turn recall is 0.5 before and after).
Of the 169 baseline wrong answers, 78 now have every gold session in the spans (62 before) and 113 in
spans or pointers (84 before). Answer accuracy is not measured (a judged run is optional and later).
