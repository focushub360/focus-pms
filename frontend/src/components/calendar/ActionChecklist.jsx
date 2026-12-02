import React, { useEffect, useMemo, useState } from "react";
import { Check, CheckSquare, Plus, Clock, Send, History, AlertCircle, CheckCircle2, Lock, Unlock } from "lucide-react";
import { toast } from "sonner";
import { keyOf, timeOf } from "./utils";

export function getTaskTimeframe(t) {
  if ((t.timeframe || "").trim()) return t.timeframe.trim();
  if ((t.due_date || "").trim() && (t.due_time || "").trim()) {
    return `${t.due_date.trim()} ${t.due_time.trim()}`;
  }
  if ((t.due_time || "").trim()) {
    const d = t.calendar_date || (t.start_at ? keyOf(t.start_at) : "");
    return d ? `${d} ${t.due_time.trim()}` : t.due_time.trim();
  }
  if (!t.all_day && t.start_at) {
    const d = t.calendar_date || keyOf(t.start_at);
    return d ? `${d} ${timeOf(t.start_at)}` : timeOf(t.start_at);
  }
  return "";
}

const REPORT_STATUS_BADGE = {
  Draft: "bg-slate-100 text-slate-700 border-slate-200",
  Submitted: "bg-emerald-50 text-emerald-700 border-emerald-200",
  "Deadline Missed": "bg-rose-50 text-rose-700 border-rose-200",
  "Approval Requested": "bg-amber-50 text-amber-800 border-amber-200",
  Approved: "bg-emerald-50 text-emerald-700 border-emerald-300",
  Rejected: "bg-rose-50 text-rose-700 border-rose-300",
  "Late Submitted": "bg-indigo-50 text-indigo-700 border-indigo-200",
};

