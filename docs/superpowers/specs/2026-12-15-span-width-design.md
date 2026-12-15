# More, shorter full spans inside the 1080 cap (2026-12-15): eval-only arm

Status: **rule fixed, not yet run.** Nothing ships from this. Runner:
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
