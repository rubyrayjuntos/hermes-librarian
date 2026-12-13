# Adaptive k — design

**Status:** draft v0.1, 2026-12-13. Phase 1 (spec and decisions only; not built). Sprint 7, ROADMAP item 8. Open decisions A1–A3 in §7 need Ray before the build starts.

**Builds on:** [competitor comparison](2026-12-03-competitor-memory-comparison.md) §4.4 (adaptive depth: raise k until the similarity gap falls or new sessions stop appearing; stop at the token cap; tiered pointers hold the tail); [retrieval widening](2026-12-03-retrieval-widening-ablation-design.md) §3.3 (the fixed arms and the per-arm report fields); the Sprint 3 sweeps ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)); the #168 packer (the one budget mechanism).

## 1. Problem

The served path asks for a fixed `vector_k` = 12 (`config.py` default) and then drops every hit under `min_similarity` = 0.58 before packing. Sprint 3 already showed that raising k alone changes almost nothing: `vector_k_48` has the same retrieval completeness as the baseline (gold_session_coverage 0.706, mean_turn_recall 0.6992 in both, `arms[].retrieval_completeness`, [`2026-12-08-sprint3-sweeps-mini-baseline.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)).

A read-only probe on the V25 eval database (main dcf44df, 500 questions, default flags) shows why, and where the missing evidence actually is. Source: [`2026-12-13-sprint7-adaptive-k-probe.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-k-probe.json).

| Probe | k=12 | k=24 | k=48 | Field |
|---|---|---|---|---|
| Questions with all gold sessions among the vector candidates | 452 | 476 | 490 | `depth_probe.questions_with_all_gold_sessions_among_vector_candidates` |
| Gold-session coverage, full spans only (the earlier exit metric) | 0.706 | 0.706 | 0.706 | `depth_probe.k*.coverage_spans` |
| Gold-session coverage, full spans or tiered pointers | 0.77 | 0.77 | 0.77 | `depth_probe.k*.coverage_spans_or_pointers` |
| Questions where the higher k adds a gold session missing at k=12 | — | 0 | 0 | `depth_probe.questions_where_higher_k_adds_a_gold_session_missing_at_k12` |
| Mean pointers per question | 2.92 | 2.918 | 2.918 | `depth_probe.k*.mean_pointers` |

- Candidates ranked 13–24 are at or above 0.58 in 0.217 of cases, and ranks 25–48 in 0.0458 (`depth_probe.candidate_similarity_by_rank_k48`). The floor removes most of what a larger k fetches.
- At k=12, 115 questions miss at least one gold session in spans or pointers, 156 missing gold sessions in all. Of those, 120 have their best candidate (within the top 96) below 0.58, 32 have a candidate at or above 0.58 that was not injected, and 4 are not among the top 96. The median best similarity of a missing gold session is 0.5621 (`floor_probe.missing_gold_sessions_at_k12`).
- k=48 with `min_similarity` 0.0 reaches coverage 0.762 (spans) and 0.858 (spans or pointers), against 0.706 and 0.77 at k=12; k=96 with the floor off gives the same 0.762 / 0.858 (`floor_probe`). This arm is a diagnostic, not a proposal: it admits everything down to similarity 0.

So a stop rule that only chooses how far to raise k, with today's floor and today's packing, is expected to be inert, like the fixed k=48 arm. The lever that moves coverage is which lower-similarity candidates are admitted, and the cheap place to put them is the tiered pointer tier, which costs about one line per hit and is fetchable by id with `memory_get`.

## 2. Principles

1. **Measurement first.** Sprint 7 is "core as a measurement" (ROADMAP item 8). Defaults do not change: `vector_k` stays 12, the cap stays 1080, `min_similarity` stays 0.58.
2. **Flags default off.** New behavior sits behind `adaptive_k: false`. With it off, prefetch is byte-identical to main.
3. **One budget mechanism.** Admitted tail hits go through the existing tiered packer (#168, `format_span_injection` with `count_tokens`). No new cap; pointer tokens stay carved out of the cap.
4. **Bounded.** The rule reads one candidate list of at most `adaptive_k_max` hits (one vector query), so it cannot loop.
5. **No model at query time.** The rule is arithmetic on similarities, sessions and ranks.
6. **Decision 30 for any default.** A flag joins the defaults only with `injected_but_wrong_gold_alternates` = 0 where it applies and a judged run with no question-type drop against flag off.

## 3. Design

### 3.1 Flag and settings

| Setting | Default | Meaning |
|---|---|---|
| `adaptive_k` | `false` | Turn the adaptive candidate depth on. |
| `adaptive_k_max` | `48` | Size of the single candidate query when `adaptive_k` is on. |
| `adaptive_k_rule` | `gap` | Stop rule: `gap` (similarity gap) or `sessions` (no new session in the last batch). |
| `adaptive_tail` | `pointers` | Where admitted hits below the floor go: `pointers` (pointer tier only) — see decision A1. |

### 3.2 Candidate depth and stop rule

When `adaptive_k` is on, prefetch runs one owner-scoped vector query with k = `adaptive_k_max` instead of `vector_k`. The hits at ranks 1..`vector_k` are handled exactly as today (floor, secret filter, fusion, packing). The stop rule then picks a depth d between `vector_k` and `adaptive_k_max`:

- `gap`: walk down from rank `vector_k`; stop at the first rank whose similarity drop from the previous rank is larger than the median drop among ranks 2..`vector_k` of the same question (a relative gap, no tuned constant), or at `adaptive_k_max`.
- `sessions`: in batches of `vector_k`, stop after the first batch that adds no session not already seen.

Hits at ranks `vector_k`+1..d that pass the floor are treated as today. Hits in that range below the floor are the **tail** (§3.3). The rule and the chosen depth are recorded as numbers only (`provider.last_adaptive` = depth, rule name, tail count), never query text.

### 3.3 The tail (decision A1)

- `pointers`: tail hits skip the floor but not the secret filter, never become full spans, and are offered to the pointer tier after the seeds that pass the floor, in similarity order, within the existing `pointer_cap` (15) and `pointer_token_budget` (300, carved from the cap). Full-span selection is unchanged, so the spans of a question stay as they are today and only pointers can be added.
- `spans`: tail hits are treated like ordinary seeds and may become full spans (decision A1 option).
- `none`: the stop rule only shortens or lengthens the above-floor list (expected inert).

### 3.4 Interaction with other flags

`lexical_arm`, `recency_rrf`, `question_routing` and `hybrid_excerpts` keep their own behavior. Adaptive depth applies to the vector candidate list only; in `retrieval_mode: hybrid` it does nothing. `quantity_aggregate` stays off.

## 4. Scope

In: the flag, the two stop rules, the pointer tail, traces with numbers only, the free exit runner, committed aggregate JSON.

Out: any default change; raising the cap; changing `min_similarity`; same-session quantity packing (ROADMAP item 8 notes it waits on item 5; not needed for the measurement); router widening (item 11); the 10k-turn corpus (the 10k cell is `not run` until it exists).

## 5. Data and migration

No new tables or columns. No migration expected; if one is needed it is V28. Provider initialize applies pending V26–V27 on the eval database; it is restored to exact V25 afterwards and verified (23 migrations, 241,342 conversations, 1,395 claims, 6 HNSW indexes).

## 6. Test plan (first, failing on main)

- `adaptive_k` defaults false; config and schema accept it; defaults of `vector_k`, `min_similarity` and the cap unchanged.
- Flag off: prefetch bytes equal today's for every question.
- Flag on: exactly one vector query, with k = `adaptive_k_max`.
- Stop rules: `gap` and `sessions` on fixed similarity fixtures, including "never past `adaptive_k_max`" and "never below `vector_k`".
- Tail in `pointers` mode: tail hits appear only as `<pointer>`, never as `<span>`; full-span ids equal flag off; secret-matching tail hits are dropped; the pointer tier respects `pointer_cap` and its budget.
- Owner isolation: tail hits come only from the caller's owner.
- Every block fits the cap by `count_tokens`.
- Trace holds numbers and the rule name only.

## 7. Open decisions

- **A1, what the tail may become.** Options: (a) pointers only; (b) ordinary seeds that may become full spans; (c) no tail, stop rule only. Recommendation: (a). It cannot displace today's full spans, costs about one line per hit, and the probe shows pointers already carry gold sessions (coverage 0.77 with pointers against 0.706 spans only, `depth_probe.k12`).
- **A2, which stop rule is the primary arm.** Options: (a) `gap`; (b) `sessions`; (c) both, reported side by side, no primary. Recommendation: (c) for the free exit, since both are cheap and the roadmap names both; pick a primary only if a judged run is approved.
- **A3, judged accuracy.** Options: (a) free exit only, accuracy `not run`; (b) judge the changed questions of the best free arm. Recommendation: (a) now; propose (b) with its exact changed count and cost after the free exit.

## 8. Free exit plan (500 eval DB)

Runner `lme_adaptive_exit.py`, phases: `off` (must match main byte for byte), `adaptive_gap`, `adaptive_sessions`, `adaptive_gap_spans` (only if A1 chooses it), plus fixed references `k48` and the diagnostic `k48_floor_off`. Report per phase and per question type: gold-session coverage for spans and for spans or pointers, mean turn recall, turn recall up/down against off, changed injections, mean tokens, pointers per question, depth chosen (histogram), `over_cap` 0, foreign-owner turns 0, prefetch p50/p95. Judged accuracy is `not run` unless Ray approves §9. Committed aggregate JSON only, no dataset text.

The 10k-turn latency cell (graph-layer budget p95 ≤ 300 ms, [graph-layer spec](2026-11-14-graph-layer-design.md) §6) is `not run` until that corpus exists; prefetch p95 on the 500 is reported instead.

## 9. Paid estimate (only on Ray's yes)

Per answered-and-judged question about $0.0044, from $0.154632 for 35 questions (`spend_usd`, [`2026-12-13-sprint5-lexical-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)). Upper bound for one arm against off: 2 × 500 × $0.0044 ≈ $4.40; the free exit gives the exact changed count.

## Changelog

| Version | Created | Updated | Author | Change |
|---|---|---|---|---|
| 0.1 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | Sprint 7 scope: probe evidence that raising k alone is inert and the floor drops most missing gold sessions; adaptive depth behind `adaptive_k` with a pointer tail; test plan, free exit, paid estimate, open decisions A1–A3. |
