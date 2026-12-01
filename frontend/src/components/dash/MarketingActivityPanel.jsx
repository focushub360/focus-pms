import { Megaphone } from "lucide-react";
import { Panel } from "./ui";

export default function MarketingActivityPanel({ marketing, testid = "cc-marketing-section" }) {
  const mkt = marketing || { total_campaigns: 0, running_campaigns: 0, completed_campaigns: 0, items: [] };
  const items = mkt.items || [];

  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-2">
          <Megaphone size={16} className="text-[#264494]" />
          Marketing Activity Dashboard
        </span>
      }
      subtitle="Live campaign overview synced dynamically from the Marketing module"
      right={
        <div className="flex flex-wrap gap-1.5 text-[11px]">
          <span className="fe-chip fe-chip-blue" data-testid="mkt-total-campaigns">
            Total: {mkt.total_campaigns || 0}
          </span>
          <span className="fe-chip fe-chip-cyan" data-testid="mkt-running-campaigns">
            Running: {mkt.running_campaigns || 0}
          </span>
          <span className="fe-chip fe-chip-green" data-testid="mkt-completed-campaigns">
            Completed: {mkt.completed_campaigns || 0}
          </span>
        </div>
      }
      testid={testid}
    >
      <div className="overflow-x-auto">
        <table className="fe-table">
          <thead>
            <tr>
              <th>Campaign Name</th>
              <th>Channel</th>
              <th>Status</th>
              <th>Owner</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr key={c.id} data-testid={`cc-mkt-row-${c.id}`}>
                <td className="font-semibold text-slate-800">{c.name}</td>
                <td className="text-xs text-slate-600">{c.channel}</td>
                <td>
                  <span
                    className={`fe-chip ${
                      c.status === "Completed"
                        ? "fe-chip-green"
                        : c.status === "Running"
                        ? "fe-chip-cyan"
                        : "fe-chip-blue"
                    }`}
                  >
                    {c.status}
                  </span>
                </td>
                <td className="text-xs text-slate-600">{c.owner_name || "—"}</td>
              </tr>
            ))}
            {!items.length && (
              <tr>
                <td colSpan={4} className="py-6 text-center text-slate-400 text-xs">
                  No marketing campaigns created yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
