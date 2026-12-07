"use client";

import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  CHAPTERS,
  chapterSummary,
  newCluster,
  parseInvitees,
  type ChapterId,
  type ClusterDraft,
  type Draft,
  type Errors,
} from "@/lib/enterprise-draft";
import {
  DEPLOYMENT_MODELS,
  ESCALATION_CHANNELS,
  INTERCONNECTS,
  LABELS,
  MAX_CLUSTERS,
  MAX_INVITEES,
  ORCHESTRATORS,
  SIZE_BANDS,
  TIERS,
  WORKLOAD_KINDS,
} from "@/lib/enterprise-profile";
import {
  ChoiceChips,
  NumberField,
  SelectField,
  TextAreaField,
  TextField,
} from "./fields";

export type ChapterProps = {
  draft: Draft;
  /** Sets one typed value by its path in the draft ("company.industry"). */
  set: (path: string, value: unknown) => void;
  errors: Errors;
};

const options = <T extends string>(
  values: readonly T[],
  labels?: Record<T, string>,
) => values.map((value) => [value, labels?.[value] ?? value] as const);

const GPU_MODELS = [
  "B200",
  "H200",
  "H100",
  "A100",
  "L40S",
  "L4",
  "MI300X",
  "RTX 6000 Ada",
  "RTX 4090",
  "T4",
];

export function CompanyChapter({
  draft,
  set,
  errors,
  hideIdentity = false,
}: ChapterProps & {
  /** Leave out the name and slug, which belong to the enterprise and are not part of its profile. */
  hideIdentity?: boolean;
}) {
  const { company } = draft;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {!hideIdentity && (
        <>
          <TextField
            label="Enterprise name"
            optional={false}
            value={draft.name}
            onChange={(value) => set("name", value)}
            error={errors.name}
            placeholder="Acme Research"
            maxLength={160}
          />
          <TextField
            label="Slug"
            optional={false}
            value={draft.slug}
            onChange={(value) => set("slug", value.toLowerCase())}
            error={errors.slug}
            placeholder="acme-research"
            hint="Short and unique; used in URLs and filters. Lowercase letters, digits and hyphens."
            maxLength={80}
          />
        </>
      )}
      <TextField
        label="Legal name"
        value={company.legalName}
        onChange={(value) => set("company.legalName", value)}
        error={errors["company.legal_name"]}
        placeholder="Acme Research GmbH"
      />
      <TextField
        label="Industry"
        value={company.industry}
        onChange={(value) => set("company.industry", value)}
        error={errors["company.industry"]}
        placeholder="Biotech"
      />
      <SelectField
        label="Company size"
        value={company.sizeBand}
        onChange={(value) => set("company.sizeBand", value)}
        options={options(SIZE_BANDS)}
        error={errors["company.size_band"]}
        hint="People employed."
      />
      <SelectField
        label="Plan"
        value={company.tier}
        onChange={(value) => set("company.tier", value)}
        options={options(TIERS, LABELS.tier)}
        error={errors["company.tier"]}
      />
      <TextField
        label="Website"
        type="url"
        inputMode="url"
        value={company.website}
        onChange={(value) => set("company.website", value)}
        error={errors["company.website"]}
        placeholder="https://acme.example"
      />
      <TextField
        label="Country"
        value={company.country}
        onChange={(value) => set("company.country", value.toUpperCase())}
        error={errors["company.country"]}
        placeholder="US"
        hint="Two letters, such as US or DE."
        maxLength={2}
      />
      <TextField
        label="Time zone"
        value={company.timeZone}
        onChange={(value) => set("company.timeZone", value)}
        error={errors["company.time_zone"]}
        placeholder="America/New_York"
        hint="An IANA name, so reports line up with their day."
      />
      <TextField
        label="Contract start"
        type="date"
        value={company.contractStart}
        onChange={(value) => set("company.contractStart", value)}
        error={errors["company.contract_start"]}
      />
    </div>
  );
}

function PersonFields({
  title,
  path,
  value,
  errorKey,
  errors,
  set,
  channel,
}: {
  title: string;
  path: string;
  value: { name: string; email: string; channel?: string };
  errorKey: string;
  errors: Errors;
  set: ChapterProps["set"];
  channel?: boolean;
}) {
  return (
    <fieldset className="glass-inset space-y-3 rounded-2xl p-4">
      <legend className="px-1 text-sm font-semibold text-ink">{title}</legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Name"
          value={value.name}
          onChange={(next) => set(`${path}.name`, next)}
          error={errors[`${errorKey}.name`]}
        />
        <TextField
          label="Email"
          type="email"
          inputMode="email"
          value={value.email}
          onChange={(next) => set(`${path}.email`, next)}
          error={errors[`${errorKey}.email`]}
        />
        {channel && (
          <SelectField
            label="Preferred channel"
            value={value.channel ?? ""}
            onChange={(next) => set(`${path}.channel`, next)}
            options={options(ESCALATION_CHANNELS, LABELS.channel)}
            error={errors[`${errorKey}.channel`]}
          />
        )}
      </div>
    </fieldset>
  );
}

