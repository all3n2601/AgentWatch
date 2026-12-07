import assert from "node:assert/strict";
import test from "node:test";
import { profileFacts, totalsWords } from "../lib/enterprise-profile-view";
import {
  enterpriseProfileSchema,
  profileTotals,
} from "../lib/enterprise-profile";

const profile = (overrides: Record<string, unknown> = {}) =>
  enterpriseProfileSchema.parse({
    company: { industry: "Biotech", tier: "pilot", size_band: "51-200" },
    people: {
      primary_admin: { name: "Ada", email: "ada@acme.test" },
      escalation: { name: "Eli", email: "eli@acme.test", channel: "slack" },
    },
    infrastructure: {
      deployment_model: "hybrid",
      providers: ["GCP"],
      regions: [],
      clusters: [],
    },
    workloads: { frameworks: [], kinds: ["training"], models_served: [] },
    limits: { data_retention_days: 90, sso_required: false },
    ...overrides,
  });

test("only the fields that were provided get a row, in words", () => {
  const facts = profileFacts(profile());
  assert.deepEqual(
    facts.company.map((f) => [f.label, f.value]),
    [
      ["Industry", "Biotech"],
      ["Company size", "51-200 people"],
      ["Plan", "Pilot"],
    ],
  );
  assert.deepEqual(
    facts.people.map((f) => f.value),
    ["Ada, ada@acme.test", "Eli, eli@acme.test (Slack)"],
  );
  assert.deepEqual(
    facts.workloads.map((f) => [f.label, f.value]),
    [
      ["Runs", "Training"],
      ["Deployment", "Hybrid"],
      ["Providers", "GCP"],
    ],
  );
});

test("a limit of false or zero is shown, and a limit that was not provided is not", () => {
  const facts = profileFacts(
    profile({ limits: { sso_required: false, run_quota_per_day: 0 } }),
  );
  assert.deepEqual(
    facts.limits.map((f) => [f.label, f.value]),
    [
      ["Runs per day at most", "0"],
      ["Single sign-on required", "No"],
    ],
  );
  assert.deepEqual(profileFacts(profile({ limits: {} })).limits, []);
});

test("totals in words never turn unknown memory into a partial sum", () => {
  const full = profileTotals([
    { name: "a", node_count: 2, gpus_per_node: 8, vram_gb_per_gpu: 80 },
  ]);
  assert.equal(
    totalsWords(full),
    "1 cluster, 16 GPUs on 2 nodes, 1,280 GB of GPU memory",
  );
  const partial = profileTotals([
    { name: "a", node_count: 2, gpus_per_node: 8 },
  ]);
  assert.equal(
    totalsWords(partial),
    "1 cluster, 16 GPUs on 2 nodes, GPU memory not fully declared",
  );
  assert.equal(
    totalsWords(
      profileTotals([{ name: "c", node_count: 3, gpus_per_node: 0 }]),
    ),
    "1 cluster, 0 GPUs on 3 nodes",
  );
});
