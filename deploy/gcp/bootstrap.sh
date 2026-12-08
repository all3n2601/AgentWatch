#!/usr/bin/env bash
# Create the whole AgentWatch Cloud Run environment in a NEW Google Cloud project.
#
# STATUS: NOT RUN against a real fresh project. Written on 2026-12-07 from a read-only discovery of
# the existing project (agentwatch-512815) and the runbooks; exercised only in DRY_RUN mode and
# against fake gcloud/gh/openssl/curl binaries (deploy/gcp/tests/test_bootstrap.py). Every gcloud
# and gh flag below was checked against the local `--help` (gcloud 590.0.1, gh 2.102.0); the two
# REST calls (Cloud SQL users, Monitoring notification channels) are marked "unverified".
#
# Run it with bash (macOS /bin/bash 3.2 works), never with zsh, and always dry-run first:
#   DRY_RUN=true PROJECT_ID=<new-project-id> bash deploy/gcp/bootstrap.sh
#   PROJECT_ID=<new-project-id> bash deploy/gcp/bootstrap.sh
# See docs/gcp-bootstrap.md for what it creates, what the owner must still supply, cost and
# teardown.
#
# Secrets: database passwords and service tokens are generated with `openssl rand`, held only in
# shell variables (never exported), and reach gcloud, gh and curl on stdin or through a file
# descriptor, never in a command line, a file or the output.

if [ -z "${BASH_VERSION:-}" ]; then
  echo "bootstrap.sh: run this script with bash: bash deploy/gcp/bootstrap.sh" >&2
  exit 2
fi
set -euo pipefail

readonly EXISTING_PRODUCTION_PROJECT="agentwatch-512815"

# Resource names. The deploy and monitor drivers name the same constants
# (deploy/model-deploy/run.py LANE_DEPLOYMENTS, deploy/model-monitor/run.py).
readonly IMAGE_REPOSITORY="agentwatch-images"
readonly MODEL_REPOSITORY="agentwatch-models"
readonly SQL_INSTANCE="agentwatch-db"
readonly WEB_SERVICE="agentwatch-web"
readonly WORKER_SERVICE="agentwatch-worker"
readonly CANDIDATE_SERVICE="agentwatch-worker-candidate"
readonly RUN_ACCOUNT="agentwatch-run"
readonly MODEL_CI_ACCOUNT="agentwatch-model-ci"
readonly DEPLOY_ACCOUNT="agentwatch-model-deploy"
readonly MONITOR_ACCOUNT="agentwatch-model-monitor"
readonly WORKLOAD_IDENTITY_POOL="github"
readonly WORKLOAD_IDENTITY_PROVIDER="github"
readonly GITHUB_OIDC_ISSUER="https://token.actions.githubusercontent.com"
# The same mapping as the existing provider (read on 2026-12-07).
readonly GITHUB_ATTRIBUTE_MAPPING="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref"
readonly PRODUCTION_DATABASE="agentwatch"
readonly PRODUCTION_DB_USER="agentwatch"
readonly CANDIDATE_DATABASE="agentwatch_candidate"
readonly CANDIDATE_DB_USER="agentwatch_candidate"
readonly DB_PASSWORD_SECRET="agentwatch-db-password"
readonly DATABASE_URL_SECRET="agentwatch-database-url"
readonly CANDIDATE_DATABASE_URL_SECRET="agentwatch-candidate-database-url"
readonly WORKER_TOKEN_SECRET="agentwatch-worker-service-token"
readonly CANDIDATE_TOKEN_SECRET="agentwatch-candidate-worker-service-token"
readonly GITHUB_PRODUCTION_TOKEN_SECRET="AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION"
readonly GITHUB_CANDIDATE_TOKEN_SECRET="AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE"
readonly GITHUB_SLACK_SECRET="AGENTWATCH_ALERT_SLACK_WEBHOOK_URL"
readonly NOTIFICATION_CHANNEL_NAME="AgentWatch alerts"
readonly BOOTSTRAP_WORKER_TAG="bootstrap"
# openssl rand -hex 24 gives 48 hex characters; the worker requires a token of at least 16.
readonly GENERATED_SECRET_BYTES=24
readonly GENERATED_SECRET_HEX_LENGTH=48

# Time bounds for external commands, in seconds.
readonly COMMAND_TIMEOUT_SECONDS=300
readonly API_ENABLE_TIMEOUT_SECONDS=900
readonly SQL_CREATE_TIMEOUT_SECONDS=2400
readonly BUILD_TIMEOUT_SECONDS=3600
readonly REST_TIMEOUT_SECONDS=60
readonly IAM_RETRY_ATTEMPTS=5
readonly IAM_RETRY_DELAY_SECONDS=10

# The APIs this system uses. Reduced from the 42 enabled in the existing project (2026-12-07);
# sts and cloudresourcemanager are not in that list and are added here because workload identity
# token exchange and project IAM reads use them.
readonly REQUIRED_APIS="artifactregistry.googleapis.com cloudbuild.googleapis.com \
cloudresourcemanager.googleapis.com compute.googleapis.com iam.googleapis.com \
iamcredentials.googleapis.com logging.googleapis.com monitoring.googleapis.com \
run.googleapis.com secretmanager.googleapis.com serviceusage.googleapis.com \
sqladmin.googleapis.com storage.googleapis.com sts.googleapis.com"

usage() {
  cat <<'EOF'
Usage: PROJECT_ID=<new-project-id> [options] bash deploy/gcp/bootstrap.sh

Creates the AgentWatch Cloud Run environment in a NEW Google Cloud project. Idempotent: each
resource is described first and skipped when it exists, so a re-run after a failure continues.

Required:
  PROJECT_ID         the new project's id (never defaults; agentwatch-512815 is refused
                     unless ALLOW_EXISTING=true, which only fills in what is missing)

Optional:
  REGION             default us-central1
  GITHUB_REPO        default all3n2601/AgentWatch (owner/name; use your fork)
  CREATE_PROJECT     true runs `gcloud projects create` and needs BILLING_ACCOUNT;
                     default false: the project must exist with billing linked
  BILLING_ACCOUNT    XXXXXX-XXXXXX-XXXXXX, used with CREATE_PROJECT=true
  MONITORING         true adds stage 10 (notification channel, alert policies, dashboard)
  ALERT_EMAIL        recipient of the notification channel (stage 10 only)
  SKIP_GITHUB        true skips stage 9 (repository variables and secrets)
  GITHUB_OVERWRITE   true lets stage 9 replace variables and secrets that already exist with
                     other values; default false stops stage 9 before it writes anything
  ALLOW_EXISTING     true allows PROJECT_ID=agentwatch-512815 (fill in missing pieces only)
  DRY_RUN            true prints every command, runs none and needs no credentials

The active gcloud account is used (choose another with CLOUDSDK_CORE_ACCOUNT=<email>).
EOF
}

die() {
  printf 'bootstrap.sh: %s\n' "$*" >&2
  exit 1
}

PROJECT_ID="${PROJECT_ID:-}"
REGION="${REGION:-us-central1}"
GITHUB_REPO="${GITHUB_REPO:-all3n2601/AgentWatch}"
CREATE_PROJECT="${CREATE_PROJECT:-false}"
BILLING_ACCOUNT="${BILLING_ACCOUNT:-}"
MONITORING="${MONITORING:-false}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
SKIP_GITHUB="${SKIP_GITHUB:-false}"
GITHUB_OVERWRITE="${GITHUB_OVERWRITE:-false}"
ALLOW_EXISTING="${ALLOW_EXISTING:-false}"
DRY_RUN="${DRY_RUN:-false}"

