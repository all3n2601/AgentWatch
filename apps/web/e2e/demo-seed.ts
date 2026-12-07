import { request as playwright } from "@playwright/test";
import { registerHomeRun, SEEDED_ENTERPRISE } from "./identity-control";

// Local demo only (run by `e2e/demo.sh start`, never by the tests): fills the scripted worker with
// synthetic data so every page has something to show. 28 runs of three models for Acme Research (a
// few failed, two still running) and a declared profile. All of it is made up, not recorded
// evidence, and it is gone when the demo's worker restarts.

const API = process.env.E2E_IDENTITY_CONTROL_URL?.replace(/\/__control$/, "");
if (!API)
  throw new Error(
    "Set E2E_IDENTITY_CONTROL_URL to the demo worker's control URL.",
  );

const MODELS = ["llama-3-70b", "mistral-7b", "qwen-2.5-32b"];
const STEP_TYPES = ["model_call", "tool", "retrieval", "other"] as const;
const RUNS = 28;
const DEV_ADMIN_TOKEN = "aw_sess_TEST_DEV_ADMIN";

async function main() {
  const api = await playwright.newContext();
  for (let n = 1; n <= RUNS; n += 1) {
    await registerHomeRun(api, SEEDED_ENTERPRISE.enterpriseId, {
      sequence: n,
      model: MODELS[n % MODELS.length],
      state: n % 7 === 0 ? "failed" : n > RUNS - 2 ? "running" : "completed",
      steps: Array.from({ length: 3 + (n % 5) }, (_, i) => ({
        type: STEP_TYPES[(n + i) % STEP_TYPES.length],
        queueSeconds: 0.2 + ((n * 7 + i * 3) % 9) * 0.35,
        executionSeconds: 0.8 + ((n * 5 + i * 11) % 13) * 0.6,
      })),
      attributionRows: n % 3 === 0 ? 3 : undefined,
    });
  }

  const profile = await api.put(
    `${API}/v1/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}/profile`,
    {
      headers: { Authorization: `Bearer ${DEV_ADMIN_TOKEN}` },
      data: {
        expected_updated_at: null,
        profile: {
          company: {
            legal_name: "Acme Research GmbH",
            industry: "Biotech",
            size_band: "51-200",
            tier: "standard",
            country: "DE",
          },
          people: {
            primary_admin: { name: "Ada Admin", email: "ada@acme.test" },
          },
          infrastructure: {
            deployment_model: "hybrid",
            providers: ["aws"],
            regions: ["eu-central-1"],
            orchestrator: "kubernetes",
            clusters: [
              {
                name: "train-a",
                node_count: 4,
                gpus_per_node: 8,
                gpu_model: "H100",
                vram_gb_per_gpu: 80,
              },
              {
                name: "serve-b",
                node_count: 2,
                gpus_per_node: 4,
                gpu_model: "L40S",
                vram_gb_per_gpu: 48,
              },
            ],
          },
          workloads: {
            frameworks: ["pytorch"],
            kinds: ["training", "inference"],
            models_served: MODELS,
            expected_runs_per_day: 400,
          },
          limits: { max_active_keys: 10, data_retention_days: 90 },
        },
      },
    },
  );
  if (!profile.ok())
    throw new Error(`Seeding the demo profile failed (${profile.status()})`);
  await api.dispose();
  console.log(
    `demo data: ${RUNS} runs and a declared profile for ${SEEDED_ENTERPRISE.name}`,
  );
}

main().catch((error: unknown) => {
  console.error(error);
  process.exit(1);
});
