# Reranked deeper pool (2026-12-15): free candidate check, rule fixed before the run

Status: **built, not run.** Nothing ships from this. Runner:
`docs/evals/longmemeval/500_run/scripts/lme_rerank_exit.py`. Tests: `tests/test_lme_rerank_exit.py`.

## Why

The top 12 vector candidates hold 0.847 of gold turns, the top 24 hold 0.917 and the top 48 hold 0.955
([session-diversity candidates](../../evals/longmemeval/500_run/artifacts/committed/2026-12-15-session-diversity-candidates.json),
`policies_no_seed_budget`). The 1080-token block fits about 8 full spans at 400 characters
([span width](../../archive/superpowers/specs/2026-12-15-span-width-design.md)), which already render 0.836 of gold turns. Reordering the same 12
can add at most about 1 point at 8 spans. The only lever past 0.847 is choosing the 6 or 8 from a deeper pool.
Roadmap item 11 lists a MiniLM-L6 cross-encoder reranker; fastembed (already a dependency) runs
`Xenova/ms-marco-MiniLM-L-6-v2` (0.08 GB ONNX) in process. No LLM, nothing hosted.

## Method

1. `rerank` (Ray's machine, eval DB only): reads the existing session-diversity probe (top candidates in
   vector order, pool ≥ 48), fetches each question's candidate turn text owner-scoped and read-only, scores
   (question, turn[:2000 chars]) pairs, times each question, and writes local JSONL of ids, scores and latency.
   No text is written. The model downloads once from Hugging Face (not testable in the cloud sandbox).
2. `score` (no DB): vector top 6/8/12 against reranked top 6/8 of the first 12, 24 or 48 candidates, after the
   secret filter. Aggregate JSON only (counts, means, latencies; no turn ids, no text).

## Rule (fixed before the run; `RULE` in the runner)

Judged arms: `rerank48_top6`, `rerank48_top8`. Each must pass all four:

1. Mean turn recall at least 0.03 above `vector_top12` (today's 12 candidates) using only 6 or 8 slots.
2. Questions with every gold turn among the candidates: at least +10 net against vector top-N (same N).
3. No question type's mean turn recall drops more than 0.01 against vector top-N; single-session-preference up
   to 0.05 (the same narrow exemption Ray set for span width).
4. Rerank latency p95 at most 0.30 s per question on the machine that ran it (added to prefetch; today's p95
   is about 0.12 s).

Proposed by Claude; Ray may change it before `score` is first run, not after. A pass leads to a free packing
exit with real blocks (8 spans at 400 characters), then a judged run only with Ray's OK. A fail is recorded here.

## Not measured by this check

Whether a reranked block is rendered inside the cap (the packer decides), answer accuracy, GPU latency, and
memory use of the cross-encoder.