case "${1:-}" in
  -h | --help)
    usage
    exit 0
    ;;
  "") ;;
  *)
    usage >&2
    die "this script takes no arguments; configure it with environment variables"
    ;;
esac

require_boolean() {
  local name="$1" value="$2"
  [[ "${value}" == "true" || "${value}" == "false" ]] || die "${name} must be true or false, not '${value}'"
}

validate_inputs() {
  if [[ -z "${PROJECT_ID}" ]]; then
    usage >&2
    die "PROJECT_ID is required (it never defaults to an existing project)"
  fi
  local name
  for name in CREATE_PROJECT MONITORING SKIP_GITHUB GITHUB_OVERWRITE ALLOW_EXISTING DRY_RUN; do
    require_boolean "${name}" "${!name}"
  done
  [[ "${PROJECT_ID}" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || die "PROJECT_ID '${PROJECT_ID}' is not a valid project id"
  [[ "${REGION}" =~ ^[a-z]+-[a-z]+[0-9]+$ ]] || die "REGION '${REGION}' is not a region name"
  [[ "${GITHUB_REPO}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "GITHUB_REPO must be owner/name"
  if [[ "${PROJECT_ID}" == "${EXISTING_PRODUCTION_PROJECT}" && "${ALLOW_EXISTING}" != "true" ]]; then
    die "refusing to run against the existing project ${EXISTING_PRODUCTION_PROJECT}: this script is for NEW projects (set ALLOW_EXISTING=true to only fill in what is missing)"
  fi
  if [[ "${CREATE_PROJECT}" == "true" ]]; then
    [[ -n "${BILLING_ACCOUNT}" ]] || die "CREATE_PROJECT=true needs BILLING_ACCOUNT"
    [[ "${BILLING_ACCOUNT}" =~ ^[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}$ ]] || die "BILLING_ACCOUNT must look like XXXXXX-XXXXXX-XXXXXX"
  fi
  if [[ -n "${ALERT_EMAIL}" ]]; then
    # No quote or backslash: the address is written into a JSON request body.
    local email_pattern='^[^@[:space:]"\\]+@[^@[:space:]"\\]+\.[^@[:space:]"\\]+$'
    [[ "${ALERT_EMAIL}" =~ ${email_pattern} ]] || die "ALERT_EMAIL is not an email address"
  fi
}

validate_inputs

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
readonly REPO_ROOT
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agentwatch-bootstrap.XXXXXX")"
readonly WORK_DIR
cleanup() {
  rm -rf "${WORK_DIR}"
  unset DB_PASSWORD DATABASE_URL_VALUE PRODUCTION_TOKEN CANDIDATE_TOKEN SQL_USER_BODY
}
trap cleanup EXIT

TIMEOUT_BIN=""
if command -v timeout >/dev/null 2>&1; then
  TIMEOUT_BIN="timeout"
elif command -v gtimeout >/dev/null 2>&1; then
  TIMEOUT_BIN="gtimeout"
fi

# Generated values, filled only when a resource is created in this run.
DB_PASSWORD=""
DATABASE_URL_VALUE=""
PRODUCTION_TOKEN=""
CANDIDATE_TOKEN=""
PROJECT_NUMBER="<project-number>"
BUILD_ACCOUNT_EMAIL="<project-number>-compute@developer.gserviceaccount.com"
NOTES=""

note() {
  # Collected for the summary; never holds a secret.
  NOTES="${NOTES}  - $*"$'\n'
}

stage() {
  printf '\n== Stage %s: %s\n' "$1" "$2"
}

show() {
  # Print a command line. Secret values are never in argv, so printing it is safe.
  local prefix="$1"
  shift
  printf '%s' "${prefix}"
  printf ' %q' "$@"
  printf '\n'
}

bounded() {
  # Run an external command with a time bound when timeout(1) exists.
  local seconds="$1"
  shift
  if [[ -n "${TIMEOUT_BIN}" ]]; then
    "${TIMEOUT_BIN}" "${seconds}" "$@"
  else
    "$@"
  fi
}

run() {
  # A command that changes something.
  show "+" "$@"
  [[ "${DRY_RUN}" == "true" ]] && return 0
  bounded "${COMMAND_TIMEOUT_SECONDS}" "$@"
}

run_long() {
  local seconds="$1"
  shift
  show "+" "$@"
  [[ "${DRY_RUN}" == "true" ]] && return 0
  bounded "${seconds}" "$@"
}

run_retry() {
  # For IAM bindings, which are idempotent; a new service account can take a moment to appear.
  show "+" "$@"
  [[ "${DRY_RUN}" == "true" ]] && return 0
  local attempt=1
  until bounded "${COMMAND_TIMEOUT_SECONDS}" "$@"; do
    if ((attempt >= IAM_RETRY_ATTEMPTS)); then
      die "failed after ${IAM_RETRY_ATTEMPTS} attempts: $1 $2 $3"
    fi
    printf '   retrying in %ss (attempt %s of %s)\n' "${IAM_RETRY_DELAY_SECONDS}" "$((attempt + 1))" "${IAM_RETRY_ATTEMPTS}"
    sleep "${IAM_RETRY_DELAY_SECONDS}"
    attempt=$((attempt + 1))
  done
}

exists() {
  # A read-only check; true when the command succeeds. Any failure reads as "missing", and the
  # create that follows then stops the script with gcloud's own error if the cause was another.
  # A dry run prints the check and treats everything as missing, so it shows the full plan.
  if [[ "${DRY_RUN}" == "true" ]]; then
    show "?" "$@"
    return 1
  fi
  bounded "${COMMAND_TIMEOUT_SECONDS}" "$@" >/dev/null 2>&1
}

read_output() {
  # A read-only command whose output is needed; prints nothing in a dry run.
  if [[ "${DRY_RUN}" == "true" ]]; then
    show "?" "$@" >&2
    return 0
  fi
  bounded "${COMMAND_TIMEOUT_SECONDS}" "$@"
}

skip() {
  printf '   exists, skipped: %s\n' "$*"
}

generate_secret_into() {
  # Fill the named variable with a new random hex value, without printing it.
  local variable="$1" value
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf '+ openssl rand -hex %s  (into %s, not shown)\n' "${GENERATED_SECRET_BYTES}" "${variable}"
    printf -v "${variable}" '%s' "dry-run-not-a-secret"
    return 0
  fi
  value="$(openssl rand -hex "${GENERATED_SECRET_BYTES}")"
  [[ "${#value}" -eq "${GENERATED_SECRET_HEX_LENGTH}" && "${value}" =~ ^[0-9a-f]+$ ]] || die "openssl rand returned an unexpected value"
  printf -v "${variable}" '%s' "${value}"
}

write_secret() {
  # Store the value of the named variable as the newest version of a Secret Manager secret,
  # creating the secret when it is missing. The value goes to gcloud on stdin only.
  # A third argument "missing" says the caller has just checked that the secret does not exist.
  local secret="$1" variable="$2" known="${3:-}"
  local command
  if [[ "${known}" != "missing" ]] && exists gcloud secrets describe "${secret}" --project="${PROJECT_ID}"; then
    command=(gcloud secrets versions add "${secret}" --project="${PROJECT_ID}" --data-file=-)
  else
    command=(gcloud secrets create "${secret}" --project="${PROJECT_ID}" --replication-policy=automatic --data-file=-)
  fi
  show "+" "${command[@]}"
  printf '   (stdin: %s, not shown)\n' "${variable}"
  [[ "${DRY_RUN}" == "true" ]] && return 0
  printf '%s' "${!variable}" | bounded "${COMMAND_TIMEOUT_SECONDS}" "${command[@]}" >/dev/null
}

rest_call() {
  # METHOD URL BODY_VARIABLE: call a Google REST API with the body read from a variable. The bearer
  # token reaches curl through file descriptor 3 and the body through stdin, so neither is in argv
  # or printed. Prints the response body on success.
  local method="$1" url="$2" body_variable="$3"
  printf '+ curl -X %s %s  (bearer token on fd 3 and body %s on stdin, not shown)\n' "${method}" "${url}" "${body_variable}" >&2
  [[ "${DRY_RUN}" == "true" ]] && return 0
  local response="${WORK_DIR}/response.json" status
  status="$(printf '%s' "${!body_variable}" | bounded "${REST_TIMEOUT_SECONDS}" curl -sS --max-time "${REST_TIMEOUT_SECONDS}" \
    -X "${method}" -H @/dev/fd/3 -H "Content-Type: application/json" --data-binary @- \
    -o "${response}" -w '%{http_code}' "${url}" \
    3< <(printf 'Authorization: Bearer %s\n' "$(bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud auth print-access-token)"))"
  if [[ "${status}" != 2* ]]; then
    # Google's error bodies carry a message and a status, never the request body.
    printf '   HTTP %s: %s\n' "${status}" "$(json_field error.message <"${response}" 2>/dev/null || true)" >&2
    rm -f "${response}"
    return 1
  fi
  cat "${response}"
  rm -f "${response}"
}

rest_get() {
  # GET a Google REST API; the bearer token reaches curl through file descriptor 3.
  local url="$1"
  printf '? curl -X GET %s  (bearer token on fd 3, not shown)\n' "${url}" >&2
  [[ "${DRY_RUN}" == "true" ]] && return 0
  bounded "${REST_TIMEOUT_SECONDS}" curl -sS --fail --max-time "${REST_TIMEOUT_SECONDS}" -H @/dev/fd/3 "${url}" \
    3< <(printf 'Authorization: Bearer %s\n' "$(bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud auth print-access-token)")
}

json_field() {
  # Print one dotted field of the JSON document on stdin (python3 is used only to parse JSON).
  python3 -I -c '
import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1].split("."):
    value = value[key]
print(value)
' "$1"
}

has_binding() {
  # KIND TARGET ROLE MEMBER: true when the IAM policy of the target grants ROLE to MEMBER.
  local kind="$1" target="$2" role="$3" member="$4"
  local policy
  case "${kind}" in
    project) policy=(gcloud projects get-iam-policy "${PROJECT_ID}") ;;
    account) policy=(gcloud iam service-accounts get-iam-policy "${target}" --project="${PROJECT_ID}") ;;
    repository) policy=(gcloud artifacts repositories get-iam-policy "${target}" --location="${REGION}" --project="${PROJECT_ID}") ;;
    bucket) policy=(gcloud storage buckets get-iam-policy "gs://${target}" --project="${PROJECT_ID}") ;;
    service) policy=(gcloud run services get-iam-policy "${target}" --region="${REGION}" --project="${PROJECT_ID}") ;;
    *) die "unknown binding kind ${kind}" ;;
  esac
  # One "role,member" line per member. `gcloud storage buckets get-iam-policy` takes no --filter
  # (checked against --help and a read-only call), so the match is made here for every kind.
  policy+=(--flatten="bindings[].members" --format="csv[no-heading](bindings.role,bindings.members)")
  if [[ "${DRY_RUN}" == "true" ]]; then
    show "?" "${policy[@]}"
    return 1
  fi
  local found
  found="$(bounded "${COMMAND_TIMEOUT_SECONDS}" "${policy[@]}" 2>/dev/null || true)"
  printf '%s\n' "${found}" | grep -Fqx "${role},${member}"
}

