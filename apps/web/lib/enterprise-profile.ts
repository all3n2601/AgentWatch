import { z } from "zod";

// What an administrator declares about an enterprise when onboarding it. It mirrors the worker's
// model (services/worker/src/agentwatch_worker/enterprise_profile.py) field for field and limit
// for limit, and every object is strict: an unknown field is refused, as the worker refuses it.
// Everything here is declared, never measured, and a field left out is "not provided", not zero.

/** Limits of the enterprise itself (api/openapi/identity.json, EnterpriseCreate), in code points. */
export const ENTERPRISE_NAME_MAX_LENGTH = 80;
export const ENTERPRISE_SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{1,38}$/;
export const ENTERPRISE_SLUG_HINT =
  "2 to 39 characters: lowercase letters, digits and hyphens, starting with a letter or digit.";

export const MAX_CLUSTERS = 20;
export const MAX_INVITEES = 25;

export const SIZE_BANDS = [
  "1-10",
  "11-50",
  "51-200",
  "201-1000",
  "1001-5000",
  "5000+",
] as const;
export const TIERS = ["pilot", "standard", "enterprise"] as const;
export const DEPLOYMENT_MODELS = ["cloud", "on_premises", "hybrid"] as const;
export const ORCHESTRATORS = [
  "kubernetes",
  "slurm",
  "nomad",
  "ray",
  "bare_metal",
  "other",
] as const;
export const INTERCONNECTS = [
  "none",
  "pcie",
  "nvlink",
  "infiniband",
  "ethernet_rdma",
  "other",
] as const;
export const WORKLOAD_KINDS = [
  "training",
  "fine_tuning",
  "inference",
  "batch",
] as const;
export const ESCALATION_CHANNELS = [
  "email",
  "slack",
  "pagerduty",
  "phone",
] as const;

export const LABELS = {
  tier: { pilot: "Pilot", standard: "Standard", enterprise: "Enterprise" },
  deployment: {
    cloud: "Cloud",
    on_premises: "On-premises",
    hybrid: "Hybrid",
  },
  orchestrator: {
    kubernetes: "Kubernetes",
    slurm: "Slurm",
    nomad: "Nomad",
    ray: "Ray",
    bare_metal: "Bare metal",
    other: "Other",
  },
  interconnect: {
    none: "None",
    pcie: "PCIe",
    nvlink: "NVLink",
    infiniband: "InfiniBand",
    ethernet_rdma: "Ethernet (RDMA)",
    other: "Other",
  },
  kind: {
    training: "Training",
    fine_tuning: "Fine-tuning",
    inference: "Inference",
    batch: "Batch",
  },
  channel: {
    email: "Email",
    slack: "Slack",
    pagerduty: "PagerDuty",
    phone: "Phone",
  },
} as const;

const text = (max: number) => z.string().trim().min(1).max(max);
const int = (min: number, max: number) => z.number().int().min(min).max(max);
const finite = z.number().refine(Number.isFinite, "Enter a finite number.");

const personSchema = z
  .object({
    name: text(120),
    email: z
      .string()
      .trim()
      .min(3)
      .max(254)
      .regex(
        /^[^@\s]+@[^@\s]+$/,
        "Enter an email address such as name@company.com.",
      ),
  })
  .strict();

const clusterSchema = z
  .object({
    name: text(80),
    site: text(80).optional(),
    node_count: int(0, 100_000),
    gpu_model: text(80).optional(),
    gpus_per_node: int(0, 64),
    vram_gb_per_gpu: finite.gt(0).max(2048).optional(),
    cpu_cores_per_node: int(1, 4096).optional(),
    ram_gb_per_node: int(1, 65_536).optional(),
    interconnect: z.enum(INTERCONNECTS).optional(),
    storage_tb: finite.min(0).max(1_000_000).optional(),
  })
  .strict();

