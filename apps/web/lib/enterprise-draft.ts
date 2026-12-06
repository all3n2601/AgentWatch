import {
  ENTERPRISE_NAME_MAX_LENGTH,
  ENTERPRISE_SLUG_HINT,
  ENTERPRISE_SLUG_PATTERN,
  MAX_INVITEES,
  enterpriseProfileSchema,
  profileTotals,
  type EnterpriseProfile,
  type ProfileTotals,
} from "./enterprise-profile";

// The new-enterprise flow's draft: what is typed, in the form it is typed (numbers as text, lists
// as one line), and the conversion to the profile the worker stores. Nothing here reads or writes
// a server; the draft is turned into a profile only to be checked and, at the end, sent.

export const CHAPTERS = [
  { id: "company", title: "Company", about: "Who they are" },
  { id: "people", title: "People", about: "Who we talk to" },
  { id: "infrastructure", title: "Infrastructure", about: "What they run on" },
  { id: "workloads", title: "Workloads", about: "What they run" },
  { id: "limits", title: "Access and limits", about: "What is allowed" },
  { id: "review", title: "Review", about: "Check and create" },
] as const;
export type ChapterId = (typeof CHAPTERS)[number]["id"];

export type PersonDraft = { name: string; email: string };
export type ClusterDraft = {
  key: string;
  name: string;
  site: string;
  nodeCount: string;
  gpuModel: string;
  gpusPerNode: string;
  vramGb: string;
  cpuCores: string;
  ramGb: string;
  interconnect: string;
  storageTb: string;
};

export type Draft = {
  name: string;
  slug: string;
  company: {
    legalName: string;
    industry: string;
    sizeBand: string;
    website: string;
    country: string;
    timeZone: string;
    tier: string;
    contractStart: string;
  };
  people: {
    primaryAdmin: PersonDraft;
    technicalOwner: PersonDraft;
    billingContact: PersonDraft;
    escalation: PersonDraft & { channel: string };
  };
  /** Email addresses to invite once the enterprise exists, separated by commas or lines. */
  invitees: string;
  infrastructure: {
    deploymentModel: string;
    providers: string;
    regions: string;
    orchestrator: string;
    clusters: ClusterDraft[];
  };
  workloads: {
    frameworks: string;
    kinds: string[];
    expectedRunsPerDay: string;
    peakConcurrentRuns: string;
    modelsServed: string;
  };
  limits: {
    maxActiveKeys: string;
    dataRetentionDays: string;
    defaultSamplingIntervalSeconds: string;
    runQuotaPerDay: string;
    gpuHourBudgetPerMonth: string;
    dataResidencyRegion: string;
    ssoRequired: "" | "yes" | "no";
  };
};

const person = (): PersonDraft => ({ name: "", email: "" });

let clusterCounter = 0;
export function newCluster(): ClusterDraft {
  clusterCounter += 1;
  return {
    key: `cluster-${Date.now().toString(36)}-${clusterCounter}`,
    name: "",
    site: "",
    nodeCount: "",
    gpuModel: "",
    gpusPerNode: "",
    vramGb: "",
    cpuCores: "",
    ramGb: "",
    interconnect: "",
    storageTb: "",
  };
}

export function emptyDraft(): Draft {
  return {
    name: "",
    slug: "",
    company: {
      legalName: "",
      industry: "",
      sizeBand: "",
      website: "",
      country: "",
      timeZone: "",
      tier: "",
      contractStart: "",
    },
    people: {
      primaryAdmin: person(),
      technicalOwner: person(),
      billingContact: person(),
      escalation: { ...person(), channel: "" },
    },
    invitees: "",
    infrastructure: {
      deploymentModel: "",
      providers: "",
      regions: "",
      orchestrator: "",
      clusters: [],
    },
    workloads: {
      frameworks: "",
      kinds: [],
      expectedRunsPerDay: "",
      peakConcurrentRuns: "",
      modelsServed: "",
    },
    limits: {
      maxActiveKeys: "",
      dataRetentionDays: "",
      defaultSamplingIntervalSeconds: "",
      runQuotaPerDay: "",
      gpuHourBudgetPerMonth: "",
      dataResidencyRegion: "",
      ssoRequired: "",
    },
  };
}