ensure_binding() {
  local kind="$1" target="$2" role="$3" member="$4"
  if has_binding "${kind}" "${target}" "${role}" "${member}"; then
    skip "${role} for ${member} on ${kind} ${target}"
    return 0
  fi
  case "${kind}" in
    project) run_retry gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${member}" --role="${role}" --condition=None --format=none ;;
    account) run_retry gcloud iam service-accounts add-iam-policy-binding "${target}" --project="${PROJECT_ID}" --member="${member}" --role="${role}" --format=none ;;
    repository) run_retry gcloud artifacts repositories add-iam-policy-binding "${target}" --location="${REGION}" --project="${PROJECT_ID}" --member="${member}" --role="${role}" --format=none ;;
    bucket) run_retry gcloud storage buckets add-iam-policy-binding "gs://${target}" --project="${PROJECT_ID}" --member="${member}" --role="${role}" --format=none ;;
    service) run_retry gcloud run services add-iam-policy-binding "${target}" --region="${REGION}" --project="${PROJECT_ID}" --member="${member}" --role="${role}" --format=none ;;
  esac
}

account_email() {
  printf '%s@%s.iam.gserviceaccount.com' "$1" "${PROJECT_ID}"
}

service_url() {
  # Cloud Run's deterministic URL form; the existing web service is configured with this form.
  printf 'https://%s-%s.%s.run.app' "$1" "${PROJECT_NUMBER}" "${REGION}"
}

preflight() {
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf 'DRY RUN: every command is printed ("+" would change something, "?" is a read-only check)\n'
    printf 'and none is run; every check reads as "missing" so the whole plan is shown.\n'
    return 0
  fi
  local tool
  for tool in gcloud openssl curl python3; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is required"
  done
  if [[ "${SKIP_GITHUB}" != "true" ]]; then
    command -v gh >/dev/null 2>&1 || die "gh is required (or set SKIP_GITHUB=true)"
    bounded "${COMMAND_TIMEOUT_SECONDS}" gh auth status >/dev/null 2>&1 || die "gh is not signed in: run gh auth login"
  fi
  [[ -n "${TIMEOUT_BIN}" ]] || printf 'warning: timeout(1) not found; external commands run without a time bound\n'
  local account
  account="$(bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud config get-value account 2>/dev/null || true)"
  [[ -n "${account}" ]] || die "gcloud has no active account: run gcloud auth login"
  printf 'gcloud account: %s\n' "${account}"
}

