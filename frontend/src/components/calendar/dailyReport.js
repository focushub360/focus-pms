import { keyOf, timeOf } from "./utils";

export const CORE_REPORT_STATUSES = ["Completed", "In Progress", "Pending", "On Hold"];

export function getTaskDueLabel(t) {
  if (!t) return "";
  if ((t.due_label || "").trim()) return t.due_label.trim();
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
  return (t.due_date || "").trim();
}

export function getTaskRemarks(t) {
  if (!t) return "";
  if (typeof t.remarks === "string" && t.remarks.trim()) return t.remarks.trim();
  const targetNote = (t.target_note || "").trim();
  const notes = (t.notes || "").trim();
  const outcome = (t.outcome || "").trim();
  let base = targetNote || notes;
  if (
    notes &&
    targetNote &&
    !targetNote.toLowerCase().includes(notes.toLowerCase()) &&
    !notes.toLowerCase().includes(targetNote.toLowerCase())
  ) {
    base = `${notes} | ${targetNote}`;
  }
  if (outcome && !base.toLowerCase().includes(outcome.toLowerCase())) {
    return base ? `${base} | Outcome: ${outcome}` : outcome;
  }
  return base;
}

export function buildDailyReportSummary(tasks = [], configuredStatuses = []) {
  const statusCounts = {};
  for (const t of tasks) {
    const st = (t?.status || "").trim() || "Unspecified";
    statusCounts[st] = (statusCounts[st] || 0) + 1;
  }
  const ordered = Array.isArray(configuredStatuses) ? [...configuredStatuses] : [];
  for (const st of Object.keys(statusCounts)) {
    if (!ordered.includes(st)) ordered.push(st);
  }
  const coreCounts = {};
  for (const st of CORE_REPORT_STATUSES) {
    coreCounts[st] = statusCounts[st] || 0;
  }
  const otherCounts = {};
  for (const [st, count] of Object.entries(statusCounts)) {
    if (!CORE_REPORT_STATUSES.includes(st) && count > 0) {
      otherCounts[st] = count;
    }
  }
  return {
    total: tasks.length,
    status_counts: statusCounts,
    core_counts: coreCounts,
    other_counts: otherCounts,
    configured_statuses: ordered,
  };
}

/**
 * Single client-side formatter mirroring backend `_format_daily_work_report`.
 * Copy & WhatsApp actions fetch fresh saved data from `/calendar/daily-tasks/report`.
 */
export function buildDailyWorkReport({
  date,
  employee = {},
  tasks = [],
  reportState = null,
  configuredStatuses = [],
}) {
  if (!tasks || tasks.length === 0) return "";
  const empName = (employee?.name || "").trim() || "Employee";
  const empDept = (employee?.department || "").trim();
  const summary = buildDailyReportSummary(tasks, configuredStatuses);

  const lines = [
    "DAILY WORK REPORT",
    `Date: ${date}`,
    `Employee: ${empName}`,
  ];
  if (empDept) lines.push(`Department: ${empDept}`);

  const rs = reportState?.status;
  if (rs && ["Draft", "Deadline Missed", "Approval Requested", "Rejected"].includes(rs)) {
    lines.push(`Report Status: ${rs} (Unsubmitted)`);
  } else if (rs) {
    lines.push(`Report Status: ${rs}`);
  }
  lines.push("");

  tasks.forEach((t, idx) => {
    const title = (t?.title || "").trim() || "Untitled Task";
    const status = (t?.status || "").trim() || "Unspecified";
    const remarks = getTaskRemarks(t) || "No remarks added";
    const due = getTaskDueLabel(t);
    lines.push(`${idx + 1}. ${title} – ${status}`);
    lines.push(`   Progress / Remarks: ${remarks}`);
    if (due) lines.push(`   Due: ${due}`);
    lines.push("");
  });

  lines.push("SUMMARY");
  lines.push(`Total tasks: ${summary.total}`);
  lines.push(
    `Completed: ${summary.core_counts["Completed"] || 0} | ` +
      `In Progress: ${summary.core_counts["In Progress"] || 0} | ` +
      `Pending: ${summary.core_counts["Pending"] || 0} | ` +
      `On Hold: ${summary.core_counts["On Hold"] || 0}`
  );
  const otherEntries = Object.entries(summary.other_counts);
  if (otherEntries.length > 0) {
    lines.push(`Other statuses: ${otherEntries.map(([k, v]) => `${k}: ${v}`).join(", ")}`);
  }
  lines.push("");
  lines.push("Generated from Focus Engineering TaskBoard PMS.");
  return lines.join("\n");
}

export function buildWhatsAppUrl(reportText) {
  if (!reportText) return "";
  return `https://wa.me/?text=${encodeURIComponent(reportText)}`;
}

export async function copyTextToClipboard(text) {
  if (!text) return { ok: false, error: "No report content to copy." };
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      return { ok: true };
    }
  } catch {
    // Fall through to execCommand fallback below.
  }

  try {
    if (typeof document !== "undefined") {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      ta.style.pointerEvents = "none";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const copied = document.execCommand("copy");
      document.body.removeChild(ta);
      if (copied) return { ok: true };
    }
  } catch {
    // Fall through to explicit blocked error.
  }
  return {
    ok: false,
    error: "Clipboard access is blocked. Please copy the report manually from the text box.",
  };
}

export function formatLastUpdatedIST(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function getTaskStatusBadgeClass(status) {
  const s = (status || "").trim().toLowerCase();
  if (s === "completed") return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (s === "in progress") return "bg-blue-50 text-blue-700 border-blue-200";
  if (s === "pending") return "bg-amber-50 text-amber-800 border-amber-200";
  if (s === "on hold") return "bg-orange-50 text-orange-800 border-orange-200";
  if (s === "cancelled") return "bg-slate-100 text-slate-500 border-slate-200";
  if (s === "planned") return "bg-indigo-50 text-indigo-700 border-indigo-200";
  return "bg-slate-50 text-slate-700 border-slate-200";
}
