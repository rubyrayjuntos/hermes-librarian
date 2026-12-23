# Castellan MLflow: server, history, logger, registry

Tooling for issues #381, #400, #401 and #402. The Assistant guide is `AGENTS.md` in this folder.

## Server (Castellan-only, MLflow 3.19.0)

Installed in `~/castellan-mlflow` (venv, SQLite `db/castellan_mlflow.db`, proxied artifacts in
`artifacts/`, logs in `logs/`). Bound to 127.0.0.1:5001 only, telemetry disabled, no autostart.

```bash
~/castellan-mlflow/bin/start.sh
~/castellan-mlflow/bin/status.sh
~/castellan-mlflow/bin/stop.sh
```

UI: http://127.0.0.1:5001

## Scripts

| Script | Purpose |
|---|---|
| `scripts/castellan_mlflow_history.py` | Idempotent copy of Tokyo Eye experiment 33 (read-only) plus the accepted MVP paired result into `castellan-benchmarks-history` |
| `scripts/castellan_mlflow_log.py` | Shared logger used by `scripts/proto_bench.py` and `scripts/proto_bench_paired.py`; also a CLI for replaying a saved results file |
| `scripts/castellan_mlflow_registry.py` | Register versions with lineage, register a challenger, compare, promote (needs `--confirm castellan` after Ray's yes), show |

All three use only the Python standard library and talk to MLflow over HTTP.
