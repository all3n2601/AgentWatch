import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { StatusBadge } from "@/components/ui/status-badge";
import { loadEnterpriseProfile } from "@/lib/admin-data-server";
import { formatCount } from "@/lib/analysis-format";
import { profileFacts } from "@/lib/enterprise-profile-view";
import { formatKeyTime } from "@/lib/own-keys";
import { ProfileEditor } from "./profile-editor";

const FACTS_SHOWN = ["Plan", "Company size", "Deployment", "Primary admin"];

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="glass-inset rounded-xl px-3 py-2">
      <p className="text-xl font-semibold text-ink tabular-nums">
        {formatCount(value)}
      </p>
      <p className="text-xs text-ink-muted">{label}</p>
    </div>
  );
}

/**
 * The declared profile in brief, with the control to edit it. The whole profile is in its own
 * tab. Everything here is declared by an admin, not measured, and a field that was not declared
 * has no row, so it never reads as zero. A profile that cannot be read says so and offers no edit,
 * because saving over one that could not be read would hide what was there.
 */
export async function ProfileCard({
  enterpriseId,
  name,
}: {
  enterpriseId: string;
  name: string;
}) {
  const result = await loadEnterpriseProfile(enterpriseId);
  const profile = result.status === "ok" ? result.data : null;
  const facts = profile ? profileFacts(profile.profile) : null;
  const shown = facts
    ? [...facts.company, ...facts.workloads, ...facts.people].filter((fact) =>
        FACTS_SHOWN.includes(fact.label),
      )
    : [];
  return (
    <GlassPanel
      as="section"
      aria-labelledby="profile-card-heading"
      padding="sm"
      className="min-w-0 space-y-3"
    >
      <PanelHeader
        compact
        title="Declared profile"
        titleId="profile-card-heading"
        actions={
          <span className="flex items-center gap-1">
            <StatusBadge label="Declared" tone="info" />
            <InfoTip label="About the declared profile">
              What a platform admin declared about this enterprise. It is
              recorded, not measured, and the limits in it are not enforced.
            </InfoTip>
          </span>
        }
      />
      {result.status === "unavailable" ? (
        <p className="text-sm text-ink-muted">
          The profile could not be read ({result.message}). This is not the same
          as having none, so it cannot be edited now.
        </p>
      ) : (
        <>
          {profile === null ? (
            <p className="text-sm text-ink-muted">
              Nothing was declared about this enterprise yet.
            </p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2">
                <Stat label="GPUs" value={profile.totals?.gpus ?? 0} />
                <Stat label="Nodes" value={profile.totals?.nodes ?? 0} />
                <Stat label="Clusters" value={profile.totals?.clusters ?? 0} />
                <Stat
                  label="Models served"
                  value={profile.profile.workloads.models_served.length}
                />
              </div>
              {shown.length > 0 && (
                <dl className="space-y-1.5 text-sm">
                  {shown.map((fact) => (
                    <div
                      key={fact.label}
                      className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2"
                    >
                      <dt className="text-ink-muted">{fact.label}</dt>
                      <dd className="font-medium text-ink [overflow-wrap:anywhere]">
                        {fact.value}
                      </dd>
                    </div>
                  ))}
                </dl>
              )}
              <p className="text-xs text-ink-muted">
                Saved{" "}
                <time dateTime={profile.updatedAt}>
                  {formatKeyTime(profile.updatedAt)}
                </time>
                . All of it is in the Declared profile tab.
              </p>
            </>
          )}
          {/* One editor in one place for both states, so it stays mounted (and keeps its
              "saved" notice) when the first save turns "nothing declared" into a profile. */}
          <ProfileEditor
            enterpriseId={enterpriseId}
            name={name}
            profile={profile?.profile ?? null}
            updatedAt={profile?.updatedAt ?? null}
          />
        </>
      )}
    </GlassPanel>
  );
}
