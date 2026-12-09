import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { makeCrudPage } from "./_crud";
import ConvertLead from "@/components/ConvertLead";
import { EscalationSettingsModal, LeadFollowUpModal } from "@/components/leads/LeadFollowUpModal";
import { api, errMsg, fmtINR } from "@/lib/api";
import { toast } from "sonner";

const TEMP_CHIP = { Hot: "fe-chip-red", Warm: "fe-chip-orange", Cold: "fe-chip-cyan" };

function LeadsDeepLinkController({ rows, users, reload, user, canEdit, followUpLead, setFollowUpLead }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const leadId = searchParams.get("leadId");

  useEffect(() => {
    if (!leadId) return;
    const found = rows.find((r) => r.id === leadId);
    if (found) {
      setFollowUpLead(found);
      return;
    }
    api
      .get(`/leads/${leadId}`)
      .then((res) => {
        if (res.data) setFollowUpLead(res.data);
      })
      .catch((e) => toast.error(errMsg(e)));
  }, [leadId, rows, setFollowUpLead]);

  const closeModal = () => {
    setFollowUpLead(null);
    if (leadId) {
      const next = new URLSearchParams(searchParams);
      next.delete("leadId");
      setSearchParams(next, { replace: true });
    }
  };

  if (!followUpLead) return null;
  const canManageFollowUp = Boolean(
    user?.is_super_admin || canEdit || followUpLead.owner_id === user?.id
  );
  return (
    <LeadFollowUpModal
      lead={followUpLead}
      users={users}
      canManageFollowUp={canManageFollowUp}
      onClose={closeModal}
      onSaved={reload}
    />
  );
}

function LeadsPageShellExtras({ rows, users, reload, user, canEdit }) {
  const [followUpLead, setFollowUpLead] = useState(null);
  const [showEscSettings, setShowEscSettings] = useState(false);

  useEffect(() => {
    const onOpenFollowUp = (ev) => setFollowUpLead(ev.detail);
    const onOpenEsc = () => setShowEscSettings(true);
    window.addEventListener("fe-open-lead-followup", onOpenFollowUp);
    window.addEventListener("fe-open-lead-escalation", onOpenEsc);
    return () => {
      window.removeEventListener("fe-open-lead-followup", onOpenFollowUp);
      window.removeEventListener("fe-open-lead-escalation", onOpenEsc);
    };
  }, []);

  return (
    <>
      <LeadsDeepLinkController
        rows={rows}
        users={users}
        reload={reload}
        user={user}
        canEdit={canEdit}
        followUpLead={followUpLead}
        setFollowUpLead={setFollowUpLead}
      />
      {showEscSettings && <EscalationSettingsModal onClose={() => setShowEscSettings(false)} />}
    </>
  );
}

