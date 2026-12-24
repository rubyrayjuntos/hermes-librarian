# Evaluation record

This page is the tiered-injection record that used to sit in the repository README.
Every figure below is copied from the JSON file named in its section, or from a
string inside that JSON. LongMemEval-S scores live on one page,
[longmemeval/RESULTS.md](longmemeval/RESULTS.md).

Accessibility and efficiency (calls, cost, RAM, VRAM, CPU-only, offline,
latency, throughput, bytes off the machine, per-module gain) are specified in
[accessibility-and-efficiency.md](accessibility-and-efficiency.md). That table
records each figure with its source file, and a metric with no file stays not
measured yet; what remains unmeasured is egress and offline behavior for the
answer call, the judge call and ingest. This page does not preview them.

There were three rounds of live-model evals before tiered injection became the
default. The first round was null, and it's included here because it shaped the
next two. Every round used `anthropic/claude-sonnet-5` at temperature 0 with a
fixed seed. Both conditions had the same tools, and grading was blind against a
rubric frozen before any answers existed. "Off" means `tiered_injection: false`
(unlimited full spans). "On" means tiered injection.

## T8.4: 40 single-fact questions. Null result.

Source: [`t84_final_graded_report.json`](t84_final_graded_report.json)

| | off | on |
|---|---|---|
| Mean score (n=38 per condition; 2 excluded per side for ground-truth defects) | 0.816 | 0.803 |
| Delta (on − off) | | −0.013 |
| Avg tokens per API call | 2,620 | 2,939 |
| Pointer-follow rate ("on" run) | | 12/40 (0.30) |
| Negative controls answered correctly | 4/4 | 4/4 |

Tiering did not help here. These questions each need one fact. That fact either already fits
in the full-span budget or the model searches for it, so pointers have nothing to add. The
default stayed off through this round, and the next round tested that explanation directly.
The grading for this round also turned up a redaction gap, which was fixed before any further
hosted calls (see the v1.0.0 changelog, Security).

## T8.4b: 10 two-fact questions. Positive, but too small to trust.

Source: [`t84b_final_graded_report.json`](t84b_final_graded_report.json)

| | off | on |
|---|---|---|
| Mean score | 0.450 (n=10) | 0.611 (n=9; 1 excluded as a harness artifact) |
| Delta (on − off) | | +0.161 |
| Avg tokens per API call | 2,823 | 4,081 |
| Pointer-follow rate ("on" run) | | 7/10 (0.70) |

This was the regime pointers were expected to help in, and the scores moved that way. It was
not treated as a pass. With n=9/10 the sample was small, the "off" baseline looked unusually
low, and the token cost per call rose. The "+45%" summary is the string in
`t84c_final_report.json` → `decision_criteria_check` ("T8.4b's +45% raw token increase").
The token fields above are off 2823, on 4081. Rationale:
[`docs/archive/hermes-memory-dev-spec.md`](../archive/hermes-memory-dev-spec.md) §8.5.3.

## T8.4c: 30 fresh multi-span questions + 5 single-fact controls. Pass.

Two blind graders, criteria fixed in advance.
Source: [`t84c_final_report.json`](t84c_final_report.json)

| | Grader 1 | Grader 2 |
|---|---|---|
| All 35: off → on | 0.457 → 0.600 (+0.143) | 0.457 → 0.643 (+0.186) |
| 30 multi-span: off → on | 0.400 → 0.567 | 0.400 → 0.617 |
| Multi-span paired delta (95% CI) | +0.167 (0.069–0.264) | +0.217 (0.126–0.307) |
| Multi-span win / loss / tie (on vs off) | 11 / 1 / 18 | 13 / 0 / 17 |
| 5 single-fact controls: off → on | 0.800 → 0.800 | 0.800 → 0.800 |
| Tokens per correct point: off → on | 6,125 → 6,836 | 6,125 → 6,378 |

- Grader agreement: 62/70 (0.886).
- Tokens per call: off 2,799, on 4,101 (`tokens_per_call.pct_increase` 46.5).
- All 4 pre-committed criteria pass (`all_4_criteria_pass: true`). The tokens-per-point
  criterion is recorded as a "borderline-pass".
- `spend_usd` is 1.445242.