export function PeopleChapter({
  draft,
  set,
  errors,
  hideInvitees = false,
}: ChapterProps & {
  /** Leave out the invitee list; an existing enterprise invites people from its own form. */
  hideInvitees?: boolean;
}) {
  const { people } = draft;
  const invitees = parseInvitees(draft.invitees);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <PersonFields
          title="Primary admin"
          path="people.primaryAdmin"
          errorKey="people.primary_admin"
          value={people.primaryAdmin}
          errors={errors}
          set={set}
        />
        <PersonFields
          title="Technical owner"
          path="people.technicalOwner"
          errorKey="people.technical_owner"
          value={people.technicalOwner}
          errors={errors}
          set={set}
        />
        <PersonFields
          title="Billing contact"
          path="people.billingContact"
          errorKey="people.billing_contact"
          value={people.billingContact}
          errors={errors}
          set={set}
        />
        <PersonFields
          title="Escalation contact"
          path="people.escalation"
          errorKey="people.escalation"
          value={people.escalation}
          errors={errors}
          set={set}
          channel
        />
      </div>
      {!hideInvitees && (
        <TextAreaField
          label="People to invite"
          value={draft.invitees}
          onChange={(value) => set("invitees", value)}
          error={errors.invitees}
          placeholder={"ada@acme.example\nbo@acme.example"}
          hint={
            invitees.emails.length === 0
              ? `Email addresses separated by commas or lines, up to ${MAX_INVITEES}. Each becomes a member once they accept; you get one link per person after the enterprise is created.`
              : `${invitees.emails.length} ${invitees.emails.length === 1 ? "person" : "people"} will get an invite link.`
          }
        />
      )}
    </div>
  );
}

