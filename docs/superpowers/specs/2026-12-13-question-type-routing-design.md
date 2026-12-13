# Question-type routing — design

**Status:** draft v0.1, 2026-12-13. Not built. Sprint 6, ROADMAP item 7. Open decisions in §7 need Ray before the build starts.

**Builds on:** [typed-fact spec](2026-12-03-typed-fact-aggregation-design.md) §3.4 (the keyword router and the aggregate line) and decisions 10, 21, 30 and 34; [competitor comparison](2026-12-03-competitor-memory-comparison.md) §4.3 (route, then choose the path; score against a hand label, not the benchmark type); [temporal-lexical spec](2026-12-03-temporal-lexical-retrieval-design.md) §3.1 (lexical arm), §3.3 (current-and-previous render, not built) and the hybrid fourth list (not built). Both §3.3 and the fourth list ride forward from Sprint 5 (ROADMAP item 6, exit status).

## 1. Problem

The keyword router already exists: `quantities.classify_aggregate` returns `count`, `sum` (money or duration), `date_diff`, `latest` or `lookup`. Today it is read in one place, the aggregate line, and only when `quantity_aggregate` is on (default off). On the V25 eval it sends 64 of 500 questions to an aggregate route: sum_duration 17, date_diff 16, sum_money 15, latest 9, count 7 (`routed_questions`, [`2026-12-12-sprint4c-quantity-exit.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-12-sprint4c-quantity-exit.json)).

Every question pays the same retrieval path whatever its route. Two Sprint 5 results say that is wrong in both directions:

- **The lexical arm helps some types and hurts one.** Judged on the 35 questions it changed: multi-session 3/5 → 4/5, knowledge-update 12/13 → 10/13 (`by_type`, [`2026-12-13-sprint5-lexical-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)). Under decision 30 that knowledge-update drop keeps `lexical_arm` off for everyone.
- **Knowledge-update needs the replaced value labeled, not more turns** (temporal-lexical spec §3.3). Nothing renders it today.

