#!/usr/bin/env bash
# Local demo of the admin console against the scripted fixture worker (synthetic data only).
# `e2e/demo.sh start` serves the production build (run `pnpm build` first) on 127.0.0.1:3198 and
# keeps the seeded admin signed in across restarts; `e2e/demo.sh stop` ends both servers.
# Sign in once as admin@agentwatch.test / admin-password-TEST-1.
set -euo pipefail
cd "$(dirname "$0")/.."
API_PORT=8198
WEB_PORT=3198

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

stop_servers() {
  pkill -f "e2e/fixture-api.ts" || true
  pkill -f "next start --port $WEB_PORT" || true
  # Wait until both ports are free. A server of another run (the Playwright suite uses the same
  # ports) that is still shutting down would otherwise answer in place of the one started here.
  for _ in $(seq 1 40); do
    if port_free $API_PORT && port_free $WEB_PORT; then return 0; fi
    sleep 0.25
  done
  echo "ports $API_PORT and $WEB_PORT are still in use" >&2
  exit 1
}

case "${1:-}" in
  start)
    stop_servers
    FIXTURE_API_PORT=$API_PORT FIXTURE_DEV_SESSION=1 \
      nohup node --import tsx e2e/fixture-api.ts >/tmp/agentwatch-demo-api.log 2>&1 &
    until curl -fs "http://127.0.0.1:$API_PORT/v1/live/runs" >/dev/null; do sleep 0.5; done
    AGENTWATCH_API_URL="http://127.0.0.1:$API_PORT" AGENTWATCH_WEB_AUTH=required \
      AGENTWATCH_SERVICE_TOKEN= \
      nohup pnpm exec next start --port $WEB_PORT --hostname 127.0.0.1 \
      >/tmp/agentwatch-demo-web.log 2>&1 &
    until curl -fs -o /dev/null "http://127.0.0.1:$WEB_PORT/login"; do sleep 0.5; done
    # The fixed admin session must be accepted, or this is not the server started above.
    curl -fs -H "Authorization: Bearer aw_sess_TEST_DEV_ADMIN" \
      "http://127.0.0.1:$API_PORT/v1/auth/me" >/dev/null \
      || { echo "the kept admin session is not accepted" >&2; exit 1; }
    echo "Open http://127.0.0.1:$WEB_PORT/login"
    ;;
  stop)
    stop_servers
    ;;
  *)
    echo "usage: e2e/demo.sh start|stop" >&2
    exit 2
    ;;
esac
