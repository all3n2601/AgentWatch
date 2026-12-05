# 0022: step-features-v3 reads the model server's cgroup CPU stall at each model call's edges

Date: December 5, 2026. Status: proposed on the local branch `feature/model-server-cpu-stall`
(not pushed; review findings of 2026-12-05 applied). Adds runner `agent-runner-v6`, coverage
method `coverage-v7`, three live-contracts-v1 metrics, the Compose service `model-server-cgroup-reader` and feature version
`step-features-v3`. Keeps `step-features-v1`, `step-features-v2`, every dataset schema, split
assignment and evaluation contract unchanged.

**Context.** `cpu_sandbox` is the attribution model's weakest class. On the split-v6 validation
rows of dataset `steps-v1.4+5b53b93abed8`, the largest single gap is model calls slowed by CPU
contention whose sandbox cgroup stall (`cgroup_psi_stall_fraction`) reads below 0.01: 44 steps,
recall 0.27, 32 of the 77 `cpu_sandbox` misses. During a model call the runner and its cgroup are
idle; the slowed work runs in the model server (Ollama or vLLM) in a Docker Desktop container on
the same WSL2 VM. No `step-features-v2` input measures that container: host PSI is VM-wide and
the cgroup counters describe the runner.

**Feasibility (2026-12-05, RTX 5070 laptop, WSL2 kernel 6.18.58.1, Docker Desktop 29.8.2, API
1.56; no model request and no CPU or GPU load).**

- Direct reads from WSL Ubuntu do not work. Each WSL2 distribution has its own cgroup namespace:
  Ubuntu's `/sys/fs/cgroup` root shows its own tree (its `cpu.pressure` `some` total was 27,366 us
  while `/proc/pressure/cpu` read 2,869,806,368 us), with no `docker/` directory. PID namespaces
  are separate too, so no container process appears in Ubuntu's `/proc` (79 processes, none of
  Docker's), and `/proc/<pid>/cgroup` cannot be used. `/mnt/wsl/docker-desktop` shares CLI tools
  and sockets only.
- The Docker API is not a per-call route: Ubuntu has no Docker WSL integration, the shared
  `docker.proxy.sock` is `root:root 0660`, and `docker inspect` through `docker.exe` (WSL
  interop) took 0.15 to 0.22 s per call. `docker exec` per model call was rejected as too slow
  before measuring. Exposing the daemon on TCP was not considered.
- A container in the host cgroup namespace (`--cgroupns=host`) sees every container's cgroup,
  read-only, at `/sys/fs/cgroup/docker/<full container ID>/` (Docker Desktop uses the cgroupfs
  driver). With `agentwatch-ollama-1` started and idle (no request), its `cpu.pressure` had both
  a `some` and a `full` line, and the directory's inode (the kernel's cgroup ID) was readable.
- All WSL2 distributions share one network namespace, so a port Docker Desktop publishes on
  `127.0.0.1` is loopback from Ubuntu, exactly as the runner reaches Ollama on 11435. A test
  reader in `python:3.13-slim` with `--cgroupns=host` answered from Ubuntu in 0.52 ms median
  (p95 0.75 ms, max 2.3 ms, 200 requests). The Compose service in this change, running as
  `nobody` with no capabilities and a read-only root, read the running Postgres container's
  cgroup from Ubuntu through the runner's own client in 0.75 ms median (p95 1.16 ms, max 5.7 ms,
  200 requests); resolving the container with `docker inspect` through `docker.exe` took 0.22 s.
  Every container was left as it was found.

**Decision.**

