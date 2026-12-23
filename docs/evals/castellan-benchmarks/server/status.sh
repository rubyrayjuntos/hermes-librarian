#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
pid=$(cat "$PIDFILE" 2>/dev/null || true)
code=$(curl -s -o /dev/null -w '%{http_code}' "$CASTELLAN_MLFLOW_URI/health" || true)
echo "pid=${pid:-none} health_http=$code url=$CASTELLAN_MLFLOW_URI"
ss -ltn | grep ":$CASTELLAN_MLFLOW_PORT " || true