stage_project() {
  stage 1 "project and billing"
  if [[ "${CREATE_PROJECT}" == "true" ]]; then
    if exists gcloud projects describe "${PROJECT_ID}"; then
      skip "project ${PROJECT_ID}"
    else
      run gcloud projects create "${PROJECT_ID}" --name="AgentWatch"
    fi
    local billing
    billing="$(read_output gcloud billing projects describe "${PROJECT_ID}" --format="value(billingEnabled)" || true)"
    if [[ "${billing}" == "True" ]]; then
      skip "billing on ${PROJECT_ID}"
    else
      run gcloud billing projects link "${PROJECT_ID}" --billing-account="${BILLING_ACCOUNT}"
    fi
  else
    exists gcloud projects describe "${PROJECT_ID}" || [[ "${DRY_RUN}" == "true" ]] ||
      die "project ${PROJECT_ID} does not exist or is not visible (create it, or set CREATE_PROJECT=true and BILLING_ACCOUNT)"
    local billing
    billing="$(read_output gcloud billing projects describe "${PROJECT_ID}" --format="value(billingEnabled)" || true)"
    [[ "${billing}" == "True" || "${DRY_RUN}" == "true" ]] ||
      die "billing is not enabled on ${PROJECT_ID}: link a billing account first"
  fi
  if [[ "${DRY_RUN}" != "true" ]]; then
    PROJECT_NUMBER="$(read_output gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)")"
    [[ "${PROJECT_NUMBER}" =~ ^[0-9]+$ ]] || die "could not read the project number of ${PROJECT_ID}"
  else
    read_output gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)" >/dev/null
  fi
  printf '   project number: %s\n' "${PROJECT_NUMBER}"
}

stage_apis() {
  stage 2 "enable APIs"
  local enabled missing="" api
  enabled="$(read_output gcloud services list --enabled --project="${PROJECT_ID}" --format="value(config.name)")"
  for api in ${REQUIRED_APIS}; do
    if printf '%s\n' "${enabled}" | grep -Fqx "${api}"; then
      skip "${api}"
    else
      missing="${missing} ${api}"
    fi
  done
  if [[ -n "${missing}" ]]; then
    # shellcheck disable=SC2086 # the API names are split on purpose
    run_long "${API_ENABLE_TIMEOUT_SECONDS}" gcloud services enable ${missing} --project="${PROJECT_ID}"
  fi
}

stage_registries() {
  stage 3 "Artifact Registry repositories and the Cloud Build staging bucket"
  if exists gcloud artifacts repositories describe "${IMAGE_REPOSITORY}" --location="${REGION}" --project="${PROJECT_ID}"; then
    skip "repository ${IMAGE_REPOSITORY}"
  else
    run gcloud artifacts repositories create "${IMAGE_REPOSITORY}" --repository-format=docker \
      --location="${REGION}" --project="${PROJECT_ID}" --description="AgentWatch web and worker images"
  fi
  if exists gcloud artifacts repositories describe "${MODEL_REPOSITORY}" --location="${REGION}" --project="${PROJECT_ID}"; then
    skip "repository ${MODEL_REPOSITORY}"
  else
    run gcloud artifacts repositories create "${MODEL_REPOSITORY}" --repository-format=generic \
      --location="${REGION}" --project="${PROJECT_ID}" --description="AgentWatch attribution models"
  fi
  # The deploy driver stages build source in gs://<project>_cloudbuild/source; the deploy account
  # gets bucket-level roles on it in stage 4, so it must exist before the first build creates it.
  if exists gcloud storage buckets describe "gs://${PROJECT_ID}_cloudbuild" --project="${PROJECT_ID}"; then
    skip "bucket gs://${PROJECT_ID}_cloudbuild"
  else
    run gcloud storage buckets create "gs://${PROJECT_ID}_cloudbuild" --project="${PROJECT_ID}" \
      --location=US --uniform-bucket-level-access
  fi
}

ensure_account() {
  local name="$1" display_name="$2"
  if exists gcloud iam service-accounts describe "$(account_email "${name}")" --project="${PROJECT_ID}"; then
    skip "service account ${name}"
  else
    run gcloud iam service-accounts create "${name}" --project="${PROJECT_ID}" --display-name="${display_name}"
  fi
}

stage_accounts() {
  stage 4 "service accounts and roles"
  ensure_account "${RUN_ACCOUNT}" "AgentWatch Cloud Run services"
  ensure_account "${MODEL_CI_ACCOUNT}" "AgentWatch model CI (GitHub Actions)"
  ensure_account "${DEPLOY_ACCOUNT}" "AgentWatch model deploy (GitHub Actions)"
  ensure_account "${MONITOR_ACCOUNT}" "AgentWatch model drift monitor"

  local run_sa ci_sa deploy_sa monitor_sa
  run_sa="serviceAccount:$(account_email "${RUN_ACCOUNT}")"
  ci_sa="serviceAccount:$(account_email "${MODEL_CI_ACCOUNT}")"
  deploy_sa="serviceAccount:$(account_email "${DEPLOY_ACCOUNT}")"
  monitor_sa="serviceAccount:$(account_email "${MONITOR_ACCOUNT}")"

  # The services' own identity: the database connector and the secrets they mount.
  ensure_binding project "${PROJECT_ID}" roles/cloudsql.client "${run_sa}"
  ensure_binding project "${PROJECT_ID}" roles/secretmanager.secretAccessor "${run_sa}"
  # The web service reads Cloud Monitoring (the admin "Our stack" page, ADR 0031) as this account;
  # roles/monitoring.viewer is read-only and holds monitoring.timeSeries.list.
  ensure_binding project "${PROJECT_ID}" roles/monitoring.viewer "${run_sa}"
  # Model CI only writes model versions.
  ensure_binding repository "${MODEL_REPOSITORY}" roles/artifactregistry.writer "${ci_sa}"
  # The deploy account (docs/cloud-run-deployment.md, one-time setup step 1).
  ensure_binding project "${PROJECT_ID}" roles/run.admin "${deploy_sa}"
  ensure_binding project "${PROJECT_ID}" roles/cloudbuild.builds.editor "${deploy_sa}"
  ensure_binding project "${PROJECT_ID}" roles/serviceusage.serviceUsageConsumer "${deploy_sa}"
  ensure_binding account "$(account_email "${RUN_ACCOUNT}")" roles/iam.serviceAccountUser "${deploy_sa}"
  ensure_binding repository "${MODEL_REPOSITORY}" roles/artifactregistry.reader "${deploy_sa}"
  ensure_binding repository "${IMAGE_REPOSITORY}" roles/artifactregistry.writer "${deploy_sa}"
  ensure_binding bucket "${PROJECT_ID}_cloudbuild" roles/storage.objectAdmin "${deploy_sa}"
  ensure_binding bucket "${PROJECT_ID}_cloudbuild" roles/storage.legacyBucketReader "${deploy_sa}"
  # The monitor account; its run.viewer on the worker services is granted in stage 7, once the
  # services exist.
  ensure_binding project "${PROJECT_ID}" roles/monitoring.metricWriter "${monitor_sa}"
  ensure_binding repository "${MODEL_REPOSITORY}" roles/artifactregistry.reader "${monitor_sa}"

  # The build identity. In the existing project Cloud Build runs as the Compute Engine default
  # account, which holds the legacy roles/editor; a new project may not grant that automatically,
  # so the build account gets the documented builder role and the two repositories explicitly.
  # The deploy account submits builds that run as it, hence Service Account User on it.
  if [[ "${DRY_RUN}" != "true" ]]; then
    local reported
    reported="$(read_output gcloud builds get-default-service-account --project="${PROJECT_ID}" --format="value(serviceAccountEmail)" 2>/dev/null || true)"
    reported="${reported##*/}"
    if [[ "${reported}" == *@* ]]; then
      BUILD_ACCOUNT_EMAIL="${reported}"
    else
      BUILD_ACCOUNT_EMAIL="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
    fi
    exists gcloud iam service-accounts describe "${BUILD_ACCOUNT_EMAIL}" --project="${PROJECT_ID}" ||
      die "the build service account ${BUILD_ACCOUNT_EMAIL} does not exist yet (it appears a few minutes after the Compute Engine API is enabled); wait and re-run"
  else
    read_output gcloud builds get-default-service-account --project="${PROJECT_ID}" --format="value(serviceAccountEmail)" >/dev/null
  fi
  local build_sa="serviceAccount:${BUILD_ACCOUNT_EMAIL}"
  ensure_binding project "${PROJECT_ID}" roles/cloudbuild.builds.builder "${build_sa}"
  ensure_binding repository "${MODEL_REPOSITORY}" roles/artifactregistry.reader "${build_sa}"
  ensure_binding repository "${IMAGE_REPOSITORY}" roles/artifactregistry.writer "${build_sa}"
  ensure_binding account "${BUILD_ACCOUNT_EMAIL}" roles/iam.serviceAccountUser "${deploy_sa}"
}