function ClusterCard({
  index,
  cluster,
  set,
  errors,
  onRemove,
}: {
  index: number;
  cluster: ClusterDraft;
  set: ChapterProps["set"];
  errors: Errors;
  onRemove: () => void;
}) {
  const at = (field: string) => `infrastructure.clusters.${index}.${field}`;
  const nodes = Number(cluster.nodeCount);
  const perNode = Number(cluster.gpusPerNode);
  const gpus =
    cluster.nodeCount !== "" &&
    cluster.gpusPerNode !== "" &&
    Number.isInteger(nodes) &&
    Number.isInteger(perNode)
      ? nodes * perNode
      : null;
  return (
    <fieldset className="glass-inset space-y-3 rounded-2xl p-4">
      <legend className="px-1 text-sm font-semibold text-ink">
        Cluster {index + 1}
        {cluster.name.trim() ? `: ${cluster.name.trim()}` : ""}
      </legend>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <TextField
          label="Cluster name"
          optional={false}
          value={cluster.name}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.name`, value)
          }
          error={errors[at("name")]}
          placeholder="train-a"
        />
        <TextField
          label="Site or region"
          value={cluster.site}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.site`, value)
          }
          error={errors[at("site")]}
          placeholder="us-central1-a"
        />
        <NumberField
          label="Nodes"
          optional={false}
          value={cluster.nodeCount}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.nodeCount`, value)
          }
          error={errors[at("node_count")]}
          placeholder="4"
        />
        <TextField
          label="GPU model"
          list="onboarding-gpu-models"
          value={cluster.gpuModel}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.gpuModel`, value)
          }
          error={errors[at("gpu_model")]}
          placeholder="H100"
        />
        <NumberField
          label="GPUs per node"
          optional={false}
          value={cluster.gpusPerNode}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.gpusPerNode`, value)
          }
          error={errors[at("gpus_per_node")]}
          hint="0 for a cluster without GPUs."
          placeholder="8"
        />
        <NumberField
          label="Memory per GPU (GB)"
          value={cluster.vramGb}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.vramGb`, value)
          }
          error={errors[at("vram_gb_per_gpu")]}
          placeholder="80"
        />
        <NumberField
          label="CPU cores per node"
          value={cluster.cpuCores}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.cpuCores`, value)
          }
          error={errors[at("cpu_cores_per_node")]}
          placeholder="128"
        />
        <NumberField
          label="Memory per node (GB)"
          value={cluster.ramGb}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.ramGb`, value)
          }
          error={errors[at("ram_gb_per_node")]}
          placeholder="1024"
        />
        <SelectField
          label="Interconnect"
          value={cluster.interconnect}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.interconnect`, value)
          }
          options={options(INTERCONNECTS, LABELS.interconnect)}
          error={errors[at("interconnect")]}
        />
        <NumberField
          label="Storage (TB)"
          value={cluster.storageTb}
          onChange={(value) =>
            set(`infrastructure.clusters.${index}.storageTb`, value)
          }
          error={errors[at("storage_tb")]}
          placeholder="200"
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-muted tabular-nums">
          {gpus === null
            ? "Enter nodes and GPUs per node to see the GPU total."
            : `${gpus.toLocaleString("en-US")} GPUs in this cluster`}
        </p>
        <Button type="button" variant="glass" size="pill" onClick={onRemove}>
          <Trash2 aria-hidden />
          Remove cluster {index + 1}
        </Button>
      </div>
    </fieldset>
  );
}

export function InfrastructureChapter({ draft, set, errors }: ChapterProps) {
  const { infrastructure } = draft;
  const clusters = infrastructure.clusters;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          label="Deployment model"
          value={infrastructure.deploymentModel}
          onChange={(value) => set("infrastructure.deploymentModel", value)}
          options={options(DEPLOYMENT_MODELS, LABELS.deployment)}
          error={errors["infrastructure.deployment_model"]}
        />
        <SelectField
          label="Orchestrator"
          value={infrastructure.orchestrator}
          onChange={(value) => set("infrastructure.orchestrator", value)}
          options={options(ORCHESTRATORS, LABELS.orchestrator)}
          error={errors["infrastructure.orchestrator"]}
        />
        <TextField
          label="Cloud providers"
          value={infrastructure.providers}
          onChange={(value) => set("infrastructure.providers", value)}
          error={errors["infrastructure.providers"]}
          placeholder="GCP, on-prem"
          hint="Separated by commas."
        />
        <TextField
          label="Regions"
          value={infrastructure.regions}
          onChange={(value) => set("infrastructure.regions", value)}
          error={errors["infrastructure.regions"]}
          placeholder="us-central1, europe-west4"
          hint="Separated by commas."
        />
      </div>
      <datalist id="onboarding-gpu-models">
        {GPU_MODELS.map((model) => (
          <option key={model} value={model} />
        ))}
      </datalist>
      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">
            GPU and compute clusters
          </h3>
          <p className="text-sm text-ink-muted">
            {clusters.length} of {MAX_CLUSTERS}. Totals are worked out from the
            rows, so nothing is typed twice.
          </p>
        </div>
        {clusters.length === 0 && (
          <p className="glass-inset rounded-2xl p-4 text-sm text-ink-muted">
            No clusters yet. Add one for each group of machines the enterprise
            runs work on, or leave this empty if you do not know yet.
          </p>
        )}
        {clusters.map((cluster, index) => (
          <ClusterCard
            key={cluster.key}
            index={index}
            cluster={cluster}
            set={set}
            errors={errors}
            onRemove={() =>
              set(
                "infrastructure.clusters",
                clusters.filter((row) => row.key !== cluster.key),
              )
            }
          />
        ))}
        <Button
          type="button"
          variant="glass"
          size="pill"
          disabled={clusters.length >= MAX_CLUSTERS}
          onClick={() =>
            set("infrastructure.clusters", [...clusters, newCluster()])
          }
        >
          <Plus aria-hidden />
          Add a cluster
        </Button>
      </div>
    </div>
  );
}

export function WorkloadsChapter({ draft, set, errors }: ChapterProps) {
  const { workloads } = draft;
  return (
    <div className="space-y-4">
      <ChoiceChips
        label="What do they run?"
        options={options(WORKLOAD_KINDS, LABELS.kind)}
        selected={workloads.kinds}
        onChange={(kinds) => set("workloads.kinds", kinds)}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          label="Frameworks"
          value={workloads.frameworks}
          onChange={(value) => set("workloads.frameworks", value)}
          error={errors["workloads.frameworks"]}
          placeholder="PyTorch, JAX, vLLM"
          hint="Separated by commas."
        />
        <TextField
          label="Models served"
          value={workloads.modelsServed}
          onChange={(value) => set("workloads.modelsServed", value)}
          error={errors["workloads.models_served"]}
          placeholder="llama-3-70b, mistral-7b"
          hint="Separated by commas."
        />
        <NumberField
          label="Expected runs per day"
          value={workloads.expectedRunsPerDay}
          onChange={(value) => set("workloads.expectedRunsPerDay", value)}
          error={errors["workloads.expected_runs_per_day"]}
          placeholder="200"
        />
        <NumberField
          label="Peak concurrent runs"
          value={workloads.peakConcurrentRuns}
          onChange={(value) => set("workloads.peakConcurrentRuns", value)}
          error={errors["workloads.peak_concurrent_runs"]}
          placeholder="25"
        />
      </div>
    </div>
  );
}

export function LimitsChapter({ draft, set, errors }: ChapterProps) {
  const { limits } = draft;
  return (
    <div className="space-y-4">
      <p className="glass-inset rounded-2xl p-4 text-sm text-ink-muted">
        These are recorded and shown on the enterprise&apos;s page. They are not
        enforced yet: the worker does not read them to refuse a run or a key.
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <NumberField
          label="Active SDK keys at most"
          value={limits.maxActiveKeys}
          onChange={(value) => set("limits.maxActiveKeys", value)}
          error={errors["limits.max_active_keys"]}
          placeholder="10"
        />
        <NumberField
          label="Keep data for (days)"
          value={limits.dataRetentionDays}
          onChange={(value) => set("limits.dataRetentionDays", value)}
          error={errors["limits.data_retention_days"]}
          placeholder="90"
        />
        <NumberField
          label="Default sampling interval (seconds)"
          value={limits.defaultSamplingIntervalSeconds}
          onChange={(value) =>
            set("limits.defaultSamplingIntervalSeconds", value)
          }
          error={errors["limits.default_sampling_interval_seconds"]}
          placeholder="0.25"
        />
        <NumberField
          label="Runs per day at most"
          value={limits.runQuotaPerDay}
          onChange={(value) => set("limits.runQuotaPerDay", value)}
          error={errors["limits.run_quota_per_day"]}
          placeholder="1000"
        />
        <NumberField
          label="GPU hours per month at most"
          value={limits.gpuHourBudgetPerMonth}
          onChange={(value) => set("limits.gpuHourBudgetPerMonth", value)}
          error={errors["limits.gpu_hour_budget_per_month"]}
          placeholder="20000"
        />
        <TextField
          label="Data residency region"
          value={limits.dataResidencyRegion}
          onChange={(value) => set("limits.dataResidencyRegion", value)}
          error={errors["limits.data_residency_region"]}
          placeholder="eu"
        />
        <SelectField
          label="Single sign-on required"
          value={limits.ssoRequired}
          onChange={(value) => set("limits.ssoRequired", value)}
          options={[
            ["yes", "Yes"],
            ["no", "No"],
          ]}
          error={errors["limits.sso_required"]}
        />
      </div>
    </div>
  );
}

/** Every earlier chapter in a line each, with a way back to it; problems are listed first. */
export function ReviewChapter({
  draft,
  errors,
  onEdit,
}: {
  draft: Draft;
  errors: Errors;
  onEdit: (chapter: ChapterId) => void;
}) {
  const problems = Object.entries(errors);
  return (
    <div className="space-y-4">
      {problems.length > 0 && (
        <div
          role="alert"
          className="rounded-2xl border border-danger-line bg-danger-soft p-4 text-sm text-danger"
        >
          <p className="font-semibold">
            {problems.length === 1
              ? "One detail needs fixing before you can create the enterprise."
              : `${problems.length} details need fixing before you can create the enterprise.`}
          </p>
          <ul className="mt-2 list-disc space-y-0.5 pl-5">
            {problems.slice(0, 6).map(([key, message]) => (
              <li key={key}>{message}</li>
            ))}
          </ul>
        </div>
      )}
      <ul className="space-y-2">
        {CHAPTERS.filter((chapter) => chapter.id !== "review").map(
          (chapter) => (
            <li
              key={chapter.id}
              className="glass-inset flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3"
            >
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ink">
                  {chapter.title}
                </p>
                <p className="text-sm text-ink-muted [overflow-wrap:anywhere]">
                  {chapterSummary(draft, chapter.id) ?? "Nothing entered"}
                </p>
              </div>
              <Button
                type="button"
                variant="glass"
                size="pill"
                onClick={() => onEdit(chapter.id)}
              >
                Edit<span className="sr-only"> {chapter.title}</span>
              </Button>
            </li>
          ),
        )}
      </ul>
      <div className="glass-inset space-y-2 rounded-2xl p-4 text-sm text-ink-muted">
        <p className="font-semibold text-ink">
          What happens when you create it
        </p>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            The enterprise and its profile are saved together; if either cannot
            be saved, neither is.
          </li>
          <li>
            Everything in the profile is <strong>declared by you</strong>, not
            measured. It is shown labelled as declared and never mixed with what
            AgentWatch measures from runs.
          </li>
          <li>
            Each person to invite gets one link, shown once on the next screen.
            AgentWatch does not email it.
          </li>
        </ul>
      </div>
    </div>
  );
}
