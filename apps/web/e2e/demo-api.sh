#!/usr/bin/env bash
# The local demo's scripted worker plus its synthetic data. `e2e/demo.sh` runs this under a restart
# loop, so whenever the worker exits and comes back (its data is in memory), the data is seeded
# again and the demo never shows an empty enterprise. Run it only through `e2e/demo.sh start`.
set -uo pipefail
cd "$(dirname "$0")/.."
: "${FIXTURE_API_PORT:?}"
node --import tsx e2e/fixture-api.ts &
worker=$!
trap 'kill "$worker" 2>/dev/null' EXIT
until curl -fs "http://127.0.0.1:$FIXTURE_API_PORT/v1/live/runs" >/dev/null; do
  kill -0 "$worker" 2>/dev/null || exit 1
  sleep 0.5
done
E2E_IDENTITY_CONTROL_URL="http://127.0.0.1:$FIXTURE_API_PORT/__control" \
  node --import tsx e2e/demo-seed.ts
wait "$worker"
exit $?
