# Hermes Librarian Planner

This Agent SDK project plans and reviews work for the Hermes Librarian.

## Run locally

From the repository root:

```bash
npx --yes "@grok/agent-sdk@0.6.0" dev ./hermes-librarian-planner
```

Open the playground URL that the command prints.

## Use repository memory

Ask a question about remembered project context. The agent can call
`search_memory`, which uses the Hermes Librarian provider's configured
embedding model and owner/profile scope. It runs the provider's retrieval path
without initializing its write lifecycle and opens PostgreSQL connections in
read-only mode. Retrieved memory text is sent to the agent model as context.

The Python environment must have the dependencies from the repository's
`pyproject.toml`. Set `HERMES_LIBRARIAN_PYTHON` if `python3` is not the correct
interpreter. Configure the database through the same provider configuration
and environment as Hermes. Set `HERMES_MEMORY_OWNER` only when you need to
override the owner resolved from the active profile.

## Run a citable benchmark

Ask the agent to run the LongMemEval-S retrieval benchmark with an explicit
execution manifest. It compares the
current provider's pgvector-only arm with its opt-in grounded claim-graph plus
pgvector arm. It uses the pinned cleaned dataset and an existing LongMemEval
ingest checkpoint. The manifest supplies explicit question IDs (dataset order
and a numeric limit are never used), retrieval arms, baseline and candidate
revisions, checkpoint policy, pinned model identifiers, spend ceiling, and
timeout. Set `LME_DATASET_PATH` if the dataset is not in one of the
locations used by the repository runbook. Set `LME_INGEST_CHECKPOINT` if the
checkpoint is not at `docs/evals/longmemeval/500_run/artifacts/`.
Follow the [LongMemEval runbook](../docs/evals/longmemeval/500_run/RUNBOOK.md)
to prepare the evaluation database and checkpoint.

Set `HERMES_LIBRARIAN_BENCH_DSN` to a disposable database whose name contains
`_eval` as a segment. The variable is mandatory; the tool never falls back to
the operational provider DSN.
It refuses ports 5450 and 5452, requires Apache AGE and pgvector extensions,
and opens PostgreSQL connections in read-only mode. The database must already
contain the benchmark memories. The agent does not seed, ingest, migrate, answer,
or judge.

Each successful run saves a JSON artifact with the run ID, repository revision,
dataset and checkpoint hashes, database name and port, per-arm evidence recall,
latency, graph-fact counts, and timestamp. This is a retrieval-only
measurement, not judged LongMemEval accuracy or a production quality claim.
Apache AGE stores the Session/Turn structure, but the current provider prompt
path does not traverse it. The hybrid arm measures the current grounded claim
graph in PostgreSQL tables together with pgvector; do not describe it as an
Apache AGE retrieval benchmark.

Rapid and full lifecycle manifests require human approval. The runner creates
a unique Docker PostgreSQL owner and database, bootstraps AGE and pgvector,
applies migrations, ingests only explicit frozen question IDs, runs the
mandatory property gate, generates and independently judges answers within the
authorized spend and timeout, writes canonical JSON plus a deterministic
Markdown report, preserves evidence, and verifies container removal. It fails
closed when Docker, the pinned dataset, credentials, or a required stage is
unavailable. See
[`docs/benchmark-asset-resolution.md`](docs/benchmark-asset-resolution.md) for
resolved assets and evidence boundaries.

The execution funnel is deliberately asymmetric:

1. `retrieval` is Tier 1: deterministic Recall@8, nDCG@8, MRR, exact frozen-answer
   window hit where measurable, p50/p95 latency, and injected-token measurements;
   it makes no answer or judge calls and spends $0.
2. `rapid` is Tier 2: an explicit frozen 1-, 10-, or 30-question canary. Its
   disposable lifecycle must first pass the live property gate and Tier 1. Tier
   1 requires complete coverage, no Recall@8 regression from vector to the
   candidate arm, p95 latency at most 250 ms, and mean injection at most 1,200
   tokens before model credentials or budget can be used.
3. `full` is Tier 3: all 500 explicit frozen question IDs, accepted only with
   `release_gate_authorized: true`. It is reserved for release-gate evidence.

Window Hit is marked `not_measured` rather than zero when the frozen answer is
not an exact normalized substring of an answer-bearing source turn. This keeps
proxy coverage distinct from proxy failure. Tier 1 stores row-level evidence in
`tier1-retrieval-result.json` and its promotion decision in `tier1-gate.json`.

## Changelog

| Version | Created | Modified | Author | Notes |
| --- | --- | --- | --- | --- |
| 0.3.0 | 2026-12-18 | 2026-12-19 | OpenAI Codex | Add isolated rapid/full lifecycle orchestration, property gate, judging, reporting, and cleanup custody |
| 0.4.0 | 2026-12-18 | 2026-12-19 | OpenAI Codex | Enforce the three-tier funnel, deterministic retrieval metrics, and authorized 500-row release profile |

## Validate

```bash
npm run check --prefix ./hermes-librarian-planner
npx --yes "@grok/agent-sdk@0.6.0" validate --dir ./hermes-librarian-planner
python3 -m unittest discover -s hermes-librarian-planner/tests -v
```
