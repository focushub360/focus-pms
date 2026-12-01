import { useEffect, useMemo, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { X } from "lucide-react";
import CreditSplitEditor from "./CreditSplitEditor";

const PROJECT_STAGES = ["Design", "Execution", "Commissioning", "Completed", "On Hold"];
const OPP_STAGES = [
  "New", "Contacted", "Qualified", "Meeting / Discovery", "Solution Development",
  "Proposal Submitted", "Negotiation", "Won", "Lost", "On Hold",
];

export default function ProjectDialog({ project, users = [], opportunities = [], readOnly = false, onClose, onSaved }) {
  const { user } = useAuth();
  const isEdit = Boolean(project?.id);

  const defaultOwner = project?.primary_owner_id || project?.project_manager_id || user?.id || "";
  const [form, setForm] = useState({
    name: project?.name || "",
    client_name: project?.client_name || "",
    account_id: project?.account_id || "",
    decision_maker: project?.decision_maker || "",
    stage: project?.stage || "Design",
    opp_stage: project?.opp_stage || "Qualified",
    contract_value_inr: project?.contract_value_inr ?? 0,
    invoiced_inr: project?.invoiced_inr ?? 0,
    collected_inr: project?.collected_inr ?? 0,
    progress_pct: project?.progress_pct ?? 10,
    project_manager_id: project?.project_manager_id || user?.id || "",
    primary_owner_id: defaultOwner,
    opportunity_id: project?.opportunity_id || "",
    expected_close_date: (project?.expected_close_date || "").slice(0, 10),
    start_date: (project?.start_date || "").slice(0, 10),
    expected_end_date: (project?.expected_end_date || "").slice(0, 10),
    po_reference: project?.po_reference || "",
    won_lost_reason: project?.won_lost_reason || "",
    contributors: project?.contributors?.length
      ? project.contributors
      : defaultOwner
      ? [{ user_id: defaultOwner, credit_pct: 100 }]
      : [],
    notes: project?.notes || "",
    create_opportunity: !isEdit && !project?.opportunity_id,
  });

  const [busy, setBusy] = useState(false);
  const [empList, setEmpList] = useState(users);
  const [accounts, setAccounts] = useState([]);
  const [oppList, setOppList] = useState(opportunities);

  useEffect(() => {
    if (!users.length) {
      api.get("/users").then((r) => setEmpList(r.data)).catch(() => {});
    }
    api.get("/accounts").then((r) => setAccounts(r.data || [])).catch(() => {});
    if (!opportunities.length) {
      api.get("/opportunities").then((r) => setOppList(r.data || [])).catch(() => {});
    }
  }, [users.length, opportunities.length]);

  const activeUsers = useMemo(
    () => empList.filter((u) => u.is_active !== false && !u.is_test && !u.is_duplicate),
    [empList]
  );
  const salesUsers = useMemo(
    () => activeUsers.filter((u) => u.is_sales_contributor !== false),
    [activeUsers]
  );

  const isPrimaryOwner = useMemo(() => {
    if (!isEdit) {
      return !form.primary_owner_id || form.primary_owner_id === user?.id;
    }
    const existingOwner = project?.primary_owner_id || project?.project_manager_id || project?.created_by;
    return existingOwner === user?.id;
  }, [isEdit, form.primary_owner_id, project, user?.id]);

  const handleAccountSelect = (val) => {
    const found = accounts.find((a) => a.name.toLowerCase() === val.trim().toLowerCase());
    setForm((f) => ({
      ...f,
      client_name: val,
      account_id: found ? found.id : "",
      decision_maker: f.decision_maker || found?.primary_contact || "",
    }));
  };

  const handlePrimaryOwnerChange = (ownerId) => {
    setForm((f) => {
      const next = { ...f, primary_owner_id: ownerId };
      if (!isEdit && (!f.contributors.length || (f.contributors.length === 1 && f.contributors[0].credit_pct === 100))) {
        next.contributors = ownerId ? [{ user_id: ownerId, credit_pct: 100 }] : [];
      }
      return next;
    });
  };

  const canSaveReadOnlySplit = readOnly && Boolean(project?.opportunity_id) && isPrimaryOwner;
  const canSubmit = !readOnly || canSaveReadOnlySplit;

  const submit = async (e) => {
    e.preventDefault();
    if (!canSubmit) return;
    const cleanContribs = form.contributors
      .filter((c) => c.user_id)
      .map((c) => ({ user_id: c.user_id, credit_pct: Number(c.credit_pct || 0) }));
    const totalPct = cleanContribs.reduce((s, c) => s + c.credit_pct, 0);
    if (cleanContribs.length > 0 && (totalPct < 99.99 || totalPct > 100.01)) {
      toast.error(`Contributor credit splits must total 100% (currently ${totalPct.toFixed(1)}%)`);
      return;
    }
    if (!readOnly && form.create_opportunity && !form.opportunity_id) {
      if (form.opp_stage === "Won" && !(form.po_reference || "").trim()) {
        toast.error("PO / Agreement Ref. is required when Opportunity stage is Won");
        return;
      }
      if (["Lost", "On Hold"].includes(form.opp_stage) && !(form.won_lost_reason || "").trim()) {
        toast.error(`Reason is required when Opportunity stage is ${form.opp_stage}`);
        return;
      }
    }

    setBusy(true);
    const payload = {
      name: form.name.trim(),
      client_name: form.client_name.trim(),
      account_id: form.account_id || null,
      decision_maker: form.decision_maker.trim(),
      stage: form.stage,
      opp_stage: form.opp_stage,
      contract_value_inr: Number(form.contract_value_inr || 0),
      invoiced_inr: Number(form.invoiced_inr || 0),
      collected_inr: Number(form.collected_inr || 0),
      progress_pct: Number(form.progress_pct || 0),
      project_manager_id: form.project_manager_id || null,
      primary_owner_id: form.primary_owner_id || null,
      opportunity_id: form.opportunity_id || null,
      expected_close_date: form.expected_close_date || null,
      start_date: form.start_date || null,
      expected_end_date: form.expected_end_date || null,
      po_reference: form.po_reference.trim(),
      won_lost_reason: form.won_lost_reason.trim(),
      notes: form.notes.trim(),
      ...(isPrimaryOwner ? { contributors: cleanContribs } : {}),
      ...(!isEdit ? { create_opportunity: Boolean(form.create_opportunity && !form.opportunity_id) } : {}),
    };

    try {
      if (canSaveReadOnlySplit) {
        await api.patch(`/opportunities/${project.opportunity_id}/credit-split`, {
          contributors: cleanContribs,
        });
        toast.success("Credit split updated");
      } else if (isEdit) {
        await api.patch(`/projects/${project.id}`, payload);
        toast.success("Project updated");
      } else {
        await api.post("/projects", payload);
        toast.success(
          payload.create_opportunity ? "Project & Opportunity created" : "Project created"
        );
      }
      onSaved();
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-2.5 overflow-y-auto"
      onClick={onClose}
    >
      <form
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-3xl p-4 sm:p-5 text-slate-900 my-4"
        data-testid="project-dialog"
      >
        <div className="flex items-center justify-between pb-2 border-b border-slate-100">
          <div>
            <h3 className="text-base font-bold text-[#262262]">
              {readOnly
                ? `View Project · ${project?.project_code || ""}`
                : isEdit
                ? `Edit Project · ${project.project_code || ""}`
                : "New Project / Opportunity"}
            </h3>
            <p className="text-[11px] text-slate-500">
              Project delivery, commercial opportunity pipeline, finance &amp; credit splits
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X size={16} />
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-x-3 gap-y-2 mt-3">
          <fieldset disabled={readOnly} className="contents">
          {/* Title & Account */}
          <div className="sm:col-span-2">
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Opportunity / Project Title *
            </label>
            <input
              required
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              data-testid="proj-name"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Client / Account *
            </label>
            <input
              required
              list="tb-accounts-list"
              placeholder="Select or type account..."
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.client_name}
              onChange={(e) => handleAccountSelect(e.target.value)}
              data-testid="proj-client"
            />
            <datalist id="tb-accounts-list">
              {accounts.map((a) => (
                <option key={a.id} value={a.name} />
              ))}
            </datalist>
          </div>

          {/* Decision Maker, Stages */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Decision Maker
            </label>
            <input
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.decision_maker}
              onChange={(e) => setForm({ ...form, decision_maker: e.target.value })}
              data-testid="proj-decision-maker"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Project Stage
            </label>
            <select
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.stage}
              onChange={(e) => setForm({ ...form, stage: e.target.value })}
              data-testid="proj-stage"
            >
              {PROJECT_STAGES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Pipeline / Opp Stage
            </label>
            <select
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.opp_stage}
              onChange={(e) => setForm({ ...form, opp_stage: e.target.value })}
              data-testid="proj-opp-stage"
            >
              {OPP_STAGES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>

          {/* Financials */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Value / Contract (INR)
            </label>
            <input
              type="number"
              min="0"
              step="1000"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.contract_value_inr}
              onChange={(e) => setForm({ ...form, contract_value_inr: e.target.value })}
              data-testid="proj-value"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Invoiced (INR)
            </label>
            <input
              type="number"
              min="0"
              step="1000"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.invoiced_inr}
              onChange={(e) => setForm({ ...form, invoiced_inr: e.target.value })}
              data-testid="proj-invoiced"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Collected (INR)
            </label>
            <input
              type="number"
              min="0"
              step="1000"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.collected_inr}
              onChange={(e) => setForm({ ...form, collected_inr: e.target.value })}
              data-testid="proj-collected"
            />
          </div>

          {/* Owners & Linked Opp */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Primary Owner
            </label>
            <select
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.primary_owner_id}
              onChange={(e) => handlePrimaryOwnerChange(e.target.value)}
              data-testid="proj-primary-owner"
            >
              <option value="">— Select —</option>
              {salesUsers.map((u) => (
                <option key={u.id} value={u.id}>{u.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Project Manager
            </label>
            <select
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.project_manager_id}
              onChange={(e) => setForm({ ...form, project_manager_id: e.target.value })}
              data-testid="proj-pm"
            >
              <option value="">— Auto —</option>
              {activeUsers.map((u) => (
                <option key={u.id} value={u.id}>{u.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Linked Opportunity
            </label>
            <select
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.opportunity_id}
              onChange={(e) => setForm({ ...form, opportunity_id: e.target.value })}
              data-testid="proj-linked-opp"
            >
              <option value="">— None / Standalone —</option>
              {oppList.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.title} ({o.account_name})
                </option>
              ))}
            </select>
          </div>

          {/* Dates */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Expected Close
            </label>
            <input
              type="date"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.expected_close_date}
              onChange={(e) => setForm({ ...form, expected_close_date: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Start Date
            </label>
            <input
              type="date"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.start_date}
              onChange={(e) => setForm({ ...form, start_date: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Target Completion
            </label>
            <input
              type="date"
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.expected_end_date}
              onChange={(e) => setForm({ ...form, expected_end_date: e.target.value })}
            />
          </div>

          {/* PO, Reason, Progress */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              PO / Agreement Ref.{form.opp_stage === "Won" && " *"}
            </label>
            <input
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.po_reference}
              onChange={(e) => setForm({ ...form, po_reference: e.target.value })}
              data-testid="proj-po"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Won / Lost / On-Hold Reason
            </label>
            <input
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              value={form.won_lost_reason}
              onChange={(e) => setForm({ ...form, won_lost_reason: e.target.value })}
              data-testid="proj-reason"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Progress ({form.progress_pct}%)
            </label>
            <input
              type="range"
              min="0"
              max="100"
              step="5"
              className="w-full mt-2 accent-[#264494]"
              value={form.progress_pct}
              onChange={(e) => setForm({ ...form, progress_pct: Number(e.target.value) })}
              data-testid="proj-progress"
            />
          </div>

          {!isEdit && !form.opportunity_id && (
            <div className="sm:col-span-3 flex items-center gap-2 pt-0.5">
              <input
                id="create-opp-toggle"
                type="checkbox"
                checked={form.create_opportunity}
                onChange={(e) => setForm({ ...form, create_opportunity: e.target.checked })}
                data-testid="proj-create-opp-toggle"
              />
              <label htmlFor="create-opp-toggle" className="text-xs font-medium text-slate-700 cursor-pointer">
                Also create &amp; track in Live Pipeline Tracking (Opportunity)
              </label>
            </div>
          )}

          </fieldset>

          {/* Credit Split */}
          <div className="sm:col-span-3">
            <CreditSplitEditor
              contributors={form.contributors}
              onChange={(next) => setForm({ ...form, contributors: next })}
              salesUsers={salesUsers}
              canEditSplit={isPrimaryOwner}
            />
          </div>

          <fieldset disabled={readOnly} className="contents">
          {/* Notes */}
          <div className="sm:col-span-3">
            <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Notes
            </label>
            <textarea
              rows={2}
              className="fe-input !py-1.5 !px-2.5 !text-xs !rounded-lg mt-0.5"
              placeholder="Remarks / deliverables..."
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
            />
          </div>
          </fieldset>
        </div>

        <div className="mt-3 pt-2.5 border-t border-slate-100 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="fe-btn-secondary !py-1.5 !px-3 !text-xs"
          >
            {canSubmit ? "Cancel" : "Close"}
          </button>
          {canSubmit && (
            <button
              type="submit"
              disabled={busy}
              className="fe-btn-primary !py-1.5 !px-3.5 !text-xs"
              data-testid="proj-submit"
            >
              {busy ? "Saving…" : canSaveReadOnlySplit ? "Save Credit Split" : isEdit ? "Save Changes" : "Create Project"}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
