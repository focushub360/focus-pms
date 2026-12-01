import React from "react";

/**
 * Reusable contributor credit-split editor (PRD 3.1).
 * Only the Primary Owner can add, remove, or modify percentages;
 * supporting contributors and non-owners see their assigned split read-only.
 */
export default function CreditSplitEditor({
  contributors = [],
  onChange,
  salesUsers = [],
  canEditSplit = false,
}) {
  const totalPct = contributors.reduce((s, c) => s + Number(c.credit_pct || 0), 0);

  const addContributor = () => {
    if (!canEditSplit) return;
    onChange([...contributors, { user_id: "", credit_pct: 0 }]);
  };

  const removeContributor = (idx) => {
    if (!canEditSplit) return;
    onChange(contributors.filter((_, i) => i !== idx));
  };

  const updateContributor = (idx, patch) => {
    if (!canEditSplit) return;
    onChange(contributors.map((c, i) => (i === idx ? { ...c, ...patch } : c)));
  };

  const normalize = () => {
    if (!canEditSplit || !contributors.length) return;
    const t = contributors.reduce((s, c) => s + Number(c.credit_pct || 0), 0);
    if (!t) return;
    onChange(
      contributors.map((c) => ({
        ...c,
        credit_pct: Math.round((Number(c.credit_pct || 0) / t) * 10000) / 100,
      }))
    );
  };

  return (
    <div className="rounded-xl border border-slate-200/90 bg-slate-50/70 p-2.5 space-y-2" data-testid="credit-split-editor">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-600">
            Credit Split · Supporting Contributors
          </div>
          <div className="text-[11px] text-slate-500">
            Total must equal 100%.{" "}
            {Math.abs(totalPct - 100) > 0.01 && (
              <span className="text-rose-600 font-semibold">(current: {totalPct.toFixed(1)}%)</span>
            )}
            {!canEditSplit && (
              <span className="ml-1 text-amber-700 font-medium">
                (View only — Primary Owner edits split)
              </span>
            )}
          </div>
        </div>
        {canEditSplit && (
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={normalize}
              className="px-2 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-[11px] font-semibold text-slate-700 cursor-pointer"
              data-testid="opp-normalize"
            >
              Normalize 100%
            </button>
            <button
              type="button"
              onClick={addContributor}
              className="px-2 py-1 rounded-lg border border-[#264494]/30 bg-white hover:bg-blue-50 text-[11px] font-semibold text-[#264494] cursor-pointer"
              data-testid="opp-add-contributor"
            >
              + Contributor
            </button>
          </div>
        )}
      </div>

      <div className="space-y-1.5 max-h-28 overflow-y-auto fe-scroll">
        {contributors.map((c, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <select
              disabled={!canEditSplit}
              value={c.user_id}
              onChange={(e) => updateContributor(i, { user_id: e.target.value })}
              className="fe-input !py-1 !px-2 !text-xs flex-1 disabled:opacity-70"
            >
              <option value="">— Contributor —</option>
              {salesUsers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </select>
            <input
              type="number"
              min="0"
              max="100"
              step="0.1"
              disabled={!canEditSplit}
              value={c.credit_pct}
              onChange={(e) => updateContributor(i, { credit_pct: Number(e.target.value) })}
              className="fe-input !py-1 !px-2 !text-xs w-20 text-right disabled:opacity-70"
            />
            <span className="text-xs text-slate-500">%</span>
            {canEditSplit && (
              <button
                type="button"
                onClick={() => removeContributor(i)}
                className="text-rose-600 text-[11px] font-semibold hover:underline px-1 cursor-pointer"
              >
                Remove
              </button>
            )}
          </div>
        ))}
        {contributors.length === 0 && (
          <div className="text-[11px] text-slate-400">
            No supporting contributors — Primary Owner gets 100%.
          </div>
        )}
      </div>
    </div>
  );
}
