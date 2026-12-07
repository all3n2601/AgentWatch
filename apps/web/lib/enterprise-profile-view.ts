import {
  LABELS,
  type EnterpriseProfile,
  type ProfileTotals,
} from "./enterprise-profile";
import { formatCount } from "./analysis-format";

// The enterprise page's reading of a declared profile: labelled facts per section, with nothing
// shown for a field the admin left out. Every figure is declared, never measured, and the page
// says so; a field that was not provided has no row, so it can never read as zero.

export type Fact = { label: string; value: string };

export type ProfileFacts = {
  company: Fact[];
  people: Fact[];
  workloads: Fact[];
  limits: Fact[];
};

const present = (facts: (Fact | null)[]): Fact[] =>
  facts.filter((fact): fact is Fact => fact !== null);
const fact = (label: string, value: string | undefined): Fact | null =>
  value === undefined || value === "" ? null : { label, value };
const count = (
  label: string,
  value: number | undefined,
  unit = "",
): Fact | null =>
  value === undefined ? null : { label, value: `${formatCount(value)}${unit}` };
const list = (label: string, values: readonly string[]): Fact | null =>
  values.length === 0 ? null : { label, value: values.join(", ") };
const label = <K extends string>(map: Record<K, string>, key: K | undefined) =>
  key === undefined ? undefined : map[key];

export function profileFacts(profile: EnterpriseProfile): ProfileFacts {
  const { company, people, infrastructure, workloads, limits } = profile;
  const contact = (name: string, person?: { name: string; email: string }) =>
    person ? { label: name, value: `${person.name}, ${person.email}` } : null;
  return {
    company: present([
      fact("Legal name", company.legal_name),
      fact("Industry", company.industry),
      fact("Company size", company.size_band && `${company.size_band} people`),
      fact("Plan", label(LABELS.tier, company.tier)),
      fact("Website", company.website),
      fact("Country", company.country),
      fact("Time zone", company.time_zone),
      fact("Contract start", company.contract_start),
    ]),
    people: present([
      contact("Primary admin", people.primary_admin),
      contact("Technical owner", people.technical_owner),
      contact("Billing contact", people.billing_contact),
      people.escalation
        ? {
            label: "Escalation contact",
            value: `${people.escalation.name}, ${people.escalation.email}${people.escalation.channel ? ` (${LABELS.channel[people.escalation.channel]})` : ""}`,
          }
        : null,
    ]),
    workloads: present([
      list(
        "Runs",
        workloads.kinds.map((kind) => LABELS.kind[kind]),
      ),
      list("Frameworks", workloads.frameworks),
      list("Models served", workloads.models_served),
      count("Expected runs per day", workloads.expected_runs_per_day),
      count("Peak concurrent runs", workloads.peak_concurrent_runs),
      fact(
        "Deployment",
        label(LABELS.deployment, infrastructure.deployment_model),
      ),
      fact(
        "Orchestrator",
        label(LABELS.orchestrator, infrastructure.orchestrator),
      ),
      list("Providers", infrastructure.providers),
      list("Regions", infrastructure.regions),
    ]),
    limits: present([
      count("Active SDK keys at most", limits.max_active_keys),
      count("Keep data for", limits.data_retention_days, " days"),
      count(
        "Default sampling interval",
        limits.default_sampling_interval_seconds,
        " seconds",
      ),
      count("Runs per day at most", limits.run_quota_per_day),
      count("GPU hours per month at most", limits.gpu_hour_budget_per_month),
      fact("Data residency region", limits.data_residency_region),
      limits.sso_required === undefined
        ? null
        : {
            label: "Single sign-on required",
            value: limits.sso_required ? "Yes" : "No",
          },
    ]),
  };
}

/** The declared totals in words; memory is "not fully declared" rather than a partial sum. */
export function totalsWords(totals: ProfileTotals): string {
  const clusters = `${formatCount(totals.clusters)} ${totals.clusters === 1 ? "cluster" : "clusters"}`;
  const gpus = `${formatCount(totals.gpus)} GPUs on ${formatCount(totals.nodes)} ${totals.nodes === 1 ? "node" : "nodes"}`;
  const memory =
    totals.gpus === 0
      ? ""
      : totals.vram_gb === null
        ? ", GPU memory not fully declared"
        : `, ${formatCount(Math.round(totals.vram_gb))} GB of GPU memory`;
  return `${clusters}, ${gpus}${memory}`;
}
