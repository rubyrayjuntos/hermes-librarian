#!/usr/bin/env bash
# Start the Castellan-only MLflow server on 127.0.0.1:5001 (SQLite + proxied local artifacts).
set -euo pipefail
source "$(dirname "$0")/common.sh"
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "already running (pid $(cat "$PIDFILE")) at $CASTELLAN_MLFLOW_URI"; exit 0
fi
if ss -ltn | grep -q "$CASTELLAN_MLFLOW_HOST:$CASTELLAN_MLFLOW_PORT "; then
  echo "port $CASTELLAN_MLFLOW_PORT is already in use by another process" >&2; exit 1
fi
cd "$CASTELLAN_MLFLOW_HOME"
export MLFLOW_DISABLE_TELEMETRY=true
export DO_NOT_TRACK=true
export MLFLOW_DISABLE_AGENT_HINT=1
setsid nohup "$CASTELLAN_MLFLOW_HOME/venv/bin/mlflow" server \
  --backend-store-uri "sqlite:///$CASTELLAN_MLFLOW_HOME/db/castellan_mlflow.db" \
  --registry-store-uri "sqlite:///$CASTELLAN_MLFLOW_HOME/db/castellan_mlflow.db" \
  --serve-artifacts --artifacts-destination "$CASTELLAN_MLFLOW_HOME/artifacts" \
  --host "$CASTELLAN_MLFLOW_HOST" --port "$CASTELLAN_MLFLOW_PORT" --workers 1 \
  > "$CASTELLAN_MLFLOW_HOME/logs/server.log" 2>&1 < /dev/null &
echo $! > "$PIDFILE"
for i in $(seq 1 60); do
  if curl -fsS "$CASTELLAN_MLFLOW_URI/health" >/dev/null 2>&1; then
    echo "started (pid $(cat "$PIDFILE")) at $CASTELLAN_MLFLOW_URI"; exit 0
  fi
  sleep 1
done
echo "server did not become healthy; see logs/server.log" >&2; exit 1
