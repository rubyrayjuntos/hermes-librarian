# Adaptive k — design

**Status:** v0.4, 2026-12-13. Merged in #174 (main ddd2363); v1.6.0 prepared on `release/v1.6.0-prep`. Built behind `adaptive_k` (default off); free exit in §8; judged runs of the sessions arm (§8.1, Ray's go 9:00 PM CT) and the gap arm (§8.2, Ray's go 9:55 PM CT). No default changes. Sprint 7, ROADMAP item 8. Decisions A1–A3 resolved by Ray (§7).

**Builds on:** [competitor comparison](../../archive/superpowers/specs/2026-12-03-competitor-memory-comparison.md) §4.4 (adaptive depth: raise k until the similarity gap falls or new sessions stop appearing; stop at the token cap; tiered pointers hold the tail); [retrieval widening](2026-12-03-retrieval-widening-ablation-design.md) §3.3 (the fixed arms and the per-arm report fields); the Sprint 3 sweeps ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)); the #168 packer (the one budget mechanism).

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

### 3.2 Candidate depth and stop rule

When `adaptive_k` is on, prefetch runs one owner-scoped vector query with k = `adaptive_k_max` instead of `vector_k`. The hits at ranks 1..`vector_k` are handled exactly as today (floor, secret filter, fusion, packing). The stop rule then picks a depth d between `vector_k` and `adaptive_k_max`:

- `gap`: walk down from rank `vector_k`; stop at the first rank whose similarity drop from the previous rank is larger than the median drop among ranks 2..`vector_k` of the same question (a relative gap, no tuned constant), or at `adaptive_k_max`.
- `sessions`: in batches of `vector_k`, stop after the first batch that adds no session not already seen.

Every hit at ranks `vector_k`+1..d is the **tail** (§3.3), above or below the floor (v0.2; v0.1 made above-floor hits there ordinary seeds, which let them displace flag-off spans, see §3.3). The rule and the chosen depth are recorded as numbers only (`provider.last_adaptive` = depth, rule name, tail count), never query text.

### 3.3 The tail (decision A1: pointers only)

Ray chose A1 (a): the tail becomes one-line pointers only. There is no `adaptive_tail` setting; the `spans` and `none` options were rejected.

- Tail hits keep the secret filter (`SECRET_RE`), skip the floor, never become full spans or neighbors, never enter `_budget_seeds`, neighbor fetch or span overlays, and are not counted in `<more>`.
- In the #168 packer they are offered to the pointer tier last: after every full span, ordinary pointer and neighbor of the same block, from what is left of `pointer_token_budget` (300) and the packing budget, within `pointer_cap` (15), in rank order.
- `format_span_injection` fits the block without the tail first, exactly as with the flag off, then adds as many tail pointers as still fit under the same packing budget and the real `count_tokens` cap. When none fits, the tail-free block stands. So the spans of a block are the flag-off spans.
- Why v0.2 changed this: the first free run of v0.1 (above-floor hits past `vector_k` as seeds, tail pointers packed before neighbors) changed the full-span ids of 120 (gap) and 146 (sessions) questions, mostly neighbors pushed out by tail pointers. That broke "only pointers can be added". With v0.2 the span-id sets match flag off on 500/500 in both arms (§8).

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

Resolved by Ray on 2026-12-13: A1 (a) pointers only; A2 (c) both rules side by side, no primary; A3 (a) free exit only, judged accuracy `not run`.

- **A1, what the tail may become.** Options: (a) pointers only; (b) ordinary seeds that may become full spans; (c) no tail, stop rule only. Recommendation: (a). It cannot displace today's full spans, costs about one line per hit, and the probe shows pointers already carry gold sessions (coverage 0.77 with pointers against 0.706 spans only, `depth_probe.k12`).
- **A2, which stop rule is the primary arm.** Options: (a) `gap`; (b) `sessions`; (c) both, reported side by side, no primary. Recommendation: (c) for the free exit, since both are cheap and the roadmap names both; pick a primary only if a judged run is approved.
- **A3, judged accuracy.** Options: (a) free exit only, accuracy `not run`; (b) judge the changed questions of the best free arm. Recommendation: (a) now; propose (b) with its exact changed count and cost after the free exit.

## 8. Free exit (500 eval DB), results

