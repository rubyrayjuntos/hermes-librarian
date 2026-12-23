# Castellan benchmarking guide for the MLflow Assistant

Read this before answering anything about Castellan benchmarks. The repo-wide rules in the root
`AGENTS.md` still apply. Every fact below names the file it comes from; if something is not
recorded, say "not run" or "not recorded" instead of estimating.

## 1. What Castellan is

- Castellan (repo name today: hermes-librarian, being redefined as `castellan-mem`) is local
  long-term memory: Postgres + pgvector + Apache AGE, with local `nomic-embed-text` embeddings
  (root `AGENTS.md`).
- The benchmark measures **retrieval**: does the evidence block that Castellan injects contain the
  gold turns for a LongMemEval-S question. It does not measure answer quality
  (`~/Documents/castellan-mvp-eval-results-9a29df58/paired-evidence.md`: "Neither run measures
  reader/judge accuracy").
- The accepted MVP is candidate `9a29df580f0629de7e47cb2d8ddb59a9c2783fc6`. Issue #378 names it as
  the behavioral reference for the 2.0.0 Beta. The `v1.9.0` tag points at `dbfa067`, and `main`
  is `cad2703`; neither of those was itself benchmarked.

## 2. Environment

| Item | Value |
|---|---|
| Castellan MLflow UI and API | http://127.0.0.1:5001 (start/stop/status: `~/castellan-mlflow/bin/{start,stop,status}.sh`) |
| MLflow install | `~/castellan-mlflow/venv` (MLflow 3.19.0, Python 3.12); CLI `~/castellan-mlflow/venv/bin/mlflow` |
| Python for repo scripts and tests | `/home/rswan/hm-worktrees/sprint4-venv/bin/python` (has pytest, hypothesis, ruff; no mlflow needed) |
| Your working directory | `/home/rswan/hm-worktrees/castellan-mlflow-assistant` (branch `wip/castellan-mlflow-assistant`) |
| Build branch with this tooling | `wip/castellan-mlflow-bench` in `/home/rswan/hm-worktrees/castellan-mlflow` |
| Dataset | `~/Documents/Codex/LongMemEval/data/longmemeval_s_cleaned.json`, SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` (`DATASET_SHA` in `scripts/proto_bench_paired.py`). Never copy its text anywhere. |
| Accepted MVP results | `~/Documents/castellan-mvp-eval-results-9a29df58/`: `full.json` (SHA-256 `1a813a57...b7b3159`), `canary.json` (`5ecda928...11b577c`), `paired-evidence.md` |
| Tokyo Eye MLflow | http://127.0.0.1:5000, experiment 33. Read-only, and not Castellan's registry. |

Set these in every shell command that talks to MLflow:

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:5001 MLFLOW_DISABLE_AGENT_HINT=1
export CASTELLAN_MLFLOW_URI=http://127.0.0.1:5001
PY=/home/rswan/hm-worktrees/sprint4-venv/bin/python
```

The old default in `scripts/proto_bench.py` (`MLFLOW_URI`, port 5000) is no longer used for
logging; the shared logger defaults to port 5001 and refuses port 5000.

## 3. Experiment map

| Experiment | What is in it | How to treat it |
|---|---|---|
| `castellan-benchmarks-history` | 8 runs tagged `historical=true`: 6 copies of the v1.8.0 baseline runs from Tokyo Eye experiment 33 (tags `source_run_id`, `source_start_time`, `source_experiment_id`), plus the accepted MVP paired result for `full.json` and `canary.json` (tag `import_kind=accepted_mvp_paired`) | Reference only. Never edit or delete. |
| `castellan-benchmarks` | Runs logged by the shared logger for full (500) and canary (30) benchmarks. Today it holds 3 **replays** of saved results files (tag `replay=true`): the MVP full and canary results and the v1.8.0 final baseline artifact. A replay re-logs a saved file; the benchmark was not re-run. | Official results live here. |
| `castellan-benchmarks-exploratory` | Subsets (`--limit`) and any run marked exploratory | Scratch. Never quote as a release result. |
| `castellan-assistant-exploratory` | Experiments and runs you create while trying things out, including synthetic tests | Scratch. Say "synthetic" in run names. |

Model Registry: registered model `castellan`. Version 1 = `v1.8.0-baseline` (commit `2411685`,
linked to history run copied from `eb9e8f06`). Version 2 = `9a29df58-accepted-mvp`, alias
`champion`. There is no `challenger` yet. Versions point at MLflow LoggedModels of type
`castellan-code-version`; they are code versions kept for lineage and are not servable models
(tag `servable=false`).

## 4. Metrics and traps

- **500 questions, 479 measurable.** Recall@8 and nDCG@8 are averaged over the questions where
  they can be measured; 21 of the 500 full-run questions are `not_measured`
  (`scripts/proto_bench.py` `score_retrieval`). MRR is averaged over all 500. Always state the
  denominator, e.g. "Recall@8 0.836221 (n=479)". The counts are stored as `*_recall_at_8_n` or
  `*_recall_at_8_measurable_n`.
- **Recall is not accuracy.** `mean_recall_at_8` says whether gold evidence was retrieved.
  Answer accuracy needs a reader model and a judge, which must be named if ever used.
- **Projections are not measurements.** Old runs stored `projected_sonnet_accuracy` and
  `projected_gpt4o_accuracy`, calibrated estimates. In Castellan's MLflow they are renamed
  `projection_not_measured_*`. Never call them accuracy results.
- **Latency is warm prefetch only.** It excludes opening and closing the candidate handle
  (`paired-evidence.md`). p50 is the median; p95 is `sorted(latencies)[int(n*0.95)]`. Logging
  happens after timings are recorded.
- **window_hit definitions differ.** Historical v1.8.0 runs show `window_hit_rate` 0.294 while the
  MVP paired result shows 0.854651 (n=172). Do not compare window hit across those two sources
  without checking how each was computed.
- **Paired verdict** = questions where both arms are valid and every compared field matches
  (rendered-byte hash, ordered span ids, status, route, recall count, recall sources, metrics,
  owner resolution). The MVP result is 500/500 full and 30/30 canary.
- Accepted MVP full result (`paired-evidence.md`, reproduced from `full.json`): legacy and core
  Recall@8 0.836221 (479), nDCG@8 0.675240 (479), MRR 0.644864 (500); p50 89.02 ms legacy vs
  108.66 ms core; p95 145.62 ms legacy vs 156.35 ms core.

## 5. Designing a valid experiment

1. Write the hypothesis and the pass rule **before** running.
2. Change one thing at a time. Keep the baseline fixed (champion `9a29df58` for behavior, v1.8.0
   for the historical baseline).
3. Use the same questions: the full 500 or the frozen balanced 30-question canary
   (`FROZEN_CANARY_30_IDS` in `scripts/proto_bench.py`).
4. Record the code commit, dataset SHA-256, settings and results file SHA-256.
5. Keep failed and null results; do not delete or overwrite result files.
6. Say "not run" for anything you did not run.
7. Full benchmarks run only at the dedicated pre-release stage, never on PRs (#378, #394). Do not
   start one unless Ray asks.

## 6. Commands

Read runs:

```bash
~/castellan-mlflow/venv/bin/mlflow experiments search
~/castellan-mlflow/venv/bin/mlflow runs list --experiment-id 1      # history; get ids from experiments search
$PY scripts/castellan_mlflow_registry.py show                        # versions and aliases
$PY scripts/castellan_mlflow_registry.py compare --version 2
```

Log a saved results file again (a replay; does not run the benchmark):

```bash
$PY scripts/castellan_mlflow_log.py <results.json> --replay-of "<where it came from>" --qualification
```

Create a synthetic exploratory experiment and run with Python (tested):

```bash
$PY - <<'PYEOF'
import json, time, urllib.request
U = "http://127.0.0.1:5001/api/2.0/mlflow/"
def post(ep, d):
    r = urllib.request.Request(U + ep, data=json.dumps(d).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r).read())
try:
    exp = json.loads(urllib.request.urlopen(U + "experiments/get-by-name?experiment_name=castellan-assistant-exploratory").read())["experiment"]["experiment_id"]
except urllib.error.HTTPError:
    exp = post("experiments/create", {"name": "castellan-assistant-exploratory"})["experiment_id"]
now = int(time.time() * 1000)
run = post("runs/create", {"experiment_id": exp, "start_time": now,
           "tags": [{"key": "mlflow.runName", "value": "synthetic-example"},
                    {"key": "run_class", "value": "exploratory"}, {"key": "synthetic", "value": "true"}]})["run"]["info"]["run_id"]
post("runs/log-batch", {"run_id": run, "metrics": [{"key": "synthetic_score", "value": 0.5, "timestamp": now, "step": 0}]})
post("runs/update", {"run_id": run, "status": "FINISHED", "end_time": int(time.time() * 1000)})
print(exp, run)
PYEOF
```

Benchmarks (only when Ray asks; they need the eval database and are not run on PRs):

```bash
PYTHONPATH=$PWD/src $PY -m scripts.proto_bench_paired --canary --candidate-sha "$(git rev-parse HEAD)" \
    --output <new-directory>/<new-file.json> --qualification
PYTHONPATH=$PWD/src $PY scripts/proto_bench.py --canary --qualification
# add --no-mlflow to skip logging entirely
```

Paired benchmark notes:

- Run it as a module (`-m scripts.proto_bench_paired`). Running the file path
  `scripts/proto_bench_paired.py` fails with `ModuleNotFoundError: No module named 'scripts'`.
- `--candidate-sha` must be the full id of the checked-out `HEAD`, and no tracked file may be
  modified. Otherwise the script exits with `ERROR: candidate sha ... does not match HEAD ...`
  (or `modified tracked files`). The default is the accepted MVP
  `9a29df580f0629de7e47cb2d8ddb59a9c2783fc6`, so on any other commit you must pass it.
  This replaced the old hard pin `HEAD == 9a29df58`. The original script bytes are preserved
  at commit `f0a231e` (`git show f0a231e:scripts/proto_bench_paired.py`).
- The results `meta.candidate_sha` and the MLflow `git_commit` are the real `HEAD` that ran.
  `meta.accepted_reference_sha` keeps the accepted MVP id for reference.
- `--embed-cache` defaults to `~/castellan-mlflow/models`. Any path that resolves inside
  `~/.hermes` (symlinks included) is refused. The old cache `~/.hermes/hermes-librarian/models`
  is no longer used. The model id and snapshot revision are recorded in `meta` and in MLflow
  (`embedding_model_id`, `embedding_model_revision`).
- The paired script reads the eval clone `hermes_memory_eval_lme500_v30_9a29df58` on port 5453
  (a V30 clone of the frozen V25 corpus) through its read-only role. `scripts/proto_bench.py`
  defaults to `hermes_memory_eval_lme500_v25` on port 5453 instead.
- The output directory must exist; the script refuses to overwrite an existing file.

Lifecycle (never move aliases yourself):

```bash
$PY scripts/castellan_mlflow_registry.py register-challenger --run-id <run> --label <label> --git-commit <sha>
$PY scripts/castellan_mlflow_registry.py promote --version <n>            # shows the comparison, moves nothing
```

## 7. Champion, challenger, versions, lineage

- Each Castellan version is a registered version with lineage tags: `git_commit`,
  `dataset_sha256`, `results_sha256`, `results_run_id`, `logged_model_id`.
- `champion` = the current behavioral reference (`9a29df58`). `challenger` = a candidate
  proposed to replace it.
- Only Ray promotes. `promote` moves aliases only with `--confirm castellan`, which is given
  only after Ray's explicit yes. Logging a run never moves an alias.

## 8. Hard limits

- Never touch Postgres ports 5450, 5452 or 5461, or `~/.hermes`.
- Never read, print or copy credentials, tokens or password files.
- Never write to Tokyo Eye's MLflow (port 5000); reads are fine.
- Never push to `main`, merge, open or merge PRs, or create, move or delete tags.
- No paid model API calls. Free and local only unless Ray approves a cost.
- Never put raw dataset text, model answers, embeddings or owner ids in MLflow, files you commit,
  or chat. Ids, hashes and scores only.
- Never move `champion` or `challenger` aliases without Ray's explicit yes.
- Do not delete or overwrite existing runs, results files or worktrees; ask first.
- Exploratory work goes in `castellan-assistant-exploratory` or
  `castellan-benchmarks-exploratory`, never in `castellan-benchmarks` or the history experiment.

## 9. Reporting to Ray

Keep it short and plain. Lead with the answer. Give every number with its source (run id,
metric name, or file path) and its denominator. Separate measured, historical, replayed,
projected and synthetic values. Say what was not run.