/** A slug suggestion from a name: lower case, hyphens, at most 39 characters. */
export function slugFrom(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 39)
    .replace(/-+$/g, "");
}

/** The items of a typed list: split on commas, semicolons and lines, trimmed, without repeats. */
export function splitList(value: string): string[] {
  const seen = new Set<string>();
  const items: string[] = [];
  for (const part of value.split(/[,;\n]/)) {
    const item = part.trim();
    if (item === "" || seen.has(item.toLowerCase())) continue;
    seen.add(item.toLowerCase());
    items.push(item);
  }
  return items;
}

const blank = (value: string) => value.trim() === "";
const put = <T>(value: T | undefined, key: string) =>
  value === undefined ? {} : { [key]: value };
const str = (value: string) => (blank(value) ? undefined : value.trim());
/** A typed number; a blank is "not provided", and text that is not a number stays NaN to be refused. */
const num = (value: string) => (blank(value) ? undefined : Number(value));

function personOf(value: PersonDraft) {
  return blank(value.name) && blank(value.email)
    ? undefined
    : { name: value.name.trim(), email: value.email.trim() };
}

function clusterOf(row: ClusterDraft) {
  return {
    name: row.name.trim(),
    ...put(str(row.site), "site"),
    node_count: num(row.nodeCount) ?? Number.NaN,
    ...put(str(row.gpuModel), "gpu_model"),
    gpus_per_node: num(row.gpusPerNode) ?? Number.NaN,
    ...put(num(row.vramGb), "vram_gb_per_gpu"),
    ...put(num(row.cpuCores), "cpu_cores_per_node"),
    ...put(num(row.ramGb), "ram_gb_per_node"),
    ...put(str(row.interconnect), "interconnect"),
    ...put(num(row.storageTb), "storage_tb"),
  };
}

/** The draft as the worker's profile object, with every blank left out. Not yet validated. */
export function draftToProfile(draft: Draft): unknown {
  const { company, people, infrastructure, workloads, limits } = draft;
  const escalation = personOf(people.escalation);
  return {
    company: {
      ...put(str(company.legalName), "legal_name"),
      ...put(str(company.industry), "industry"),
      ...put(str(company.sizeBand), "size_band"),
      ...put(str(company.website), "website"),
      ...put(str(company.country)?.toUpperCase(), "country"),
      ...put(str(company.timeZone), "time_zone"),
      ...put(str(company.tier), "tier"),
      ...put(str(company.contractStart), "contract_start"),
    },
    people: {
      ...put(personOf(people.primaryAdmin), "primary_admin"),
      ...put(personOf(people.technicalOwner), "technical_owner"),
      ...put(personOf(people.billingContact), "billing_contact"),
      ...(escalation
        ? {
            escalation: {
              ...escalation,
              ...put(str(people.escalation.channel), "channel"),
            },
          }
        : {}),
    },
    infrastructure: {
      ...put(str(infrastructure.deploymentModel), "deployment_model"),
      providers: splitList(infrastructure.providers),
      regions: splitList(infrastructure.regions),
      ...put(str(infrastructure.orchestrator), "orchestrator"),
      clusters: infrastructure.clusters.map(clusterOf),
    },
    workloads: {
      frameworks: splitList(workloads.frameworks),
      kinds: workloads.kinds,
      ...put(num(workloads.expectedRunsPerDay), "expected_runs_per_day"),
      ...put(num(workloads.peakConcurrentRuns), "peak_concurrent_runs"),
      models_served: splitList(workloads.modelsServed),
    },
    limits: {
      ...put(num(limits.maxActiveKeys), "max_active_keys"),
      ...put(num(limits.dataRetentionDays), "data_retention_days"),
      ...put(
        num(limits.defaultSamplingIntervalSeconds),
        "default_sampling_interval_seconds",
      ),
      ...put(num(limits.runQuotaPerDay), "run_quota_per_day"),
      ...put(num(limits.gpuHourBudgetPerMonth), "gpu_hour_budget_per_month"),
      ...put(str(limits.dataResidencyRegion), "data_residency_region"),
      ...(limits.ssoRequired === ""
        ? {}
        : { sso_required: limits.ssoRequired === "yes" }),
    },
  };
}

