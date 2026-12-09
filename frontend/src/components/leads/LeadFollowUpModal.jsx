import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { CalendarClock, CheckCircle2, X, XCircle } from "lucide-react";
import { api, errMsg, fmtINR } from "@/lib/api";
import { toast } from "sonner";

export function LeadFollowUpModal({ lead, users, canManageFollowUp, onClose, onSaved }) {
  const [dateVal, setDateVal] = useState(lead?.follow_up_date || "");
  const [timeVal, setTimeVal] = useState(lead?.follow_up_time || "");
  const [statusVal, setStatusVal] = useState(lead?.follow_up_status || "Pending");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDateVal(lead?.follow_up_date || "");
    setTimeVal(lead?.follow_up_time || "");
    setStatusVal(lead?.follow_up_status || "Pending");
  }, [lead]);

  if (!lead) return null;
  const ownerName = users.find((u) => u.id === lead.owner_id)?.name || "—";

  const saveFollowUp = async (overridePayload = null) => {
    if (saving) return;
    setSaving(true);
    try {
      const payload = overridePayload || {
        follow_up_date: dateVal || null,
        follow_up_time: dateVal && timeVal ? timeVal : null,
        follow_up_status: dateVal ? statusVal || "Pending" : "Cancelled",
      };
      await api.patch(`/leads/${lead.id}/follow-up`, payload);
      toast.success("Lead follow-up updated & synced to Calendar");
      onSaved?.();
      onClose?.();
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setSaving(false);
    }
  };

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4"
      onClick={onClose}
      data-testid="lead-followup-modal"
    >
      <div
        className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md p-6 space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              {lead.lead_code || "Lead"} · {lead.status}
            </div>
            <h3 className="text-lg font-bold text-[#262262] mt-0.5">
              {lead.company || lead.name}
            </h3>
            <p className="text-xs text-slate-500">
              Contact: {lead.name} · Owner: {ownerName} · Est: {fmtINR(lead.estimated_value_inr || 0)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-full hover:bg-slate-100 text-slate-400 hover:text-slate-600"
          >
            <X size={18} />
          </button>
        </div>

        {(lead.email || lead.phone || lead.notes) && (
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-100 text-xs text-slate-600 space-y-1">
            {(lead.email || lead.phone) && (
              <div>{[lead.email, lead.phone].filter(Boolean).join(" · ")}</div>
            )}
            {lead.notes && <div className="text-slate-500">{lead.notes}</div>}
          </div>
        )}

        <div className="space-y-3 pt-1">
          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#262262]">
            <CalendarClock size={14} />
            <span>Follow-up Schedule (IST)</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="fe-kpi-label">Follow-up Date</label>
              <input
                type="date"
                disabled={!canManageFollowUp}
                value={dateVal}
                onChange={(e) => {
                  const v = e.target.value;
                  setDateVal(v);
                  if (v && (statusVal === "Completed" || statusVal === "Cancelled")) {
                    setStatusVal("Pending");
                  }
                }}
                className="fe-input mt-1"
                data-testid="lf-date"
              />
            </div>
            <div>
              <label className="fe-kpi-label">Time (Optional · 9 AM default)</label>
              <input
                type="time"
                disabled={!canManageFollowUp || !dateVal}
                value={timeVal}
                onChange={(e) => setTimeVal(e.target.value)}
                className="fe-input mt-1"
                data-testid="lf-time"
              />
            </div>
          </div>

          <div>
            <label className="fe-kpi-label">Follow-up Status</label>
            <select
              disabled={!canManageFollowUp || !dateVal}
              value={dateVal ? statusVal : "Cancelled"}
              onChange={(e) => setStatusVal(e.target.value)}
              className="fe-input mt-1"
              data-testid="lf-status"
            >
              <option value="Pending">Pending</option>
              <option value="Completed">Completed</option>
              <option value="Cancelled">Cancelled</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
          <div className="flex items-center gap-2">
            {canManageFollowUp && lead.follow_up_date && lead.follow_up_status !== "Completed" && (
              <button
                type="button"
                disabled={saving}
                onClick={() =>
                  saveFollowUp({
                    follow_up_date: dateVal || lead.follow_up_date,
                    follow_up_time: (dateVal || lead.follow_up_date) ? (timeVal || null) : null,
                    follow_up_status: "Completed",
                  })
                }
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 cursor-pointer"
                data-testid="lf-mark-completed"
              >
                <CheckCircle2 size={14} /> Mark Completed
              </button>
            )}
            {canManageFollowUp && (lead.follow_up_date || dateVal) && (
              <button
                type="button"
                disabled={saving}
                onClick={() =>
                  saveFollowUp({
                    follow_up_date: null,
                    follow_up_time: null,
                    follow_up_status: "Cancelled",
                  })
                }
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100 cursor-pointer"
                data-testid="lf-clear"
              >
                <XCircle size={14} /> Clear
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="fe-btn-secondary">
              Close
            </button>
            {canManageFollowUp && (
              <button
                type="button"
                disabled={saving}
                onClick={() => saveFollowUp()}
                className="fe-btn-primary"
                data-testid="lf-save"
              >
                {saving ? "Saving…" : "Save Follow-up"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}

export function EscalationSettingsModal({ onClose }) {
  const [days, setDays] = useState(3);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .get("/settings/lead-followup")
      .then((r) => setDays(Number(r.data?.overdue_escalation_days || 3)))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      await api.put("/settings/lead-followup", { overdue_escalation_days: Number(days) });
      toast.success("Escalation threshold updated");
      onClose?.();
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setSaving(false);
    }
  };

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4"
      onClick={onClose}
      data-testid="escalation-settings-modal"
    >
      <form
        onSubmit={save}
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-sm p-6 space-y-4"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-base font-bold text-[#262262]">Lead Follow-up Escalation</h3>
          <button type="button" onClick={onClose} className="p-1 rounded-full hover:bg-slate-100 text-slate-400">
            <X size={16} />
          </button>
        </div>
        <p className="text-xs text-slate-500">
          Escalate unresolved overdue lead follow-ups to the HOD automatically after the configured number of overdue days.
        </p>
        <div>
          <label className="fe-kpi-label">Overdue Escalation Threshold (Days)</label>
          <input
            type="number"
            min={1}
            max={365}
            disabled={loading}
            value={days}
            onChange={(e) => setDays(e.target.value)}
            required
            className="fe-input mt-1"
            data-testid="escalation-days-input"
          />
          <p className="text-[11px] text-slate-400 mt-1">
            Default daily reminder time when no time is specified: 09:00 AM IST.
          </p>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="fe-btn-secondary">Cancel</button>
          <button type="submit" disabled={saving || loading} className="fe-btn-primary" data-testid="escalation-days-save">
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </div>,
    document.body
  );
}
