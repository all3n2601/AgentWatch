# Enterprise accounts: operator runbook

This page is for the person who runs AgentWatch for enterprises: creating the first admin,
configuring web sign-in, inviting people, resetting passwords, and knowing what a signed-in
member can and cannot see. The design is in the
[enterprise accounts spec](superpowers/specs/2026-12-02-enterprise-accounts-design.md), the
decision and its known gaps in [ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md), the
worker's HTTP behaviour in the [ingestion API](ingestion-api.md#authentication-and-tenancy), and
the status of each item in the [project checklist](project-checklist.md#enterprise-identity-and-tenant-isolation-in-the-worker--2026-12-02).

Status (2026-12-02): the worker side (PR 1), the web sign-in and admin dashboard (PR 2) and the
SDK key, `model` label and SDK download (PR 3) and the enterprise Home (PR 4) are implemented on
branches that are not merged. The run publisher and the dataset extractor's API source
still present no credential (see the known limits).

## What runs where

The worker owns identity, sessions, SDK keys, the audit log and tenant filtering, all in the
same PostgreSQL database as the runs. The web app is a client of it. After sign-in the web
server keeps the worker's session token in an `HttpOnly`, `SameSite=Lax` cookie named
`aw_session` (`Secure` in a production build) and sends it to the worker as the bearer on every
call. Browser JavaScript never sees the token. The web server's proxy only checks that the
cookie exists; every page, route handler and Server Action asks the worker who the session
belongs to, so a forged or expired cookie never grants access.

## Settings

| Variable | Read by | Meaning |
|---|---|---|
| `DATABASE_URL` | worker, `make create-admin` | PostgreSQL DSN. |
| `AGENTWATCH_AUTH_MODE` | worker | `required` (default): every request needs a bearer. `open` is for local development only and the worker refuses to start in it once any enterprise exists. Leave it unset. |
| `AGENTWATCH_SERVICE_TOKEN` | worker; web server only with `AGENTWATCH_WEB_AUTH=off` | Optional platform service secret (at least 16 characters, use 32 random bytes; guesses are not rate limited). A production web build ignores it. |
| `AGENTWATCH_API_KEY` | Python SDK, agent runner and CLI, attribution-latency measurement | The bearer these producers send: an enterprise SDK key (Settings > SDK keys) to record into that enterprise, or the worker's `AGENTWATCH_SERVICE_TOKEN` value for platform-level producers. Unset or empty sends no header. A value with whitespace or non-ASCII characters stops the client at construction. Never commit it. |
| `AGENTWATCH_API_URL` | web server, SDK example, agent CLI | Worker base URL, for example `http://127.0.0.1:8090`. Must not contain a username or password (it fails closed and logs once). |
| `AGENTWATCH_SDK_DIR` | web server | Directory with the SDK wheel and `manifest.json` built by `make sdk-wheel`; default `../../dist/sdk` from `apps/web`. Not a secret. See [Building the SDK wheel](#building-the-sdk-wheel). |
| `AGENTWATCH_SDK_API_URL` | web server | Optional. The address SDK users can reach the worker on (it need not equal `AGENTWATCH_API_URL`, which is where the web server reaches it). The SDK tab puts it in the first-run `export AGENTWATCH_API_URL=...` command; unset, the tab shows the placeholder `https://<worker-address-from-your-administrator>`. Plain `http` or `https` address only: no username, password, query or fragment, at most 200 characters. An invalid value is ignored with one warning in the web server log (the value is not logged) and the placeholder is shown. Not a secret. |
| `AGENTWATCH_HOME_COOLDOWN_SECONDS` | web server | Optional. Seconds the enterprise Home reuses a successful load for the same signed-in user, scope and model group (default 5; `0` turns the reuse off; a value outside 0 to 60 is ignored). Per web-server process; see [Enterprise Home](#what-a-home-view-costs-and-how-it-is-limited). Not a secret. |
| `AGENTWATCH_WEB_AUTH` | web server | `required` (default) or `off` (lowercase; any other value stops the server). `off` makes every visitor a platform admin and is for local development only: `make dev-web` sets it. A production build in `off` mode logs a warning and sends no credential. See [Local development with web sign-in off](#local-development-with-web-sign-in-off). |
| `AGENTWATCH_WEB_PUBLIC_URL` | web server | The public origin of the web app, scheme and host only, for example `https://agentwatch.example.com`. Invite and reset links are built from it. Required in production: without it the dashboard refuses to create an invite or reset link rather than trust the request's `Host` header. Development and `off` mode fall back to the request's host. Not a secret. |
| `AGENTWATCH_ADMIN_PASSWORD` | `make create-admin` only | The first admin's password, read from the shell environment (the Makefile does not load `.env`). Unset it to be prompted. Never commit a value. |

`.env.example` documents each with a placeholder. The web server reads the root `.env` through
`apps/web/next.config.ts`; a value already in the shell wins.

## Local development with web sign-in off

The web app now defaults to `AGENTWATCH_WEB_AUTH=required`, so **every** way of starting it needs
a signed-in account unless you opt out: `next start`, `pnpm dev` and `pnpm --filter
@agentwatch/web dev` (the root `package.json` `dev` script and the design-system page's
instructions) all land on `/login` now. For local development use `make dev-web`, or set
`AGENTWATCH_WEB_AUTH=off` yourself, and run the worker in `open` mode (`make dev-worker`).

`off` has no account: every visitor is treated as a platform admin in the UI and the web server
presents `AGENTWATCH_SERVICE_TOKEN` to the worker when one is set. The worker's admin routes need
a real platform-admin session, which `off` mode cannot provide, so in `off` mode:

- the Admin link, `/admin/**` (answers 404), the Settings "Open Admin" link and the Runs and Live
  enterprise selector are not offered, and invites, resets and key revocation are unavailable;
- the pages that read local files (experiments, Data quality, Controls, the assistant and
  insights) still open for everyone.

To use the admin pages, run the web app with `AGENTWATCH_WEB_AUTH` unset and sign in as a platform
admin (see below). Do not set `off` on a deployed host: a production build logs a warning and
sends no worker credential, but it still opens **every page that reads local files** (dataset,
experiments, assistant, insights) to any anonymous visitor, not only the UI shell.

## First platform admin

No account exists by default. With the worker's database reachable:

```bash
AGENTWATCH_ADMIN_PASSWORD='<a long random password>' make create-admin EMAIL=you@example.com
```

The command migrates the schema, creates one `platform_admin` and never prints the password. It
fails with "A user with that email already exists" if you run it twice. There is no operator
command yet to reset the last admin's password when no admin session is left; keep a second
admin or a database backup (ADR 0016, gap 10).

Start the worker with the default `required` mode and the web app with `AGENTWATCH_WEB_AUTH`
unset (or `required`):

```bash
uv run --package agentwatch-worker uvicorn agentwatch_worker.app:app --port 8090

export AGENTWATCH_API_URL=http://127.0.0.1:8090
export AGENTWATCH_WEB_PUBLIC_URL=http://127.0.0.1:3000
pnpm --filter @agentwatch/web build
pnpm --filter @agentwatch/web start
```

Open the web app and sign in at `/login`. An admin lands on `/admin`.

## Creating an enterprise and inviting people

1. `/admin` > Create an enterprise: a name (up to 80 characters) and a slug (lowercase letters,
   digits and hyphens, 2 to 39 characters, starting with a letter or digit).
2. Open the enterprise, then Invite a member: enter the invitee's email and choose Create invite.
   The page shows the invite link **once**. AgentWatch sends no email; copy the link and send it
   over a channel you trust. The worker stores only a hash of the token, so after you dismiss
   the notice or reload there is no way to show it again: create a new invite instead.
   A link is valid for 7 days and works once. Anyone holding it can create the account for that
   email until it expires, and invites cannot be listed or revoked yet (ADR 0016, gap 13).
3. The invitee opens the link, chooses a password of at least 12 characters, and is signed in on
   Home. The enterprise page then lists them under Users.
4. A member creates SDK keys under Settings > SDK keys. A key is shown once, to the member who
   creates it; admins see only each key's visible prefix. Give the key to the producer as
   `AGENTWATCH_API_KEY` (or `LiveClient(url, api_key=...)`); the SDK sends it as
   `Authorization: Bearer aw_live_...` and the run is recorded under the key's enterprise. A
   revoked key or a suspended enterprise gets `401` or `403` on the next request; the SDK raises
   `AgentWatchAuthError`, whose message never contains the key. To confirm which enterprise a
   key records into before recording, call `LiveClient.whoami()` (`GET /v1/live/whoami`): it
   returns the resolved `kind`, the enterprise's id, name and status, and the key's id, name and
   visible prefix, never the key itself. The platform service token and an open-mode worker
   with no credential report no enterprise (their runs are unassigned). See the
   [SDK README](../packages/sdk-python/README.md).

## Building the SDK wheel

The Python SDK is distributed as one wheel built from `packages/sdk-python`. Build it when you
cut a release, on a machine with [uv](https://docs.astral.sh/uv/) and the release commit checked
out:

```sh
make sdk-wheel
```

This writes two files to `dist/sdk/` (gitignored; no wheel is ever committed), or to
`SDK_WHEEL_DIR=<dir>` if you set it:

- `agentwatch_sdk-<version>-py3-none-any.whl`, containing only the `agentwatch_sdk` package.
- `manifest.json` with `filename`, `version`, `sha256`, `size_bytes`, `requires_python` and
  `built_from_commit`. The commit ends in `-dirty` when `packages/sdk-python` has uncommitted
  changes, so a wheel built from a modified tree is never labelled as the clean commit.

The build is reproducible given the same toolchain: every timestamp in the wheel comes from
`SOURCE_DATE_EPOCH`, which defaults to the commit time of `HEAD`. The same commit, the same
`SOURCE_DATE_EPOCH`, the same uv and the pinned build backend (`hatchling==1.33.0` in the SDK's
`[build-system]`, recorded in the wheel as `Generator`) give the same SHA-256; a different uv or
hatchling can change the bytes. The manifest records the commit, not the toolchain, so
`make sdk-wheel` prints the uv and hatchling versions it used (kept in the build log, for
example `uv 0.13.1; hatchling 1.33.0`). Set `SOURCE_DATE_EPOCH` yourself to build outside a git
checkout (the script refuses to guess a clock). The wheel is built in a scratch directory and
moved into place before the manifest, so a failed or interrupted build never leaves a
half-written wheel; a wheel from an older version is removed after the new manifest is written.
The version is declared once, in `packages/sdk-python/src/agentwatch_sdk/__init__.py`.
Treat `built_from_commit` as an opaque label: it can be `unknown` (the build could not ask git)
or end in `-dirty` (the SDK sources had uncommitted changes), so do not parse it as a bare commit.

Give the web server the directory through `AGENTWATCH_SDK_DIR` (mount or copy `dist/sdk` next to
it; the default `../../dist/sdk` resolves from `apps/web`). The web app serves the wheel to
signed-in members and platform admins and checks its SHA-256 against the manifest on every
download, as described next. When the directory, manifest or wheel is absent, unreadable or does
not match, the SDK tab says the package is unavailable instead of serving anything, and the rest
of the app is unaffected.

## The SDK download

A member's Settings has an **SDK** tab (next to Account and SDK keys). It shows the wheel's
version, the Python requirement recorded in the wheel (for example `<3.15,>=3.13`), its file
name and size, the build label from the manifest (`built_from_commit`, shown as given: it can
be `unknown` or end in `-dirty`) and its SHA-256, with a copy button and a download button. Under
that are the install commands (`pip install ./<file>` and `uv pip install ./<file>`) and the first
run: create a key on the SDK keys tab, save the example script, set `AGENTWATCH_API_URL` and
`AGENTWATCH_API_KEY`, and run it with an optional `--model` label. The tab shows the address from
`AGENTWATCH_SDK_API_URL` in the environment commands when an operator set it, and otherwise an
unmistakable placeholder (`https://<worker-address-from-your-administrator>`) that is not a valid
command until replaced; the worker's own address is never shown. The script and commands on the tab are the text of
`packages/sdk-python/examples/record_run.py`, kept identical by a test.

`GET /api/sdk/wheel` serves the file to any signed-in member or platform admin (`401` JSON with
no session, `403` for a suspended account). For each request it reads the manifest, reads the
wheel once, compares its size and SHA-256 with the manifest and returns those same bytes with
`Content-Disposition: attachment`, `X-Content-SHA256` and `Cache-Control: no-store`. The file
name comes only from the manifest and only when it matches
`agentwatch_sdk-<version>-py3-none-any.whl`, a bare name read from inside `AGENTWATCH_SDK_DIR`
(on POSIX systems the file is opened with `O_NOFOLLOW`, so a symlink is refused; where the
platform has no `O_NOFOLLOW`, such as Windows, that guard is not applied); the request chooses nothing. Failures answer `503` with JSON
`{error, kind}` and no wheel bytes; for a platform admin a `not_built` answer also carries
`operatorHint` (how an operator builds the package), which members are never shown:

| `kind` | Cause | The tab says |
|---|---|---|
| `not_built` | No directory or no `manifest.json` | The package has not been built on this server; ask your administrator. The operator's step, `make sdk-wheel` (see [Building the SDK wheel](#building-the-sdk-wheel)), is in the admin's `operatorHint` only |
| `unreadable` | Manifest unparseable, oversized or of the wrong shape, or the wheel cannot be opened | The package could not be read; ask your administrator |
| `integrity` | The manifest names something other than a bare wheel name, or the wheel is absent, a symlink (POSIX only), over 32 MiB, or differs in size or SHA-256 | The package does not match its manifest; ask your administrator to rebuild it |

The check protects against a stale, truncated or damaged file, for example a rebuild that
replaced the wheel but not yet the manifest. It is not a signature: whoever can write
`AGENTWATCH_SDK_DIR` can write both files, and the checksum does not prove who built the
package. The wheel is reproducible only given the same toolchain (see above), so two builds on
different machines can differ. Downloads are not audited: the worker's audit log has no event
for them yet.

## Enterprise Home

A member's Home (`/`) shows their enterprise's own recorded live runs grouped by the `model` label
the SDK sent with each registration, shown exactly as recorded (`review-model:1b`, never the
research dataset's friendly "Review-model 1B"; `qwen3:1.7b` and `Qwen3:1.7B` are two groups with
two names). A run sent without a label is its own group, **No model recorded**; it is never
merged into a model or guessed. A label spelled `No model recorded` is shown quoted. One link per group (the model switcher,
hidden when there is only one group) selects it with `?model=<label>` or, for the unlabelled
group, `?unlabelled=1`; an unknown `?model=` value falls back to the group with the most runs (ties: the
group with the newest run). A member's
`?enterprise=` is ignored, and the worker pins every read to their enterprise, so another
enterprise's runs and labels never reach the page.

A platform admin without a scope still sees the project's research-dataset Home. With
`?enterprise=<id>` (or `unassigned`, the runs recorded before accounts) the admin sees that
scope's live Home; the Enterprise selector in the top bar, now also on Home, sets it. With web
auth `off` an admin's `?enterprise=` is honoured the same way, and the scope is named by its id
because the enterprise list is a worker admin route.

What the page covers is stated under the "Home" title, in three lines (2026-12-02):

- **Run figures:** the listed page and when its runs were recorded, in UTC ("Newest 50 runs ·
  Nov 26, 2026, 22:38–22:48 UTC; older runs are not in these figures", or "All 4 runs · …" when
  the page holds every run). The Run states donut repeats its own window beside its counts ("23 of
  the newest 50 runs · …" when another model shares the page).
- **All time:** every run in the scope by state, from one worker count
  (`GET /v1/live/runs/counts`, scoped exactly like the run list: a member's own enterprise, an
  admin's chosen enterprise or Unassigned): total, completed, failed, cancelled, in progress when
  any, and the first and last recorded day ("5,928 runs · 5,750 completed · 177 failed · 1
  cancelled · Oct 21, 2026 – Nov 26, 2026"). It is the whole scope, not the selected model. If the
  count cannot be read the line says "Unavailable — All-time totals could not be read: <reason>"
  and never shows zero or the page's counts; such a load is not kept for the 5 s reuse. The list
  and the count are separate statements, so a run recorded between them can be in one only.
- **Step figures:** which runs the step-level figures come from ("the newest 20 runs of
  qwen3:1.7b", or "14 of the newest 20 runs …").

The figures themselves are bounded:

- Run states come from the newest 50 runs of the scope (one list page).
- Step-level figures (call types, queue and execution time, attributions) come from the newest 20
  runs of the selected group only, read as one run snapshot and one attribution page each, at
  most four reads at a time and none started after 20 s. The scope line says how many of those runs
  actually contributed ("14 of the newest 20 runs"). A step or attribution page that could not be
  read, or one that holds more rows than were read, is named in a Coverage notes panel and the
  figure is shown as "at least"; it is never shown as zero.
- Run states are completed, failed, cancelled and in progress, as recorded. A live run records
  how it ended, not whether its task passed, so there is no pass or fail figure.
- Not measured for live runs, in one line under the queue and execution panel ("Not measured
  for live runs: Largest observed slowdown · Task pass or fail · Learned model readings"), whose
  "Why" disclosure gives each reason: the largest observed slowdown (it needs a clean-replay
  baseline of the same workload), the task's pass or fail result, and the learned model's
  readings while the served model is not promoted or has scored none of the rows read (its
  section appears instead once a promoted model has scored rows). Host telemetry, the rule
  baseline and the learned model stay in their own sections and read "Unavailable — <reason>"
  while their attribution pages cannot be read or hold no usable rows, so a failed read is never
  listed as "not measured". None
  is ever shown as zero or borrowed from the dataset. The rule baseline is a rule verdict
  (`rules-v1` can only name `cpu_sandbox`), not a measured stage count; the learned model is
  shown only when the page reports it promoted, and as a classifier output rather than a
  calibrated confidence.
- Queue time and execution wall time are summed only over finished steps that measured them and
  are kept apart from the attribution readings; execution wall time is when a step ran, not pure
  useful work.

The page is rendered on the server when it is opened and does not refresh itself; reload it to
read again. The dataset Home's assistant and release wording are not shown on this page.

The page draws the same 3D campus as the dataset Home (the static picture when WebGL is
unavailable), fed by `lib/live-campus-status.ts` from the figures above and not by the dataset's
`lib/campus-status.ts`. What each building says:

- **Agent gateway:** "N runs listed", the newest-N sample (never "all runs"), the runs in the
  selected model group and, when step details were read, "Steps recorded" (every step the read
  runs reported, including untimed and unfinished ones) with "Step figures from: M of the newest
  N runs of <model>", the scope line's own wording.
- **Model runtime, Retrieval, CPU tool:** the number of model, retrieval and tool calls the
  sampled runs recorded, stated with the runs it covers ("12 model calls recorded across 5 of 20
  sampled runs") and as "at least" when a sampled run's steps could not be read or steps wait for
  a missing revision, or "Unavailable" when step details could not be read at all; a call type
  with no calls is a measured zero. The building chip's accessible name carries the same text,
  so it is never read as a count over the group's listed runs. These buildings carry no colour and
  read "Not judged": excess wait is measured against a clean-replay baseline, a live run is
  recorded once and has none, so "Excess wait" is "Unavailable" and the roads between the
  buildings carry plain beads. The rule baseline's verdict is not used here (it names only
  `cpu_sandbox` and is not per stage).
- **Complete:** the run states as recorded (completed, failed, cancelled, in progress) and the
  share of completed or failed runs that failed (cancelled and in-progress runs are listed and
  left out of the share). It is coloured with the dataset campus's failure-share thresholds
  (display emphasis, not a quality gate) only once a run has completed or failed. The exit road
  flags that failed share; nothing is called "passed".

The scene's legend and caption are 14 px. The caption is one sentence: "Recorded runs, not live
traffic, with excess wait not measured for live runs; select a building to see its counts." (the
selection clause only once the 3D scene is interactive). Selecting a building opens its card on
the page; it links nowhere.

Shared interfaces this changed, for reviewers: `CampusLiveScene` (`components/widgets/campus-live-scene.tsx`)
takes a required `caption: string` in place of `releaseName` (`components/model-overview.tsx`, the
dataset Home, is the only other caller and passes `Recorded in <release>, not live traffic`, the
text it showed before), plus optional `legendItems` (default `DATASET_LEGEND_ITEMS`, the four
dataset items), `legendClassName`, and (2026-12-02) `interactiveCaption` (the caption once
buildings can be selected, used instead of appending " · select a building to open it") and
`legendSize` (`compact`, the default and the dataset Home's 12 px, or `readable`, 14 px);
`StageStatus` (`lib/campus-status.ts`) gains the optional
`statusWord`, shown on a stage card's badge instead of "No data" when set (no dataset stage sets
it, and `campusStages` and `campusTraffic` behave as before); the scene's stage chips and its
pause and back buttons gain an invisible 44 px hit area (classes only); `KeyValueList` values
may wrap long unbroken text. The scope lines sit under the title in normal flow above the scene
(not floating over it), so a long model label cannot run under a building chip; the scene takes
the remaining height of the first screen. The scope lines and the campus cards share
`stepCoverageText` (`lib/live-home-view.ts`).

### Unusually slow runs and passed vs failed paths

The run analyses have their own page, **Analysis** (`/analysis`, 2026-12-03), listed after
Runs in the side navigation and in the mobile navigation grid for members and platform admins.
They were first built as two sections at the foot of the live Home; Home no longer reads them,
which takes about 1.2 s of worker database time off every Home view on the review copy (the
measured 970 ms slow-run read, 28 ms task list and 230 ms task comparison below).

The page covers every completed and failed run of the scope up to the worker's bounds, not the newest-50 page,
from the worker's `GET /v1/live/analysis/slow-runs` and `GET /v1/live/analysis/paths`
([Run analyses](live-ingestion.md#run-analyses)), scoped like the run list. A member always gets
their own enterprise: a `?enterprise=` they send is not forwarded, and the worker pins them
anyway. A platform admin picks the scope with the header's Enterprise selector, as on Home, Runs
and Live: an enterprise, `unassigned`, or none, which reads every enterprise's runs (unlike
Home, where no scope means the research dataset). Changing the scope drops `?task=` and
`?server=`, whose tasks belong to the previous scope. The subtitle names the scope ("in the
runs of Acme Research", "in the unassigned runs", "in every enterprise's runs"), and its info
tooltip says what the page reads.

At the top, a summary answers "Which runs were unusually slow?" ("292 of 5,863 runs judged were
unusually slow", with the largest part's share of the extra time) and "How do failed runs differ
from passed ones?" ("94 of 601 runs of fix-window-count-r1 failed", with the steps the failed
path skipped or added), each with a link to its section. Each summary card and each section is
read under its own loading state, and a summary and its section share one worker read per page
view (React `cache`), so the page makes the same reads as one section each. An analysis that
cannot be read says "Could not be read" in the summary and "Unusually slow runs could not be
read" or "Passed and failed paths could not be read" with the reason in its section, and is never
shown as an empty analysis.

Colours keep one meaning across the page: hatched amber is waiting for a runner slot, green is
working (model, tools, retrieval in three shades), filled grey is time outside the steps and an
empty outline is the time up to a normal (median) run; red marks only a failed step and orange only a step one path took
and the other skipped. Each chart leads with a sentence that holds the real number and has a
"How to read this" line; units are written in words.

**Unusually slow runs** compares each completed or failed run with the completed runs of the
same task, on the same model server with the same limit setting, as recorded. A run is
unusually slow when it is slower than 95% of those completed runs and more than twice their
median. Only completed runs set that baseline, so quick failures cannot lower it; cancelled runs
are left out, as in Passed vs failed paths (2026-12-04, review of #121). A group needs at least
20 timed completed runs to be judged ("Not enough completed runs of these tasks to judge" names
the ones that have fewer, with their run and completed counts). Groups use the task id exactly
as registered, so `fix-window-count-r1` and `fix-window-count` are two tasks. When no limit setting was linked to a run, its group says "limit setting not recorded"
and groups by task and model server alone.

- One sentence leads with the real numbers ("292 runs were unusually slow; 93% of the 3,337
  seconds of extra time the slower parts added was the model working longer."), then the rule
  in words.
- **Where the extra time went** draws one labelled bar per part that added time, largest first:
  **waiting for a runner slot** (the steps' submitted-to-started time), **model working**,
  **tools**, **retrieval** and **outside the steps** (run time outside those steps), each with
  its seconds in words and its share of the extra time the drawn parts added, the same
  denominator as the lead sentence and the chart's accessible name, so the drawn shares add up
  to 100%. A part that was quicker than typical makes the net extra time smaller than that sum;
  it is not used as the denominator, which would give the drawn parts more than 100%. The
  largest part is drawn at full strength and in bold; the rest are lighter in their own
  colours. A part that was quicker than typical is said in a line, not drawn as a negative.
- **The slowest runs** follow, most extra time first: five shown and the rest of the worker's
  list (at most 50) behind "Show N more slow runs", separated by thin dividers. Each row has
  the rank and task as its title, one muted line of model server, limit setting, state and date,
  and an **Open timeline** link to `/runs/<uuid>?tab=timeline`. Its headline is the run time
  ("74.1 seconds") with "51.1 seconds extra · 3.2× normal" beside it; screen readers get the
  same as one sentence ("Took 74.1 seconds: a normal run of this task takes 23.1 seconds, so 51.1
  seconds were extra (about 3.2 times normal)."). One bar of the run time follows, on one scale
  for every listed run, under two brackets that meet edge to edge and cover the bar: "normal 23.1
  seconds" over the empty outline and, larger and bolder, "extra 51.1 seconds" over the coloured
  parts. A bracket label too long for its bracket moves to its own line above, with a leader
  line down to the bracket, and a part is labelled on the bar only where its label fits (both
  decided by container queries), so labels never overlap. A normal run adds up the median of
  each part over the group's runs, so the extra splits exactly into parts; "How to read this"
  says "normal (median)" once. Under the bar a key names the parts largest first, each with a
  swatch of its colour or hatch; parts under 1% of the extra are added into "Other parts" with
  their swatches. The bar adds up to the run time: when a part was quicker than normal, the
  outline is shorter than a normal run and the coloured parts add up to more than the extra, by
  the time saved. A **Details** disclosure keeps the quieter notes: the slowest step against its
  normal time, any quicker part with that effect on the bar, the vLLM queue estimate, and the
  exact seconds of every part when some were added into "Other parts".
- Run time and parts come from each run's own step ticks on its own monotonic clock (only ticks
  on one clock are subtracted). A run with no single top-level step that has a start and finish,
  missing ticks, steps on several clocks or overlapping steps is not timed; how many were left
  out and why is listed, never counted as zero.
- **Model work is the model server's measured time for each call, so it includes any waiting
  inside the server.** For vLLM runs that recorded the server's queue counters, a separate line
  gives an estimate of that queue time ("Estimate, shared by overlapping runs: …"): the
  server-wide queue-seconds per request over the run's window, times the run's model calls,
  capped at its model time. It is server-wide and overlapping runs share it, so it is shown
  beside the measured parts and never added to or taken out of them. When the server's counters
  went down during the run (a restart), the run has no estimate.

**Passed vs failed paths** sets, for one task, the most common ordered step path of passed runs
beside the most common path of failed runs, the same step on the same row ("Passed" means the run
ended `completed` and "failed" that it ended `failed`, as the runner recorded; a live run records
no separate task result, and cancelled runs are left out).

- Steps are named in plain words from the tool name in the step id (`tool-3-read_file` is "Read
  file", its second use "Read file 2"; an unknown tool is quoted). Model calls between steps are
  left out. A step the runner refused or the tool failed is marked in red with its recorded
  reason. Tool arguments are not recorded, so no file name is ever shown or guessed.
- Rows are aligned (longest common subsequence); a step one side never took reads "(skipped)",
  and each differing row is highlighted in orange with a label in words ("The difference: failed
  runs never read file 2"). Headers give each path's run count; rarer paths are counted in a
  footnote.
- "What it doesn't prove" lists what else differs between the two paths' runs (model servers,
  limit settings, registration dates) and that the comparison is observed, not causal.
- The **Task** menu (`?task=`, the existing `FilterSelect`) lists only tasks with at least one
  passed and one failed run, most failed runs first, each with its counts
  ("fix-window-count-r1: 507 passed, 94 failed"), and the first is shown when none is chosen; a
  requested task that is not comparable is still offered, so the menu never claims another
  task. With no comparable task the section says "Nothing to compare yet". When a task's runs
  span model servers, the **Model server** menu (`?server=`) offers "Every model server" and
  "Only <server>: N passed, M failed" for each; choosing a new task drops the server. Each
  option's value is the page URL it opens, so the choice survives a reload or a shared link and
  keeps the admin's scope. The menus work by pointer, typing and arrow keys.

### What a Home view costs and how it is limited

An uncached view makes up to 1 list + 1 count + 20 snapshot + 20 attribution reads (42
requests) to the worker; the list and the count are read in parallel. Each request opens its own database connections (the worker has no connection pool), a
snapshot read locks the run's row, and an attribution read may compute and write rows. The worker
has no rate limit of its own, so the web server limits what one signed-in user can start. These
limits are per web-server process: a deployment with several web servers multiplies them, and
there is no worker-side limit behind them. No load test has been run, so no latency or connection
count is claimed.

- **One load per user.** While a user's load is running, any other Home request by the same user
  (another model, another scope, anything that does not resolve to the same group) makes no worker
  read and shows "Your Home is still loading from another request. Reload in a few seconds." It is
  a status page, not an error, an empty Home or zeros. Requests are compared by the group they
  resolve to, not by their `?model=` text, so any number of junk `?model=` values are the same
  request as no model and share the running load and its result. Telling groups apart needs the
  run list, so a request that arrives while the list is being read waits for that one read.
- **A short reuse of a settled load.** A successful result with no read notes is reused for 5
  seconds for the same user, scope and resolved group (`AGENTWATCH_HOME_COOLDOWN_SECONDS`, default
  5, `0` turns it off, at most 64 entries per process, oldest dropped first). This is a deliberate
  exception to "nothing is cached": figures can be up to the cooldown old, and a failure, an empty
  Home, a result with read notes or one whose all-time count could not be read is never kept, so
  an error is not served again. The entry is
  never shared across users, scopes or groups. Every request first goes through the page's session
  check (`requirePageSession`, which asks the worker who the session belongs to on each request),
  so a revoked or suspended session is refused before the reuse is consulted.
- **First-requester caveat.** A request that joins a running load, or is served from the reuse
  window, shows reads made with the first request's session. It is always the same user id, and
  the reads were started within the 20 s read deadline of the first request, and a reused result
  is at most the 5 s reuse window older than that.
- The loads of different users are independent: one user's load never blocks, or is shared with,
  another's.

- **Home makes no run analysis read** (2026-12-03): the analyses are on the Analysis page.
  Every Analysis view makes one slow-runs read and one or two paths reads (two when no task is
  chosen: the task list, then the first task), shared between the summary and the sections, and
  nothing is reused between views; these reads are outside the per-user load limit and the 5 s
  reuse above. On the 1.8M-record review copy (5,928 runs) the store took a median 970 ms for
  slow runs and 230 ms for one task's paths, 28 ms for the task list alone (5 runs each, warm
  cache); the step and vLLM counter statements are sequential scans of `live_records` of about
  250 ms each at that size, bounded by the worker's 5 s statement timeout. They are read-only
  (one repeatable-read transaction each) and lock no rows.


## Suspending, deactivating and revoking

- **Suspend an enterprise** (enterprise page > Status): every member session and SDK key of that
  enterprise is refused on the next request, recorded runs are kept. A signed-in member's next
  page load goes to `/login?reason=suspended`, which says the account or enterprise is
  suspended; signing in again shows the generic "email or password is incorrect" message, because
  the worker does not reveal why. Reactivate with one click; members sign in again.
  Suspending also expires every unused invite and password-reset link of that enterprise, so
  reactivating does not bring old links back; issue new ones.
- **Deactivate a user** (Users table > Actions): revokes that user's sessions and expires their
  unused password-reset link and every unused invite or reset link they issued (reactivating does
  not bring any of them back; issue new ones); an invite whose creator is deactivated is also
  refused when accepted. It does not touch SDK keys unless you tick the dialog's key option, which is unticked every time the dialog
  opens and names how many keys it would revoke ("Also revoke the 3 SDK keys they created",
  counted from the enterprise's key list when the page loaded). Ticked, it revokes, in the same
  transaction, every active SDK key whose creator is that user, with one `key.revoked` audit
  event per key (detail `reason: creator_deactivated`). SDK keys belong to the enterprise and may
  feed production pipelines, and the key's creator is its only link to a user, so keys other
  members created keep working, and a revoked key stays revoked if you reactivate the user. A
  deactivated user cannot create a key; a key creation already under way when you deactivate
  finishes first and is revoked with the others when the option is ticked. When
  the user has created no active key the dialog says so and offers nothing to revoke; when the
  key list could not be read it offers the option without a number.
- **Revoke a key** (enterprise page > SDK keys, or the member's own Settings): the worker refuses
  it on its next use. Revocation is permanent; the key stays listed as revoked.
- Every one of these is a confirm step in the UI, and each writes an audit event.

## Password reset

There is no self-service recovery and no email. A platform admin opens the enterprise page,
chooses Reset password on the user (Users table > Actions), then **Issue reset link**, and copies
the link shown once (same handling as an invite; valid 7 days, single use, a newer reset
supersedes an unused older one). The user opens `/reset-password?token=...`, chooses a new
password, and is signed in. Resetting revokes all of that user's other sessions.

Issuing a link does not sign the user out: until the link is used, their sessions and current
password keep working. The same dialog's **Sign out everywhere now** ends every session of the
user immediately (`user.sessions_revoked`, with the number ended). It does not change the
password or the pending link, so the user, or whoever holds their password, can sign in again
with the current password until a reset link is used; to stop sign-in as well, deactivate the
user.

### Changing your own password

A signed-in member changes their password under Settings > Account > Change password: current
password, new password (12 to 256 characters, the same rule as an invite or reset) and
confirmation. The new password must differ from the current one (the form and the worker both
refuse it otherwise). The worker verifies the current password, replaces the hash, keeps the
session that made the change, ends every other session of that user, expires a pending
admin-issued reset link, and records `password.changed` (with the number of other sessions
ended), all in one transaction. Expiring the link means a link issued before the change cannot
replace the password the user just chose; if someone else changed it, the admin issues a new
link. SDK keys are not affected. A
wrong current password is recorded as a `login.failed` row (detail `via: change_password`) and
counts toward the same lockout as failed sign-ins (10 per 15 minutes per email); past the limit
both the form and sign-in answer "Too many attempts" until the window passes. So someone holding
a stolen session can lock the real user out of sign-in for that window by typing wrong current
passwords. This is a known limit, kept so that the form cannot be used to guess the password
faster than sign-in allows; it does not end the stolen session (an admin's Sign out everywhere
or Deactivate does). The form is a
self-contained component (`components/pages/settings/change-password-form.tsx`); platform
admins have no Account tab yet, so they cannot use it from the web, although the worker route
accepts an admin session. A reset does not clear a sign-in lockout (10 failures per
15 minutes per email, ADR 0016, gaps 8 and 11), but the reset's own session does not consult it.
An admin can reset another admin. Because the admin who issues a reset link also sees the link,
an admin can reset **any** user, including another admin, open the link, and sign in as them.
The `password.reset` audit event is recorded with the target user as its actor, so the audit
log shows that a reset happened but cannot show who redeemed the link; the earlier
`password.reset_requested` event names the admin who issued it. Treat reset links as
credentials (ADR 0016, gap 10).

## Audit log

`/admin/audit` lists events newest first (`login.succeeded`, `login.failed`, `enterprise.created`,
`enterprise.status_changed`, `invite.created`, `invite.accepted`, `user.status_changed`,
`user.sessions_revoked`, `password.reset_requested`, `password.reset`, `password.changed`,
`key.created`, `key.revoked`) with the actor's
email, target and detail. Tokens and passwords are never recorded, and the page hides
secret-looking detail values as a second line of defence. Failed sign-ins also land here and are
unbounded (ADR 0016, gap 12).

## Customer health and Server load

Two read-only analyses sit in the Admin area beside Enterprises and the Audit log, for platform
admins only (a member gets `404`; the worker routes `GET /v1/admin/analysis/customer-health` and
`/server-load` refuse members and SDK keys with `403`). Each tab leads with a one-sentence
answer that carries the real numbers, and ends with a "How to read this" line.

**Customer health** (`/admin/health`) has one row per company, worst first:

- *Who needs help*: the status, the rule that decided it, why, and the suggested next action.
  The worker judges on the real calendar, at the moment of the request, by rules R1 to R11 (the
  first that matches wins) plus key risk F, all listed under *Why this status?* with the
  thresholds the worker used (`services/worker/src/agentwatch_worker/customer_health.py`). A
  week is the 7 days ending now. "Older than" comparisons are strict: an invite open exactly
  2 days is not yet stuck.
- *Journeys*: an adoption funnel (how many companies reached each step and the median time it
  took) and each company's steps (created, first invite, first accepted invite, first SDK key,
  first run, runs every week) with the real time between them.
- *Activity*: for companies with keys or runs, runs this week against last week, this week's
  failed share against the company's own share over the 4 weeks before (unknown with fewer than
  5 finished runs, shown as a dash, never 0%), the typical run time (median, from each run's own
  monotonic clock, of up to the newest 200 runs each company completed this week), people signed
  in in the last 7 days and keys used in the last 7 days. The 200 is per company, so a busy company
  cannot leave a quieter one unmeasured; the cost therefore grows with the number of companies,
  and run times that the worker cannot read within 2 s show as "Unavailable" ("could not be read
  in time") while every other figure and status is still shown.
- Runs with no company (the platform's own producers) get their own row, judged by the same
  activity rules.

Limits that are stated on the page: a key's `last_used_at` keeps only its latest use and is
refreshed at most every 300 seconds, so "keys used" counts keys last used in the last 7 days, not
every key used in them. Runs record neither the person nor the key that sent them, so the page
never says who ran what. A sign-in is a session being created; the last sign-in of a person
with no session is not known.

**Server load** (`/admin/load`) covers the last 90 whole UTC days by the server's receive time:

- *Over time*: reports per day (resource samples and step events) and a day by hour grid.
- *Senders and bursts*: each company's share of reports and payload size (Unassigned is the
  platform's producers), and the 6 busiest minutes with the runs and tasks that caused them,
  against a typical busy minute (the median minute that had any reports).
- *Storage*: the weight of a typical finished run per declared sampling interval (every record
  of each run that sent any in the period, so a run that began before it is not cut), each
  sender's share of payload bytes, payload stored (all time) and the records table on disk, and a
  stored-payload chart whose dotted fan is an estimate: it repeats the quietest, average and
  busiest of the last complete weeks (up to 4) for 4 weeks, and is not drawn without a complete
  week. Payload sizes are `pg_column_size` sums, an approximation of disk use.

It is volume, not strain, and the page says so: see the known limits. The figures come from
`live_record_minutes`, kept at ingestion ([live ingestion](live-ingestion.md#per-minute-record-totals-migration-0009),
which also has its check and rebuild commands).

## Behind a reverse proxy or CDN

Server Actions (sign-in, sign-out, the admin and key forms) are protected by Next.js comparing
the request's `Origin` header with its `Host` (or `X-Forwarded-Host`). If your proxy forwards
the public host in `X-Forwarded-Host`, nothing is needed. If it forwards its own internal host
instead, the browser's `Origin` and the server's host differ and **every form is refused until
you list the public host** in `apps/web/next.config.ts`:

```ts
experimental: {
  serverActions: { allowedOrigins: ["agentwatch.example.com"] },
},
```

Write each entry as the host the browser shows, including a port when it is not the default
(`agentwatch.example.com:8443`); `*.example.com` matches one subdomain label. The setting is not
read from an environment variable and is not set in this repository, so a proxied deployment
must add it. Failure is closed: the forms refuse rather than skip the check. Serve the app over
HTTPS in production: the session cookie is `Secure` in a production build, and browsers accept it
over plain HTTP only for `localhost` and `127.0.0.1`. When running more than one web instance,
set the same `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` on each so action references decrypt everywhere.

Set `AGENTWATCH_WEB_PUBLIC_URL` to that same public origin so invite links point at it.

## What a member can and cannot see

A member belongs to one enterprise and sees only that enterprise's live runs; a run of another
enterprise is a 404, exactly like an unknown id, and a forged `?enterprise=` is ignored.

| | Member | Platform admin |
|---|---|---|
| Home | Their enterprise's recorded runs by model (see [Enterprise Home](#enterprise-home)) | The project overview; one enterprise's (or the unassigned) live Home with the selector or `?enterprise=` |
| Runs, run page, Live | Their enterprise's live runs only; no saved history and no local artifact files | All runs; the selector in the top bar on Home, Runs and Live scopes to one enterprise or Unassigned |
| Compare | Two of their enterprise's own live runs, checked for the same task, model label, configuration digest and steps (see [Comparing runs](#comparing-runs)); saved history is project-level research data and is never offered | Saved runs |
| Settings | Account (with Change password), SDK keys, SDK download, Workspace and Display preferences; no API URL, readiness or model | Connection and Insights too, no key manager or SDK tab (the admin can still call the download route) |
| Experiments, Data quality, Controls, design system, assistant, insights, concurrency policy and GPU diagnostics | Not available: pages answer 404 and API routes 403, except that an SDK key can read the active concurrency policy (`GET /v1/policies/concurrency/{target}`, operator detail hidden) because an agent runner reads it before it starts | Available |
| `/admin` | 404 | Enterprises, users, invites, resets, keys, audit log |

### Comparing runs

A member's Compare page (`/compare?run=UUID&baseline=UUID`) lists their enterprise's newest
live runs in its pickers and reads each requested run through the live API, which scopes it to
their enterprise: another enterprise's run answers "not found" exactly like an unknown id, and
no other run is shown in its place. A failed read is a notice, not an empty list. A live run
records its task, an optional model label, a configuration digest and its step timings; it has
no baseline repeats, output checksum or recorded concurrency policy. So the compatibility check
lists **Task**, **Model label**, **Configuration digest** and **Steps recorded**; a model label
that either run omits is unknown, never a match. A differing setting suppresses every
difference, ratio and headline, as for saved runs; matching settings show candidate minus
baseline for total step time, worker queue delay, execution wall time and process CPU time,
labelled observed, not causal. A step that has not finished, or a run still in progress, has no
timings: those totals are "Not recorded", never zero. The concurrency policy each run ran under
is not compared, and the task result is not measured (a live run records whether it finished).

## Known limits

Read these before exposing the app to an enterprise.

### Worker limits (ADR 0016, "Known gaps and limits", gaps 1 to 18)

1. Counts are not fully hidden: global `sequence` values let one enterprise infer the others'
   aggregate volume until opaque per-scope cursors exist.
2. A member or SDK key can read the learned-model reading and `model` status object inside the
   attribution pages of its own enterprise's runs; the model status route stays platform-only.
3. A suspended enterprise's members cannot call sign-out; the web app still clears their cookie,
   but the worker session lives until the enterprise is reactivated or the session expires.
4. The hashing concurrency limit (4 slots) and its 2-second `429` wait are per worker process,
   so more `workers` means more simultaneous argon2 work; login serialization is per email.
5. Platform admins and the platform service can ingest into, change and read any enterprise's run.
6. The audit log is append-only by convention only; no trigger or revoked privilege stops an
   `UPDATE` or `DELETE` by a database role.
7. `/docs`, `/redoc` and `/openapi.json` are public, and malformed JSON can get `422` before the
   credential is checked; the body-size and timeout middleware runs before authentication.
8. Ten failed sign-ins for an invitee's email before the invite is accepted leave that email rate
   limited; the new user gets a session on accepting but cannot sign in again for 15 minutes.
9. Of the in-repo clients only the web app, the Python SDK (and so the agent runner and CLI
   through `LiveClient`), and the attribution-latency measurement send a credential, from
   `AGENTWATCH_API_KEY` (the measurement reads a platform-only route, so it needs the service
   token). The run publisher (`agentwatch_worker.publish`) and the dataset extractor's API
   source (`agentwatch_data.extract`, used by `python -m agentwatch_data.build --source api:...` and by
   the pipeline DAG when `AGENTWATCH_DATASET_API_URL` is set) do not yet and get `401` from a
   `required` worker; builds from local run directories are unaffected. The Go CLI only prints
   its version and never calls the worker. The SDK sends the key
   over plain `http://` if you give it one: use `https://` off a private network.
10. Password recovery is an admin-issued reset only; there is no operator command to reset the
    last platform admin when no admin session is left.
11. The sign-in lockout (10 failures per 15 minutes per email, unknown emails included) can be
    sustained against any account, including every admin, and there is no per-source limit or
    unlock command; admins with a live session keep access meanwhile.
12. Every failed sign-in appends a `login.failed` audit row without a credential, so anyone who
    can reach the worker can grow `audit_events` and push admin events off the first audit pages.
13. Invites cannot be listed or revoked and last 7 days, including a platform admin invite.
14. SDK keys outlive their creator unless the admin ticks the Deactivate dialog's key option
    (unticked by default); a key with no recorded creator is never revoked that way.
15. `AGENTWATCH_SERVICE_TOKEN` needs only 16 characters and its guesses are not throttled; use
    32 random bytes and keep the worker off untrusted networks.
16. The per-request cost of resolving a credential (an extra connection and a `last_seen_at`
    write) has not been measured.
17. Record and change ids are unique per run, not per enterprise, so the same UUID in two runs is
    accepted as two records (it was `409` before migration `0007`).
18. Tenants share global advisory locks (live run creation, policy changes) and have no quotas on
    runs, records, keys or users, so one enterprise's burst can delay another's.

### Web limits

- Sessions end after 12 hours idle or 7 days. A page that has been open longer notices on its
  next navigation or refresh. A request refreshes the idle timer only when the user is active
  and the enterprise is not suspended, so a token that keeps polling a suspended enterprise does
  not stay alive to be revived by reactivation.
- A member's run page shows the route error, not "not found", when the live API fails; only a
  not-found answer is a 404.
- Admin pages show the first 10 recent runs of an enterprise and say so; the run page is not
  filtered by `?enterprise=` (a run is read by its id); the enterprise list is read twice per
  admin page load.
- A member's run page shows the run's own concurrency policy (the linked versions and what the
  runner applied) but not the operator's current policy: that row reads "Not shown to
  enterprise accounts" because its route is admin-only. The enterprise Home does not add a
  member-aware panel, so this stays open.
- The enterprise Home's figures come from a bounded sample (the newest 50 runs, step figures from
  the newest 20 of one model); only its all-time line counts every run in the scope, by state and
  not per model (`GET /v1/live/runs/counts`, one unindexed-by-state aggregate over the scope's
  runs, bounded by the worker's 5 s statement timeout; its cost at large histories is not
  measured). It does not refresh itself, and an uncached load costs up to 42 worker requests (see
  [Enterprise Home](#enterprise-home)). The per-user limit and the 5 s reuse are per web-server
  process, there is no worker-side rate limit, and no load test has been run. It has no pass or
  fail figure, and its 3D campus does not judge excess wait (not measured for live runs).
- The Analysis page's run analyses (2026-12-03) read at most the newest 10,000 completed and failed runs and 400,000
  step events per scope, and say so when cut. Their "passed" is a run that ended `completed`,
  not a recorded task result. Tool names come only from the `tool-<n>-<name>` step id
  convention and tool arguments are not recorded, so paths never name files. The vLLM queue
  estimate is server-wide and shared by overlapping runs. Their reads are outside the per-user
  load limit and the reuse window (see above).
- Per-source login rate limiting is not built (needs the web server to forward the client
  address as a trusted principal).
- Server load is volume, not strain. The worker collects no request timings, rejected requests
  (they leave no row), CPU or memory, so the page cannot say whether the server was slow or
  overloaded. Collecting those (the "P1-collect" follow-up) is not built.
- Customer health and Server load are computed on every page load (about 0.4 s and 0.07 s on a
  copy with 1.8 million records); they are not cached, and the cost of Customer health at many
  enterprises is not measured (its run times give up after 2 s and show as Unavailable instead
  of failing the page). Server load needs migration `0009`; records written by an
  application without it are not counted until `ingest_rollup rebuild` runs.
- The browser checks use a scripted worker; the real worker was exercised by hand once (see the
  checklist for the date and what was covered, and what was not). No load or latency
  measurement of sign-in or of the per-request session lookup exists.