/** Field errors keyed by path ("company.website", "infrastructure.clusters.0.node_count"). */
export type Errors = Record<string, string>;

const SECTION_OF_CHAPTER: Partial<Record<ChapterId, string>> = {
  company: "company",
  people: "people",
  infrastructure: "infrastructure",
  workloads: "workloads",
  limits: "limits",
};

function friendly(issue: {
  code: string;
  message: string;
  minimum?: unknown;
  maximum?: unknown;
  origin?: string;
}): string {
  if (issue.code === "invalid_type")
    return "Enter a number, or leave this blank.";
  if (issue.code === "too_small" || issue.code === "too_big") {
    if (issue.origin === "number" || issue.origin === "int") {
      const low = issue.minimum !== undefined ? `${issue.minimum}` : "";
      const high = issue.maximum !== undefined ? `${issue.maximum}` : "";
      return low && high
        ? `Use a value from ${low} to ${high}.`
        : `Use a value ${low ? `of at least ${low}` : `of at most ${high}`}.`;
    }
    if (issue.code === "too_big") return "That is too long.";
    return "This cannot be empty.";
  }
  if (issue.code === "invalid_format") return issue.message;
  return issue.message;
}

/** Parses the typed email addresses and reports the first problem, in the invitee field's words. */
export function parseInvitees(value: string): {
  emails: string[];
  error?: string;
} {
  const emails = splitList(value.replace(/\s+/g, ","));
  const bad = emails.find((email) => !/^[^@\s]+@[^@\s]+$/.test(email));
  if (bad) return { emails, error: `“${bad}” is not an email address.` };
  if (emails.length > MAX_INVITEES)
    return { emails, error: `Invite at most ${MAX_INVITEES} people here.` };
  return { emails };
}

/** The problems with the typed values of one chapter, or of all of them for the review. */
export function validateChapter(draft: Draft, chapter: ChapterId): Errors {
  const errors: Errors = {};
  const all = chapter === "review";
  if (all || chapter === "company") {
    const name = draft.name.trim();
    if (!name) errors.name = "Enter the enterprise's name.";
    else if ([...name].length > ENTERPRISE_NAME_MAX_LENGTH)
      errors.name = `Use at most ${ENTERPRISE_NAME_MAX_LENGTH} characters.`;
    if (!ENTERPRISE_SLUG_PATTERN.test(draft.slug.trim().toLowerCase()))
      errors.slug = `The slug must be ${ENTERPRISE_SLUG_HINT}`;
  }
  if (all || chapter === "people") {
    const { error } = parseInvitees(draft.invitees);
    if (error) errors.invitees = error;
  }
  const parsed = enterpriseProfileSchema.safeParse(draftToProfile(draft));
  if (!parsed.success) {
    for (const issue of parsed.error.issues) {
      const section = String(issue.path[0] ?? "");
      if (!all && SECTION_OF_CHAPTER[chapter] !== section) continue;
      errors[issue.path.join(".")] ??= friendly(
        issue as Parameters<typeof friendly>[0],
      );
    }
  }
  return errors;
}

/** The profile to send, or the problems that stop it. Unchecked drafts never leave the browser. */
export function checkedProfile(
  draft: Draft,
): { ok: true; profile: EnterpriseProfile } | { ok: false; errors: Errors } {
  const errors = validateChapter(draft, "review");
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  return {
    ok: true,
    profile: enterpriseProfileSchema.parse(draftToProfile(draft)),
  };
}

/** Totals of the clusters typed so far; a row that is not yet a whole cluster is left out. */
export function liveTotals(draft: Draft): ProfileTotals {
  const parsed = draft.infrastructure.clusters
    .map((row) => clusterOf(row))
    .filter(
      (cluster) =>
        cluster.name !== "" &&
        Number.isInteger(cluster.node_count) &&
        Number.isInteger(cluster.gpus_per_node),
    );
  return profileTotals(parsed as Parameters<typeof profileTotals>[0]);
}

