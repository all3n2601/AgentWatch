# 0028: A two-lane model deploy from the registry to Cloud Run

Date: December 7, 2026. Status: proposed in the `feature/model-deploy-workflow` PR.

Model CI pushes every evaluated model to the `attribution-candidate` package and only an eligible
one to `attribution-champion` ([ADR 0013](0013-model-ci-and-gcp-artifact-registry.md)), but
reaching Cloud Run was a manual build and deploy ([ADR 0027](0027-cloud-run-demo-deployment.md)).
The course asks for a deployment that is automated, connected to the repository, logged and
verified. The constraint is the project rule that a model replaces the serving one only when it has
earned it. **No model has ever been eligible, so the `attribution-champion` package does not
exist.**

**Decision.**

- **Two lanes, two services.** The production lane deploys only a version of
  `attribution-champion` to `agentwatch-worker`. The candidate lane deploys every new version of
  `attribution-candidate` to a new service, `agentwatch-worker-candidate`, with
  `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1`, so it answers `ready_not_promoted`. The candidate service
  has its own image repository (`agentwatch-images/worker-candidate`, so its build never moves
  production's `:latest`), its own database on the existing Cloud SQL instance and its own
  `DATABASE_URL` secret. It is not wired to the web app. Candidate predictions therefore never
  reach production rows or the web app.
- **The pointer is "newest in the package".** The registry has no champion pointer (the open item
  in [model CI](../model-ci.md)), so each lane deploys the version with the latest creation time in
  its package, ties broken by name. Versions are immutable and named by identity hash, so creation
  time is deterministic and needs no state outside the registry. It is not a quality ranking: the
  deploy driver does not compare models. A newer champion version is deployed because the Model
  pipeline admitted it to the package, which since #160 (2026-12-07) means it passed the gates and
  is at least as good as the champion it was compared with at push time
  ([model CI](../model-ci.md#what-gets-pushed)); before #160 the comparison did not persist across
  CI runs.
- **What is serving is read from Cloud Run.** The driver reads the labels of the revision that
  takes traffic (`model-package`, `model-version`, `deploy-run`, `pinned`), so an automatic run for
  a version already serving does nothing. A no-traffic revision that failed its check never counts
  as serving, because the labels come from the revision, not from the service.
- **A manual rollback pins production.** Without a pin, the next automatic run would redeploy the
  newest version and undo the rollback. A manual run for a version that is not the newest sets
  `pinned=true`; automatic runs then skip the lane. A manual run without `version`, or with
  `unpin`, clears the pin. A rollback is a rebuild of the older version from the registry through
  the same checks, not a traffic flip.
- **Verify before traffic moves.** A revision is deployed with no traffic and a tag, its tagged
  URL must report the registry version's identity and the lane's state, and only then does
  traffic move; the service URL is checked again and traffic returns to the previous revision if
  that fails. The expected values come from the version's `registration.json`, never from the
  response.
- **The check uses the worker's service token, not an account.** The worker already accepts
  `AGENTWATCH_SERVICE_TOKEN` as a platform service principal, and the model status route accepts
  any platform principal. Each service mounts its own Secret Manager secret as that variable and
  the same value is a GitHub secret. No account is added to either database. The identity CLI can
  only create platform administrators, so an account would have been the highest role. The token
  is scrubbed from every recorded outcome.
- **The calibration check is a consistency check, not an independent pin.** The build pins
  `calibration.json` to a SHA-256 read from the registry's file metadata for the same version, or,
  when the registry records none, computed from the downloaded file (the summary then says so).
  `verify_model.py` cross-checks it with that version's `registration.json`: the calibration
  version, the identity prefix of the version name, and `eligible` and `blocks_promotion` for the
  lane. Someone who can write the registry can write both sides, so this catches damage and
  mismatch, not a substituted package.
- **A newly created candidate service is deleted when anything fails before its check passes.**
  `gcloud` refuses `--no-traffic` for a service that does not exist yet, so a first revision serves
  before it is checked. Left in place after a failed check, a failed lookup, an unexpected error or a
  cancelled job, it would carry the version label and the next run would read it as serving that
  version and skip it for good. Deleting it restores the state before
  the run, so the next run creates it again. The production lane never creates its service, which
  is why it can always hold traffic back.
- **The candidate lane leaves an eligible model to the production lane.** The model pipeline pushes
  an eligible model to both packages under one version name, with `blocks_promotion: false`. The
  candidate lane serves not promoted and `verify_model.py` demands `blocks_promotion: true` for it,
  so the driver skips a candidate whose registration says `eligible` or `blocks_promotion: false`
  before building. A non-blocking candidate is therefore never shown on the candidate service, which
  keeps its last blocking version until a newer blocking one arrives. `verify_model.py` is not
  weakened.
- **The production lane is inert without a champion.** With no `attribution-champion` package it
  reports "no champion" and skips; once a champion exists it fails before building if
  `agentwatch-worker` does not exist. The existing
  production service keeps its current revision (a candidate pair served not promoted) until the
  first champion replaces it.
- **Deploy identity.** A separate service account on the existing workload-identity pool with its
  `main`-only condition; the owner runs the IAM steps ([runbook](../cloud-run-deployment.md#automatic-deploys)).

**Consequences.** Both lanes have run against Cloud Run (2026-12-07: the candidate lane deployed
and then skipped as already serving, run 47784179033; the production lane deployed the hand-uploaded
champion `m-a44672268ac2`, run 47909004663;
[runbook](../cloud-run-deployment.md#automatic-deploys)). The automatic start after the Model
pipeline was observed for pushes (`workflow_run`: runs 47941078179 and 47949210766, both lanes
skipped because nothing new existed); a deploy of a newly pushed version through it has not
happened, and a pipeline run created with a `GITHUB_TOKEN` does not trigger it at all (found live,
fixed by explicit dispatches in #163, unverified on GitHub; see [ADR 0029](0029-model-drift-monitoring.md)).
The missing-package error text is an assumption checked only against stubs. A deploy rebuilds the image (up to about half an hour), and only when the model version changes, so a worker code change reaches a running service only through a manual run with `rebuild`, which redeploys the serving version (run live on both lanes: 47926478669 and 47927476889). Two runs for
one lane never overlap, and a manual run queued behind a running one can be replaced by a newer
queued run for the same lane. The deploy service account holds `roles/run.admin` at project level because the
driver deletes a failed first service and `--allow-unauthenticated` sets an IAM policy. That lets it
modify or delete any Cloud Run service in the project and set any service's IAM policy, which is
broader than model CI's account, and anything running on `main` can act as it. The driver's delete
is aimed only at the candidate service constant, but the role does not enforce that. A narrower role
with an IAM condition on the resource name is the follow-up, still open after the passing candidate run ([runbook](../cloud-run-deployment.md#automatic-deploys)). Eligibility
rules, gates and thresholds are unchanged and nothing promotes a model automatically. Monitoring,
drift detection and retraining are separate tasks.
