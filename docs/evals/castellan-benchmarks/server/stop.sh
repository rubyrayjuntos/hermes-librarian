#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  pid=$(cat "$PIDFILE"); kill -- -"$pid" 2>/dev/null || kill "$pid"
  for i in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  rm -f "$PIDFILE"; echo "stopped"
else
  rm -f "$PIDFILE"; echo "not running"
fi