/** A one-line summary of a chapter for the storyboard strip, or null when nothing is entered. */
export function chapterSummary(
  draft: Draft,
  chapter: ChapterId,
): string | null {
  switch (chapter) {
    case "company": {
      const parts = [
        draft.name.trim(),
        draft.company.tier && draft.company.tier,
        draft.company.industry.trim(),
      ].filter(Boolean);
      return parts.length ? parts.join(" · ") : null;
    }
    case "people": {
      const contacts = [
        draft.people.primaryAdmin,
        draft.people.technicalOwner,
        draft.people.billingContact,
        draft.people.escalation,
      ].filter((p) => !blank(p.name) || !blank(p.email)).length;
      const invitees = parseInvitees(draft.invitees).emails.length;
      const parts = [
        contacts
          ? `${contacts} ${contacts === 1 ? "contact" : "contacts"}`
          : "",
        invitees ? `${invitees} to invite` : "",
      ].filter(Boolean);
      return parts.length ? parts.join(" · ") : null;
    }
    case "infrastructure": {
      const totals = liveTotals(draft);
      if (totals.clusters === 0) return null;
      return `${totals.clusters} ${totals.clusters === 1 ? "cluster" : "clusters"} · ${totals.gpus} GPUs`;
    }
    case "workloads": {
      const kinds = draft.workloads.kinds.length;
      const frameworks = splitList(draft.workloads.frameworks).length;
      const parts = [
        kinds ? `${kinds} ${kinds === 1 ? "kind" : "kinds"}` : "",
        frameworks ? `${frameworks} frameworks` : "",
      ].filter(Boolean);
      return parts.length ? parts.join(" · ") : null;
    }
    case "limits": {
      const set = Object.entries(draft.limits).filter(
        ([, value]) => value !== "",
      ).length;
      return set ? `${set} ${set === 1 ? "limit" : "limits"} set` : null;
    }
    default:
      return null;
  }
}

/**
 * A copy of `root` with `value` set at `path` ("company.legalName", "infrastructure.clusters.0.name"),
 * leaving `root` untouched. Every step of the path must already exist.
 */
export function setPath<Root>(root: Root, path: string, value: unknown): Root {
  const keys = path.split(".");
  const walk = (node: unknown, depth: number): unknown => {
    const key = keys[depth];
    const copy: Record<string, unknown> | unknown[] = Array.isArray(node)
      ? [...node]
      : { ...(node as Record<string, unknown>) };
    const slot = copy as Record<string, unknown>;
    slot[key] = depth === keys.length - 1 ? value : walk(slot[key], depth + 1);
    return copy;
  };
  return walk(root, 0) as Root;
}

const isPlainObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** `saved` laid over `base`: same keys, and only values of the same kind, so a stale or edited store cannot break the form. */
function overlay<T>(base: T, saved: unknown): T {
  if (Array.isArray(base)) return (Array.isArray(saved) ? saved : base) as T;
  if (isPlainObject(base)) {
    const source = isPlainObject(saved) ? saved : {};
    return Object.fromEntries(
      Object.entries(base).map(([key, value]) => [
        key,
        overlay(value, source[key]),
      ]),
    ) as T;
  }
  return (typeof saved === typeof base ? saved : base) as T;
}

/** A draft read back from browser storage, or null when it is not one. Cluster rows are rebuilt. */
export function restoreDraft(raw: unknown): Draft | null {
  if (!isPlainObject(raw) || typeof raw.name !== "string") return null;
  const draft = overlay(emptyDraft(), raw);
  const rows = isPlainObject(raw.infrastructure)
    ? raw.infrastructure.clusters
    : null;
  draft.infrastructure.clusters = Array.isArray(rows)
    ? rows.filter(isPlainObject).map((row) => overlay(newCluster(), row))
    : [];
  draft.workloads.kinds = draft.workloads.kinds.filter(
    (kind): kind is string => typeof kind === "string",
  );
  return draft;
}
