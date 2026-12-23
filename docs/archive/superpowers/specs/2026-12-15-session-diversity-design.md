# Session-diverse candidates (2026-12-15): measured, rejected

Status: **rejected on the eval data; nothing shipped.** The free candidate-recall tool stays:
`docs/evals/longmemeval/500_run/scripts/lme_session_diversity.py` (`probe` once on the eval database,
then `score` offline in seconds).

## Hypothesis

Multi-session (0.549) and temporal-reasoning (0.541) are the weakest types in the Sprint 3 baseline
([`2026-12-08-sprint3-baseline-gpt4o.json`](../../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)).
On recall-first main, the questions of those types without every gold session in the spans had every gold
turn in the spans or pointers for only 8 of 50 (multi-session) and 9 of 51 (temporal)
([`2026-12-14-sprint9-packer-flower-exit.json`](../../../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json),
`phases.base.subsets`). The guess: plain top-12 is often several turns of one off-topic session, so capping
any one session at N of the 12 would bring in the missing sessions.

## Result (Ray's local run, 2026-12-14 CT; file `2026-12-15-session-diversity-candidates.json`, `policies` and `policies_no_seed_budget`)

Candidate level, 500 questions, against plain top-12 (mean gold-turn recall 0.847, 361 questions with every gold turn):

| policy | every gold session: gained / lost | questions losing gold turns | mean turn recall |
|---|---|---|---|
| at most 2 per session | 21 / 1 | 107 | 0.671 |
| at most 3 per session | 11 / 0 | 58 (81 down) | 0.757 |

The cap evicts the gold session's own other evidence turns: the top-12 is usually the *right* session
holding several gold turns, not an off-topic one. Rule 1 below fails at every cap, so the flag was removed
before merge rather than shipped dark.

Other findings from the same file:

- The prefetch seed budget (`_budget_seeds`, 400-character estimates) is **not** the gap at k=12: plain
  top-12 holds 0.850 of gold turns without it against 0.847 with it (362 vs 361 questions; 11.87 vs 11.68
  candidates).
- Depth helps only without the seed budget: top-24 has every gold turn for 409 questions (turn recall
  0.917), top-48 for 443 (0.955). With the budget on, top-48 yields only 13.06 candidates and 0.860, so the
  seed budget is what caps depth.
- Recall-first main puts 0.735 of gold turns in the spans; candidates hold 0.847. That loss happens after
  the seed budget, in packing and rendering. It is the next place to look.

## Decision rule (fixed before the run)

1. `score`: every-gold-turn gained > lost overall, and no question type loses more than it gains.
2. Injected block: every-gold-turn-in-spans not down for any type; over_cap 0; foreign-owner turns 0;
   prefetch p95 within 1.5x of base.
3. Judged run on the changed questions, no question-type drop (decision 30).

Rule 1 failed for per_session 2 and 3; rules 2 and 3 were not run.
