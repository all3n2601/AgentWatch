import { Activity, Cpu, KeyRound, Users } from "lucide-react";
import { KpiTile } from "@/components/enterprise/kpi-tile";
import type { EnterpriseRow } from "@/lib/admin-data";
import { formatKeyTime } from "@/lib/own-keys";
import { StatusControl } from "../status-control";

/**
 * The enterprise's headline figures in one row: its status with the suspend or reactivate
 * control, then runs, users, active keys and declared GPUs. Counts are what the worker reports
 * now; the GPU figure is declared by an admin and never measured, and a missing one is a dash,
 * not zero.
 */
export function EnterpriseKpis({ enterprise }: { enterprise: EnterpriseRow }) {
  const suspended = enterprise.status === "suspended";
  return (
    <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
      <div className="aw-rise glass-panel relative col-span-2 min-w-0 overflow-hidden rounded-2xl p-3 lg:col-span-1">
        <span
          aria-hidden
          className={`absolute inset-y-0 left-0 w-1 ${suspended ? "bg-warning-solid" : "bg-success-solid"}`}
        />
        <p className="mb-1.5 text-xs font-medium text-ink-muted">Status</p>
        <StatusControl
          compact
          enterpriseId={enterprise.enterpriseId}
          name={enterprise.name}
          status={enterprise.status}
        />
      </div>
      <KpiTile
        icon={<Activity aria-hidden />}
        label="Runs recorded"
        value={enterprise.runCount}
        hint={
          enterprise.lastRunAt
            ? `last ${formatKeyTime(enterprise.lastRunAt)}`
            : "no run recorded yet"
        }
        tone="info"
        delay={60}
      />
      <KpiTile
        icon={<Users aria-hidden />}
        label="Users"
        value={enterprise.userCount}
        hint="accounts in this enterprise"
        tone="success"
        delay={120}
      />
      <KpiTile
        icon={<KeyRound aria-hidden />}
        label="Active SDK keys"
        value={enterprise.activeKeyCount}
        hint="accepted by the worker now"
        tone="info"
        delay={180}
      />
      <KpiTile
        icon={<Cpu aria-hidden />}
        label="Declared GPUs"
        value={enterprise.declaredGpuCount}
        hint={
          enterprise.declaredGpuCount === null
            ? "none declared"
            : "declared, not measured"
        }
        tone="neutral"
        delay={240}
      />
    </div>
  );
}