Runner [`lme_adaptive_exit.py`](../../evals/longmemeval/500_run/scripts/lme_adaptive_exit.py), phases `off`, `adaptive_gap`, `adaptive_sessions` and the diagnostic `k48_floor_off` (vector_k 48, min_similarity 0, adaptive off; never a candidate). `adaptive_gap_spans` was dropped with A1; the fixed `k48` reference is the Sprint 3 arm and the probe (§1). Source for every number: [`2026-12-13-sprint7-adaptive-k-exit.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-k-exit.json), `phases.<phase>`.

| Field | off | adaptive_gap | adaptive_sessions | k48_floor_off (diagnostic) |
|---|---|---|---|---|
| Gold-session coverage, spans (`completeness.gold_session_coverage_spans`) | 0.706 | 0.706 | 0.706 | 0.762 |
| Gold-session coverage, spans or pointers (`completeness.gold_session_coverage_spans_or_pointers`) | 0.77 | 0.786 | 0.8 | 0.858 |
| Mean turn recall, spans (`completeness.mean_turn_recall_spans`) | 0.6992 | 0.6992 | 0.6992 | 0.7354 |
| Mean turn recall, spans or pointers (`completeness.mean_turn_recall_spans_or_pointers`) | 0.7512 | 0.7512 | 0.755 | 0.7997 |
| Mean injected tokens (`completeness.mean_injected_tokens`) | 883.6 | 910.3 | 928.0 | 967.2 |
| Mean pointers per question (`completeness.mean_pointers`) | 2.92 | 3.37 | 3.686 | 4.426 |
| Over cap (`over_cap`) | 0 | 0 | 0 | 0 |
| Foreign-owner turns (`foreign_owner_turns`) | 0 | 0 | 0 | 0 |
| Prefetch p95, s (`prefetch_latency_s.p95`) | 0.1188 | 0.1714 | 0.2515 | 0.2039 |
| Changed injections vs off (`changed_injection`) | — | 119 | 154 | 463 |
| Changed span-id sets vs off (`changed_full_span_id_sets`) | — | 0 | 0 | 202 |
| Turn recall (spans or pointers) up / down vs off | — | 0 / 0 | 3 / 0 | 37 / 0 |

- Flag off is byte-identical to the Sprint 6 flag-off trace on 500/500 (`phases.off.main_trace_identical`; that code, 75870d0, differs from main dcf44df in `src/hermes_librarian` only in the version string). Against the older v25 reference trace it is 495/500 (`reference_identical`), the same 5 blocks the #168 fit repacks, as in Sprint 6.
- One question per adaptive arm lists the same span ids in another order (`changed_full_span_id_order` 1): two duplicate turns with identical embeddings tie exactly, and the k=48 ANN query returns the tie in the other order.
- Depth chosen (`adaptive_depth_histogram`): gap stops at 12 on 130 questions and reaches 48 on 140; sessions reaches 48 on 463.
- p95 for the adaptive phases was measured while a local integration run shared the machine for part of the time; off was rerun alone. Treat the latency differences as indicative.
- Judged accuracy: `not run` (A3). The 10k-turn latency cell: `not run` (the corpus does not exist).

### 8.1 Judged run, sessions arm (Ray's go, 2026-12-13 9:00 PM CT)

Same harness as Sprint 5 (`lme_generate_tiered.py --arm adaptive_sessions`, `lme_judge.py`; arm added to `scripts/eval_sweep_arms.py`): answer model `anthropic/claude-sonnet-5`, judge `openai/gpt-4o-mini`, only the 154 questions whose injection the sessions arm changed, V27 applied for the run and the eval database restored to exact V25 afterwards. The gap arm was not judged and the flag-off answers were not redone: the flag-off side is the Sprint 3 V25 baseline answers judged by the same cheap judge (all 154 exist; flag-off injection equals the baseline's on 151 of 154, the other 3 are among the 5 blocks the #168 fit repacks). Source: [`2026-12-13-sprint7-adaptive-sessions-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-sessions-judged.json).

| Question type | Questions | Flag off correct | Flag on correct | Net |
|---|---|---|---|---|
| knowledge-update | 20 | 16 | 16 | 0 |
| multi-session | 36 | 15 | 15 | 0 |
| single-session-assistant | 12 | 6 | 6 | 0 |
| single-session-preference | 4 | 4 | 4 | 0 |
| single-session-user | 32 | 29 | 29 | 0 |
| temporal-reasoning | 50 | 26 | 29 | +3 |
| **All 154** | 154 | 96 | 99 | **+3** |