- **Route.** The Compose service `model-server-cgroup-reader` (profile `cgroup-reader`, `make
  cgroup-reader-up`) runs `services/agent/src/agentwatch_agent/cgroup_reader_server.py` in the
  pinned Python image with `cgroup: host`, user `65534`, `cap_drop: [ALL]`, `no-new-privileges`, a
  read-only root and 64 MiB, published on `127.0.0.1:18090`. Its one route,
  `GET /v1/containers/<64 lowercase hex>/cpu.pressure`, accepts only a full container ID and
  reads only `docker/<id>` or `system.slice/docker-<id>.scope` (Docker's two cgroup layouts),
  opening the directory once so the text and the cgroup ID describe the same cgroup. It returns
  the raw file (at most 4 KiB) and the cgroup ID, or an error code. It imports nothing from
  AgentWatch, so the stock image runs it.
- **Identity, once per run.** With `--model-server-cgroup-reader` (or
  `AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL`), the runner resolves `--model-server-container`
  (default `agentwatch-ollama-1` or `agentwatch-vllm-1` by backend) during setup, before the run
  is registered, with `docker inspect` (`docker`, then `docker.exe`; 10 s timeout, no shell; the
  helper `docker_inspect` is now shared with `vllm_launch`; the name is passed after `--` and
  must be nonblank and not start with `-`). It is `resolved` only if the model endpoint's host is
  loopback (`localhost` or a loopback address; a remote endpoint is never resolved, because a
  local container publishing the same port number is not the server the run calls), the
  container's ID is exactly 64 lowercase hex characters, and the container is running and
  publishes the endpoint's port on loopback. Evidence keeps the endpoint host, the ID,
  `StartedAt`, and the reason when unresolved.
- **Readings, per model call.** Just before a model call's step starts (after any admission
  wait) and just after it ends (right after the terminal event, before the placement read), the
  runner reads the reader within 0.2 s, taking a tick just before and just after the read. The
  reading's tick is their midpoint, so each total is within half the read's duration of its
  tick. Each reading is three ResourceSamples of the call's own inference resource at that tick:
  `inference.server_cgroup.cpu.psi.some.total_usec.v1` and
  `inference.server_cgroup.cpu.psi.full.total_usec.v1` (class `inference`, microseconds, minimum
  0), and `inference.server_cgroup.read_seconds.v1` (seconds, minimum 0), the read's duration
  between its two ticks (measured whenever a read was made, even one that failed). They are
  bracketing counter readings on the call's edges, not samples on the cadence; a
  call shorter than the 0.25 s sampling interval is covered. Tool and retrieval steps get none.