Widening k is not the lever: the Sprint 3 `vector_k_48` arm has the same retrieval completeness as k=12 (gold_session_coverage 0.706, mean_turn_recall 0.6992 in both, `arms[].retrieval_completeness`, [`2026-12-08-sprint3-sweeps-mini-baseline.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)) because the 1080-token cap binds first. Adaptive depth is Sprint 7 (item 8).

## 2. Principles

1. **Keywords, frozen before scoring.** The router is `classify_aggregate` as of `origin/main` 8a2584e. It is not tuned against the label file. A learned router is item 11 and has to beat these keywords.
2. **Lookup keeps today's path, byte for byte.** With the routing flag on, every question the router calls `lookup` gets the exact bytes it gets with the flag off. That is what "no lookup accuracy drop versus unrouted" means without a paid run: identical bytes are judged identically.
3. **Flags default off.** `question_routing: false`. A route's path joins the default only under decision 30: `injected_but_wrong_gold_alternates` 0 where it applies, and a judged run with no question-type drop against flag off.
4. **One budget mechanism.** Every routed block goes through the real-token packer from #168 (`format_span_injection` budgets with `count_tokens`). No route gets its own cap; the cap stays 1080 and `vector_k` stays 12.
5. **No model at query time.** Routing, lexical and the current/previous read are SQL and string rules.
6. **`quantity_aggregate` stays off.** Routing does not turn it on. The aggregate line keeps its own flag.
7. **Owner on every lookup, no raw text in shadow tables, tests first.** No migration is expected; if one is needed it is V28.

## 3. Design

### 3.1 The routing flag

`question_routing` (bool, default false). When on, prefetch classifies the query once and records the route in the prefetch trace (route name only, no query text). The route then selects the path in §3.2. Flag off, prefetch does not call the router outside the existing aggregate-line code and the bytes are today's.

### 3.2 Path per route (proposed; decision R2 in §7)

| Route | Path with `question_routing` on |
|---|---|
| `lookup` | Today's vector path. Byte-identical to flag off. |
| `count`, `sum`, `date_diff` | Vector path plus the owner-scoped lexical arm (`lexical_arm` semantics, `lexical_match: all`), fused by the existing RRF in the vector path. Amounts, names and dates are exact tokens. The aggregate line is added only if `quantity_aggregate` is on, as today. |
| `latest` | Vector path plus the temporal-lexical §3.3 block: the current grounded claim (`valid_to IS NULL`) for the matched functional key and its immediately previous interval, rendered `<fact status="current" …>` and `<fact status="previous" …>`, ahead of the excerpts, inside the cap. No interval, no block. No lexical arm on this route (the Sprint 5 knowledge-update drop). |

At serve time there is no benchmark label, so §3.3 is driven by the router's `latest` route only, not by the LongMemEval `knowledge-update` type. The hybrid fourth list is not part of this design (decision R3).

### 3.3 Route label file

`docs/evals/longmemeval/500_run/route_labels_500.json`: one entry per question, `question_id` and `route` only, no question text. Labeled from the question text by the rubric below, without reading the router's output first. The benchmark type is not the label (competitor comparison §4.3).

Rubric `sprint6-route-rubric-v1` (applied to the question text only, frozen and committed with the label file before agreement was computed):
- `count`: a "how many" for distinct items or occasions accumulated across reports: things owned or currently held ("how many bikes do I own"), occasions attended or done ("how many times", "how many weddings"), and a total formed by adding counts ("total number of episodes from two podcasts", "fish in both tanks"). A single stated quantity of one event ("how many shirts did I pack for the trip") is `lookup`.
- `sum`: a total of money or time across more than one reported item or event ("total", "combined", "in total", plural events, two named purchases). One purchase price or one duration is `lookup`. Distance and weight totals are `lookup` (sum covers money and time).
- `date_diff`: elapsed time between two events, "how many days, weeks or months ago", how long one thing had lasted when another happened, or days to finish or receive after starting or ordering. Ordering questions ("which first", "what order") are `lookup`. A stated duration ("how long have I been collecting") is `lookup`.
- `latest`: the current value of one attribute that changes, cued by currently, now, so far, most recent, lately, these days, or "after the recent move". A previous value ("what was my previous ...") is `lookup`. A count of owned items stays `count` even with "currently".
- `lookup`: everything else, including comparisons, differences, percentages, averages, orderings, preferences, recommendations and recall of what the assistant said.

Labeler (decision R1, Ray 2026-12-13): Grok Bot labels all 500 from the question text before reading the router output; Ray reviews the router-versus-label disagreements as a batch.

## 4. Exit (ROADMAP item 7 and the Sprint 6 row of the date table)

1. **Agreement.** Router route vs label on all 500: overall agreement, per-route precision and recall, and the confusion matrix, in a committed JSON.
2. **No lookup drop.** With `question_routing` on, 100% of router-`lookup` questions have injected bytes identical to flag off (`injected_sha256`). If the label file is missing, the router flag stays off (Sprint 6 row of the date table).
3. **Aggregate line goes to counting questions.** With `quantity_aggregate` on in the eval only, the questions that receive an aggregate line are scored against the labels: how many are labeled count/sum/date_diff/latest, and how many labeled-aggregate questions get no line.
4. **Routed-path effect, free.** For the non-lookup routes, retrieval completeness against flag off (turn recall up/down, gold sessions all injected), `over_cap` 0 by `count_tokens`, foreign-owner turns 0, router and lexical p95.
5. **Not run.** Temporal and knowledge-update routes on the MEM-8 181 (it has none of those questions). Judged accuracy of the routed paths is `not run` unless Ray approves the run in §6; without it no routed path joins the default.

## 5. Test plan (first, failing on main)

- `question_routing` defaults false; config accepts it; `quantity_aggregate` stays false.
- Flag off: prefetch bytes equal today's for every route.
- Flag on, lookup query: bytes equal flag off.
- Flag on, count/sum/date_diff query: the lexical seeds are fused; flag on, latest query: no lexical call.
- Latest route: current and previous claims render labeled, owner-scoped, previous only when it exists, never another owner's claim; no interval renders nothing.
- Every routed block fits the cap by `count_tokens`.
- Route trace carries the route name and no query text.
- Agreement scorer: confusion matrix and precision/recall on a small fixture.

## 6. Paid run (only on Ray's yes)

To put a routed path in the default, decision 30 needs a judged run of the questions whose bytes change. Upper bound: the 64 router-aggregate questions; the free exit gives the exact changed count. Per-question cost from the Sprint 5 judged run: $0.154632 for 35 questions (claude-sonnet-5 answer, gpt-4o-mini judge), about $0.0044 each (`spend_usd`, [`2026-12-13-sprint5-lexical-judged.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-13-sprint5-lexical-judged.json)), so at most about $0.29 for 64 questions. Proposed caps: answer $0.40, judge $0.05.

## 7. Open decisions

- **R1, labeler.** "Hand-labeled" needs a person or an agreed stand-in. Proposal: Grok Bot labels all 500 by the §3.3 rubric before reading router output, and Ray reviews the disagreements with the router as a batch. Alternative: Ray labels.
- **R2, routed paths.** Proposal as §3.2: lexical arm on count/sum/date_diff only, §3.3 render on latest only. Alternatives: routing ships as classification and trace only in Sprint 6, with paths later; or lexical on every non-lookup route.
- **R3, hybrid fourth list.** Proposal: not in Sprint 6. The Sprint 3 `hybrid` arm has gold_session_coverage 0.012 and accuracy 0.07 ([`2026-12-08-sprint3-sweeps-mini-baseline.json`](../../evals/longmemeval/500_run/artifacts/committed/2026-12-08-sprint3-sweeps-mini-baseline.json)), so a fourth list there cannot be measured until hybrid itself works. It keeps riding forward.

## Changelog

| Version | Created | Updated | Author | Change |
|---|---|---|---|---|
| 0.1 | 2026-12-13 | 2026-12-13 | Grok Bot for Ray Swan | Sprint 6 scope: frozen keyword router behind `question_routing`, lookup byte-identical, per-route paths proposed, route label file, exit, paid-run estimate, open decisions R1–R3. |