sql_user_exists() {
  local user="$1" users
  if [[ "${DRY_RUN}" == "true" ]]; then
    show "?" gcloud sql users list --instance="${SQL_INSTANCE}" --project="${PROJECT_ID}" --format="value(name)"
    return 1
  fi
  users="$(bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud sql users list --instance="${SQL_INSTANCE}" --project="${PROJECT_ID}" --format="value(name)")"
  printf '%s\n' "${users}" | grep -Fqx "${user}"
}

set_sql_user_password() {
  # USER EXISTS(true|false): create the user, or reset its password, with DB_PASSWORD. `gcloud sql
  # users create --password` would put the password in the process list and has no stdin form
  # (checked against --help), so this uses the Cloud SQL Admin REST API (users.insert /
  # users.update; unverified: not run live) with the body on stdin.
  local user="$1" user_exists="$2"
  local method url operation
  if [[ "${user_exists}" == "true" ]]; then
    method="PUT"
    url="https://sqladmin.googleapis.com/v1/projects/${PROJECT_ID}/instances/${SQL_INSTANCE}/users?name=${user}"
  else
    method="POST"
    url="https://sqladmin.googleapis.com/v1/projects/${PROJECT_ID}/instances/${SQL_INSTANCE}/users"
  fi
  # shellcheck disable=SC2034 # rest_call reads it by name
  printf -v SQL_USER_BODY '{"name":"%s","password":"%s"}' "${user}" "${DB_PASSWORD}"
  local response
  response="$(rest_call "${method}" "${url}" SQL_USER_BODY)" || {
    unset SQL_USER_BODY
    die "could not set the Cloud SQL user ${user}"
  }
  unset SQL_USER_BODY
  if [[ "${DRY_RUN}" == "true" ]]; then
    show "+" gcloud sql operations wait "<operation>" --project="${PROJECT_ID}" --timeout=600
    return 0
  fi
  operation="$(printf '%s' "${response}" | json_field name)"
  run gcloud sql operations wait "${operation}" --project="${PROJECT_ID}" --timeout=600
}

ensure_database_user() {
  # USER DATABASE URL_SECRET PASSWORD_SECRET(or ""): a user per database and its DATABASE_URL
  # secret, in the unix-socket form of the existing agentwatch-database-url.
  local user="$1" database="$2" url_secret="$3" password_secret="$4"
  local user_found="false" url_found="false"
  sql_user_exists "${user}" && user_found="true"
  exists gcloud secrets describe "${url_secret}" --project="${PROJECT_ID}" && url_found="true"
  if [[ "${user_found}" == "true" && "${url_found}" == "true" ]]; then
    skip "database user ${user} and secret ${url_secret}"
    return 0
  fi
  if [[ "${user_found}" == "true" ]]; then
    printf '   user %s exists but %s does not: its password is reset so the secret can be written\n' "${user}" "${url_secret}"
  fi
  generate_secret_into DB_PASSWORD
  set_sql_user_password "${user}" "${user_found}"
  if [[ -n "${password_secret}" ]]; then
    write_secret "${password_secret}" DB_PASSWORD
  fi
  # Braces on every variable: an unbraced "$VAR:text" corrupted a URL in zsh on 2026-12-07.
  printf -v DATABASE_URL_VALUE 'postgresql://%s:%s@/%s?host=/cloudsql/%s:%s:%s' \
    "${user}" "${DB_PASSWORD}" "${database}" "${PROJECT_ID}" "${REGION}" "${SQL_INSTANCE}"
  if [[ "${url_found}" == "true" ]]; then
    write_secret "${url_secret}" DATABASE_URL_VALUE
  else
    write_secret "${url_secret}" DATABASE_URL_VALUE missing
  fi
  DB_PASSWORD=""
  # shellcheck disable=SC2034 # write_secret read it by name
  DATABASE_URL_VALUE=""
}

stage_database() {
  stage 5 "Cloud SQL instance, databases and users"
  if exists gcloud sql instances describe "${SQL_INSTANCE}" --project="${PROJECT_ID}"; then
    skip "Cloud SQL instance ${SQL_INSTANCE}"
  else
    # The settings of the existing instance (read on 2026-12-07). Deletion protection is off, as
    # there, so the documented teardown works; turn it on for anything kept.
    run_long "${SQL_CREATE_TIMEOUT_SECONDS}" gcloud sql instances create "${SQL_INSTANCE}" \
      --project="${PROJECT_ID}" --region="${REGION}" --database-version=POSTGRES_16 \
      --edition=enterprise --tier=db-f1-micro --availability-type=zonal \
      --storage-type=HDD --storage-size=10 --storage-auto-increase \
      --backup-start-time=08:00 --retained-backups-count=7 --retained-transaction-log-days=7 \
      --no-deletion-protection
  fi
  local database
  for database in "${PRODUCTION_DATABASE}" "${CANDIDATE_DATABASE}"; do
    if exists gcloud sql databases describe "${database}" --instance="${SQL_INSTANCE}" --project="${PROJECT_ID}"; then
      skip "database ${database}"
    else
      run gcloud sql databases create "${database}" --instance="${SQL_INSTANCE}" --project="${PROJECT_ID}"
    fi
  done
  ensure_database_user "${PRODUCTION_DB_USER}" "${PRODUCTION_DATABASE}" "${DATABASE_URL_SECRET}" "${DB_PASSWORD_SECRET}"
  ensure_database_user "${CANDIDATE_DB_USER}" "${CANDIDATE_DATABASE}" "${CANDIDATE_DATABASE_URL_SECRET}" ""
}

ensure_token() {
  # SECRET VARIABLE: a service token secret, generated only when it is missing.
  local secret="$1" variable="$2"
  if exists gcloud secrets describe "${secret}" --project="${PROJECT_ID}"; then
    skip "secret ${secret}"
    return 0
  fi
  generate_secret_into "${variable}"
  write_secret "${secret}" "${variable}" missing
}