export const Leads = makeCrudPage({
  title: "Leads",
  subtitle: "Prospective customers in your pipeline (Hot / Warm / Cold).",
  endpoint: "/leads",
  perm: "SALES_LEAD_MANAGE",
  testid: "leads-page",
  supportsArchive: true,
  headers: ["Lead ID", "Name", "Company / Account", "Temp", "Status", "Follow-up", "Est. Value", "Source", "Owner", "Actions"],
  defaultForm: { name: "", company: "", email: "", phone: "", source: "Outbound", campaign_id: "", status: "New", temperature: "Warm", estimated_value_inr: 0, owner_id: "", follow_up_date: "", follow_up_time: "", follow_up_status: "Pending", notes: "" },
  renderHeaderExtra: (user) =>
    user?.is_super_admin ? (
      <button
        type="button"
        onClick={() => window.dispatchEvent(new CustomEvent("fe-open-lead-escalation"))}
        className="fe-btn-secondary"
        data-testid="lead-escalation-settings-btn"
      >
        Escalation Rules
      </button>
    ) : null,
  renderPageExtra: (ctx) => <LeadsPageShellExtras {...ctx} />,
  extraOptionsLoader: async () => {
    try {
      const r = await api.get("/accounts");
      return { accounts: (r.data || []).map((a) => a.name).filter(Boolean) };
    } catch {
      return { accounts: [] };
    }
  },
  fields: [
    { key: "name", label: "Lead Name", required: true },
    { key: "company", label: "Company / Account", type: "datalist", optionsKey: "accounts", required: true },
    { key: "email", label: "Email", type: "email" },
    { key: "phone", label: "Phone" },
    { key: "temperature", label: "Temperature", type: "select", options: ["Hot", "Warm", "Cold"] },
    { key: "estimated_value_inr", label: "Est. Deal Value (INR)", type: "number" },
    { key: "source", label: "Source", type: "select", options: ["Outbound", "Inbound", "Referral", "Campaign", "Event"] },
    { key: "status", label: "Status", type: "select", options: ["New", "Contacted", "Qualified", "Converted", "Disqualified"] },
    { key: "owner_id", label: "Owner", type: "users" },
    { key: "follow_up_date", label: "Follow-up Date", type: "date" },
    { key: "follow_up_time", label: "Follow-up Time (Optional, 9 AM default)", type: "time" },
    { key: "follow_up_status", label: "Follow-up Status", type: "select", options: ["Pending", "Completed", "Cancelled"], showWhen: (f) => Boolean(f.follow_up_date) },
    { key: "notes", label: "Notes", full: true },
  ],
  rowRender: (r, users, reload, { canEdit, openEdit, toggleArchive, user }) => {
    const temp = r.temperature || "Warm";
    const canManageFollowUp = Boolean(user?.is_super_admin || canEdit || r.owner_id === user?.id);
    const changeTemp = async (nextTemp) => {
      try {
        await api.patch(`/leads/${r.id}`, { temperature: nextTemp });
        toast.success(`Lead marked ${nextTemp}`);
        reload();
      } catch (e) { toast.error(errMsg(e)); }
    };
    const fuDate = r.follow_up_date;
    const fuStatus = r.follow_up_status || (fuDate ? "Pending" : "");
    const fuBadgeCls =
      fuStatus === "Completed"
        ? "fe-chip-green"
        : fuStatus === "Cancelled"
          ? "fe-chip-orange"
          : "fe-chip-blue";
    return (
      <tr key={r.id} data-testid={`lead-${r.id}`} className={r.is_archived ? "opacity-60" : ""}>
        <td className="text-xs text-slate-500">
          {r.lead_code || "—"}
          {r.is_archived && <span className="ml-1 fe-chip fe-chip-orange">Archived</span>}
        </td>
        <td className="font-semibold">
          {r.name}
          <div className="text-[11px] text-slate-400 font-normal">{r.email || "—"}</div>
        </td>
        <td>{r.company}</td>
        <td>
          <select
            value={temp}
            disabled={!canEdit}
            onChange={(e) => changeTemp(e.target.value)}
            className={`fe-chip ${canEdit ? "cursor-pointer" : "cursor-default opacity-85"} focus:outline-none ${TEMP_CHIP[temp] || "fe-chip-orange"}`}
            data-testid={`lead-temp-${r.id}`}
          >
            {["Hot", "Warm", "Cold"].map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </td>
        <td><span className="fe-chip fe-chip-blue">{r.status}</span></td>
        <td className="text-xs">
          {fuDate ? (
            <div className="space-y-0.5">
              <div className="font-semibold text-slate-700">
                {fuDate} {r.follow_up_time || "09:00"}
              </div>
              <span className={`fe-chip ${fuBadgeCls}`}>{fuStatus}</span>
            </div>
          ) : (
            <span className="text-slate-400">—</span>
          )}
        </td>
        <td className="font-semibold">{fmtINR(r.estimated_value_inr || 0)}</td>
        <td>{r.source}</td>
        <td>{users.find((u) => u.id === r.owner_id)?.name || "—"}</td>
        <td className="whitespace-nowrap space-x-2">
          {!r.is_archived && canManageFollowUp && (
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent("fe-open-lead-followup", { detail: r }))}
              className="text-xs font-semibold text-indigo-700 hover:underline cursor-pointer"
              data-testid={`followup-lead-${r.id}`}
            >
              Follow-up
            </button>
          )}
          {!r.is_archived && <ConvertLead lead={r} onDone={reload} />}
          {canEdit && (
            <>
              <button
                type="button"
                onClick={() => openEdit(r)}
                className="text-xs font-semibold text-[#264494] hover:underline cursor-pointer"
                data-testid={`edit-lead-${r.id}`}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() => toggleArchive(r)}
                className="text-xs font-semibold text-amber-700 hover:underline cursor-pointer"
                data-testid={`archive-lead-${r.id}`}
              >
                {r.is_archived ? "Restore" : "Archive"}
              </button>
            </>
          )}
        </td>
      </tr>
    );
  },
});

