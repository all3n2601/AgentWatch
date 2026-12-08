# 0030: An automatic, checked, reversible deploy of the web app to Cloud Run

Date: December 7, 2026. Status: proposed in the `feature/deploy-web-workflow` PR. The workflow has
not run on GitHub.

Only the two worker services had CI/CD ([ADR 0028](0028-two-lane-model-deploy.md)). The web
service `agentwatch-web` was built and deployed by hand once, on 2026-12-06
([ADR 0027](0027-cloud-run-demo-deployment.md); revision `agentwatch-web-00003-t5t`), and never
redeployed, so it lacks everything merged to `apps/web` since. The course asks for deployment that
is automated, connected to the repository, checked and reversible, and the web app is part of the
product.

**Decision.**

- **One workflow, one existing service.** `.github/workflows/deploy-web.yaml` runs
  `deploy/web-deploy/run.py` for a push to `main` that changes what the web image is built from,
  or by hand (`dry_run`, `force`). The paths are the ones `deploy/docker/web.Dockerfile` copies
  (`apps/web`, `packages/ui`, `packages/sdk-typescript`, the root `package.json`, lock file and
  workspace file) plus the web Dockerfile, build config and ignore file, the driver and the
  workflow; a test fails if the Dockerfile copies a path the trigger list lacks. The driver never
  creates the service, because gcloud cannot hold traffic back for a service it creates and there
  is no web counterpart of the candidate lane's delete-on-failure.
- **Same shape as the model deploy, without its second lane.** Read what is serving, build with
  Cloud Build, deploy a new revision with `--no-traffic` and a `w-<12 hex>` tag, check the tagged
  URL, move traffic by revision name, check the service, and send traffic back to the previous
  revision by name if that fails; a failed first check leaves traffic untouched. The driver is a
  separate directory with its own tests rather than a mode of `deploy/model-deploy/run.py`: the
  two share a pattern and some small helpers, not a lane model or a registry, and the repository
  rule against abstractions the task does not need applies. The cost is a copy of the gcloud runner
  and the traffic read-back; a shared module is the follow-up if a third driver appears.
- **What is serving is the commit label.** The deploy sets `git-sha=<12 hex>` and
  `deploy-run=<run id>` on the revision, and the driver reads them from the revision taking
  traffic. The same commit already serving skips unless `force`. A revision without the label (the
  hand-built 00003) is replaced. An older commit is deployed when asked for: re-running an earlier
  run is a rollback that rebuilds.
- **The check needs no credential and no worker.** `GET /login` must answer 200 with the page text
  `AgentWatch`, `GET /` must answer 200 with the landing page (it carries a `data-landing`
  marker), and `GET /runs` must answer 307 to `/login` (relative, or absolute on the same host;
  another host or path fails). The web app's default `AGENTWATCH_WEB_AUTH=required` produces that
  redirect for an unauthenticated visitor, and the live service sets no such variable, so
  `required` is what the driver expects. It reads the variable from the live service: `off`
  expects 200 at `/` and skips the `/runs` check, and records a warning; any other value is refused before the build, because
  the app throws at start-up on it. The probes follow no redirect, read at most 1 MB, carry no
  `Authorization` header or cookie, run only against an https Cloud Run address, and are retried up
  to 6 times 10 s apart for a revision that is still starting.
- **A plain image update keeps the template.** The deploy sets the image, tag, labels and
  `--no-traffic` only, so the live service's environment, scaling and service account stay. Nothing
  the web code reads at this commit is a new required variable (the optional insights and SDK
  settings are absent today and stay absent).
- **The deploy identity is the model deploy's.** `agentwatch-model-deploy` through the same
  workload identity binding, its project-level `roles/run.admin` and the same repository variables,
  and the same Slack webhook secret. No role, secret or variable is added. The role's breadth
  already covers `agentwatch-web` ([ADR 0028](0028-two-lane-model-deploy.md) records it); this does
  not widen it.
- **Output hygiene.** The driver writes `result.json`, `summary.md` and `slack.json` like the model
  deploy. It never records a response body, an environment value or an exception message, and text
  that gcloud reports is scrubbed of credential-shaped values (bearer tokens, `ghp_` and `ya29.`
  tokens, JWTs, `token=` style assignments, private keys, Slack webhook URLs). This is defence in
  depth, not a guarantee.

**Consequences.** `agentwatch-web` can follow `main` with a check before traffic moves and a
rollback, and the course's "automated deploy connected to the repository" now covers the web app.
**Nothing here has run.** The driver is covered by stubbed `gcloud`, HTTP and clock (including a
mutation check that inverting the rollback condition fails a test), and `actionlint` is clean; no
GitHub run exists, and the assumptions recorded in the
[runbook](../cloud-run-deployment.md#automatic-web-deploys) (the build report's image digest, the
revision labels on this service, the real check against the new code) are unverified until the
first dry run and deploy. The check covers the sign-in page and the auth gate, not a signed-in
page or the worker connection. Revision tags `w-<12 hex>` accumulate and are never removed. The
first run switches the service from following the latest revision to named revisions. The unit
tests do not prove the 45-minute job limit or the Cloud Build time of the roughly 1.9 GB web image
is enough.
