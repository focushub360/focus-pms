import React, { useState } from "react";
import { api, canApproveMissedCalendar, errMsg } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { CheckCircle2, Clock, ShieldAlert, XCircle } from "lucide-react";

const STATUS_STYLE = {
  PENDING: "fe-chip-orange",
  APPROVED: "fe-chip-green",
  CONSUMED: "fe-chip-blue",
  REJECTED: "fe-chip-red",
};

export default function MissedApprovalsPanel({ requests = [], onReload }) {
  const { user } = useAuth();
  const canApprove = canApproveMissedCalendar(user);
  const [comments, setComments] = useState({});
  const [busyId, setBusyId] = useState(null);

  const decide = async (reqId, decision) => {
    const comment = (comments[reqId] || "").trim();
    if (comment.length < 2) {
      toast.error("Approver comments are mandatory before approving or rejecting.");
      return;
    }
    setBusyId(reqId);
    try {
      await api.post(`/calendar/missed-approvals/${reqId}/decide`, {
        decision,
        comments: comment,
      });
      toast.success(
        decision === "APPROVED"
          ? "Approved — missed submission unlocked for employee"
          : "Rejected — submission remains locked"
      );
      setComments((prev) => ({ ...prev, [reqId]: "" }));
      onReload();
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div
      className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-4 sm:p-5 space-y-4"
      data-testid="missed-approvals-panel"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-[#262262] flex items-center gap-2">
            <ShieldAlert size={18} className="text-[#264494]" />
            Missed Activity Late-Submission Approvals
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            {canApprove
              ? "Review late-submission requests from employees. Mandatory comments are recorded in the Audit Log."
              : "Track your late-submission approval requests and reviewer decisions."}
          </p>
        </div>
        <span className="fe-chip fe-chip-orange">
          Pending: {requests.filter((r) => r.status === "PENDING").length}
        </span>
      </div>

      {requests.length === 0 ? (
        <div className="py-10 text-center text-xs text-slate-400">
          No missed-activity approval requests found.
        </div>
      ) : (
        <div className="space-y-3">
          {requests.map((r) => (
            <div
              key={r.id}
              data-testid={`late-req-${r.id}`}
              className="p-3.5 rounded-xl border border-slate-200/90 bg-slate-50/50 space-y-2.5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-bold text-sm text-[#262262]">{r.employee_name}</span>
                    <span className={`fe-chip ${STATUS_STYLE[r.status] || "fe-chip-blue"}`}>
                      {r.status}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-slate-800 mt-1">
                    {r.activity_details}
                  </div>
                  <div className="text-[11px] text-slate-500 flex items-center gap-2 mt-0.5 flex-wrap">
                    <span>Activity Date: <b>{r.activity_date}</b></span>
                    {r.timeframe && (
                      <span className="inline-flex items-center gap-1">
                        <Clock size={11} /> Deadline: {r.timeframe}
                      </span>
                    )}
                    <span>
                      Requested: {r.requested_at ? new Date(r.requested_at).toLocaleString("en-IN") : "—"}
                    </span>
                  </div>
                </div>
              </div>

              <div className="text-xs bg-white border border-slate-200 rounded-lg px-3 py-2 text-slate-700">
                <span className="font-semibold text-slate-500">Reason: </span>
                {r.reason}
              </div>

              {r.status !== "PENDING" ? (
                <div className="text-xs bg-white border border-slate-200 rounded-lg px-3 py-2 text-slate-700 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-semibold text-slate-500">
                      {r.approver_name || "Approver"} comments:{" "}
                    </span>
                    {r.approver_comments || "—"}
                  </div>
                  <span className="text-[11px] text-slate-400">
                    {r.reviewed_at ? new Date(r.reviewed_at).toLocaleString("en-IN") : ""}
                  </span>
                </div>
              ) : (
                canApprove && (
                  <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-1">
                    <input
                      type="text"
                      placeholder="Mandatory approval / rejection comments..."
                      value={comments[r.id] || ""}
                      onChange={(e) => setComments((p) => ({ ...p, [r.id]: e.target.value }))}
                      className="fe-input !py-1.5 !text-xs flex-1"
                      data-testid={`late-comment-${r.id}`}
                    />
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={busyId === r.id}
                        onClick={() => decide(r.id, "APPROVED")}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                        data-testid={`late-approve-${r.id}`}
                      >
                        <CheckCircle2 size={13} /> Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyId === r.id}
                        onClick={() => decide(r.id, "REJECTED")}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                        data-testid={`late-reject-${r.id}`}
                      >
                        <XCircle size={13} /> Reject
                      </button>
                    </div>
                  </div>
                )
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