stage_secrets() {
  stage 6 "service-token secrets"
  # The worker mounts its token as AGENTWATCH_SERVICE_TOKEN; the deploy check and the drift
  # monitor send the same value as the bearer. The web app mounts no secret (its sessions are the
  # worker's), so there is no web session secret to create.
  ensure_token "${WORKER_TOKEN_SECRET}" PRODUCTION_TOKEN
  ensure_token "${CANDIDATE_TOKEN_SECRET}" CANDIDATE_TOKEN
}

ensure_image() {
  # IMAGE CONFIG: build IMAGE with a Cloud Build config of the repository unless it exists.
  local image="$1" config="$2" reference="$3"
  if exists gcloud artifacts docker images describe "${reference}" --project="${PROJECT_ID}"; then
    skip "image ${reference}"
    return 0
  fi
  # The explicit staging directory is what the deploy driver uses too (run.py).
  (cd "${REPO_ROOT}" && run_long "${BUILD_TIMEOUT_SECONDS}" gcloud builds submit --project="${PROJECT_ID}" \
    --config="${config}" --substitutions="_IMAGE=${image}" \
    --gcs-source-staging-dir="gs://${PROJECT_ID}_cloudbuild/source" .)
}

stage_services() {
  stage 7 "images and the initial Cloud Run services"
  local image_base="${REGION}-docker.pkg.dev/${PROJECT_ID}/${IMAGE_REPOSITORY}"
  local worker_url web_url
  worker_url="$(service_url "${WORKER_SERVICE}")"
  web_url="$(service_url "${WEB_SERVICE}")"

  # The production worker: the deploy workflow never creates it (ADR 0028), so it is created here.
  # No model exists yet, so its first image is built without one (worker-bootstrap.yaml) and the
  # worker serves the rules verdict only until the first production deploy replaces the revision.
  if exists gcloud run services describe "${WORKER_SERVICE}" --region="${REGION}" --project="${PROJECT_ID}"; then
    skip "service ${WORKER_SERVICE}"
  else
    ensure_image "${image_base}/worker" deploy/cloudbuild/worker-bootstrap.yaml "${image_base}/worker:${BOOTSTRAP_WORKER_TAG}"
    run gcloud run deploy "${WORKER_SERVICE}" --project="${PROJECT_ID}" --region="${REGION}" \
      --image="${image_base}/worker:${BOOTSTRAP_WORKER_TAG}" \
      --service-account="$(account_email "${RUN_ACCOUNT}")" \
      --add-cloudsql-instances="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}" \
      --set-secrets="DATABASE_URL=${DATABASE_URL_SECRET}:latest,AGENTWATCH_SERVICE_TOKEN=${WORKER_TOKEN_SECRET}:latest" \
      --cpu=1 --memory=1Gi --cpu-boost --min-instances=0 --max-instances=2 --allow-unauthenticated --quiet
  fi

  if exists gcloud run services describe "${WEB_SERVICE}" --region="${REGION}" --project="${PROJECT_ID}"; then
    skip "service ${WEB_SERVICE}"
  else
    ensure_image "${image_base}/web" deploy/cloudbuild/web.yaml "${image_base}/web:latest"
    run gcloud run deploy "${WEB_SERVICE}" --project="${PROJECT_ID}" --region="${REGION}" \
      --image="${image_base}/web:latest" \
      --service-account="$(account_email "${RUN_ACCOUNT}")" \
      --set-env-vars="AGENTWATCH_API_URL=${worker_url},AGENTWATCH_WEB_PUBLIC_URL=${web_url}" \
      --cpu=1 --memory=1Gi --cpu-boost --min-instances=0 --max-instances=2 --allow-unauthenticated --quiet
  fi

  # The candidate service is created by the deploy driver's candidate lane (run.py creates it when
  # missing and deletes it again if its first check fails), so it is not created here.
  local monitor_sa
  monitor_sa="serviceAccount:$(account_email "${MONITOR_ACCOUNT}")"
  ensure_binding service "${WORKER_SERVICE}" roles/run.viewer "${monitor_sa}"
  if exists gcloud run services describe "${CANDIDATE_SERVICE}" --region="${REGION}" --project="${PROJECT_ID}"; then
    ensure_binding service "${CANDIDATE_SERVICE}" roles/run.viewer "${monitor_sa}"
  else
    printf '   %s does not exist yet (the first candidate deploy creates it)\n' "${CANDIDATE_SERVICE}"
    note "after the first candidate deploy, re-run this script so the monitor account gets run.viewer on ${CANDIDATE_SERVICE}"
  fi
}

stage_workload_identity() {
  stage 8 "workload identity federation for GitHub Actions"
  local condition="assertion.repository=='${GITHUB_REPO}' && assertion.ref=='refs/heads/main'"
  if exists gcloud iam workload-identity-pools describe "${WORKLOAD_IDENTITY_POOL}" --location=global --project="${PROJECT_ID}"; then
    skip "workload identity pool ${WORKLOAD_IDENTITY_POOL}"
  else
    run gcloud iam workload-identity-pools create "${WORKLOAD_IDENTITY_POOL}" --location=global \
      --project="${PROJECT_ID}" --display-name="GitHub Actions"
  fi
  if exists gcloud iam workload-identity-pools providers describe "${WORKLOAD_IDENTITY_PROVIDER}" \
    --workload-identity-pool="${WORKLOAD_IDENTITY_POOL}" --location=global --project="${PROJECT_ID}"; then
    skip "provider ${WORKLOAD_IDENTITY_PROVIDER}"
    local current
    current="$(read_output gcloud iam workload-identity-pools providers describe "${WORKLOAD_IDENTITY_PROVIDER}" \
      --workload-identity-pool="${WORKLOAD_IDENTITY_POOL}" --location=global --project="${PROJECT_ID}" \
      --format="value(attributeCondition)")"
    if [[ "${current}" != "${condition}" ]]; then
      printf '   warning: the provider condition is "%s", expected "%s"; it was not changed\n' "${current}" "${condition}"
      note "check the workload identity provider condition: it does not match ${GITHUB_REPO} on refs/heads/main"
    fi
  else
    run gcloud iam workload-identity-pools providers create-oidc "${WORKLOAD_IDENTITY_PROVIDER}" \
      --workload-identity-pool="${WORKLOAD_IDENTITY_POOL}" --location=global --project="${PROJECT_ID}" \
      --display-name="GitHub Actions" --issuer-uri="${GITHUB_OIDC_ISSUER}" \
      --attribute-mapping="${GITHUB_ATTRIBUTE_MAPPING}" --attribute-condition="${condition}"
  fi
  local principal="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${WORKLOAD_IDENTITY_POOL}/attribute.repository/${GITHUB_REPO}"
  local account
  for account in "${MODEL_CI_ACCOUNT}" "${DEPLOY_ACCOUNT}" "${MONITOR_ACCOUNT}"; do
    ensure_binding account "$(account_email "${account}")" roles/iam.workloadIdentityUser "${principal}"
  done
  note "IAM propagation: wait a few minutes after a new workload identity binding before the first workflow run (two monitor dry runs failed on it on 2026-12-07)"
}

github_secret_names() {
  read_output gh secret list --repo "${GITHUB_REPO}" --json name --jq ".[].name"
}

