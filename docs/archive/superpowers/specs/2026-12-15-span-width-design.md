# More, shorter full spans inside the 1080 cap (2026-12-15): eval-only arm

Status: **rounds 1 and 2 run 2026-12-15: no arm passes** (original or amended rule). A judged test of w400_f8 is built as an experiment rung of the gap ladder, not run; it needs Ray's OK because it spends money and overrides rule 3. Nothing ships from this. Runner:
`docs/evals/longmemeval/500_run/scripts/lme_span_width_exit.py`.

## Why

On recall-first main the top-12 candidates hold 0.847 of gold turns, but the spans hold 0.735 and spans
plus pointers 0.80 (Ray's 2026-12-14 probe; [session diversity spec](2026-12-15-session-diversity-design.md)).
About 5 points render only as 140-character pointers and about 5 fit nowhere: 4 full spans of a
600-character window, then a 300-token pointer budget. A shorter window frees tokens for more full spans.

## Arms (same 1080 cap, vector_k 12, recall-first packing, span_window match)

| arm | full-span window | full spans |
|---|---|---|
| base (today's main) | 600 | 4 |
| w300_f4 | 300 | 4 |
| w300_f6 | 300 | 6 |
| w300_f8 | 300 | 8 |

w300_f4 isolates the window; f6 vs f8 shows whether the gain comes from more spans. The width changes only
inside the eval process (a wrapper around `provider_helpers._span_tag`; byte-identical at 600, tested);
`full_span_cap` is an existing config field. The answer-in-window check renders the same width.

## Decision rule (Ray, 2026-12-14, fixed before the run; `RULE` in the runner, verdict per arm)

Against base:

1. Questions with every gold turn in spans: at least +10 net (gained minus lost).
2. Mean turn recall in spans goes up, and no question type's mean drops by more than 0.01.
3. Of the 12 `answer_past_600_char_span_window` questions (Sprint 8b reader triage), at least as many have
   the answer inside a rendered window as base (10 of 12 today). Across all 500, at most 2 questions lose
   an answer from the window.
4. over_cap 0, empty injections 0, foreign-owner turns 0, prefetch p95 rises by at most 0.05 s.

If an arm passes, the judged run costs money: ask Ray first. A passing arm would then need a real
`span_chars` setting (default 600) before any default changes.

## Round 1 result (Ray, 2026-12-15; [`2026-12-15-span-width-exit.json`](../../../evals/longmemeval/500_run/artifacts/committed/2026-12-15-span-width-exit.json))

Base reproduced main byte for byte (500/500 identical injected SHA-256). All arms: over_cap 0, empty 0,
foreign 0, p95 within 0.003 s of base.

| arm | all gold turns in spans (net) | mean turn recall | worst type drop | answers lost / gained from window | passes |
|---|---|---|---|---|---|
| w300_f4 | 292 (−4) | 0.7331 | multi-session 0.025 | 14 / 4 | no (r1, r2, r3) |
| w300_f6 | 338 (+42) | 0.8052 | preference 0.0055 | 11 / 20 | no (r3 only) |
| w300_f8 | 355 (+59) | 0.8362 | preference 0.0222 | 11 / 36 | no (r2, r3) |

Shorter windows alone lose ground (w300_f4); the gain comes from more full spans. w300_f8 lifts
multi-session 0.674 → 0.817 and temporal 0.603 → 0.742 on turn recall, but 11 questions lose the answer
from the rendered window (limit 2). The rule is not changed after the fact.

## Round 2 arms (added after round 1; same RULE, unchanged)

Aimed at the failing check: wider windows should keep more answers visible while still fitting more spans.

| arm | full-span window | full spans |
|---|---|---|
| w400_f6 | 400 | 6 |
| w450_f6 | 450 | 6 |
| w400_f8 | 400 | 8 |

**Rule amendment (Ray, 2026-12-15, made after round 1 and before round 2 was summarized):** rule 2's type
check exempts single-session-preference only, which may drop by up to 0.05 instead of 0.01. Reason: Hermes'
own per-profile memory is where personalization is meant to live, so users are directed there. That is a
design reason, not a measured one. Every other type keeps the 0.01 limit, and rules 1, 3 and 4 are unchanged.
Under the amendment, round 1's w300_f8 still fails (rule 3: 11 answers lost, limit 2).

Caveat: round 2 is chosen after seeing round 1 on the same 500 questions, so a pass is weaker evidence than a
first-round pass; any default change still needs a judged run (Ray's OK first).

## Round 2 result (Ray, 2026-12-15; same file)

| arm | all gold turns in spans (net) | mean turn recall | answers lost / gained from window | fails |
|---|---|---|---|---|
| w400_f6 | 338 (+42) | 0.8034 | 6 / 21 | r3 only |
| w450_f6 | 337 (+41) | 0.8024 | 4 / 21 | r3 only |
| w400_f8 | 355 (+59) | 0.8362 | 6 / 36 | r3 only |

Wider windows cut lost answers 11 → 6 → 4 but never to the limit of 2. w400_f8 keeps all of w300_f8's
retrieval gain (multi-session 0.674 → 0.817, temporal 0.603 → 0.742). Rule 3 is a string-match proxy, so the
only way to weigh 6 lost against 36 gained is a judged run: `lme_gap_ladder.py` rung `span_w400_f8`, paired
with rung `main`. Its blocks must reproduce `span_width_w400_f8.jsonl` byte for byte (main's must reproduce
`span_width_base.jsonl`), or it stops before sending that question.

## Judged result and decision (2026-12-15)

Gap ladder (Ray's run; Sonnet 5 reader, gpt-4o judge, all 500): `main` (4 × 600) 358/500 = 0.716,
`span_w400_f8` 391/500 = 0.782. By type, main → w400_f8: knowledge-update 64 → 74, multi-session 81 → 91,
single-session-assistant 45 → 45, single-session-preference 20 → 22, single-session-user 66 → 68,
temporal-reasoning 82 → 91. Rule 3 (a string-match proxy) had rejected the arm; the judged run overrides it,
as Ray's budget approval allowed. **Ray chose to make it the default.** Code: `span_chars` (default 400) and
`full_span_cap` (default 8); `lme_span_width_exit.py default-check` (free) confirms the shipped defaults render
the judged blocks byte for byte (500/500). Confirmed by the committed
[`2026-12-15-gap-ladder.json`](../../../evals/longmemeval/500_run/artifacts/committed/2026-12-15-gap-ladder.json): paired
+0.066 [+0.036, +0.094] capped, +0.076 [+0.048, +0.106] with the 500-token answer limit lifted, +0.048 with a
gpt-4o reader (369 vs 345).
