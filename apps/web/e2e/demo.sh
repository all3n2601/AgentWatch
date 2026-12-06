#!/usr/bin/env bash
# Local demo of the admin console against the scripted fixture worker (synthetic data only).
# `e2e/demo.sh start` serves the production build (run `pnpm build` first) on 127.0.0.1:3198 and
# keeps the seeded admin signed in across restarts; `e2e/demo.sh stop` ends both servers.
# Sign in once as admin@agentwatch.test / admin-password-TEST-1.
set -euo pipefail
cd "$(dirname "$0")/.."
API_PORT=8198
WEB_PORT=3198

case "${1:-}" in
  start)
    FIXTURE_API_PORT=$API_PORT FIXTURE_DEV_SESSION=1 \
      nohup node --import tsx e2e/fixture-api.ts >/tmp/agentwatch-demo-api.log 2>&1 &
    until curl -fs "http://127.0.0.1:$API_PORT/v1/live/runs" >/dev/null; do sleep 0.5; done
    AGENTWATCH_API_URL="http://127.0.0.1:$API_PORT" AGENTWATCH_WEB_AUTH=required \
      AGENTWATCH_SERVICE_TOKEN= \
      nohup pnpm exec next start --port $WEB_PORT --hostname 127.0.0.1 \
      >/tmp/agentwatch-demo-web.log 2>&1 &
    until curl -fs -o /dev/null "http://127.0.0.1:$WEB_PORT/login"; do sleep 0.5; done
    echo "Open http://127.0.0.1:$WEB_PORT/login"
    ;;
  stop)
    pkill -f "e2e/fixture-api.ts" || true
    pkill -f "next start --port $WEB_PORT" || true
    ;;
  *)
    echo "usage: e2e/demo.sh start|stop" >&2
    exit 2
    ;;
esac
