# Platform-admin Overview page: design

Date: 2026-12-05. Status: draft for the owner's approval. Nothing is built.

## Intent

The platform admin area opens on the enterprise list. An admin who wants the state of the
whole platform (is anything broken, who needs help, what changed) has to open Customer health,
Server load and the Audit log one by one. The Overview is one page that answers "is the
platform fine, and what should I look at first" and links to the page that answers each part
in depth. It was mocked up first (`docs/designs/admin-mockup/`, not committed by this work).

## Goals

- A new page, `/admin/overview`, platform admin only, with the same guard as the other
  admin pages.
- A first "Overview" link in the admin sub-navigation. `/admin` stays the enterprise list.
- Real worker data only, from the endpoints the admin pages already call. No worker, API or
  database change.
- Each section loads on its own and says "unavailable" when the worker cannot answer, never an
  empty list or a zero.

## Non-goals

- The mockup's sidebar layout, period selector and Export CSV. The real admin area keeps its
  pill navigation.
- Per-enterprise failure share or queue delay (the worker has no endpoint for them).
- Making `/admin` the landing page, or moving the enterprise list (the other option considered;
  see Approaches).
- Any action on this page (suspend, invite, revoke). It reads and links.

## Anti-goals

- Any number the worker did not report, or a missing value shown as zero (`AGENTS.md`).
- A chart whose values can be read only by hovering.
- A second implementation of a rule the worker already judges: attention comes from the
  worker's own health judgement, not from filters rewritten in the web app.

## Approaches

1. **New page `/admin/overview`, `/admin` unchanged (chosen by the owner).** No existing link,
   route constant or end-to-end test changes. Cost: the admin lands on the list, not the
   Overview, until a follow-up changes that.
2. Make `/admin` the Overview and move the list to `/admin/enterprises`. Matches the mockup,
   but touches `ADMIN_PATHS`, links, the guard test and the e2e specs for no extra capability.
   Left as a one-line follow-up once this page exists.

## The page

Top to bottom, each a separately loaded section:

1. **Summary row, four figures.** Runs this week against last week, summed over enterprises,
   with a "no baseline" label when last week is zero; enterprises by the worker's health tone
   (needs help, watch, fine, waiting) plus suspended; people (active users, open invites);
   count needing help. Unassigned runs are shown on their own line, not added into the
   enterprise totals.
2. **Needs attention.** The enterprises the worker judged "needs help", then "watch", at most
   five, each with its status label, the reason the health view already writes, and a link to
   its page. "See all" links to Customer health.
3. **Recent admin activity.** The five newest audit events, with a link to the Audit log.
4. **Runs per week by enterprise.** Stacked bars over the five weeks the health analysis
   returns, the four busiest enterprises plus "Other", with a table beside it carrying every
   value and each enterprise's share. Week means the worker's `week_days` ending at `as_of`;
   the chart caption says so.
5. **Unassigned history.** The existing note, with the run count the health analysis reports
   for unassigned producers.

## Data and structure

- One loader, `loadAdminOverview`, in `lib/admin-data.ts` (injected clients, as the others),
  returns `Loaded<...>` per section from `customerHealth`, `listEnterprises` and the first
  audit page. The server binding goes in `lib/admin-data-server.ts`.
- A pure view-model in `lib/admin-overview-view.ts` built on `healthView`
  (`lib/customer-health-view.ts`), so wording, tones and status labels are reused, not copied.
- The route page is thin (guard, header, sections); sections live in
  `components/pages/admin/overview/`. Existing primitives (`AdminSection`, `FigureGrid`,
  `StackTableRegion`) are reused where they fit.

## Tests and verification

- Unit: view-model (totals, "no baseline", other-grouping, ordering by tone, missing values
  stay missing) and loader (each section unavailable independently).
- Guard-coverage test lists the new route; an end-to-end spec on the existing admin fixtures
  covers loaded, one section unavailable, and empty platform; accessibility check.
- Layout checked at 390, 768, 1280 px and 200% zoom, and recorded in the PR.
- Update `docs/project-checklist.md` with the date and the test references.

## Left to the builder

Exact copy, chart colours (existing tokens), and whether the chart reuses the Server load
stack primitive or a smaller one.

## Calls made without the owner (check these)

- Terminology follows the health view ("companies" where it reuses that text; "enterprises"
  elsewhere), because both already exist in the app.
- The mockup's separate "Share of runs" tile becomes a table column, to avoid two views of
  one number.
- The chart is weekly, not daily, because the health analysis is weekly.

## Revision: matched to the mockup (2026-12-05)

The owner asked for the page to match `docs/designs/admin-mockup/` (v6 Overview). Changed from the
first build, with the app's own glass panels, not the mockup's styling:

- Title "Overview" (was "Platform overview"), a "New enterprise" button linking to the create form on
  `/admin`, and a one-line scope subtitle.
- One summary panel with four cells (runs with a change chip and five weekly bars, enterprises
  recording this week with a meter and the worker's tone counts, people, count to review).
- Needs attention beside Recent admin activity; the activity is a feed of sentences with an actor's
  initials and "N minutes ago" (the Audit log keeps raw codes, ids and times).
- The weekly chart beside a "Share of runs" card (the share was a table column before). The table of
  every value stays, under "Show the numbers", so no value is readable only by pointing.
- No Unassigned history card (removed the same day: runs are expected to come through SDK keys).

Not in the mockup version because the worker has no data for it: the "last 14 days" period selector
and the daily chart (the analysis is weekly, five weeks), "expired invites", and "No SDK key" and
"Quiet 7+ days" counts (the page shows the worker's own tone counts instead). Needs-attention rows are
still only those the worker's health judgement produces.
