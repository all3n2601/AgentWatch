# Enterprise onboarding: a step-by-step flow and an enterprise profile

Date: 2026-12-06. Status: built (worker, API, scripted worker and web flow); editing a saved profile
from the enterprise page is not built yet. It added a worker table, API routes and an OpenAPI change
(shared interfaces), approved by the owner before the build.

## Why

"New enterprise" is a name and a slug in a form under the list. The platform owner wants to onboard
an enterprise the way an account manager would: who they are, who the people are, what hardware they
run (clusters, GPUs and their counts), what they run on it, and what limits apply, so the admin
console can show and later control that enterprise from facts, not just a name.

## The flow (a storyboard, one chapter per screen)

A new page, `/admin/enterprises/new`, replaces the form below the list. Three zones on one screen:

- **Left, the storyboard strip:** six chapter cards in order, each with its icon, a one-line summary of
  what has been entered, and a state (not started, in progress, done, needs a fix). Click to jump back.
- **Centre, the stage:** the current chapter's fields, big and calm, with a short "why we ask" line.
  Moving on slides the stage; a chapter validates before the next opens.
- **Right, the live card:** the enterprise as it will look in the admin list, filling in as you type
  (name, tier, people count, cluster count, GPU total, VRAM total, region map of clusters).

The draft survives a reload (kept in this browser only until the enterprise is created). Create is the
last chapter; nothing is sent to the worker before it.

| # | Chapter | Fields |
| --- | --- | --- |
| 1 | Company | name, slug, legal name, industry, size band, website, country, time zone, tier (pilot, standard, enterprise), contract start date |
| 2 | People | primary admin (name, email), technical owner, billing contact, escalation contact and channel; invitees (email, role) up to 25 |
| 3 | Infrastructure | deployment model (cloud, on-premises, hybrid), providers, regions, orchestrator; clusters (up to 20): name, site or region, node count, GPU model, GPUs per node, VRAM per GPU, CPU cores and RAM per node, interconnect, storage TB |
| 4 | Workloads | frameworks, workload kinds (training, fine-tuning, inference, batch), expected runs per day, peak concurrent runs, models served |
| 5 | Access and limits | maximum active SDK keys, data retention days, default sampling interval, run quota per day, monthly GPU-hour budget, data residency region, single sign-on required |
| 6 | Review | the whole storyboard on one page, each chapter editable, then Create |

Totals (clusters, nodes, GPUs, VRAM) are computed from the cluster rows, never typed twice.

## Declared, not measured

Everything in a profile is **declared by an admin**, like a contract or a questionnaire. It is stored,
shown and labelled as "declared" and never mixed with what the worker measures (runs, resource samples,
health). Where a declared figure and a measured one could be compared (declared GPUs against GPUs seen
in samples) the page shows both, labelled, and never presents the declared one as observed. A field left
empty is "not provided", never zero.

## Data and API

- **Migration `0010_enterprise_profile.sql`:** `enterprise_profiles(enterprise_id uuid primary key
  references enterprises, schema_version int not null, profile jsonb not null, created_at, updated_at,
  updated_by uuid)`. Additive; no existing table changes; no data is rewritten or dropped. Recovery: the
  table can be dropped without affecting any other data.
- **Validation:** one pydantic model in the worker (sizes capped: 20 clusters, 25 invitees, string
  lengths, non-negative finite numbers) and one zod schema in the web app generated from the same field
  list; both reject unknown fields.
- **Routes (api/openapi/identity.json), platform admin only:** `POST /v1/admin/enterprises` accepts an
  optional `profile` (create and profile in one transaction, so a failed profile creates nothing);
  `GET` and `PUT /v1/admin/enterprises/{id}/profile` (the PUT carries the `updated_at` it read, and a
  stale one is refused with 409). Listing enterprises gains `declared_gpu_count` and
  `declared_node_count` (null when no profile). All additive and backward compatible.
- **Audit:** profile creation and each change write an audit event naming the fields changed, never the
  contact emails' values beyond what the audit log already shows for accounts.
- **Invitees:** inviting uses the existing invite flow after the enterprise exists; the profile stores
  the intended people, and Create sends the invites in one step with a per-invitee result, so one bad
  address does not undo the enterprise.

## Where it shows

- Enterprise page: new "Infrastructure", "People" and "Limits" sections reading the profile, each marked
  declared, with an Edit that reopens the matching chapter.
- Enterprises list: a "Declared GPUs" column and a chart of declared GPUs by enterprise.
- Overview and Health stay measured-only.

## Differences from the proposal

- Invitees are not stored in the profile. After the enterprise is created the web server invites each
  person through the existing invite route, one by one, and shows each link once; a failed invitation
  is listed and does not undo the enterprise. The worker's create route takes the profile only.
- Editing: the `PUT` route and its stale-edit refusal exist and are tested, but the enterprise page
  only shows the profile; reopening a chapter to edit it is the next step.
- The profile body cap is 64 KiB for `POST /v1/admin/enterprises` and the profile routes, because a
  full profile is about 10 KiB; every other identity route keeps its 16 KiB cap.

## Not in this change

Enforcing the limits (quotas, retention, key caps) in the worker is a separate change: this one records
and shows them. Reading GPU inventory from the customer's own systems is out of scope.

## Verification plan

Worker: migration upgrade test and API tests against a dedicated PostgreSQL test database
(`AGENTWATCH_TEST_DATABASE_URL`, isolated schema), including rollback of a failed create, the 409 on a
stale update, size limits and unknown fields. Web: unit tests for the schema and totals, Playwright for
the whole flow against the scripted worker (which gains the same routes), draft survival on reload,
keyboard-only completion, 390 px layout and the accessibility scan.