copy_token_to_github() {
  # GITHUB_SECRET GCP_SECRET VARIABLE: the deploy-check token, from this run's value or from the
  # Secret Manager secret, piped to gh; the value is never printed.
  local github_secret="$1" gcp_secret="$2" variable="$3"
  if [[ -n "${!variable}" ]]; then
    show "+" gh secret set "${github_secret}" --repo "${GITHUB_REPO}"
    printf '   (stdin: %s, generated in this run, not shown)\n' "${variable}"
    [[ "${DRY_RUN}" == "true" ]] && return 0
    printf '%s' "${!variable}" | bounded "${COMMAND_TIMEOUT_SECONDS}" gh secret set "${github_secret}" --repo "${GITHUB_REPO}" >/dev/null
  else
    show "+" gcloud secrets versions access latest --secret="${gcp_secret}" --project="${PROJECT_ID}"
    show "  |" gh secret set "${github_secret}" --repo "${GITHUB_REPO}"
    [[ "${DRY_RUN}" == "true" ]] && return 0
    bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud secrets versions access latest --secret="${gcp_secret}" --project="${PROJECT_ID}" |
      bounded "${COMMAND_TIMEOUT_SECONDS}" gh secret set "${github_secret}" --repo "${GITHUB_REPO}" >/dev/null
  fi
}

stage_github() {
  stage 9 "GitHub repository variables and secrets (${GITHUB_REPO})"
  if [[ "${SKIP_GITHUB}" == "true" ]]; then
    printf '   skipped (SKIP_GITHUB=true)\n'
    note "GitHub variables and secrets were not set (SKIP_GITHUB=true); see docs/gcp-bootstrap.md"
    return 0
  fi
  # NAME=VALUE pairs; none of them grants access by itself.
  local variables
  variables="GCP_PROJECT_ID=${PROJECT_ID}
GCP_LOCATION=${REGION}
GCP_ARTIFACT_REPOSITORY=${MODEL_REPOSITORY}
GCP_WORKLOAD_IDENTITY_PROVIDER=projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${WORKLOAD_IDENTITY_POOL}/providers/${WORKLOAD_IDENTITY_PROVIDER}
GCP_SERVICE_ACCOUNT=$(account_email "${MODEL_CI_ACCOUNT}")
GCP_DEPLOY_SERVICE_ACCOUNT=$(account_email "${DEPLOY_ACCOUNT}")
GCP_MONITOR_SERVICE_ACCOUNT=$(account_email "${MONITOR_ACCOUNT}")"

  # Read everything first: a repository that already points at another project is not changed
  # at all unless GITHUB_OVERWRITE=true, so a run never leaves it half re-pointed.
  local line name value current to_set="" conflicts=""
  while IFS= read -r line; do
    name="${line%%=*}"
    value="${line#*=}"
    if [[ "${DRY_RUN}" == "true" ]]; then
      show "?" gh variable get "${name}" --repo "${GITHUB_REPO}"
      to_set="${to_set}${line}"$'\n'
      continue
    fi
    if current="$(bounded "${COMMAND_TIMEOUT_SECONDS}" gh variable get "${name}" --repo "${GITHUB_REPO}" 2>/dev/null)"; then
      if [[ "${current}" == "${value}" ]]; then
        skip "variable ${name}"
        continue
      fi
      conflicts="${conflicts}    ${name}: is '${current}', this project needs '${value}'"$'\n'
    fi
    to_set="${to_set}${line}"$'\n'
  done <<<"${variables}"

  # A token secret that exists is left alone when this run generated no new token for it (it is
  # assumed to hold the Secret Manager value; GitHub cannot show it). When this run generated the
  # token, the existing GitHub secret belongs to another environment and is a conflict.
  local existing_secrets copy_production="false" copy_candidate="false"
  existing_secrets="$(github_secret_names)"
  if printf '%s\n' "${existing_secrets}" | grep -Fqx "${GITHUB_PRODUCTION_TOKEN_SECRET}"; then
    if [[ -n "${PRODUCTION_TOKEN}" ]]; then
      conflicts="${conflicts}    ${GITHUB_PRODUCTION_TOKEN_SECRET}: secret exists, and this run generated a new production token"$'\n'
      copy_production="true"
    else
      skip "secret ${GITHUB_PRODUCTION_TOKEN_SECRET}"
    fi
  else
    copy_production="true"
  fi
  if printf '%s\n' "${existing_secrets}" | grep -Fqx "${GITHUB_CANDIDATE_TOKEN_SECRET}"; then
    if [[ -n "${CANDIDATE_TOKEN}" ]]; then
      conflicts="${conflicts}    ${GITHUB_CANDIDATE_TOKEN_SECRET}: secret exists, and this run generated a new candidate token"$'\n'
      copy_candidate="true"
    else
      skip "secret ${GITHUB_CANDIDATE_TOKEN_SECRET}"
    fi
  else
    copy_candidate="true"
  fi
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf '   (a real run stops here, before any write, if %s already holds other values;\n' "${GITHUB_REPO}"
    printf '    GITHUB_OVERWRITE=true replaces them)\n'
  fi
  if [[ -n "${conflicts}" && "${GITHUB_OVERWRITE}" != "true" ]]; then
    printf '   %s already has values that this script would replace:\n%s' "${GITHUB_REPO}" "${conflicts}"
    printf '   Nothing was changed on GitHub. Use your own fork (GITHUB_REPO=<you>/AgentWatch), or\n'
    printf '   re-run with GITHUB_OVERWRITE=true to point this repository at %s.\n' "${PROJECT_ID}"
    die "stage 9 stopped before writing to GitHub"
  fi

  while IFS= read -r line; do
    [[ -n "${line}" ]] || continue
    run gh variable set "${line%%=*}" --repo "${GITHUB_REPO}" --body "${line#*=}"
  done <<<"${to_set}"

  if [[ "${copy_production}" == "true" ]]; then
    copy_token_to_github "${GITHUB_PRODUCTION_TOKEN_SECRET}" "${WORKER_TOKEN_SECRET}" PRODUCTION_TOKEN
  fi
  if [[ "${copy_candidate}" == "true" ]]; then
    copy_token_to_github "${GITHUB_CANDIDATE_TOKEN_SECRET}" "${CANDIDATE_TOKEN_SECRET}" CANDIDATE_TOKEN
  fi

  if printf '%s\n' "${existing_secrets}" | grep -Fqx "${GITHUB_SLACK_SECRET}"; then
    skip "secret ${GITHUB_SLACK_SECRET}"
  else
    note "the owner must set ${GITHUB_SLACK_SECRET} (an incoming-webhook URL from your Slack workspace; it cannot be generated): gh secret set ${GITHUB_SLACK_SECRET} --repo ${GITHUB_REPO}  (paste at the prompt; without it the workflows run and post nothing)"
  fi
}

write_runbook_policies() {
  # Used only while deploy/monitoring/ is absent from this checkout: the 5xx and p95 latency
  # policies of the runbook (docs/cloud-run-deployment.md, Service alert policies), with its
  # placeholder thresholds chosen without measurement.
  local directory="$1" service
  for service in "${WORKER_SERVICE}" "${CANDIDATE_SERVICE}"; do
    cat >"${directory}/${service}-5xx.json" <<JSON
{
  "displayName": "${service} 5xx rate",
  "combiner": "OR",
  "conditions": [{
    "displayName": "5xx responses",
    "conditionThreshold": {
      "filter": "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${service}\" AND metric.type=\"run.googleapis.com/request_count\" AND metric.labels.response_code_class=\"5xx\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_RATE"}],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 0.02,
      "duration": "300s"
    }
  }]
}
JSON
    cat >"${directory}/${service}-latency.json" <<JSON
{
  "displayName": "${service} p95 latency",
  "combiner": "OR",
  "conditions": [{
    "displayName": "p95 request latency",
    "conditionThreshold": {
      "filter": "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${service}\" AND metric.type=\"run.googleapis.com/request_latencies\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_PERCENTILE_95"}],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 5000,
      "duration": "600s"
    }
  }]
}
JSON
  done
}