export default function ActionChecklist({
  tasks = [],
  selectedDate,
  submissionData = { latest: null, history: [], report_state: null },
  reportState = null,
  missedTasks = [],
  lateApprovals = [],
  submitting = false,
  submitError = "",
  onToggleComplete,
  onUpdateMetric,
  onAddTask,
  onSubmitProgress,
  onRequestLateApproval,
}) {
  const effectiveReport = reportState || submissionData?.report_state || {
    activity_date: selectedDate,
    status: "Draft",
    editable: true,
    can_submit: true,
    can_request_approval: false,
  };
  const reportStatus = effectiveReport.status || "Draft";
  const isDateEditable = effectiveReport.editable !== false;
  const canRequestDateApproval = Boolean(effectiveReport.can_request_approval);
  const latestApproval = effectiveReport.approval_request || (lateApprovals && lateApprovals[0]) || null;
  const [editingId, setEditingId] = useState(null);
  const [metricValue, setMetricValue] = useState(0);
  const [newTitle, setNewTitle] = useState("");
  const [newDueDate, setNewDueDate] = useState(selectedDate || "");
  const [newDueTime, setNewDueTime] = useState("");
  const [newPriority, setNewPriority] = useState("High");
  const [newTarget, setNewTarget] = useState("");
  const [isAdding, setIsAdding] = useState(false);
  const [formErr, setFormErr] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [lateDlg, setLateDlg] = useState(null); // { task, details, reason }

  useEffect(() => {
    setNewDueDate(selectedDate || "");
  }, [selectedDate]);

  const validTasks = useMemo(() => tasks.filter((t) => Boolean(getTaskTimeframe(t))), [tasks]);
  const missedSet = useMemo(() => new Set((missedTasks || []).map((m) => m.task_id)), [missedTasks]);
  const approvalByTask = useMemo(() => {
    const map = {};
    for (const a of lateApprovals || []) {
      if (!map[a.task_id]) map[a.task_id] = a;
    }
    return map;
  }, [lateApprovals]);
  const hasLockedMissed = useMemo(
    () =>
      !isDateEditable ||
      validTasks.some(
        (t) =>
          missedSet.has(t.id) &&
          approvalByTask[t.id]?.status !== "APPROVED" &&
          reportStatus !== "Approved"
      ),
    [isDateEditable, validTasks, missedSet, approvalByTask, reportStatus]
  );
  const checkedCount = useMemo(
    () => validTasks.filter((t) => t.status === "Completed").length,
    [validTasks]
  );

  const startEdit = (t) => {
    if (!isDateEditable) return;
    setEditingId(t.id);
    setMetricValue(t.metric_current ?? 0);
  };

  const saveEdit = (t) => {
    if (!isDateEditable) return;
    const val = Number(metricValue) || 0;
    onUpdateMetric(t.id, val, t.metric_target);
    setEditingId(null);
    if (t.metric_target && val >= t.metric_target) {
      toast.success(`Target achieved! (${val}/${t.metric_target})`);
    } else {
      toast.success(`Progress updated to ${val}${t.metric_target ? `/${t.metric_target}` : ""}`);
    }
  };

  const handleCreate = (e) => {
    e.preventDefault();
    if (!isDateEditable) {
      toast.error(`Tasks for ${selectedDate} are locked (${reportStatus}).`);
      return;
    }
    setFormErr("");
    if (!newTitle.trim()) {
      setFormErr("Task description is required.");
      return;
    }
    if (!newDueDate.trim() || !newDueTime.trim()) {
      setFormErr("A timeframe (due date and time) is required for submission eligibility.");
      return;
    }
    const trimmedTarget = newTarget.trim();
    const isNumericTarget = /^[1-9]\d*$/.test(trimmedTarget);
    onAddTask({
      title: newTitle.trim(),
      priority: newPriority,
      metric_target: isNumericTarget ? Number(trimmedTarget) : null,
      metric_current: isNumericTarget ? 0 : null,
      target_note: trimmedTarget || null,
      notes: trimmedTarget || "",
      due_date: newDueDate.trim(),
      due_time: newDueTime.trim(),
      timeframe: `${newDueDate.trim()} ${newDueTime.trim()}`,
      activity_type: "Task",
    });
    setNewTitle("");
    setNewDueDate(selectedDate || "");
    setNewDueTime("");
    setNewTarget("");
    setFormErr("");
    setIsAdding(false);
    toast.success("Task added to action checklist");
  };

  const handleSubmit = () => {
    if (!isDateEditable || validTasks.length === 0 || submitting) return;
    onSubmitProgress(
      validTasks.map((t) => ({
        task_id: t.id,
        description: t.title,
        timeframe: getTaskTimeframe(t),
        priority: t.priority || "Normal",
        target_note: t.target_note || null,
        completed: t.status === "Completed",
      }))
    );
  };

  const latest = submissionData?.latest;
  const history = submissionData?.history || [];

  return (
    <div
      className="bg-white rounded-2xl border border-slate-200/80 shadow-xs flex flex-col h-full"
      data-testid="action-checklist-panel"
    >
      {/* Panel Header */}
      <div className="p-4 border-b border-slate-100 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <CheckSquare size={18} className="text-[#007AFF] shrink-0" />
          <div className="min-w-0">
            <h3 className="font-bold text-sm text-[#262262] tracking-wide truncate">Tasks &amp; Action Checklist</h3>
            <div className="flex items-center gap-1.5 flex-wrap mt-0.5">
              <span className="text-[10px] text-slate-400 font-medium">{selectedDate} · Cutoff 11:00 PM IST</span>
              <span
                className={`text-[10px] font-bold px-2 py-0.2 rounded-full border ${
                  REPORT_STATUS_BADGE[reportStatus] || REPORT_STATUS_BADGE.Draft
                }`}
                data-testid="checklist-report-status"
              >
                {reportStatus}
              </span>
            </div>
          </div>
        </div>
        {isDateEditable && (
          <button
            type="button"
            onClick={() => {
              setIsAdding(!isAdding);
              setNewDueDate(selectedDate || "");
              setFormErr("");
            }}
            className="fe-btn-secondary text-xs px-2.5 py-1 shrink-0"
            title="Add task"
            data-testid="checklist-add-btn"
          >
            <Plus size={14} />
            <span className="text-[11px]">Add</span>
          </button>
        )}
      </div>

      {/* Quick Add Form */}
      {isAdding && isDateEditable && (
        <form onSubmit={handleCreate} className="p-3 border-b border-slate-100 bg-slate-50/70 space-y-2" data-testid="checklist-add-form">
          <input
            type="text"
            placeholder="Task description (e.g. Call 10 prospects)..."
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            className="w-full px-3 py-1.5 text-xs rounded-xl border border-slate-300 bg-white text-slate-900 outline-none focus:border-[#007AFF]"
            data-testid="checklist-new-title"
            autoFocus
          />
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
              Timeframe (Due Date & Time) *
            </label>
            <div className="grid grid-cols-2 gap-1.5 text-xs">
              <input
                type="date"
                value={newDueDate}
                onChange={(e) => setNewDueDate(e.target.value)}
                className="w-full px-2 py-1 text-[11px] rounded-lg border border-slate-300 bg-white text-slate-900"
                data-testid="checklist-new-date"
              />
              <input
                type="time"
                value={newDueTime}
                onChange={(e) => setNewDueTime(e.target.value)}
                className="w-full px-2 py-1 text-[11px] rounded-lg border border-slate-300 bg-white text-slate-900"
                data-testid="checklist-new-time"
              />
            </div>
          </div>
          <textarea
            rows={2}
            placeholder="Comment box"
            value={newTarget}
            onChange={(e) => setNewTarget(e.target.value)}
            className="w-full px-2.5 py-1.5 text-[11px] rounded-lg border border-slate-300 bg-white text-slate-900 outline-none focus:border-[#007AFF] resize-y"
            data-testid="checklist-new-target"
          />
          <div className="flex items-end justify-between gap-2 text-xs">
            <div className="flex-1 max-w-[130px]">
              <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">Priority</label>
              <select
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value)}
                className="w-full px-2 py-1 rounded-lg border border-slate-300 bg-white text-slate-700 text-[11px]"
                data-testid="checklist-new-priority"
              >
                <option value="High">High</option>
                <option value="Medium">Medium</option>
                <option value="Low">Low</option>
              </select>
            </div>
            <button
              type="submit"
              className="px-3.5 py-1.5 rounded-lg bg-[#007AFF] hover:bg-blue-600 text-white font-semibold text-[11px] transition-all cursor-pointer"
              data-testid="checklist-save-task"
            >
              Save
            </button>
          </div>
          {formErr && (
            <div className="text-[11px] text-rose-600 font-semibold flex items-center gap-1" data-testid="checklist-form-error">
              <AlertCircle size={12} /> {formErr}
            </div>
          )}
        </form>
      )}

      {/* Task List */}
      <div className="flex-1 p-3 space-y-2.5 overflow-y-auto fe-scroll max-h-[480px]">
        {tasks.length === 0 ? (
          <div className="py-10 text-center text-xs text-slate-400">
            No action items for {selectedDate}. Click "+ Add" to plan a task with a timeframe.
          </div>
        ) : (
          tasks.map((t) => {
            const isCompleted = t.status === "Completed";
            const isEditing = editingId === t.id;
            const hasMetric = t.metric_target !== null && t.metric_target !== undefined;
            const current = t.metric_current ?? 0;
            const target = t.metric_target;
            const tf = getTaskTimeframe(t);
            const hasTf = Boolean(tf);

            const priorityBadge = (priority) => {
              if (priority === "High") {
                return (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                    High
                  </span>
                );
              }
              if (priority === "Medium") {
                return (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">
                    Medium
                  </span>
                );
              }
              return (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-50 text-slate-700 border border-slate-200">
                  Low
                </span>
              );
            };

            return (
              <div
                key={t.id}
                data-testid={`checklist-task-${t.id}`}
                className={`p-3 rounded-xl border transition-all ${
                  isCompleted
                    ? "bg-slate-50/80 border-slate-200 opacity-75"
                    : "bg-white border-slate-200/90 hover:border-slate-300 shadow-2xs"
                }`}
              >
                <div className="flex items-start gap-2.5">
                  <button
                    type="button"
                    disabled={!isDateEditable}
                    onClick={() => isDateEditable && onToggleComplete(t.id, isCompleted ? "Planned" : "Completed")}
                    className={`mt-0.5 shrink-0 w-4 h-4 rounded flex items-center justify-center border transition-all ${
                      isDateEditable ? "cursor-pointer" : "cursor-not-allowed opacity-60"
                    } ${
                      isCompleted
                        ? "bg-emerald-500 border-emerald-500 text-white"
                        : "border-slate-400 hover:border-[#007AFF] bg-white"
                    }`}
                    title={
                      !isDateEditable
                        ? `Locked (${reportStatus})`
                        : isCompleted
                        ? "Mark incomplete"
                        : "Mark completed"
                    }
                    data-testid={`checklist-checkbox-${t.id}`}
                  >
                    {isCompleted && <Check size={12} strokeWidth={3} />}
                  </button>

                  <div className="flex-1 min-w-0">
                    <p
                      className={`text-xs font-semibold leading-snug break-words ${
                        isCompleted ? "line-through text-slate-400" : "text-slate-900"
                      }`}
                    >
                      {t.title}
                    </p>

                    <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                      {hasTf ? (
                        <span className="text-[11px] text-slate-500 flex items-center gap-1">
                          <Clock size={11} className="text-slate-400" />
                          Due {tf}
                        </span>
                      ) : (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
                          No timeframe (excluded)
                        </span>
                      )}
                      {priorityBadge(t.priority || "Normal")}
                    </div>

                    <div className="mt-2">
                      {hasMetric ? (
                        isEditing ? (
                          <div className="flex items-center gap-1.5 bg-slate-50 p-1.5 rounded-lg border border-slate-200">
                            <button
                              type="button"
                              onClick={() => setMetricValue(Math.max(0, Number(metricValue) - 1))}
                              className="w-6 h-6 rounded bg-slate-200 hover:bg-slate-300 text-slate-800 font-bold flex items-center justify-center text-xs"
                            >
                              -
                            </button>
                            <input
                              type="number"
                              value={metricValue}
                              onChange={(e) => setMetricValue(e.target.value)}
                              className="w-12 text-center text-xs bg-white text-emerald-700 font-bold rounded py-0.5 border border-slate-300"
                            />
                            <span className="text-xs text-slate-500">/ {target}</span>
                            <button
                              type="button"
                              onClick={() => setMetricValue(Number(metricValue) + 1)}
                              className="w-6 h-6 rounded bg-slate-200 hover:bg-slate-300 text-slate-800 font-bold flex items-center justify-center text-xs"
                            >
                              +
                            </button>
                            <button
                              type="button"
                              onClick={() => saveEdit(t)}
                              className="ml-auto px-2 py-0.5 text-[10px] bg-emerald-600 hover:bg-emerald-700 text-white font-bold rounded"
                            >
                              Save
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            disabled={!isDateEditable}
                            onClick={() => startEdit(t)}
                            className={`text-[11px] font-semibold px-2.5 py-1 rounded-lg border bg-emerald-50 text-emerald-800 border-emerald-200 transition-all flex items-center gap-1.5 ${
                              isDateEditable ? "hover:bg-emerald-100 cursor-pointer" : "opacity-60 cursor-not-allowed"
                            }`}
                            title={isDateEditable ? "Click to update actual count" : `Locked (${reportStatus})`}
                          >
                            <span>{current}/{target} {isDateEditable ? "– tap to update" : ""}</span>
                          </button>
                        )
                      ) : (
                        <div className="space-y-1.5">
                          {(t.target_note || "").trim() && (
                            <p className="text-[11px] text-slate-600 bg-slate-50 border border-slate-200/80 rounded-lg px-2 py-1 break-words">
                              {t.target_note}
                            </p>
                          )}
                          <span className={`inline-block text-[11px] font-medium ${isCompleted ? "text-emerald-600" : "text-slate-500"}`}>
                            {isCompleted ? "Completed" : "Open"}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Submission Progress Summary & Submit Action */}
      <div className="p-3.5 border-t border-slate-100 space-y-3 bg-slate-50/50">
        {submitError && (
          <div className="p-2 rounded-xl bg-rose-50 border border-rose-200 text-[11px] text-rose-700 font-medium flex items-start gap-1.5" data-testid="checklist-submit-error">
            <AlertCircle size={13} className="shrink-0 mt-0.5" />
            <span>{submitError}</span>
          </div>
        )}

        {latest && (
          <div className="p-3 rounded-xl bg-white border border-slate-200 space-y-2 shadow-2xs" data-testid="checklist-progress-summary">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-700 flex items-center gap-1">
                <CheckCircle2 size={12} /> Latest Submission
              </span>
              <span className="text-xs font-extrabold text-[#262262]" data-testid="checklist-completion-pct">
                {latest.completion_pct}%
              </span>
            </div>
            <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-[#264494] to-[#10B981] transition-all duration-500"
                style={{ width: `${Math.min(latest.completion_pct || 0, 100)}%` }}
              />
            </div>
            <div className="grid grid-cols-3 gap-1.5 text-center text-[10px]">
              <div className="bg-slate-50 rounded-lg py-1 px-1">
                <div className="text-slate-400 font-semibold">Total</div>
                <div className="font-bold text-slate-800" data-testid="checklist-total-count">{latest.total_tasks}</div>
              </div>
              <div className="bg-emerald-50 rounded-lg py-1 px-1">
                <div className="text-emerald-600 font-semibold">Completed</div>
                <div className="font-bold text-emerald-700" data-testid="checklist-completed-count">{latest.completed_tasks}</div>
              </div>
              <div className="bg-amber-50 rounded-lg py-1 px-1">
                <div className="text-amber-600 font-semibold">Uncleared</div>
                <div className="font-bold text-amber-700" data-testid="checklist-uncleared-count">{latest.uncleared_tasks}</div>
              </div>
            </div>
            <div className="flex items-center justify-between text-[10px] text-slate-400 pt-0.5">
              <span>Submitted {new Date(latest.submitted_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</span>
              {history.length > 1 && (
                <button
                  type="button"
                  onClick={() => setShowHistory(!showHistory)}
                  className="inline-flex items-center gap-1 text-[#264494] font-semibold hover:underline cursor-pointer"
                  data-testid="checklist-history-toggle"
                >
                  <History size={11} /> History ({history.length})
                </button>
              )}
            </div>
            {showHistory && history.length > 1 && (
              <div className="pt-2 border-t border-slate-100 space-y-1 max-h-28 overflow-y-auto fe-scroll" data-testid="checklist-history-list">
                {history.map((h) => (
                  <div key={h.id} className="flex items-center justify-between text-[10px] text-slate-600">
                    <span>{new Date(h.submitted_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
                    <span>{h.completed_tasks}/{h.total_tasks} ({h.completion_pct}%)</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {reportStatus === "Approved" && (
          <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-[11px] text-emerald-800 flex items-start gap-2" data-testid="checklist-unlocked-banner">
            <Unlock size={13} className="shrink-0 mt-0.5 text-emerald-600" />
            <span>
              <b>Temporary Late Access Granted</b>
              {latestApproval?.approver_name ? ` by ${latestApproval.approver_name}` : ""}
              {latestApproval?.approver_comments ? ` (“${latestApproval.approver_comments}”)` : ""}. Update tasks and submit once ready to lock as Late Submitted.
            </span>
          </div>
        )}

        {(reportStatus === "Submitted" || reportStatus === "Late Submitted") && (
          <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-[11px] text-emerald-800 flex items-start gap-2" data-testid="checklist-submitted-lock-banner">
            <Lock size={13} className="shrink-0 mt-0.5 text-emerald-600" />
            <span>
              <b>{reportStatus}</b> — This reporting date is locked and read-only.
            </span>
          </div>
        )}

        {reportStatus === "Approval Requested" && (
          <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-[11px] text-amber-800 flex items-start gap-2" data-testid="checklist-pending-banner">
            <Clock size={13} className="shrink-0 mt-0.5 text-amber-600" />
            <span>
              <b>Approval Requested</b> — Waiting for Manoj Mohan or Kiran Kulkarni to review
              {latestApproval?.reason ? ` (“${latestApproval.reason}”)` : ""}.
            </span>
          </div>
        )}

        {(reportStatus === "Deadline Missed" || reportStatus === "Rejected") && (
          <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-[11px] text-rose-800 space-y-2" data-testid="checklist-missed-lock-banner">
            <div className="flex items-start gap-2">
              <Lock size={13} className="shrink-0 mt-0.5 text-rose-600" />
              <span>
                {reportStatus === "Rejected" ? (
                  <>
                    <b>Request Rejected</b>
                    {latestApproval?.approver_name ? ` by ${latestApproval.approver_name}` : ""}
                    {latestApproval?.approver_comments ? `: “${latestApproval.approver_comments}”` : ""}. {selectedDate} remains locked.
                  </>
                ) : (
                  <>
                    <b>Deadline Missed</b> — 11:00 PM IST cut-off passed for {selectedDate}. Editing &amp; submission are locked.
                  </>
                )}
              </span>
            </div>
            {canRequestDateApproval && (
              <button
                type="button"
                onClick={() =>
                  setLateDlg({
                    task: null,
                    details: `Daily activity report for ${selectedDate}`,
                    reason: "",
                  })
                }
                data-testid="request-late-date-btn"
                className="w-full py-1.5 px-2.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold text-[11px] inline-flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
              >
                <Unlock size={12} /> {reportStatus === "Rejected" ? "Request Approval Again" : "Request Approval"}
              </button>
            )}
          </div>
        )}

        <div className="flex items-center justify-between text-[11px] text-slate-500">
          <span>
            Ready: <b className="text-slate-800">{validTasks.length}</b> valid ·{" "}
            <b className="text-emerald-700">{checkedCount}</b> checked
          </span>
          {validTasks.length > 0 && (
            <span className="font-semibold text-[#264494]">
              {Math.round((checkedCount / validTasks.length) * 100)}%
            </span>
          )}
        </div>

        <button
          type="button"
          disabled={!isDateEditable || validTasks.length === 0 || submitting || hasLockedMissed}
          onClick={handleSubmit}
          data-testid="checklist-submit-btn"
          className="fe-btn-primary w-full !py-2 !text-xs disabled:opacity-45 disabled:cursor-not-allowed"
          title={
            !isDateEditable
              ? `Locked (${reportStatus})`
              : validTasks.length === 0
              ? "Add at least one task with a timeframe to submit"
              : reportStatus === "Approved"
              ? "Submit approved late daily report (locks again)"
              : "Submit daily report (11:00 PM IST cut-off)"
          }
        >
          <Send size={13} />
          {submitting
            ? "Submitting Report…"
            : reportStatus === "Approved"
            ? "Submit Late Report"
            : "Submit Daily Report"}
        </button>

        <p className="italic text-[11px] leading-relaxed text-slate-500">
          Rule: ticking a task never marks a KPI achieved. Daily reports lock at 11:00 PM IST or upon submission.
        </p>
      </div>

      {/* Late Approval Request Modal */}
      {lateDlg && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-[1px] flex items-center justify-center p-4"
          data-testid="late-approval-modal"
          onClick={() => setLateDlg(null)}
        >
          <div
            className="bg-white rounded-2xl border border-slate-200 shadow-xl w-full max-w-md p-5 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div>
              <h4 className="font-bold text-sm text-[#262262]">Request Late Reporting Approval</h4>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Reporting Date: <b className="text-slate-800">{selectedDate}</b> (11:00 PM IST cut-off)
              </p>
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                Report / Activity Details
              </label>
              <input
                type="text"
                value={lateDlg.details}
                onChange={(e) => setLateDlg((prev) => ({ ...prev, details: e.target.value }))}
                placeholder="Daily tasks / activity summary..."
                className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white text-slate-900 outline-none focus:border-[#007AFF]"
                data-testid="late-details-input"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                Reason for Missing Deadline *
              </label>
              <textarea
                rows={3}
                value={lateDlg.reason}
                onChange={(e) => setLateDlg((prev) => ({ ...prev, reason: e.target.value }))}
                placeholder="Explain why you missed the 11:00 PM IST reporting deadline..."
                className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white text-slate-900 outline-none focus:border-[#007AFF] resize-y"
                data-testid="late-reason-input"
                autoFocus
              />
            </div>
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setLateDlg(null)}
                className="fe-btn-secondary text-xs px-3 py-1.5"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={!lateDlg.reason?.trim()}
                onClick={async () => {
                  const ok = await onRequestLateApproval?.(lateDlg.task, lateDlg.details, lateDlg.reason.trim());
                  if (ok !== false) setLateDlg(null);
                }}
                data-testid="late-submit-btn"
                className="fe-btn-primary text-xs px-3 py-1.5 disabled:opacity-45 disabled:cursor-not-allowed"
              >
                Submit Request
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
