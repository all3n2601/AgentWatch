# syntax=docker/dockerfile:1.7
# The AgentWatch web app (Next.js). Build from the repository root:
#   docker build -f deploy/docker/web.Dockerfile -t agentwatch-web .
# The SDK wheel is not built here: dist/sdk (agentwatch_sdk-<version>-py3-none-any.whl and
# manifest.json) must already exist in the build context, or the build fails. deploy/cloudbuild/web.yaml
# builds it in its first step; for a plain `docker build`, run `make sdk-wheel` first.
# Node 22 on Debian bookworm, pinned by digest (node:22-bookworm-slim).
FROM node@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

ENV NEXT_TELEMETRY_DISABLED=1
# pnpm at the version package.json pins (packageManager).
RUN corepack enable && corepack prepare pnpm@10.17.1 --activate

WORKDIR /agentwatch
# Dependencies first, so a code change does not reinstall them.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/
COPY packages/ui/package.json packages/ui/
COPY packages/sdk-typescript/package.json packages/sdk-typescript/
RUN pnpm install --frozen-lockfile

COPY apps/web apps/web
COPY packages/ui packages/ui
COPY packages/sdk-typescript packages/sdk-typescript
RUN pnpm --filter @agentwatch/web build
# The wheel the web app serves. It resolves `../../dist/sdk` from /agentwatch/apps/web, the default
# of AGENTWATCH_SDK_DIR. Copied after the build so a new wheel does not invalidate the build layer.
COPY dist/sdk /agentwatch/dist/sdk

# The sign-in default (`AGENTWATCH_WEB_AUTH=required`) is kept: never set `off` on a deployed host.
# AGENTWATCH_API_URL (the worker) and AGENTWATCH_WEB_PUBLIC_URL are set where the image runs.
ENV NODE_ENV=production
RUN chown -R node:node /agentwatch/apps/web/.next
USER node
EXPOSE 8080
CMD ["sh", "-c", "exec pnpm --filter @agentwatch/web exec next start -H 0.0.0.0 -p ${PORT:-8080}"]
