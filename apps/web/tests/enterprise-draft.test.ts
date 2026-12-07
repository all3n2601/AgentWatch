import assert from "node:assert/strict";
import test from "node:test";
import {
  chapterSummary,
  checkedProfile,
  draftToProfile,
  emptyDraft,
  liveTotals,
  newCluster,
  parseInvitees,
  checkedProfileEdit,
  profileToDraft,
  restoreDraft,
  setPath,
  slugFrom,
  splitList,
  validateChapter,
  type Draft,
} from "../lib/enterprise-draft";
import { profileTotals } from "../lib/enterprise-profile";

function filled(): Draft {
  const draft = emptyDraft();
  draft.name = "Acme Research";
  draft.slug = "acme-research";
  draft.company.tier = "pilot";
  draft.company.country = "us";
  draft.people.primaryAdmin = { name: "Ada Admin", email: "ada@acme.test" };
  const train = newCluster();
  Object.assign(train, {
    name: "train-a",
    nodeCount: "4",
    gpusPerNode: "8",
    gpuModel: "H100",
    vramGb: "80",
  });
  const infer = newCluster();
  Object.assign(infer, { name: "infer-b", nodeCount: "2", gpusPerNode: "4" });
  draft.infrastructure.clusters = [train, infer];
  draft.workloads.kinds = ["training", "inference"];
  draft.limits.dataRetentionDays = "90";
  return draft;
}

test("a slug is suggested from a name, within the slug rules", () => {
  assert.equal(slugFrom("Acme Research, Inc."), "acme-research-inc");
  assert.equal(slugFrom("  Société Générale  "), "societe-generale");
  assert.equal(slugFrom("***"), "");
  assert.ok(slugFrom("x".repeat(80)).length <= 39);
});

test("a typed list is split on commas, semicolons and lines, trimmed and without repeats", () => {
  assert.deepEqual(splitList("PyTorch, jax;\n vLLM ,pytorch,, "), [
    "PyTorch",
    "jax",
    "vLLM",
  ]);
  assert.deepEqual(splitList(""), []);
});

test("blank fields are left out of the profile, never sent as zero or empty text", () => {
  const profile = draftToProfile(emptyDraft()) as Record<string, unknown>;
  assert.deepEqual(profile.company, {});
  assert.deepEqual(profile.people, {});
  assert.deepEqual(profile.limits, {});
  assert.deepEqual(profile.infrastructure, {
    providers: [],
    regions: [],
    clusters: [],
  });
});

test("a filled draft becomes a valid profile with the country in upper case", () => {
  const result = checkedProfile(filled());
  assert.ok(result.ok);
  if (!result.ok) return;
  assert.equal(result.profile.company.country, "US");
  assert.equal(result.profile.infrastructure.clusters.length, 2);
  assert.equal(result.profile.limits.data_retention_days, 90);
  assert.equal(result.profile.limits.sso_required, undefined);
});

test("the live totals match the worker's: nodes times GPUs, memory unknown unless every GPU cluster gives it", () => {
  const draft = filled();
  const totals = liveTotals(draft);
  assert.deepEqual([totals.clusters, totals.nodes, totals.gpus], [2, 6, 40]);
  // infer-b has GPUs but no memory per GPU, so the memory total is not known.
  assert.equal(totals.vram_gb, null);
  draft.infrastructure.clusters[1].vramGb = "48";
  assert.equal(liveTotals(draft).vram_gb, 4 * 8 * 80 + 2 * 4 * 48);
  assert.deepEqual(
    profileTotals([{ name: "cpu", node_count: 3, gpus_per_node: 0 }]),
    { clusters: 1, nodes: 3, gpus: 0, vram_gb: 0 },
  );
});

test("a cluster row that is not yet whole is left out of the live totals", () => {
  const draft = emptyDraft();
  const row = newCluster();
  row.name = "half";
  row.nodeCount = "4";
  draft.infrastructure.clusters = [row];
  assert.equal(liveTotals(draft).clusters, 0);
});

test("each chapter reports only its own problems", () => {
  const draft = filled();
  draft.company.website = "ftp://example.test";
  draft.infrastructure.clusters[0].nodeCount = "-1";
  draft.limits.dataRetentionDays = "0";
  assert.deepEqual(Object.keys(validateChapter(draft, "company")), [
    "company.website",
  ]);
  assert.deepEqual(Object.keys(validateChapter(draft, "infrastructure")), [
    "infrastructure.clusters.0.node_count",
  ]);
  assert.deepEqual(Object.keys(validateChapter(draft, "limits")), [
    "limits.data_retention_days",
  ]);
  assert.deepEqual(validateChapter(draft, "workloads"), {});
  assert.equal(Object.keys(validateChapter(draft, "review")).length, 3);
  assert.equal(checkedProfile(draft).ok, false);
});

test("the name and slug are required in the first chapter and nowhere else", () => {
  const draft = emptyDraft();
  assert.deepEqual(Object.keys(validateChapter(draft, "company")).sort(), [
    "name",
    "slug",
  ]);
  assert.deepEqual(validateChapter(draft, "infrastructure"), {});
  draft.name = "x".repeat(81);
  draft.slug = "Not A Slug";
  assert.match(validateChapter(draft, "company").name, /at most 80/);
  assert.match(validateChapter(draft, "company").slug, /lowercase/);
});

