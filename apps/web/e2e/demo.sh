#!/usr/bin/env bash
# Local demo of the admin console against the scripted fixture worker (synthetic data only).
# `e2e/demo.sh start` serves the app with hot reload (`next dev`: save a file and the page updates,
# no rebuild) on two ports and signs every browser in, so there is no sign-in step: 127.0.0.1:3198 is
# the platform admin and 127.0.0.1:3398 is an enterprise member of Acme Research (demo.member@acme.test),
# through a small proxy (e2e/demo-autologin-proxy.ts) in front of the web server that sets the
# account's session cookie. It also seeds synthetic runs and a profile (e2e/demo-seed.ts). Each of the three servers runs under a restart loop, so one that
# crashes comes back within a second. `DEMO_MODE=prod e2e/demo.sh start` serves the production
# build instead (run `pnpm build` first). `DEMO_AUTOLOGIN=0 e2e/demo.sh start` turns the
# autologin off to try the sign-in page by hand (admin@agentwatch.test / admin-password-TEST-1).
# `e2e/demo.sh stop` ends the restart loops and all three servers. The Playwright suite uses
# other ports (e2e/fixture-control.ts), so running it does not disturb the demo; the fixture
# worker keeps its data in memory, so a restart of it resets anything created by hand.
set -euo pipefail
cd "$(dirname "$0")/.."
API_PORT=8198
WEB_PORT=3198
MEMBER_PORT=3398
# The web server itself; the proxy owns WEB_PORT.
UPSTREAM_PORT=3298

PID_FILE=/tmp/agentwatch-demo.pids

# The dataset is DVC-tracked and so not in a git worktree. Data quality reads it from
# AGENTWATCH_DATASET_DIR; when that is unset, use the main checkout's data/datasets if it has one.
if [ -z "${AGENTWATCH_DATASET_DIR:-}" ]; then
  main_checkout="$(git worktree list --porcelain | awk '/^worktree /{print substr($0, 10); exit}')"
  if [ -d "$main_checkout/data/datasets" ]; then
    export AGENTWATCH_DATASET_DIR="$main_checkout/data/datasets"
  fi
fi

# Runs a command again a second after it exits, until `stop` ends the loop recorded in PID_FILE.
keep_alive() {
  local log="$1"; shift
  (
    while :; do
      "$@" >>"$log" 2>&1
      status=$?
      echo "[demo] $(date +%T) $1 exited with status $status; restarting" >>"$log"
      sleep 1
    done
  ) </dev/null >/dev/null 2>&1 &
  echo $! >>"$PID_FILE"
}

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

stop_servers() {
  # The restart loops first, or they would bring the servers straight back.
  if [ -f "$PID_FILE" ]; then
    while read -r loop; do kill "$loop" 2>/dev/null || true; done <"$PID_FILE"
    rm -f "$PID_FILE"
  fi
  # Whatever listens on the demo's own ports, found by port: a renamed process (`next-server`)
  # would not match a command-line pattern, and a pattern could match another project's server.
  for port in $API_PORT $WEB_PORT $MEMBER_PORT $UPSTREAM_PORT; do
    lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null || true
  done
  # Wait until both ports are free. A server of another run (the Playwright suite uses the same
  # ports) that is still shutting down would otherwise answer in place of the one started here.
  for _ in $(seq 1 40); do
    if port_free $API_PORT && port_free $WEB_PORT && port_free $MEMBER_PORT && port_free $UPSTREAM_PORT; then return 0; fi
    sleep 0.25
  done
  echo "ports $API_PORT, $WEB_PORT, $MEMBER_PORT and $UPSTREAM_PORT are still in use" >&2
  exit 1
}

case "${1:-}" in
  start)
    stop_servers
    : >/tmp/agentwatch-demo-api.log
    : >/tmp/agentwatch-demo-web.log
    : >/tmp/agentwatch-demo-proxy.log
    FIXTURE_API_PORT=$API_PORT FIXTURE_DEV_SESSION=1 \
      keep_alive /tmp/agentwatch-demo-api.log bash e2e/demo-api.sh
    until curl -fs "http://127.0.0.1:$API_PORT/v1/live/runs" >/dev/null; do sleep 0.5; done
    # A production build refuses to write invite links without a trusted public origin.
    if [ "${DEMO_MODE:-dev}" = "prod" ]; then web_command=start; else web_command=dev; fi
    AGENTWATCH_API_URL="http://127.0.0.1:$API_PORT" AGENTWATCH_WEB_AUTH=required \
      AGENTWATCH_WEB_PUBLIC_URL="http://127.0.0.1:$WEB_PORT" \
      AGENTWATCH_SERVICE_TOKEN= \
      keep_alive /tmp/agentwatch-demo-web.log \
      pnpm exec next $web_command --port $UPSTREAM_PORT --hostname 127.0.0.1
    until curl -fs -o /dev/null "http://127.0.0.1:$UPSTREAM_PORT/login"; do sleep 0.5; done
    PROXY_LISTEN_PORT=$WEB_PORT PROXY_MEMBER_LISTEN_PORT=$MEMBER_PORT \
      PROXY_UPSTREAM_PORT=$UPSTREAM_PORT \
      keep_alive /tmp/agentwatch-demo-proxy.log node --import tsx e2e/demo-autologin-proxy.ts
    until curl -fs -o /dev/null "http://127.0.0.1:$WEB_PORT/login"; do sleep 0.5; done
    # The fixed admin session must be accepted, or this is not the server started above.
    curl -fs -H "Authorization: Bearer aw_sess_TEST_DEV_ADMIN" \
      "http://127.0.0.1:$API_PORT/v1/auth/me" >/dev/null \
      || { echo "the kept admin session is not accepted" >&2; exit 1; }
    until curl -fs -o /dev/null "http://127.0.0.1:$MEMBER_PORT/login"; do sleep 0.5; done
    curl -fs -H "Authorization: Bearer aw_sess_TEST_DEV_MEMBER" \
      "http://127.0.0.1:$API_PORT/v1/auth/me" >/dev/null \
      || { echo "the kept member session is not accepted" >&2; exit 1; }
    # The worker seeds its synthetic data once it is up (e2e/demo-api.sh); wait for it to show.
    for _ in $(seq 1 120); do
      curl -fs -H "Authorization: Bearer aw_sess_TEST_DEV_ADMIN" \
        "http://127.0.0.1:$API_PORT/v1/admin/enterprises" | grep -q '"run_count":[1-9]' && break
      sleep 0.5
    done
    echo "Admin:    http://127.0.0.1:$WEB_PORT/admin/overview (no sign-in needed)"
    echo "Member:   http://127.0.0.1:$MEMBER_PORT/ (no sign-in needed; Acme Research)"
    ;;
  stop)
    stop_servers
    ;;
  *)
    echo "usage: e2e/demo.sh start|stop" >&2
    exit 2
    ;;
esac
