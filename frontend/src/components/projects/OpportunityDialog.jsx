import { useEffect, useMemo, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { X } from "lucide-react";
import CreditSplitEditor from "./CreditSplitEditor";

const STAGES = [
  "New", "Contacted", "Qualified", "Meeting / Discovery", "Solution Development",
  "Proposal Submitted", "Negotiation", "Won", "Lost", "On Hold",
];

export default function OpportunityDialog({ opp, users = [], canEdit = true, onClose, onSaved }) {
  const { user } = useAuth();
  const [accounts, setAccounts] = useState([]);
  const [busy, setBusy] = useState(false);

  const [form, setForm] = useState({
    title: opp?.title || "",
    account_name: opp?.account_name || "",
    decision_maker: opp?.decision_maker || "",
    stage: opp?.stage || "New",
    value_inr: opp?.value_inr ?? 0,
    invoiced_inr: opp?.invoiced_inr ?? 0,
    collected_inr: opp?.collected_inr ?? 0,
    expected_close_date: (opp?.expected_close_date || "").slice(0, 10),
    primary_owner_id: opp?.primary_owner_id || user?.id || "",
    po_reference: opp?.po_reference || "",
    won_lost_reason: opp?.won_lost_reason || "",
    contributors: opp?.contributors?.length
      ? opp.contributors
      : opp?.primary_owner_id
      ? [{ user_id: opp.primary_owner_id, credit_pct: 100 }]
      : [],
    notes: opp?.notes || "",
  });

  useEffect(() => {
    api.get("/accounts").then((r) => setAccounts(r.data || [])).catch(() => {});
  }, []);

  const salesUsers = useMemo(
    () => users.filter((u) => u.is_sales_contributor !== false && u.is_active !== false),
    [users]
  );
  const isPrimaryOwner = opp?.primary_owner_id === user?.id;
  const canSave = canEdit || isPrimaryOwner;

  const save = async (e) => {
    e.preventDefault();
    if (!canSave) return;
    const cleanContribs = form.contributors
      .filter((c) => c.user_id)
      .map((c) => ({ user_id: c.user_id, credit_pct: Number(c.credit_pct || 0) }));
    const totalPct = cleanContribs.reduce((s, c) => s + c.credit_pct, 0);
    if (cleanContribs.length > 0 && (totalPct < 99.99 || totalPct > 100.01)) {
      toast.error(`Contributor credit splits must total 100% (currently ${totalPct.toFixed(1)}%)`);
      return;
    }

    setBusy(true);
    try {
      if (!canEdit && isPrimaryOwner) {
        await api.patch(`/opportunities/${opp.id}/credit-split`, {
          contributors: cleanContribs,
        });
        toast.success("Credit split updated");
      } else {
        await api.patch(`/opportunities/${opp.id}`, {
          ...form,
          value_inr: Number(form.value_inr || 0),
          invoiced_inr: Number(form.invoiced_inr || 0),
          collected_inr: Number(form.collected_inr || 0),
          expected_close_date: form.expected_close_date || null,
          contributors: isPrimaryOwner ? cleanContribs : (opp.contributors || cleanContribs),
        });
        toast.success("Opportunity updated");
      }
      onSaved();
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-3 overflow-y-auto" onClick={onClose}>
      <form
        onSubmit={save}
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl p-4 sm:p-5 text-slate-900"
        data-testid="opp-edit-dialog"
      >
        <div className="flex items-center justify-between pb-2 border-b border-slate-100">
          <div>
            <h3 className="text-base font-bold text-[#262262]">
              {canEdit ? "Edit Pipeline Opportunity" : isPrimaryOwner ? "Manage Opportunity Credit Split" : "View Pipeline Opportunity & Credit Split"}
            </h3>
            <p className="text-[11px] text-slate-500">{opp?.account_name}</p>
          </div>
          <button type="button" onClick={onClose} className="p-1 rounded-lg text-slate-400 hover:bg-slate-100">
            <X size={16} />
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-x-3 gap-y-2 mt-3">
          <fieldset disabled={!canEdit} className="contents">
          <div className="sm:col-span-2">
            <label className="block text-[10px] font-bold uppercase text-slate-500">Title *</label>
            <input required className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Account *</label>
            <input required list="tb-opp-accounts" className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.account_name} onChange={(e) => setForm({ ...form, account_name: e.target.value })} />
            <datalist id="tb-opp-accounts">
              {accounts.map((a) => <option key={a.id} value={a.name} />)}
            </datalist>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Decision Maker</label>
            <input className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.decision_maker} onChange={(e) => setForm({ ...form, decision_maker: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Stage</label>
            <select className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.stage} onChange={(e) => setForm({ ...form, stage: e.target.value })}>
              {STAGES.map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Value (INR)</label>
            <input type="number" min="0" step="1000" className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.value_inr} onChange={(e) => setForm({ ...form, value_inr: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Expected Close</label>
            <input type="date" className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.expected_close_date} onChange={(e) => setForm({ ...form, expected_close_date: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Primary Owner</label>
            <select required className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.primary_owner_id} onChange={(e) => setForm({ ...form, primary_owner_id: e.target.value })}>
              <option value="">— Select —</option>
              {salesUsers.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">PO / Agreement Ref.{form.stage === "Won" && " *"}</label>
            <input required={form.stage === "Won"} className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.po_reference} onChange={(e) => setForm({ ...form, po_reference: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Reason{["Lost", "On Hold"].includes(form.stage) && " *"}</label>
            <input required={["Lost", "On Hold"].includes(form.stage)} className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.won_lost_reason} onChange={(e) => setForm({ ...form, won_lost_reason: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Invoiced (INR)</label>
            <input type="number" min="0" step="1000" className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.invoiced_inr} onChange={(e) => setForm({ ...form, invoiced_inr: e.target.value })} />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500">Collected (INR)</label>
            <input type="number" min="0" step="1000" className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.collected_inr} onChange={(e) => setForm({ ...form, collected_inr: e.target.value })} />
          </div>
          </fieldset>
          <div className="sm:col-span-3">
            <CreditSplitEditor
              contributors={form.contributors}
              onChange={(next) => setForm({ ...form, contributors: next })}
              salesUsers={salesUsers}
              canEditSplit={isPrimaryOwner}
            />
          </div>
          <fieldset disabled={!canEdit} className="contents">
          <div className="sm:col-span-3">
            <label className="block text-[10px] font-bold uppercase text-slate-500">Notes</label>
            <textarea rows={2} className="fe-input !py-1.5 !px-2.5 !text-xs mt-0.5" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
          </fieldset>
        </div>

        <div className="mt-3 pt-2.5 border-t border-slate-100 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="fe-btn-secondary !py-1.5 !px-3 !text-xs">{canSave ? "Cancel" : "Close"}</button>
          {canSave && (
            <button type="submit" disabled={busy} className="fe-btn-primary !py-1.5 !px-3.5 !text-xs">
              {busy ? "Saving…" : !canEdit && isPrimaryOwner ? "Save Credit Split" : "Save Changes"}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
