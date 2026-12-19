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

Ask the agent to run the LongMemEval-S retrieval benchmark. It compares the
current provider's pgvector-only arm with its opt-in grounded claim-graph plus
pgvector arm. It uses the pinned cleaned dataset and an existing LongMemEval
ingest checkpoint. Set `LME_DATASET_PATH` if the dataset is not in one of the
locations used by the repository runbook. Set `LME_INGEST_CHECKPOINT` if the
checkpoint is not at `docs/evals/longmemeval/500_run/artifacts/`. The `limit`
defaults to all 500 questions; a smaller value is a partial run.
Follow the [LongMemEval runbook](../docs/evals/longmemeval/500_run/RUNBOOK.md)
to prepare the evaluation database and checkpoint.

Set `HERMES_LIBRARIAN_BENCH_DSN` to a disposable database whose name contains
`_eval` as a segment. If unset, the tool checks the configured provider DSN.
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

## Validate

```bash
npm run check --prefix ./hermes-librarian-planner
npx --yes "@grok/agent-sdk@0.6.0" validate --dir ./hermes-librarian-planner
python3 -m unittest discover -s hermes-librarian-planner/tests -v
```