export const enterpriseProfileSchema = z
  .object({
    company: z
      .object({
        legal_name: text(120).optional(),
        industry: text(60).optional(),
        size_band: z.enum(SIZE_BANDS).optional(),
        website: z
          .string()
          .max(200)
          .regex(/^https?:\/\/\S{1,190}$/, "Start with http:// or https://.")
          .optional(),
        country: z
          .string()
          .regex(/^[A-Z]{2}$/, "Use a two-letter country code such as US.")
          .optional(),
        time_zone: z
          .string()
          .max(64)
          .regex(
            /^[A-Za-z_]+(\/[A-Za-z0-9_+-]+){0,2}$/,
            "Use a time zone name such as Europe/Paris.",
          )
          .optional(),
        tier: z.enum(TIERS).optional(),
        contract_start: z
          .string()
          .regex(/^\d{4}-\d{2}-\d{2}$/, "Use a date such as 2026-12-01.")
          .optional(),
      })
      .strict(),
    people: z
      .object({
        primary_admin: personSchema.optional(),
        technical_owner: personSchema.optional(),
        billing_contact: personSchema.optional(),
        escalation: personSchema
          .extend({ channel: z.enum(ESCALATION_CHANNELS).optional() })
          .strict()
          .optional(),
      })
      .strict(),
    infrastructure: z
      .object({
        deployment_model: z.enum(DEPLOYMENT_MODELS).optional(),
        providers: z.array(text(40)).max(8),
        regions: z.array(text(40)).max(20),
        orchestrator: z.enum(ORCHESTRATORS).optional(),
        clusters: z.array(clusterSchema).max(MAX_CLUSTERS),
      })
      .strict(),
    workloads: z
      .object({
        frameworks: z.array(text(40)).max(12),
        kinds: z.array(z.enum(WORKLOAD_KINDS)).max(4),
        expected_runs_per_day: int(0, 10_000_000).optional(),
        peak_concurrent_runs: int(0, 1_000_000).optional(),
        models_served: z.array(text(80)).max(30),
      })
      .strict(),
    limits: z
      .object({
        max_active_keys: int(1, 1000).optional(),
        data_retention_days: int(1, 3650).optional(),
        default_sampling_interval_seconds: finite.gt(0).max(3600).optional(),
        run_quota_per_day: int(0, 10_000_000).optional(),
        gpu_hour_budget_per_month: int(0, 100_000_000).optional(),
        data_residency_region: text(40).optional(),
        sso_required: z.boolean().optional(),
      })
      .strict(),
  })
  .strict();

export type EnterpriseProfile = z.infer<typeof enterpriseProfileSchema>;
export type Cluster = z.infer<typeof clusterSchema>;

export const profileTotalsSchema = z.object({
  clusters: z.number().int(),
  nodes: z.number().int(),
  gpus: z.number().int(),
  vram_gb: z.number().nullable(),
});
export type ProfileTotals = z.infer<typeof profileTotalsSchema>;

/**
 * Sums of the declared clusters, as the worker computes them: GPUs are nodes times GPUs per
 * node, and the memory total is unknown (null) unless every cluster that has GPUs declares its
 * memory per GPU.
 */
export function profileTotals(clusters: readonly Cluster[]): ProfileTotals {
  const gpusOf = (cluster: Cluster) =>
    cluster.node_count * cluster.gpus_per_node;
  const withGpus = clusters.filter((cluster) => gpusOf(cluster) > 0);
  return {
    clusters: clusters.length,
    nodes: clusters.reduce((sum, cluster) => sum + cluster.node_count, 0),
    gpus: clusters.reduce((sum, cluster) => sum + gpusOf(cluster), 0),
    vram_gb: withGpus.some((cluster) => cluster.vram_gb_per_gpu === undefined)
      ? null
      : withGpus.reduce(
          (sum, cluster) =>
            sum + gpusOf(cluster) * (cluster.vram_gb_per_gpu ?? 0),
          0,
        ),
  };
}