export const Accounts = makeCrudPage({
  title: "Accounts",
  subtitle: "Customer accounts and decision-makers.",
  endpoint: "/accounts",
  perm: "SALES_ACCOUNT_MANAGE",
  testid: "accounts-page",
  headers: ["Account", "Industry", "City", "Primary Contact", "Owner"],
  defaultForm: { name: "", industry: "", city: "", primary_contact: "", primary_contact_email: "", primary_contact_phone: "", owner_id: "" },
  fields: [
    { key: "name", label: "Account Name", required: true },
    { key: "industry", label: "Industry" },
    { key: "city", label: "City" },
    { key: "primary_contact", label: "Primary Contact" },
    { key: "primary_contact_email", label: "Contact Email", type: "email" },
    { key: "primary_contact_phone", label: "Contact Phone" },
    { key: "owner_id", label: "Owner", type: "users" },
  ],
  rowRender: (r, users) => (
    <tr key={r.id} data-testid={`account-${r.id}`}>
      <td className="font-semibold">{r.name}</td><td>{r.industry}</td><td>{r.city}</td>
      <td>{r.primary_contact}</td>
      <td>{users.find((u) => u.id === r.owner_id)?.name || "—"}</td>
    </tr>
  ),
});

export const Campaigns = makeCrudPage({
  title: "Marketing Campaigns",
  subtitle: "Plan, run and track campaigns with budget and spend.",
  endpoint: "/campaigns",
  perm: "MARKETING_CAMPAIGN_MANAGE",
  allowAllAccess: true,
  testid: "campaigns-page",
  headers: ["Campaign", "Channel", "Status", "Budget", "Spend", "Owner", "Dates", "Actions"],
  defaultForm: { name: "", channel: "Email", status: "Planned", budget_inr: 0, spend_inr: 0, start_date: "", end_date: "", owner_id: "", notes: "" },
  fields: [
    { key: "name", label: "Campaign Name", required: true },
    { key: "channel", label: "Channel", type: "select", options: ["Email", "LinkedIn", "Trade Show", "Content", "Webinar", "Paid Ads", "Other"] },
    { key: "status", label: "Status", type: "select", options: ["Planned", "Running", "Completed", "Paused"] },
    { key: "budget_inr", label: "Budget (INR)", type: "number" },
    { key: "spend_inr", label: "Spend (INR)", type: "number" },
    { key: "start_date", label: "Start Date", type: "date" },
    { key: "end_date", label: "End Date", type: "date" },
    { key: "owner_id", label: "Owner", type: "users" },
    { key: "notes", label: "Notes", full: true },
  ],
  rowRender: (r, users, _reload, { openEdit, removeRow }) => (
    <tr key={r.id} data-testid={`campaign-${r.id}`}>
      <td className="font-semibold">{r.name}</td><td>{r.channel}</td>
      <td><span className="fe-chip fe-chip-cyan">{r.status}</span></td>
      <td>₹{Number(r.budget_inr || 0).toLocaleString("en-IN")}</td>
      <td>₹{Number(r.spend_inr || 0).toLocaleString("en-IN")}</td>
      <td>{users.find((u) => u.id === r.owner_id)?.name || "—"}</td>
      <td className="text-xs">{r.start_date?.slice(0, 10) || "—"} → {r.end_date?.slice(0, 10) || "—"}</td>
      <td className="whitespace-nowrap space-x-2">
        <button
          type="button"
          onClick={() => openEdit(r)}
          className="text-xs font-semibold text-[#264494] hover:underline cursor-pointer"
          data-testid={`edit-campaign-${r.id}`}
        >
          Edit
        </button>
        <button
          type="button"
          onClick={() => removeRow(r)}
          className="text-xs font-semibold text-rose-600 hover:underline cursor-pointer"
          data-testid={`delete-campaign-${r.id}`}
        >
          Delete
        </button>
      </td>
    </tr>
  ),
});
