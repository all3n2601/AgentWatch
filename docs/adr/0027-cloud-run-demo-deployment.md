# 0027: A Cloud Run demo deployment with Cloud SQL and the model baked into the worker image

Date: December 6, 2026. Status: proposed in the `feature/cloud-run-demo-deploy` PR.

Milestone 7 asks for a deployed stack. The repository had no Dockerfile for the web app or the
worker, and Helm and Terraform held only READMEs. The team needed a reachable demo with real
sign-in, not a production platform.

**Decision.**

- Two Dockerfiles (`deploy/docker/`), each with its own BuildKit ignore file, build the web app
  and the worker. Base images are pinned by digest, as the model pipeline image is.
- Cloud Build (`deploy/cloudbuild/`) builds both for linux/amd64 into an Artifact Registry Docker
  repository. The worker build fetches the model pair from the model registry and refuses to
  build when its files do not match the hashes its report records or its calibration does not
  match a pinned hash and record `blocks_promotion: true`.
- Cloud Run runs both services with scale to zero; the worker reaches Cloud SQL (PostgreSQL 16,
  smallest tier) over the Cloud SQL unix socket, with the connection string in Secret Manager.
- Authentication is the application's own: the worker keeps `AGENTWATCH_AUTH_MODE=required` and
  the web app `AGENTWATCH_WEB_AUTH=required`. Both services accept unauthenticated Cloud Run
  requests, because the browser and SDK users must reach them; no route is open without a bearer
  or session.
- The model baked into the image is the registry's `m-008af1ca3879`, served with
  `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1`, so every prediction is labelled not promoted.
- A dedicated service account holds only `cloudsql.client` and `secretmanager.secretAccessor`.

**Consequences.** The demo is reproducible from the repository and the documented commands
([Cloud Run deployment](../cloud-run-deployment.md)). A new model needs a new worker image.
Helm, GKE, the Go control plane, the agent runner, GPU serving, CI-built images, a custom domain
and monitoring are not done. The worker's API documentation is public. The database is a single
small instance; deleting it deletes all history and accounts. Cloud Run was chosen over GKE
because there is no GPU or cluster requirement for the web app and worker.