- Flips: 3 wrong to right, 0 right to wrong (`flips`). All 154 injections match the free-exit trace (`injection_matches_free_exit_trace`); 0 failed answers.
- All 500 with the cheap judge: 331 flag off, 334 projected on (`all_500_with_cheap_judge`; not comparable with the gpt-4o headline baseline).
- Decision 30: `injected_but_wrong_gold_alternates` = 0 (the arm renders no aggregate line or current/previous block, so it does not apply); no question-type drop (`no_question_type_drop`). The sample is small (3 flips on 154) and the answer model is not a fixed function of the block, so this is a signal, not a proof; the default stays off.
- Spend: 0.642539 USD (answer 0.637194, judge 0.005345; `spend_usd`, against the 0.68 estimate and the 1.00 stop).

### 8.2 Judged run, gap arm (Ray's go, 2026-12-13 9:55 PM CT)

Same harness and models as §8.1 (`lme_generate_tiered.py --arm adaptive_gap`, `lme_judge.py`; `adaptive_gap` added to `scripts/eval_sweep_arms.py`): answer `anthropic/claude-sonnet-5`, judge `openai/gpt-4o-mini`, only the 119 questions whose injection the gap arm changed; the flag-off side is the same reused Sprint 3 V25 baseline judgments (all 119 exist; the off injection equals the baseline's on 116 of 119). V27 was applied for the run and the eval database restored to exact V25 afterwards. Source: [`2026-12-13-sprint7-adaptive-gap-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint7-adaptive-gap-judged.json).

| Question type | Questions | Flag off correct | Flag on correct | Net |
|---|---|---|---|---|
| knowledge-update | 18 | 16 | 16 | 0 |
| multi-session | 32 | 15 | 15 | 0 |
| single-session-assistant | 10 | 5 | 5 | 0 |
| single-session-preference | 4 | 4 | 4 | 0 |
| single-session-user | 21 | 20 | 20 | 0 |
| temporal-reasoning | 34 | 18 | 18 | 0 |
| **All 119** | 119 | 78 | 78 | **0** |

Side by side with the sessions arm (`side_by_side_with_sessions`):

| | gap | sessions |
|---|---|---|
| Changed questions judged | 119 | 154 |
| Flag off correct | 78 | 96 |
| Flag on correct | 78 | 99 |
| Net | 0 | +3 |
| Wrong to right / right to wrong | 1 / 1 | 3 / 0 |
| Spend, USD | 0.493555 | 0.642539 |

- 116 questions changed in both arms, 97 of them with identical injection bytes; 3 changed only in gap, 38 only in sessions.
- All 119 injections match the free-exit trace; 0 failed answers. The one right-to-wrong flip is multi-session and had new pointers.
- Decision 30: `injected_but_wrong_gold_alternates` = 0 (not applicable, as in §8.1); no question-type drop; but gap gained nothing and lost one question, so it is not a candidate for a default. The default stays off.
- Spend: 0.493555 USD (answer 0.48947, judge 0.004085; `spend_usd`).

## 9. Paid estimate (only on Ray's yes)

Per answered-and-judged question about $0.0044, from $0.154632 for 35 questions (`spend_usd`, [`2026-12-13-sprint5-lexical-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)). Upper bound for one arm against off: 2 × 500 × $0.0044 ≈ $4.40; the free exit gives the exact changed count.

## Changelog

| Version | Created | Updated | Author | Change |
|---|---|---|---|---|
| 0.1 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | Sprint 7 scope: probe evidence that raising k alone is inert and the floor drops most missing gold sessions; adaptive depth behind `adaptive_k` with a pointer tail; test plan, free exit, paid estimate, open decisions A1–A3. |
| 0.2 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | A1–A3 resolved (pointers only; both rules; free exit only). Tail is every hit past `vector_k`, packed after neighbors from the leftover pointer budget, so spans equal flag off. Free exit results (§8). |
| 0.3 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | Judged run of the sessions arm on the 154 changed questions (§8.1): +3 net, 0 right-to-wrong, 0 wrong gold alternates, 0.64 USD. No default changed. |
| 0.4 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | Judged run of the gap arm on its 119 changed questions (§8.2): 78 to 78, 1 right-to-wrong, 1 wrong-to-right, 0.49 USD; side by side with sessions. Merged in #174; v1.6.0 prep. |
