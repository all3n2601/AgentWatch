# syntax=docker/dockerfile:1.7
# The AgentWatch ingestion worker (FastAPI) with the attribution model it serves. Build from the
# repository root, after placing the model pair under ./model (see docs/cloud-run-deployment.md):
#   docker build -f deploy/docker/worker.Dockerfile -t agentwatch-worker .
# uv with Python 3.13 on Debian bookworm, pinned by digest (ghcr.io/astral-sh/uv:python3.13-bookworm).
FROM ghcr.io/astral-sh/uv@sha256:47965cdc9d53a515f68f78241161c901e70051ce428f12e791bd7fe19f6a631a

# LightGBM, which serves the model, needs OpenMP (libgomp1).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_HTTP_TIMEOUT=180 \
    UV_NO_DEV=1

RUN useradd --create-home --uid 10001 worker \
 && install -d -o worker -g worker /agentwatch
WORKDIR /agentwatch
COPY --chown=worker:worker . .
USER worker

RUN uv sync --frozen --no-dev --package agentwatch-worker

# The model pair is data, not code: both folders are read once at start-up. The worker checks
# their hashes and, while the calibration blocks promotion, serves it only with
# AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1, labelled "not promoted" in every prediction.
ENV AGENTWATCH_MODEL_CANDIDATES_DIR=/agentwatch/model/candidates \
    AGENTWATCH_MODEL_CALIBRATION_DIR=/agentwatch/model/calibration \
    PATH="/agentwatch/.venv/bin:$PATH"

# Cloud Run sets PORT; the worker's own default authentication mode (`required`) applies.
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn agentwatch_worker.app:app --host 0.0.0.0 --port ${PORT:-8080}"]