- **Never zero for missing.** A reading that cannot be measured is emitted with a reason:
  `unavailable` (container unresolved, reader unreachable or timed out, cgroup gone, or a cgroup
  ID different from the call's start reading, which is a restart or recreation during the call),
  `unsupported` (no `cpu.pressure`, or no `full` line) or `malformed` (a reply or file that does
  not parse, a total that is not a whole non-negative count). Every transport or HTTP failure,
  including a truncated reply, is `unavailable` for that reading and never fails the run. Nothing is read when no reader is
  configured, and evidence says `not_configured`.
- **Bounds, declared on 2026-12-05 before any reading was recorded.** A bracket is used only if
  both reads' durations are measured and together at most 10% of the span between the two
  midpoint ticks (`MAX_READ_SHARE_OF_SPAN`), so the timing error is at most 5% of the span. A
  stall fraction above 1.05 (`STALL_FRACTION_TOLERANCE`), which that error cannot produce, is
  null, not kept. Under contention the end read can approach the 0.2 s timeout; on a 0.5 s call
  that would otherwise give a fraction near 1.3. `step-features-v3` and `coverage-v7` declare
  the same values (a contract test compares them); `coverage-v7` reports why each fraction is
  null.
- **Versions.** `agent-runner-v6`; `RunConfiguration.model_call_metrics` names the three
  metrics when a reader is configured, so a configured run has another configuration digest. The
  sample budget counts 6 records per allowed model call (`config.model_call_records`, used by the
  runner, the configuration and the capacity sweep). Evidence adds `model_server_cpu` (identity,
  availability counts, `read_latency`: reads, timeouts, median, p95 and maximum read seconds;
  and read cost) and each model call's start and end reading.
  `coverage-v7` keeps these readings out of `sampling`, the cadence limits and every step
  window, and reports them per model call, matched by the ticks the evidence records.
- **`step-features-v3`** (`agentwatch_features.live_v3`) is every `step-features-v2` input,
  computed by the v2 code and unchanged, then `model_server_psi_stall_fraction` and
  `model_server_psi_full_stall_fraction`. For a model call, each is found with v2's bracket rule
  among the readings of the step's own resource, service and clock, then tied to this call: the
  start reading is not older than the step's submission, and neither reading is more than 1 s
  from the edge it bounds. The value is the counter's gain over the bracket span in
  microseconds, under the bounds above. It is null for every other step type, for journals
  without the readings (every run before `agent-runner-v6` and runs without a reader), and for
  any missing, unmeasured, decreasing, distant, zero-span, slowly read or impossible bracket, so
  existing journals still yield a v3 row for every step with a v2 row. A feature row carries no
  reason for a null; the coverage report does. `FeatureRowV3` adds `model_server_sample_ids`
  (the readings, then the reads' durations). A started model call still waiting for its end
  reading is listed in `open_bracket_step_ids`.

**Consequences.**

- `step-features-v2` rows are unchanged by the new readings (they read other metrics), and its
  code changed only by moving the bracket search into `bracket_stream` (tests compare v2 rows with
  and without the readings, and v3's v2 part with v2). Nothing serves or releases v3 yet: the
  worker still computes and stores `step-features-v2` rows, `MODEL_INPUTS` keeps 18 inputs, and
  the served pair is unchanged.
- **Not done here, and needed before a model uses v3:** a dataset schema `steps-v1.5` (two
  appended nullable FEATURE columns, minimum 0, frozen from its first release with its TFDV
  schema), replay rows built with `compute_feature_rows_v3`, a split assignment `split-v7` that
  is `split-v6` with `feature_versions = ["step-features-v3"]`, an evaluation contract
  `eval-contract-v7` pinning `steps-v1.5`, `MODEL_INPUTS` with 20 inputs (a pair trained on 18 is
  then refused at load), worker serving of v3 with the open-bracket rule above, and the web view.
  `split-assignment-v6.toml` and every frozen contract stay as they are.
- **Recording.** Only runs recorded with the reader running and configured carry the inputs.
  The ~79k existing rows keep them null; LightGBM treats them as missing. Missing readings may
  cluster on contended runs: a starved reader or runner answers slowly, so reads time out or
  exceed the read-share bound exactly when contention is high. A pilot must report the null rate
  per condition (`model_server_cpu.read_latency` and the coverage reasons) before the inputs
  are trusted; a model could otherwise learn missingness itself as the contention signal. Whether enough new
  runs of the weak case exist to learn from them is a data question for the next dataset.
- **Overhead.** The readings add about 1 ms of reader time per model call (half inside the call's
  queue time, half before the next step is submitted) plus a `docker inspect` during setup. This
  changes instrumentation: the instrumentation overhead must be re-measured under a declared
  protocol before a model trained on `agent-runner-v6` data can be promoted. The declared
  measurements sample around a tool step (`agent-overhead-v1`) and around a model request
  (`resource-sampling-overhead-v1` and `-v2`) but take no edge readings, so the model-request measurement's
  sampled condition must add them (a new protocol version, declared before measuring).
  `model_server_cpu.read_cost` records each run's wall and thread CPU time of the reads.

**Limitations.**

- The reader sees every container's cgroup on the Docker host (read-only, PSI files only, on
  loopback). It is a new local service to run and keep pinned; its image is pinned by digest.
- The stall is the container's: it includes competing requests the server handled during the
  call, and the reads themselves (about 1 ms against calls of 0.2 s or more). It says the server
  waited for CPU, not which process caused it.
- A total is read at an unknown instant inside its read; with midpoint ticks and the read-share
  bound the span's error is at most 5%, and the fraction keeps that uncertainty.
- A call ended by cancellation is closed after the run stops and has no end reading (null).
- A restart between runs is caught by resolution and the cgroup ID; a restart between two calls
  is not an error (each call has its own pair of readings). A counter that only grew past its
  old value after a restart within one call is caught by the cgroup ID, not by the values.
- Only Docker's cgroupfs and systemd layouts are read; Podman, nested runtimes or Kubernetes
  pods would need another route.
- Not verified live: no model call has been recorded with the reader, so it has not yet been
  shown that the readings rise during model calls under CPU contention.
