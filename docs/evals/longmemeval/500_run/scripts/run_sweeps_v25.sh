#!/usr/bin/env bash
# Sprint 3 sweeps: answer + judge over the 500 on the reused V25 eval database, then summarize.
# Tracked copy (Sprint 4c) of the local, gitignored artifacts/baseline-v25/run_sweeps_v25.sh.
# Fix: the summary step used to cd into "$REPO_ROOT_FOR_SUMMARY", which nothing set; it now
# resolves the repository root with git from this script's own directory.
# Holds no secret: the DB password is read from the eval container and OPENROUTER_API_KEY from the
# one line in ~/.hermes/.env, both only into this process's env. Nothing else from that .env is
# loaded (it holds the production DSN). These calls are PAID (OpenRouter); run only when approved.
set -u
set +x
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "$HERE" rev-parse --show-toplevel)" || { echo "not inside a git checkout"; exit 2; }
RUN="${LME_RUN_DIR:-$REPO_ROOT/docs/evals/longmemeval/500_run}"
A="${LME_ARTIFACT_DIR:-$RUN/artifacts/baseline-v25}"
EVAL_CONTAINER="${LME_EVAL_CONTAINER:-hermes-eval-lme500-v102}"
EVAL_DB="${LME_EVAL_DB:-hermes_memory_eval_lme500_v25}"
case "$EVAL_DB" in *_eval*) ;; *) echo "refusing a database without _eval in its name"; exit 2 ;; esac
export LME_DATASET_PATH="${LME_DATASET_PATH:-$HOME/Documents/Codex/LongMemEval/data/longmemeval_s_cleaned.json}"
DEFAULT_MACHINE="Ray's Quadro T1000 4 GB"
export LME_MACHINE="${LME_MACHINE:-$DEFAULT_MACHINE}"
export LME_ARTIFACT_DIR="$A"
export LME_INGEST_CHECKPOINT="${LME_INGEST_CHECKPOINT:-$RUN/artifacts/full-c3-v25/lme_full_ingest_checkpoint.json}"
export HERMES_HOME="$A/empty_hermes_home"
unset HYBRID_AGE_EMBED_URL HYBRID_AGE_DSN_DEFAULT
HERMES_PG_PASSWORD="$(docker exec "$EVAL_CONTAINER" printenv POSTGRES_PASSWORD)"
[ -n "$HERMES_PG_PASSWORD" ] || { echo "no password from eval container"; exit 3; }
export HYBRID_AGE_DSN="postgres://hermes:${HERMES_PG_PASSWORD}@127.0.0.1:5453/${EVAL_DB}"
unset HERMES_PG_PASSWORD
OPENROUTER_API_KEY="$(grep -m1 '^OPENROUTER_API_KEY=' "$HOME/.hermes/.env" | cut -d= -f2- | sed -e 's/^["'"'"']//' -e 's/["'"'"']$//')"
[ -n "$OPENROUTER_API_KEY" ] || { echo "no OPENROUTER_API_KEY"; exit 3; }
export OPENROUTER_API_KEY
# Query embedding uses CUDA when the nvidia wheels are present (same libs the ingest embed server used).
NV="${LME_NVIDIA_DIR:-$HOME/miniconda3/lib/python3.13/site-packages/nvidia}"
if [ -d "$NV" ]; then
  NVLIBS="$(ls -d "$NV"/*/lib | tr '\n' ':')"
  export LD_LIBRARY_PATH="${NVLIBS}${LD_LIBRARY_PATH:-}"
fi
# Sweeps use the cheaper judge (openai/gpt-4o-mini). Judged files get a __judge-<slug> suffix,
# so they never collide with the gpt-4o baseline judgments. Override: SWEEP_JUDGE_MODEL=...
JUDGE="${SWEEP_JUDGE_MODEL:-openai/gpt-4o-mini}"
mkdir -p "$A"
cd "$RUN"
ARMS="${SWEEP_ARMS:-vector_k_24 vector_k_48 combined_k48 hybrid cap_2000 cap_4000}"
date -u +%FT%TZ > "$A/sweeps_started.txt"
for cond in ${SWEEP_CONDITIONS-tiered_off}; do
  python3 scripts/lme_generate_tiered.py --condition "$cond" >> "$A/sweep_$cond.log" 2>&1
  python3 scripts/lme_judge.py --condition "$cond" --judge-model "$JUDGE" >> "$A/sweep_${cond}_judge.log" 2>&1
done
for arm in $ARMS; do
  python3 scripts/lme_generate_tiered.py --arm "$arm" --answer-cap-usd "${ANSWER_CAP_USD:-15}" >> "$A/sweep_$arm.log" 2>&1
  python3 scripts/lme_judge.py --arm "$arm" --judge-model "$JUDGE" >> "$A/sweep_${arm}_judge.log" 2>&1
  echo "$arm done $(date -u +%FT%TZ)" >> "$A/sweeps_progress.txt"
done
cd "$REPO_ROOT"
PYTHONPATH=src python3 -m scripts.eval_sweep_arms summarize --artifact-dir "$A" \
  --out "$A/sprint3_sweeps_report.json" --git-sha "$(git rev-parse HEAD)" \
  --answer-model anthropic/claude-sonnet-5 --judge-model "$JUDGE (arms) / openai/gpt-4o-2024-08-06 (baseline)" --judge-file-model "$JUDGE" --baseline-judge-file-model "${SWEEP_BASELINE_JUDGE:-$JUDGE}" \
  --machine "$LME_MACHINE"
date -u +%FT%TZ > "$A/sweeps_finished.txt"
touch "$A/sweeps_done.flag"
