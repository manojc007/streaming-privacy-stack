#!/usr/bin/env bash
set -e

API_LOG=/tmp/spstack-api.log
WEB_LOG=/tmp/spstack-web.log

echo "api log: $API_LOG"
echo "web log: $WEB_LOG"
echo "tail -f either file to follow output"

(cd apps/api && .venv/bin/python -m uvicorn main:app --reload --port 8000) > "$API_LOG" 2>&1 &
API_PID=$!

(cd apps/web && npm run dev) > "$WEB_LOG" 2>&1 &
WEB_PID=$!

trap "kill $API_PID $WEB_PID 2>/dev/null" EXIT
wait