ensure_notification_channel() {
  # Prints the channel name. The REST calls (notificationChannels.list/create) are unverified here;
  # the same create was run live through the API on 2026-12-08 (deploy/monitoring/README.md, #164).
  local listing
  listing="$(rest_get "https://monitoring.googleapis.com/v3/projects/${PROJECT_ID}/notificationChannels")"
  if [[ "${DRY_RUN}" != "true" ]]; then
    local found
    found="$(printf '%s' "${listing}" | python3 -I -c '
import json, sys
wanted_name, wanted_email = sys.argv[1], sys.argv[2]
for channel in json.load(sys.stdin).get("notificationChannels", []):
    if channel.get("displayName") == wanted_name and channel.get("labels", {}).get("email_address") == wanted_email:
        print(channel["name"])
        break
' "${NOTIFICATION_CHANNEL_NAME}" "${ALERT_EMAIL}")"
    if [[ -n "${found}" ]]; then
      printf '   exists, skipped: notification channel %s\n' "${found}" >&2
      printf '%s' "${found}"
      return 0
    fi
  fi
  # shellcheck disable=SC2034 # rest_call reads it by name
  printf -v CHANNEL_BODY '{"type":"email","displayName":"%s","enabled":true,"labels":{"email_address":"%s"}}' \
    "${NOTIFICATION_CHANNEL_NAME}" "${ALERT_EMAIL}"
  local created
  created="$(rest_call POST "https://monitoring.googleapis.com/v3/projects/${PROJECT_ID}/notificationChannels" CHANNEL_BODY)" ||
    die "could not create the notification channel"
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf '%s' "projects/${PROJECT_ID}/notificationChannels/<id>"
    return 0
  fi
  printf '%s' "${created}" | json_field name
}

stage_monitoring() {
  stage 10 "Cloud Monitoring (optional, MONITORING=true)"
  if [[ "${MONITORING}" != "true" ]]; then
    printf '   skipped (set MONITORING=true, and ALERT_EMAIL for a notification channel)\n'
    return 0
  fi
  local channel=""
  if [[ -n "${ALERT_EMAIL}" ]]; then
    channel="$(ensure_notification_channel)"
  else
    printf '   no ALERT_EMAIL: policies are created without a notification channel\n'
    note "the alert policies notify no one until a channel is attached (re-run with ALERT_EMAIL, or gcloud monitoring policies update <policy> --add-notification-channels=<channel>)"
  fi

  local source_dir="${REPO_ROOT}/deploy/monitoring" policy_dir dashboard=""
  if [[ -d "${source_dir}" ]]; then
    policy_dir="${source_dir}"
    [[ -f "${source_dir}/dashboard.json" ]] && dashboard="${source_dir}/dashboard.json"
  else
    printf '   deploy/monitoring/ is not in this checkout: using the runbook'"'"'s 5xx and latency policies, no dashboard\n'
    policy_dir="${WORK_DIR}/policies"
    mkdir -p "${policy_dir}"
    write_runbook_policies "${policy_dir}"
    note "no dashboard was created: deploy/monitoring/dashboard.json is not in this checkout"
  fi

  local existing file display_name
  existing="$(read_output gcloud monitoring policies list --project="${PROJECT_ID}" --format="value(displayName)")"
  for file in "${policy_dir}"/*.json; do
    [[ -f "${file}" && "$(basename "${file}")" != "dashboard.json" ]] || continue
    display_name="$(json_field displayName <"${file}")"
    if printf '%s\n' "${existing}" | grep -Fqx "${display_name}"; then
      skip "alert policy ${display_name}"
      continue
    fi
    if [[ -n "${channel}" ]]; then
      run gcloud monitoring policies create --project="${PROJECT_ID}" --policy-from-file="${file}" \
        --notification-channels="${channel}" --format=none
    else
      run gcloud monitoring policies create --project="${PROJECT_ID}" --policy-from-file="${file}" --format=none
    fi
  done

  if [[ -n "${dashboard}" ]]; then
    local dashboards
    dashboards="$(read_output gcloud monitoring dashboards list --project="${PROJECT_ID}" --format="value(displayName)")"
    display_name="$(json_field displayName <"${dashboard}")"
    if printf '%s\n' "${dashboards}" | grep -Fqx "${display_name}"; then
      skip "dashboard ${display_name}"
    else
      run gcloud monitoring dashboards create --project="${PROJECT_ID}" --config-from-file="${dashboard}" --format=none
    fi
  fi
}

summary() {
  printf '\n== Summary\n'
  local service url
  for service in "${WEB_SERVICE}" "${WORKER_SERVICE}" "${CANDIDATE_SERVICE}"; do
    if [[ "${DRY_RUN}" == "true" ]]; then
      url="(dry run)"
    else
      url="$(bounded "${COMMAND_TIMEOUT_SECONDS}" gcloud run services describe "${service}" --region="${REGION}" \
        --project="${PROJECT_ID}" --format="value(status.url)" 2>/dev/null || true)"
      [[ -n "${url}" ]] || url="(not created)"
    fi
    printf '   %-28s %s\n' "${service}" "${url}"
  done
  cat <<EOF

Next steps (by hand, in this order):
  1. Wait a few minutes for IAM propagation, then run the Model pipeline once on main so the
     registry holds a model version:  gh workflow run model.yaml --repo ${GITHUB_REPO} --ref main
  2. Deploy the candidate lane, dry run first; it creates ${CANDIDATE_SERVICE}:
       gh workflow run deploy-model.yaml --repo ${GITHUB_REPO} --ref main -f lane=candidate -f dry_run=true
       gh workflow run deploy-model.yaml --repo ${GITHUB_REPO} --ref main -f lane=candidate
     then re-run this script so the monitor account can read the new service.
  3. The production lane deploys only an attribution-champion version; until the pipeline
     promotes one it reports "no champion" and ${WORKER_SERVICE} keeps the rules-only image.
  4. Create the first platform admin with the one-off Cloud Run job in
     docs/cloud-run-deployment.md#first-platform-admin (it runs
     python -m agentwatch_worker.identity_cli create-admin against Cloud SQL), then sign in at
     the ${WEB_SERVICE} URL above.
  5. Cost: Cloud SQL bills while it exists. Teardown: docs/gcp-bootstrap.md#cost-and-teardown.
EOF
  if [[ -n "${NOTES}" ]]; then
    printf '\nNotes:\n%s' "${NOTES}"
  fi
}

main() {
  printf 'AgentWatch bootstrap: project %s, region %s, repository %s\n' "${PROJECT_ID}" "${REGION}" "${GITHUB_REPO}"
  preflight
  stage_project
  stage_apis
  stage_registries
  stage_accounts
  stage_database
  stage_secrets
  stage_services
  stage_workload_identity
  stage_github
  stage_monitoring
  summary
}

main