test("half a contact is refused, and a number typed as text is checked as a number", () => {
  const draft = emptyDraft();
  draft.name = "A";
  draft.slug = "ab";
  draft.people.technicalOwner = { name: "Tess", email: "" };
  assert.ok("people.technical_owner.email" in validateChapter(draft, "people"));
  const row = newCluster();
  Object.assign(row, { name: "c", nodeCount: "two", gpusPerNode: "1.5" });
  draft.infrastructure.clusters = [row];
  const errors = validateChapter(draft, "infrastructure");
  assert.ok("infrastructure.clusters.0.node_count" in errors);
  assert.ok("infrastructure.clusters.0.gpus_per_node" in errors);
});

test("invitees are parsed from one box, checked and capped", () => {
  assert.deepEqual(parseInvitees("a@x.test, b@x.test\nc@x.test").emails, [
    "a@x.test",
    "b@x.test",
    "c@x.test",
  ]);
  assert.match(parseInvitees("a@x.test nope").error ?? "", /“nope”/);
  const many = Array.from({ length: 26 }, (_, i) => `p${i}@x.test`).join(",");
  assert.match(parseInvitees(many).error ?? "", /at most 25/);
  assert.equal(parseInvitees("").error, undefined);
});

test("the storyboard summaries say what was entered and are null when nothing was", () => {
  const draft = filled();
  draft.invitees = "a@x.test, b@x.test";
  assert.equal(chapterSummary(draft, "company"), "Acme Research · pilot");
  assert.equal(chapterSummary(draft, "people"), "1 contact · 2 to invite");
  assert.equal(chapterSummary(draft, "infrastructure"), "2 clusters · 40 GPUs");
  assert.equal(chapterSummary(draft, "workloads"), "2 kinds");
  assert.equal(chapterSummary(draft, "limits"), "1 limit set");
  const empty = emptyDraft();
  for (const id of [
    "company",
    "people",
    "infrastructure",
    "workloads",
    "limits",
  ] as const)
    assert.equal(chapterSummary(empty, id), null, id);
});

test("a draft read back from storage keeps what fits and ignores what does not", () => {
  const saved = JSON.parse(JSON.stringify(filled()));
  saved.company.tier = 7; // wrong kind: ignored
  saved.surprise = "ignored";
  delete saved.limits; // missing: back to blank
  const restored = restoreDraft(saved);
  assert.ok(restored);
  assert.equal(restored.name, "Acme Research");
  assert.equal(restored.company.tier, "");
  assert.equal(restored.limits.dataRetentionDays, "");
  assert.equal(restored.infrastructure.clusters.length, 2);
  assert.equal(restored.infrastructure.clusters[0].name, "train-a");
  assert.equal(restoreDraft(null), null);
  assert.equal(restoreDraft({ name: 5 }), null);
});

test("setPath copies along the path and leaves the original alone", () => {
  const draft = filled();
  const next = setPath(draft, "infrastructure.clusters.1.name", "renamed");
  assert.equal(next.infrastructure.clusters[1].name, "renamed");
  assert.equal(draft.infrastructure.clusters[1].name, "infer-b");
  assert.notEqual(next.infrastructure.clusters, draft.infrastructure.clusters);
  assert.equal(
    next.infrastructure.clusters[0],
    draft.infrastructure.clusters[0],
  );
  assert.equal(setPath(draft, "name", "X").name, "X");
});

test("a saved profile round-trips through the editable draft unchanged", () => {
  const checked = checkedProfile(filled());
  assert.ok(checked.ok);
  const back = checkedProfileEdit(profileToDraft(checked.profile));
  assert.ok(back.ok);
  assert.deepEqual(back.profile, checked.profile);
});

test("an empty profile becomes a blank draft that is valid to save again", () => {
  const empty = checkedProfileEdit(emptyDraft());
  assert.ok(empty.ok);
  const draft = profileToDraft(empty.profile);
  assert.equal(draft.name, "");
  assert.equal(draft.infrastructure.clusters.length, 0);
  assert.equal(draft.limits.ssoRequired, "");
});

test("editing a profile does not require the name or slug, but still refuses bad values", () => {
  const draft = profileToDraft(
    (() => {
      const checked = checkedProfile(filled());
      assert.ok(checked.ok);
      return checked.profile;
    })(),
  );
  assert.equal(draft.name, "");
  assert.ok(checkedProfileEdit(draft).ok);
  draft.company.website = "ftp://nope";
  const bad = checkedProfileEdit(draft);
  assert.ok(!bad.ok);
  assert.ok(bad.errors["company.website"]);
  const text = emptyDraft();
  text.limits.maxActiveKeys = "many";
  const worse = checkedProfileEdit(text);
  assert.ok(!worse.ok);
  assert.equal(
    worse.errors["limits.max_active_keys"],
    "Enter a number, or leave this blank.",
  );
});

test("a blank sso choice stays unset and yes or no map to true and false", () => {
  const draft = emptyDraft();
  draft.limits.ssoRequired = "no";
  const checked = checkedProfileEdit(draft);
  assert.ok(checked.ok);
  assert.equal(checked.profile.limits.sso_required, false);
  assert.equal(profileToDraft(checked.profile).limits.ssoRequired, "no");
});