Caveats, also recorded in `docs/archive/hermes-memory-dev-spec.md` §8.5.3:

- The second grader was an independent subagent, but probably from the same model family. It
  was not a different model or a human.
- n=5 is a small control arm.
- Individual fact anchors repeat across some of the 30 question pairs.

**Result:** `tiered_injection` defaults to `true` from v1.0.0 onward. The recorded cost on
this round is `tokens_per_call.pct_increase` 46.5, in exchange for better answers on questions
that need several facts. Set `tiered_injection: false` to opt out.

## LongMemEval

Judged LongMemEval-S scores (500 questions), with their setup and source files, are on [longmemeval/RESULTS.md](longmemeval/RESULTS.md). The v1.0.1 run in [`longmemeval/500_run/README.md`](longmemeval/500_run/README.md) is a historical partial record.

A 20-question dry run exists ([`longmemeval/dryrun_20q_final_report.json`](longmemeval/dryrun_20q_final_report.json)).
With 3–4 questions per category, it is too small to read as an accuracy result, so this page
does not quote its scores. It was useful as a shakedown, and it surfaced:

- the issues below (#118, #119, #123);
- `ingest_timing.evidence_turns_dropped_to_noise_filter` is the string `10/381` in that file.

Full results, with methodology and those caveats, will land in a later release.

## Issues named by the dry run

Status checked 2026-12-03:

- [#118](https://github.com/rubyrayjuntos/hermes-memory/issues/118) was open when this dry run was written. It is closed in #133: graph string values are bound as an agtype map. The dry-run report still names the old failure.
- [#119](https://github.com/rubyrayjuntos/hermes-memory/issues/119) (open): under very heavy write bursts,
  a memory write can be dropped with only a WARNING log line, when both the queue and its
  durable outbox fallback are saturated.
- [#123](https://github.com/rubyrayjuntos/hermes-memory/issues/123) (closed in v1.0.1): the dry-run
  report still names the unscoped noun-table read. The fix scopes the lookup to the current
  turn. See the v1.0.1 changelog. The growth-check timings in that changelog (mean, stdev, r)
  stay there; this page does not repeat them.
- [#125](https://github.com/rubyrayjuntos/hermes-memory/issues/125): a passport-isolation
  property test failed because its fake embedder had no batch method, so no graph edges were
  written. Test fake fixed; no user-facing impact.

## Other files in this directory

Rubrics and earlier harness notes live beside the JSON:

- [`t84_grading_rubric.md`](t84_grading_rubric.md)
- [`t84b_grading_rubric_addendum.md`](t84b_grading_rubric_addendum.md)
- [`t84c_grading_rubric_and_decision_criteria.md`](t84c_grading_rubric_and_decision_criteria.md)

The T8.4 rounds were run against the maintainer's own private memory store, so their
question sets, raw model transcripts and blind-grading transcripts are not published.
The rubrics above still name those frozen question files; they were removed in December
2026 for privacy. `t84_final_graded_report.json` and `t84b_final_graded_report.json` keep
only aggregate figures (each carries a `sanitization_note`), and `t84c_final_report.json`
was aggregate-only from the start. Every number on this page is still in those files.

The T8.4c rubric was frozen before the run. It still describes the pre-decision default
(`tiered_injection: false`). The flip is recorded in the v1.0.0 changelog and in
`src/hermes_librarian/config.py`, not by editing that frozen rubric.

## G5 live eval: work-memory extraction (Spec 5 + Spec 7)

[`g5_live_eval_report.json`](g5_live_eval_report.json) is the output of
[`scripts/eval_work_capture.py`](../../scripts/eval_work_capture.py) from one earlier run against a
replayed real session corpus in a disposable `*_eval` database. The figures below are
copied from that JSON, not re-measured for this page: 3264 work items from 615 sessions;
status confirmed for 6 items (confirmed_rate 0.0018) and unknown for 3258 (unknown_rate 0.9982);
sessions over the 20-item threshold hold 71.51% of items (over_split_item_share 0.7151).
Embeddings in that run were a fixed dummy vector, so it says nothing about retrieval quality.

The report carries aggregates only: no owner or session ids, text, embeddings or model answers.
The script has not been re-run against current main in this change; its summarising code and the
report file are covered by `tests/test_eval_work_capture.py`.
