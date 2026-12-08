# Cloud Monitoring configuration

Environment configuration for the Cloud Run model deployment in project `agentwatch-512815`
(requirement 6.4 of the [deployment submission guide](../../docs/deployment-submission.md); the
runbook is [Cloud Run deployment](../../docs/cloud-run-deployment.md#monitoring)). Cloud Run itself
is still configured by `gcloud` commands in that runbook; these files hold the alert policies and
the dashboard.

| File | What it is |
|---|---|
| `agentwatch-worker-5xx.json`, `agentwatch-worker-candidate-5xx.json` | 5xx request rate above 0.02 per second for 5 minutes, per worker service |
| `agentwatch-worker-latency.json`, `agentwatch-worker-candidate-latency.json` | p95 request latency above 5000 ms for 10 minutes, per worker service |
| `drift-policy.json` | `breached_features` above 0 on the production lane (custom metric `custom.googleapis.com/agentwatch/drift/breached_features`, hourly max alignment) |
| `dashboard.json` | "AgentWatch model monitoring": six charts (drift `psi_max`, `breached_features` and `rows` by lane; request counts of both workers; production request latency) |

**The thresholds of the 5xx and latency policies are placeholders chosen without measurement**, not
tuned values. The services scale to zero and a cold start takes several seconds, so the latency
policy may alert on cold starts. The drift policy uses the declared drift thresholds
(`deploy/model-monitor/drift-v1.toml`) through the metric, not a threshold of its own. The
production request latency chart applies `ALIGN_RATE` to the latency distribution, as created; it
is not a percentile chart.

No notification channel is stored in these files. `drift-policy.json` has an empty
`notificationChannels` list, and the other policies have none; the channel is attached afterwards
with `policies update` (below), so the repository holds no recipient address and no channel id.

## Commands

Every command needs `--project=agentwatch-512815` and the account that may administer monitoring
(`--account=<your account>`, or `gcloud auth login` first). Run from the repository root. All of
the commands below were run live on 2026-12-08 against `agentwatch-512815`.

```sh
P=agentwatch-512815

# 1. The five alert policies
for FILE in agentwatch-worker-5xx agentwatch-worker-latency agentwatch-worker-candidate-5xx \
  agentwatch-worker-candidate-latency drift-policy; do
  gcloud monitoring policies create --project="$P" --policy-from-file="deploy/monitoring/$FILE.json"
done

# 2. The dashboard
gcloud monitoring dashboards create --project="$P" --config-from-file=deploy/monitoring/dashboard.json
```

The `gcloud monitoring channels` commands need the `beta` component, which was not installed, so
the email notification channel was created through the REST API (`notificationChannels.create`).
Set the recipient in `NOTIFY_EMAIL` in your shell, not in a file. The snippet reads the access
token from `gcloud` into a variable and never prints it:

```sh
P=agentwatch-512815
NOTIFY_EMAIL=<recipient address>   # not committed anywhere
NOTIFY_EMAIL="$NOTIFY_EMAIL" PROJECT_ID="$P" python3 -I - <<'PY'
import json, os, subprocess, urllib.request

token = subprocess.run(["gcloud", "auth", "print-access-token"], check=True,
                       capture_output=True, text=True).stdout.strip()
body = {
    "type": "email",
    "displayName": "AgentWatch alerts",
    "enabled": True,
    "labels": {"email_address": os.environ["NOTIFY_EMAIL"]},
}
request = urllib.request.Request(
    f"https://monitoring.googleapis.com/v3/projects/{os.environ['PROJECT_ID']}/notificationChannels",
    data=json.dumps(body).encode(),
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(request, timeout=60) as response:
    print(json.load(response)["name"])   # projects/<project>/notificationChannels/<id>
PY
```

Attach the channel to each policy with the name that was printed (`CHANNEL`), then verify:

```sh
CHANNEL=projects/agentwatch-512815/notificationChannels/<id printed above>
gcloud monitoring policies list --project="$P" --format='value(name,displayName)'
gcloud monitoring policies update <POLICY name from the list> --project="$P" \
  --add-notification-channels="$CHANNEL"          # once per policy, five times

# Verify: each policy lists one enabled channel
gcloud monitoring policies list --project="$P" \
  --format='yaml(displayName,enabled,notificationChannels)'
```

## What was verified (2026-12-08) and what was not

- Verified: the five policies and the dashboard were created with the commands above; the channel was
  created through the REST API; `gcloud monitoring policies update ... --add-notification-channels`
  attached it to all five policies; `gcloud monitoring policies list` showed each policy with one
  enabled channel.
- **Not verified: delivery.** No alert has ever fired, so no message has reached the recipient. The
  channel being enabled and attached does not show that a notification is delivered.
- The dashboard's drift charts show only the synthetic demo runs and manual monitor runs so far;
  the candidate-lane `breach` in them is demo data, and no real traffic has reached either worker.
- Not created: uptime checks.
