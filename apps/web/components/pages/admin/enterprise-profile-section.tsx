import { BarsChart } from "@/components/charts/admin-charts";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseProfile } from "@/lib/admin-data-server";
import { formatCount } from "@/lib/analysis-format";
import { LABELS, type Cluster } from "@/lib/enterprise-profile";
import {
  profileFacts,
  totalsWords,
  type Fact,
} from "@/lib/enterprise-profile-view";
import { formatKeyTime } from "@/lib/own-keys";
import { ChartPanel, summaryOf } from "./chart-panel";
import { CELL_CLASS, RowHeader, TableRegion } from "./table-region";

function FactCard({
  id,
  title,
  facts,
}: {
  id: string;
  title: string;
  facts: Fact[];
}) {
  return (
    <GlassPanel
      as="section"
      aria-labelledby={`${id}-heading`}
      className="min-w-0"
    >
      <PanelHeader compact title={title} titleId={`${id}-heading`} />
      {facts.length === 0 ? (
        <p className="text-sm text-ink-muted">Nothing was declared here.</p>
      ) : (
        <dl className="space-y-2">
          {facts.map((item) => (
            <div
              key={item.label}
              className="grid gap-0.5 text-sm sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-3"
            >
              <dt className="text-ink-muted">{item.label}</dt>
              <dd className="font-medium text-ink [overflow-wrap:anywhere]">
                {item.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </GlassPanel>
  );
}

const gpusOf = (cluster: Cluster) => cluster.node_count * cluster.gpus_per_node;
const optional = (value: number | undefined, unit = "") =>
  value === undefined ? "not provided" : `${formatCount(value)}${unit}`;

function ClusterTable({ clusters }: { clusters: readonly Cluster[] }) {
  return (
    <TableRegion
      label="Declared clusters table"
      caption="The clusters declared in the profile, with their declared GPUs"
    >
      <thead>
        <tr>
          <th scope="col">Cluster</th>
          <th scope="col">Site</th>
          <th scope="col" className="text-right">
            Nodes
          </th>
          <th scope="col">GPU model</th>
          <th scope="col" className="text-right">
            GPUs per node
          </th>
          <th scope="col" className="text-right">
            GPUs
          </th>
          <th scope="col" className="text-right">
            Memory per GPU
          </th>
          <th scope="col">Interconnect</th>
          <th scope="col" className="text-right">
            Storage
          </th>
        </tr>
      </thead>
      <tbody>
        {clusters.map((cluster, index) => (
          <tr key={`${cluster.name}-${index}`}>
            <RowHeader>{cluster.name}</RowHeader>
            <td className={CELL_CLASS}>{cluster.site ?? "not provided"}</td>
            <td className={`${CELL_CLASS} text-right`}>
              {formatCount(cluster.node_count)}
            </td>
            <td className={CELL_CLASS}>
              {cluster.gpu_model ?? "not provided"}
            </td>
            <td className={`${CELL_CLASS} text-right`}>
              {formatCount(cluster.gpus_per_node)}
            </td>
            <td className={`${CELL_CLASS} text-right font-semibold`}>
              {formatCount(gpusOf(cluster))}
            </td>
            <td className={`${CELL_CLASS} text-right`}>
              {optional(cluster.vram_gb_per_gpu, " GB")}
            </td>
            <td className={CELL_CLASS}>
              {cluster.interconnect
                ? LABELS.interconnect[cluster.interconnect]
                : "not provided"}
            </td>
            <td className={`${CELL_CLASS} text-right`}>
              {optional(cluster.storage_tb, " TB")}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}

/**
 * What an admin declared about the enterprise: company, people, infrastructure, workloads and
 * limits. It is labelled declared, not measured, and a field that was not provided has no row,
 * so it never reads as zero. A profile that cannot be read says so; it is not "no profile".
 */
export async function EnterpriseProfileSection({
  enterpriseId,
}: {
  enterpriseId: string;
}) {
  const result = await loadEnterpriseProfile(enterpriseId);
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="Profile unavailable"
        reason={`${result.message} This is not the same as having no profile.`}
      />
    );
  if (result.data === null)
    return (
      <EmptyState
        title="No profile declared"
        detail="Nothing was declared about this enterprise's company, people, infrastructure or limits when it was created."
      />
    );
  const { profile, totals, updatedAt } = result.data;
  const facts = profileFacts(profile);
  const perCluster = profile.infrastructure.clusters
    .map((cluster) => ({ label: cluster.name, value: gpusOf(cluster) }))
    .filter((item) => item.value > 0);
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-ink-muted">
        Declared by a platform admin, last saved{" "}
        <time dateTime={updatedAt}>{formatKeyTime(updatedAt)}</time>. Declared,
        not measured: it is never mixed with what AgentWatch measures from runs.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <FactCard id="profile-company" title="Company" facts={facts.company} />
        <FactCard id="profile-people" title="People" facts={facts.people} />
      </div>
      <GlassPanel
        as="section"
        aria-labelledby="profile-infrastructure-heading"
        className="min-w-0 space-y-3"
      >
        <PanelHeader
          compact
          title="Infrastructure"
          titleId="profile-infrastructure-heading"
        />
        {profile.infrastructure.clusters.length === 0 ? (
          <p className="text-sm text-ink-muted">No cluster was declared.</p>
        ) : (
          <>
            <p className="text-sm font-medium text-ink">
              {totalsWords(totals)}
            </p>
            <ClusterTable clusters={profile.infrastructure.clusters} />
          </>
        )}
      </GlassPanel>
      {perCluster.length > 0 && (
        <ChartPanel
          id="profile-gpus-chart"
          title="Declared GPUs by cluster"
          note="Nodes times GPUs per node for each declared cluster."
          summary={`Declared GPUs by cluster: ${summaryOf(perCluster)}.`}
        >
          <BarsChart
            label="Declared GPUs by cluster"
            items={perCluster}
            horizontal
            height={Math.max(110, perCluster.length * 36 + 30)}
          />
        </ChartPanel>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <FactCard
          id="profile-workloads"
          title="Workloads and deployment"
          facts={facts.workloads}
        />
        <FactCard
          id="profile-limits"
          title="Limits (recorded, not enforced)"
          facts={facts.limits}
        />
      </div>
    </div>
  );
}
