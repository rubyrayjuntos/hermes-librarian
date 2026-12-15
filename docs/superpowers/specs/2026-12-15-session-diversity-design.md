# Session-diverse candidates (2026-12-15)

Status: built, flag off, **not measured on the eval database**. No default changes. Ray rules on defaults.
Code: `src/hermes_memory/diversify.py`, the `session_diversity*` settings in `config.py`, one block in
`provider._aprefetch`. Free check: `docs/evals/longmemeval/500_run/scripts/lme_session_diversity.py`.

## Why

Multi-session (0.549) and temporal-reasoning (0.541) are the weakest types in the Sprint 3 baseline
([`2026-12-08-sprint3-baseline-gpt4o.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json)).
On recall-first main, the questions of those types without every gold session in the spans had every gold
turn in the spans *or pointers* for only 8 of 50 (multi-session) and 9 of 51 (temporal)
([`2026-12-14-sprint9-packer-flower-exit.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json),
`phases.base.subsets`). Spans and pointers are drawn from the top `vector_k` candidates, so for most of these
questions the gold turns were never candidates. Packing levers (pointer_promote, neighbours, match window)
cannot place a turn retrieval never offered.

These question types need evidence from several sessions, and a plain top-12 by cosine can be several turns
of the single most similar session. That is a hypothesis about the eval data, not a measurement:
`score` below reports `mean_distinct_sessions` for plain top-12, which tests it directly.

## What the flag does

`session_diversity: true` (default false): prefetch asks vector search once for `session_diversity_pool`
(48) hits and keeps the `vector_k` (12) it would keep anyway, except that one conversation session may hold
at most `session_diversity_per_session` (2) of them. Selection is in rank order; if fewer than `vector_k`
pass the cap, the skipped hits refill the free slots in rank order. Candidates with no session (doc chunks,
memory entries) are never capped. Everything after that (secret filter, score order, seed budget, #168
packer, 1080 cap) is unchanged.

- Off: the query asks for `vector_k` and the block is byte-identical (tested).
- Hybrid mode: inert. `memory_search`: unchanged.
- With `adaptive_k` on, the adaptive tail is cut from the diversified list. That combination is not measured.

Properties (hypothesis, `tests/property/test_session_diversity.py`): the order is a permutation; the head is
exactly `min(vector_k, pool)` long; head and tail keep rank order; rank 1 is always kept; `per_session < 1`
or `>= vector_k` is the identity; no session passes the cap when enough candidates exist; the head never has
fewer distinct sessions than plain top-k.

## Risk

A single-session question whose gold turn is the third-best turn of its session can lose it from the
candidates. `score` reports losses per type (`vs_plain_k12_by_type`, `all_gold_turns_lost_ids`), and
per_session 1, 2 and 3 are all replayed so the trade-off is visible before anything is judged.

## How to measure (Ray's machine, reused *_eval database, no model calls)

```bash
cd docs/evals/longmemeval/500_run/scripts
python3 lme_session_diversity.py probe            # one DB pass, top 100 per question, ids and numbers only
python3 lme_session_diversity.py score --out ../artifacts/committed/2026-12-15-session-diversity-candidates.json
python3 lme_session_diversity.py run --phase base
python3 lme_session_diversity.py run --phase diverse_p2   # and/or diverse_p1, diverse_p3
python3 lme_session_diversity.py summarize --out ../artifacts/committed/2026-12-15-session-diversity-exit.json
```

`score` replays the library's own `session_diverse_order` and the prefetch seed budget over the probe file in
seconds, so pool and per_session can be swept without the database. It also reports
`policies_no_seed_budget`: the prefetch's `_budget_seeds` prices every seed at its first 400 characters
against the same 1080 cap before packing, which by arithmetic admits only about 10 of the 12 when the turns are 400 characters or longer.
How much that pre-filter costs is measured by the same file.

## Decision rule (fixed before the run)

A per_session value is a candidate for a judged run only if, on the same 500 questions:

1. `score`: `all_gold_turns_gained` > `all_gold_turns_lost` overall, and no question type loses more than it gains.
2. `summarize`: every-gold-turn-in-spans does not fall for any type versus `base`; `over_cap` 0;
   foreign-owner turns 0; prefetch p95 within 1.5x of `base`.
3. Judged run on only the questions whose injected bytes change, cheap judge, no question-type drop
   (decision 30). The default flips only on Ray's ruling.
