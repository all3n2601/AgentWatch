#!/usr/bin/env bash
# Local demo of the admin console against the scripted fixture worker (synthetic data only).
# `e2e/demo.sh start` serves the production build (run `pnpm build` first) on 127.0.0.1:3198 and
# signs every browser in as the seeded admin, so there is no sign-in step: a small proxy
# (e2e/demo-autologin-proxy.ts) in front of the web server sets the admin's session cookie.
# `DEMO_AUTOLOGIN=0 e2e/demo.sh start` turns that off to try the sign-in page by hand
# (admin@agentwatch.test / admin-password-TEST-1). `e2e/demo.sh stop` ends all three servers.
set -euo pipefail
cd "$(dirname "$0")/.."
API_PORT=8198
WEB_PORT=3198
# The web server itself; the proxy owns WEB_PORT.
UPSTREAM_PORT=3298

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

stop_servers() {
  pkill -f "e2e/fixture-api.ts" || true
  pkill -f "next start --port $UPSTREAM_PORT" || true
  pkill -f "e2e/demo-autologin-proxy.ts" || true
  # Wait until both ports are free. A server of another run (the Playwright suite uses the same
  # ports) that is still shutting down would otherwise answer in place of the one started here.
  for _ in $(seq 1 40); do
    if port_free $API_PORT && port_free $WEB_PORT && port_free $UPSTREAM_PORT; then return 0; fi
    sleep 0.25
  done
  echo "ports $API_PORT, $WEB_PORT and $UPSTREAM_PORT are still in use" >&2
  exit 1
}

case "${1:-}" in
  start)
    stop_servers
    FIXTURE_API_PORT=$API_PORT FIXTURE_DEV_SESSION=1 \
      nohup node --import tsx e2e/fixture-api.ts >/tmp/agentwatch-demo-api.log 2>&1 &
    until curl -fs "http://127.0.0.1:$API_PORT/v1/live/runs" >/dev/null; do sleep 0.5; done
    # A production build refuses to write invite links without a trusted public origin.
    AGENTWATCH_API_URL="http://127.0.0.1:$API_PORT" AGENTWATCH_WEB_AUTH=required \
      AGENTWATCH_WEB_PUBLIC_URL="http://127.0.0.1:$WEB_PORT" \
      AGENTWATCH_SERVICE_TOKEN= \
      nohup pnpm exec next start --port $UPSTREAM_PORT --hostname 127.0.0.1 \
      >/tmp/agentwatch-demo-web.log 2>&1 &
    until curl -fs -o /dev/null "http://127.0.0.1:$UPSTREAM_PORT/login"; do sleep 0.5; done
    PROXY_LISTEN_PORT=$WEB_PORT PROXY_UPSTREAM_PORT=$UPSTREAM_PORT \
      nohup node --import tsx e2e/demo-autologin-proxy.ts >/tmp/agentwatch-demo-proxy.log 2>&1 &
    until curl -fs -o /dev/null "http://127.0.0.1:$WEB_PORT/login"; do sleep 0.5; done
    # The fixed admin session must be accepted, or this is not the server started above.
    curl -fs -H "Authorization: Bearer aw_sess_TEST_DEV_ADMIN" \
      "http://127.0.0.1:$API_PORT/v1/auth/me" >/dev/null \
      || { echo "the kept admin session is not accepted" >&2; exit 1; }
    echo "Open http://127.0.0.1:$WEB_PORT/admin/overview (no sign-in needed)"
    ;;
  stop)
    stop_servers
    ;;
  *)
    echo "usage: e2e/demo.sh start|stop" >&2
    exit 2
    ;;
esac
