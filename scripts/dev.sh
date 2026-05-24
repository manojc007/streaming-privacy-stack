#!/usr/bin/env bash
set -e

# Start FastAPI in background
(cd apps/api && python -m uvicorn main:app --reload --port 8000) &
API_PID=$!

# Start Next.js
(cd apps/web && npm run dev) &
WEB_PID=$!

# Cleanup on exit
trap "kill $API_PID $WEB_PID 2>/dev/null" EXIT
wait
