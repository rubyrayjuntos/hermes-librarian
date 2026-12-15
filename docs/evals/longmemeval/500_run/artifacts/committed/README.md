# Committed LongMemEval artifacts

This directory is the narrow git exception under `artifacts/`.

It holds judgments, per-question metrics, retrieval traces (turn ids, hashes, and summaries), ingest checkpoint metadata, and resource logs.

Full-text traces stay in the parent `artifacts/` tree and are gitignored. A trace row here does not contain haystack text.

`results/` holds per-question result files written by `scripts/lme_publish_results.py` (ids, verdicts, numbers and hashes only). The scores they back are listed in [../../../RESULTS.md](../../../RESULTS.md).

No v1.0.2 re-run has been copied here. Those metrics are not measured yet.
