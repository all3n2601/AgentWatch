#!/usr/bin/env bash
# Finishes the retrain chain: finds the Model pipeline run the monitor just dispatched, waits for
# it to finish and, only if it succeeded, dispatches the Deploy model workflow for each lane.
#
# Why this exists: GitHub does not fire `workflow_run` for a run that was created with the
# workflow's GITHUB_TOKEN, so the deploy workflow's own trigger never sees the pipeline run the
# `retrain` job starts. A pipeline run a person starts, or a push, still triggers it as before.
#
# Run from the `retrain` job of .github/workflows/monitor-model.yaml, after `gh workflow run
# model.yaml`. Inputs (environment): GH_TOKEN and GH_REPO for gh, DISPATCHED_AT (UTC, whole
# seconds, `YYYY-MM-DDTHH:MM:SSZ`, taken just before the dispatch), and these optional bounds in
# seconds (the defaults are the production values; a test shortens them):
#   FIND_TIMEOUT_SECONDS (120)   FIND_INTERVAL_SECONDS (10)
#   POLL_TIMEOUT_SECONDS (3000)  POLL_INTERVAL_SECONDS (60)
#
# It appends `outcome=` (and `pipeline_run_id=` once found) to $GITHUB_OUTPUT, where outcome is
# `success` (the deploys were dispatched), `not_found`, `poll_timeout`, `deploy_dispatch_failed` or
# the pipeline run's own conclusion. Exit status: 0 when the chain ended in a state that needs no
# attention from this job (including a failed or cancelled pipeline run, which the pipeline reports
# itself, and a run that never appeared, which only warns), 1 when the wait ran out or a deploy
# could not be dispatched.
set -euo pipefail

FIND_TIMEOUT_SECONDS="${FIND_TIMEOUT_SECONDS:-120}"
FIND_INTERVAL_SECONDS="${FIND_INTERVAL_SECONDS:-10}"
POLL_TIMEOUT_SECONDS="${POLL_TIMEOUT_SECONDS:-3000}"
POLL_INTERVAL_SECONDS="${POLL_INTERVAL_SECONDS:-60}"
OUTPUT_FILE="${GITHUB_OUTPUT:-/dev/null}"
# Candidate first: it is the cheaper lane to find a problem on. Both deploys are safe to dispatch
# whatever the retrain produced: an automatic decision skips a service that is pinned or already
# serves the newest version, and the candidate lane skips a model that is not eligible.
DEPLOY_LANES=(candidate production)

fail_setup() {
  echo "redeploy-after-retrain: $1" >&2
  exit 2
}

[[ "${DISPATCHED_AT:-}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] \
  || fail_setup "DISPATCHED_AT must be a UTC time like 2026-12-07T12:00:00Z"
for name in FIND_TIMEOUT_SECONDS POLL_TIMEOUT_SECONDS; do
  [[ "${!name}" =~ ^[0-9]+$ ]] || fail_setup "$name must be a whole number of seconds"
done
for name in FIND_INTERVAL_SECONDS POLL_INTERVAL_SECONDS; do
  [[ "${!name}" =~ ^[0-9]+(\.[0-9]+)?$ ]] || fail_setup "$name must be a number of seconds"
done

report() {
  echo "outcome=$1" >> "$OUTPUT_FILE"
}

# Prints the id of the newest Model pipeline dispatch created at or after DISPATCHED_AT (the
# createdAt values are all `...Z` UTC strings, so they compare as text). The run may take a few
# seconds to appear, and a failed listing is retried until the deadline.
find_run() {
  local deadline=$((SECONDS + FIND_TIMEOUT_SECONDS)) listing id
  while :; do
    if listing=$(gh run list --workflow model.yaml --event workflow_dispatch --branch main \
      --limit 5 --json databaseId,createdAt,status) \
      && id=$(jq -r --arg since "$DISPATCHED_AT" \
        '[.[] | select(.createdAt >= $since)] | sort_by(.createdAt) | last | .databaseId // empty' \
        <<< "$listing"); then
      # The id goes into a command line only after it is known to be digits.
      if [[ "$id" =~ ^[0-9]+$ ]]; then
        echo "$id"
        return 0
      fi
    else
      echo "Could not list the Model pipeline runs; retrying." >&2
    fi
    if ((SECONDS >= deadline)); then return 1; fi
    sleep "$FIND_INTERVAL_SECONDS"
  done
}

# Prints the conclusion of the run once it has completed; returns 1 when the deadline passes first.
# A failed `gh run view` is treated as transient and retried at the next poll.
wait_for_run() {
  local run_id=$1 deadline=$((SECONDS + POLL_TIMEOUT_SECONDS)) view status conclusion
  while :; do
    if view=$(gh run view "$run_id" --json status,conclusion) \
      && status=$(jq -r '.status // ""' <<< "$view") \
      && conclusion=$(jq -r '.conclusion // ""' <<< "$view"); then
      if [ "$status" = "completed" ]; then
        if [[ "$conclusion" =~ ^[a-z_]+$ ]]; then
          echo "$conclusion"
        else
          echo "unknown"
        fi
        return 0
      fi
      echo "Model pipeline run ${run_id} is ${status:-in an unknown state}; waiting." >&2
    else
      echo "Could not read Model pipeline run ${run_id}; retrying." >&2
    fi
    if ((SECONDS >= deadline)); then return 1; fi
    sleep "$POLL_INTERVAL_SECONDS"
  done
}

if ! run_id=$(find_run); then
  echo "::warning::The Model pipeline run started by the retrain did not appear within ${FIND_TIMEOUT_SECONDS} seconds; no deploy is dispatched."
  report not_found
  exit 0
fi
echo "pipeline_run_id=${run_id}" >> "$OUTPUT_FILE"
echo "Waiting for Model pipeline run ${run_id}."

if ! conclusion=$(wait_for_run "$run_id"); then
  echo "::error::Model pipeline run ${run_id} did not finish within ${POLL_TIMEOUT_SECONDS} seconds; no deploy is dispatched."
  report poll_timeout
  exit 1
fi
if [ "$conclusion" != "success" ]; then
  echo "::warning::Model pipeline run ${run_id} ended with ${conclusion}; no deploy is dispatched."
  report "$conclusion"
  exit 0
fi

dispatch_failed=false
for lane in "${DEPLOY_LANES[@]}"; do
  if gh workflow run deploy-model.yaml --ref main -f "lane=${lane}" -f automatic=true; then
    echo "Dispatched the deploy for the ${lane} lane."
  else
    echo "::error::Could not dispatch the deploy for the ${lane} lane."
    dispatch_failed=true
  fi
done
if [ "$dispatch_failed" = "true" ]; then
  report deploy_dispatch_failed
  exit 1
fi
report success
