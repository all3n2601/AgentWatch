# Platform-admin Users and SDK keys pages: design

Date: 2026-12-05. Status: approved by the owner in conversation ("A"). Short design for a small change.

## Intent

The admin area has the enterprise list, Customer health, Server load, the audit log and the new
Overview. An admin who wants to find a person or a key must open each enterprise in turn. Two pages
answer that across enterprises: **Users** and **SDK keys**. Both read existing worker endpoints.

## Scope

- `/admin/users`: every user from `GET /v1/admin/users` (no enterprise filter), with their enterprise
  (platform admins show as "Platform"), role, status and creation time. Search by email; filter by
  enterprise, role and status. Read only: deactivate and password-reset stay on the enterprise page,
  linked from each row, so there is one implementation of those actions.
- `/admin/keys`: every SDK key from `GET /v1/admin/enterprises/{id}/keys`, read once per enterprise
  from the enterprise list with bounded concurrency. Prefix only, never a secret. Name, enterprise,
  creator (email when the user is in the Users list, otherwise "Unknown"), created, last used ("Never
  used" when null), status; summary of active, never used, unused 30+ days, revoked. Revoking stays on
  the enterprise page (reuse the existing key table where it fits).
- A signed-in admin's sidebar lists the admin pages under an "Admin" group (Overview, Enterprises, Users,
  SDK keys, Data quality, Controls, Health, Audit log) and Settings, instead of one "Admin" item and a pill
  row on each page. Health is one entry for the Customer health and Server load pages, which link to each
  other. The workspace pages (Home, Runs, ...) are the members' sidebar, not the admin's. Data quality (`/quality`) and Controls (`/controls`) are the workspace's existing pages,
  unchanged, listed in the group.

## Non-goals

- No worker, API or database change. No change to Home, Runs, Analysis, Quality, Controls.
- Registry (models and DVC) and Reports and feedback have no backend and are separate tasks.
- No tenant-scoped Controls, Experiments or roles (a separate design).

## Anti-goals

- A failed read shown as an empty list or zero. If one enterprise's keys cannot be read, say which,
  show the rest, and do not count it as having no keys.
- A key secret, token hash or password material anywhere on these pages.

## Approaches

Cross-enterprise keys could come from a new worker endpoint (one query) or from the existing
per-enterprise endpoint once per enterprise. Chosen: the existing endpoint, because it needs no API
or openapi change and an admin console has few enterprises; revisit if the count grows.

## Verification

Loader and view-model unit tests (unavailable stays unavailable; partial key reads); an e2e spec on
the scripted worker per page (loaded, empty, down, one enterprise's keys down); the pages added to the
layout and accessibility check at 390, 768, 1280 px and 200% zoom; checklist updated.
