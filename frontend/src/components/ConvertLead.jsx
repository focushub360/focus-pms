import { useState } from "react";
import { createPortal } from "react-dom";
import { api, errMsg } from "@/lib/api";
import { toast } from "sonner";

export default function ConvertLead({ lead, onDone }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ opportunity_title: `${lead.company} – ${lead.name}`, value_inr: 0, expected_close_date: "", service_category: "" });
  if (lead.related_opportunity_id) return <span className="fe-chip fe-chip-green">Converted</span>;
  if (["Disqualified", "Lost"].includes(lead.status)) return null;
  const save = async (e) => {
    e.preventDefault();
    try {
      await api.post(`/leads/${lead.id}/convert`, { ...f, value_inr: Number(f.value_inr || 0), expected_close_date: f.expected_close_date || null });
      toast.success("Converted: account linked and opportunity created");
      setOpen(false); onDone();
    } catch (err) { toast.error(errMsg(err)); }
  };
  return (
    <>
      <button type="button" className="text-xs text-[#264494] hover:underline cursor-pointer" onClick={() => setOpen(true)} data-testid={`convert-lead-${lead.id}`}>Convert</button>
      {open && createPortal(
        <div
          className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs z-50 flex items-center justify-center p-4 whitespace-normal"
          onClick={() => setOpen(false)}
        >
          <form
            onSubmit={save}
            onClick={(e) => e.stopPropagation()}
            className="bg-white rounded-2xl shadow-2xl w-full max-w-lg p-6 border border-slate-200 text-left space-y-3"
            data-testid="convert-lead-dialog"
          >
            <div>
              <h3 className="text-lg font-bold text-[#262262]">Convert lead</h3>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                Links to existing account “{lead.company}” or creates it, then creates a Qualified opportunity owned by the lead owner.
              </p>
            </div>
            <div>
              <label className="fe-kpi-label block mb-1">Opportunity name</label>
              <input required className="fe-input w-full" value={f.opportunity_title} onChange={(e) => setF({ ...f, opportunity_title: e.target.value })} data-testid="convert-title" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="min-w-0">
                <label className="fe-kpi-label block mb-1">Value (INR)</label>
                <input type="number" min="0" className="fe-input w-full" value={f.value_inr} onChange={(e) => setF({ ...f, value_inr: e.target.value })} data-testid="convert-value" />
              </div>
              <div className="min-w-0">
                <label className="fe-kpi-label block mb-1">Expected close</label>
                <input type="date" className="fe-input w-full" value={f.expected_close_date} onChange={(e) => setF({ ...f, expected_close_date: e.target.value })} />
              </div>
            </div>
            <div>
              <label className="fe-kpi-label block mb-1">Service / product category</label>
              <input className="fe-input w-full" value={f.service_category} onChange={(e) => setF({ ...f, service_category: e.target.value })} />
            </div>
            <div className="pt-2 flex justify-end gap-2">
              <button type="button" className="fe-btn-secondary" onClick={() => setOpen(false)}>Cancel</button>
              <button type="submit" className="fe-btn-primary" data-testid="convert-submit">Convert</button>
            </div>
          </form>
        </div>,
        document.body
      )}
    </>
  );
}
