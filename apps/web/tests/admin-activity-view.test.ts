import assert from "node:assert/strict";
import test from "node:test";
import { activityView } from "../lib/admin-activity-view";
import type { AuditRow } from "../lib/admin-data";

const NOW = new Date("2026-12-05T12:00:00Z");

const event = (overrides: Partial<AuditRow> = {}): AuditRow => ({
  eventId: 1,
  at: "2026-12-05T11:25:00Z",
  actor: { userId: "u-1", email: "pa@agentwatch.test" },
  action: "enterprise.created",
  target: null,
  detail: "",
  ...overrides,
});

test("a known action reads as a sentence with the actor's initials and how long ago", () => {
  const [item] = activityView([event()], NOW);
  assert.equal(item.sentence, "Created an enterprise");
  assert.equal(item.initials, "PA");
  assert.equal(item.actor, "pa@agentwatch.test");
  assert.equal(item.ago, "35 minutes ago");
  assert.equal(item.at, "2026-12-05T11:25:00Z");
});

test("an action the feed does not know keeps its raw code", () => {
  const [item] = activityView([event({ action: "plan.upgraded" })], NOW);
  assert.equal(item.sentence, "plan.upgraded");
});

test("an event with no signed-in user says so, and an actor without an email shows the id", () => {
  const [none, byId] = activityView(
    [
      event({ actor: null, action: "login.failed" }),
      event({ actor: { userId: "u-9", email: null } }),
    ],
    NOW,
  );
  assert.equal(none.actor, "No signed-in user");
  assert.equal(none.initials, "–");
  assert.equal(byId.actor, "u-9");
  assert.equal(byId.initials, "U-");
});

test("the feed keeps the order and the detail it was given", () => {
  const items = activityView(
    [
      event({ eventId: 5, detail: "members refused, runs kept" }),
      event({ eventId: 4 }),
    ],
    NOW,
  );
  assert.deepEqual(
    items.map((item) => item.id),
    [5, 4],
  );
  assert.equal(items[0].detail, "members refused, runs kept");
});

test("a profile write reads as a sentence, with its sections as words", () => {
  const [created, updated] = activityView(
    [
      event({
        action: "enterprise.profile_created",
        detail: 'sections: ["company","infrastructure","limits"]',
      }),
      event({
        action: "enterprise.profile_updated",
        detail: 'sections: ["people"]',
      }),
    ],
    NOW,
  );
  assert.equal(created.sentence, "Created an enterprise profile");
  assert.equal(created.detail, "Sections: company, infrastructure, limits");
  assert.equal(updated.sentence, "Updated an enterprise profile");
  assert.equal(updated.detail, "Sections: people");
});

test("a profile detail in an unexpected shape, and other actions' detail, are kept as written", () => {
  const [odd, empty, other] = activityView(
    [
      event({
        action: "enterprise.profile_created",
        detail: "sections: [not json]",
      }),
      event({ action: "enterprise.profile_created", detail: "sections: []" }),
      event({ action: "key.created", detail: 'sections: ["company"]' }),
    ],
    NOW,
  );
  assert.equal(odd.detail, "sections: [not json]");
  assert.equal(empty.detail, "sections: []");
  assert.equal(other.detail, 'sections: ["company"]');
});
