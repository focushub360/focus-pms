import React, { useCallback, useEffect, useState, useMemo, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ChevronLeft,
  ChevronRight,
  Plus,
  Search,
  Calendar as CalIcon,
  Bell,
  Clock,
  Sparkles,
  ShieldAlert,
} from "lucide-react";
import { api, canApproveMissedCalendar, errMsg } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import MonthGrid from "@/components/calendar/MonthGrid";
import DayAgendaTimeline from "@/components/calendar/DayAgendaTimeline";
import ActionChecklist from "@/components/calendar/ActionChecklist";
import MissedApprovalsPanel from "@/components/calendar/MissedApprovalsPanel";
import { WeekView, DayView, AgendaView, YearView } from "@/components/calendar/Views";
import EventDialog from "@/components/calendar/EventDialog";
import { rangeFor, step, title, todayKey, keyOf } from "@/components/calendar/utils";

const GOOGLE_VIEWS = ["month", "week", "day", "agenda"];

export default function CalendarPage() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const urlDate = searchParams.get("date");
  const initialTab = searchParams.get("tab") === "approvals" ? "approvals" : "calendar";

  // Google Calendar View Mode
  const [pageTab, setPageTab] = useState(initialTab);
  const [view, setView] = useState("month");

  // Default anchor & selected date to URL param or current IST date
  const [anchor, setAnchor] = useState(() => urlDate || todayKey());

  const [selectedDate, setSelectedDate] = useState(() => urlDate || todayKey());

  // Search & Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [scope, setScope] = useState("mine");
  const [activityTypeFilter, setActivityTypeFilter] = useState("All");

  // Data states
  const [backendEvents, setBackendEvents] = useState([]);
  const [customTasks, setCustomTasks] = useState([]);
  const [submissionData, setSubmissionData] = useState({ latest: null, history: [], report_state: null });
  const [missedStatus, setMissedStatus] = useState({ missed_tasks: [], approvals: [], report_state: null });
  const [lateRequests, setLateRequests] = useState([]);
  const [submittingTasks, setSubmittingTasks] = useState(false);
  const [submitTaskError, setSubmitTaskError] = useState("");
  const [meta, setMeta] = useState(null);
  const [dlg, setDlg] = useState(null);
  const pendingMutationsRef = useRef({});

  useEffect(() => {
    if (searchParams.get("tab") === "approvals") setPageTab("approvals");
    if (searchParams.get("date")) {
      const d = searchParams.get("date");
      setAnchor(d);
      setSelectedDate(d);
    }
  }, [searchParams]);

  // Load calendar metadata once
  useEffect(() => {
    api
      .get("/calendar/meta")
      .then((r) => setMeta(r.data))
      .catch(() => {
        setMeta({
          types: ["Appointment", "Task", "Meeting", "Customer Meeting", "Sales Call", "Follow-up"],
          statuses: ["Planned", "Completed", "Cancelled"],
          people: [],
        });
      });
  }, []);

  // Fetch events only when view, anchor, or scope changes
  const loadEvents = useCallback(() => {
    const [start, end] = rangeFor(view, anchor);
    api
      .get("/calendar/events", { params: { start, end, scope } })
      .then((r) => {
        setBackendEvents(r.data || []);
      })
      .catch(() => {
        setBackendEvents([]);
      });
  }, [view, anchor, scope]);

  useEffect(() => {
    loadEvents();
  }, [loadEvents]);

  const loadSubmissions = useCallback(() => {
    api
      .get("/calendar/tasks/submissions", { params: { date: selectedDate } })
      .then((r) => setSubmissionData({
        latest: r.data?.latest || null,
        history: r.data?.history || [],
        report_state: r.data?.report_state || null,
      }))
      .catch(() => setSubmissionData({ latest: null, history: [], report_state: null }));
  }, [selectedDate]);

  const loadMissed = useCallback(() => {
    api
      .get("/calendar/missed-status", { params: { date: selectedDate } })
      .then((r) => setMissedStatus({
        missed_tasks: r.data?.missed_tasks || [],
        approvals: r.data?.approvals || [],
        report_state: r.data?.report_state || null,
      }))
      .catch(() => setMissedStatus({ missed_tasks: [], approvals: [], report_state: null }));
    api
      .get("/calendar/missed-approvals")
      .then((r) => setLateRequests(r.data || []))
      .catch(() => setLateRequests([]));
  }, [selectedDate]);

  const reportState = missedStatus.report_state || submissionData.report_state || {
    activity_date: selectedDate,
    status: "Draft",
    editable: true,
    can_submit: true,
    can_request_approval: false,
  };

  useEffect(() => {
    setSubmitTaskError("");
    loadSubmissions();
    loadMissed();
  }, [loadSubmissions, loadMissed]);

  // Combine backend events + locally added tasks (memoized, no preloaded sample events)
  const allEvents = useMemo(() => {
    const map = new Map();

    // 1. Backend events (includes recurring Daily Sales Meet + saved employee activities)
    (backendEvents || []).forEach((e) => map.set(e.id, { ...e }));

    // 2. Optimistic custom tasks created locally
    customTasks.forEach((e) => map.set(e.id, { ...e }));

    return Array.from(map.values());
  }, [backendEvents, customTasks]);

  // Fast filtered events
  const filteredEvents = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const type = activityTypeFilter;

    if (!q && type === "All") return allEvents;

    return allEvents.filter((e) => {
      if (type !== "All" && e.activity_type !== type) return false;
      if (q) {
        const titleMatch = (e.title || "").toLowerCase().includes(q);
        const typeMatch = (e.activity_type || "").toLowerCase().includes(q);
        const notesMatch = (e.notes || "").toLowerCase().includes(q);
        const locMatch = (e.location || "").toLowerCase().includes(q);
        return titleMatch || typeMatch || notesMatch || locMatch;
      }
      return true;
    });
  }, [allEvents, activityTypeFilter, searchQuery]);

  // High-performance O(1) day lookup mapping in IST timezone
  const eventsByDay = useMemo(() => {
    const map = {};
    for (const e of filteredEvents) {
      const s = e.start_at ? keyOf(e.start_at) : "";
      if (!s) continue;
      const en = e.end_at ? keyOf(e.end_at) : s;
      if (!map[s]) map[s] = [];
      map[s].push(e);
      if (en !== s) {
        if (!map[en]) map[en] = [];
        map[en].push(e);
      }
    }
    return map;
  }, [filteredEvents]);

  // Tasks for Action Checklist (right panel) — strictly scoped to selectedDate
  const checklistTasks = useMemo(() => {
    return filteredEvents
      .filter((e) => {
        const isTask = e.activity_type === "Task" || (e.metric_target !== null && e.metric_target !== undefined);
        const eDate = e.calendar_date || keyOf(e.start_at);
        return isTask && eDate === selectedDate;
      })
      .sort((a, b) => {
        if (a.status === "Completed" && b.status !== "Completed") return 1;
        if (a.status !== "Completed" && b.status === "Completed") return -1;
        return (a.start_at || "").localeCompare(b.start_at || "");
      });
  }, [filteredEvents, selectedDate]);

  // Persisted checkbox toggle (respects 11 PM IST lock & flushes in-flight additions)
  const handleToggleComplete = useCallback(async (taskId, nextStatus) => {
    if (reportState?.editable === false) {
      toast.error(`Cannot modify tasks for ${selectedDate} (${reportState.status}).`);
      return;
    }
    const updater = (prev) =>
      prev.map((item) => (item.id === taskId ? { ...item, status: nextStatus } : item));

    setBackendEvents(updater);
    setCustomTasks(updater);

    const sid = String(taskId);
    if (sid.startsWith("task-")) {
      pendingMutationsRef.current[sid] = {
        ...(pendingMutationsRef.current[sid] || {}),
        status: nextStatus,
      };
      toast.success(nextStatus === "Completed" ? "Marked completed" : "Marked open");
      return;
    }
    if (/^(proto-|rel-)/.test(sid)) return;

    try {
      const r = await api.patch(`/calendar/events/${taskId}/task-progress`, { status: nextStatus });
      if (r.data?.id) {
        setBackendEvents((prev) => prev.map((it) => (it.id === taskId ? r.data : it)));
      }
      toast.success(nextStatus === "Completed" ? "Marked completed" : "Marked open");
    } catch (e) {
      toast.error(errMsg(e));
      loadEvents();
      loadMissed();
    }
  }, [reportState, selectedDate, loadEvents, loadMissed]);

  // Persisted metric update
  const handleUpdateMetric = useCallback(async (taskId, currentVal, targetVal) => {
    if (reportState?.editable === false) {
      toast.error(`Cannot update metrics for ${selectedDate} (${reportState.status}).`);
      return;
    }
    const isNowCompleted = targetVal ? currentVal >= targetVal : false;
    const updater = (prev) =>
      prev.map((item) =>
        item.id === taskId
          ? {
              ...item,
              metric_current: currentVal,
              status: isNowCompleted ? "Completed" : item.status,
            }
          : item
      );

    setBackendEvents(updater);
    setCustomTasks(updater);

    const sid = String(taskId);
    const body = {
      metric_current: currentVal,
      ...(isNowCompleted ? { status: "Completed" } : {}),
    };
    if (sid.startsWith("task-")) {
      pendingMutationsRef.current[sid] = {
        ...(pendingMutationsRef.current[sid] || {}),
        ...body,
      };
      return;
    }
    if (/^(proto-|rel-)/.test(sid)) return;

    try {
      const r = await api.patch(`/calendar/events/${taskId}/task-progress`, body);
      if (r.data?.id) {
        setBackendEvents((prev) => prev.map((it) => (it.id === taskId ? r.data : it)));
      }
    } catch (e) {
      toast.error(errMsg(e));
      loadEvents();
      loadMissed();
    }
  }, [reportState, selectedDate, loadEvents, loadMissed]);

  // Persist new checklist task to backend and flush any queued checkbox/metric toggles
  const handleAddChecklistTask = useCallback(async (taskData) => {
    const dueDate = taskData.due_date || selectedDate;
    const dueTime = taskData.due_time || "";
    const endDate = dueDate >= selectedDate ? dueDate : selectedDate;
    const tempId = `task-${Date.now()}`;
    const newTask = {
      id: tempId,
      title: taskData.title,
      activity_type: "Task",
      priority: taskData.priority || "High",
      calendar_date: selectedDate,
      due_date: dueDate,
      due_time: dueTime,
      timeframe: taskData.timeframe || (dueTime ? `${dueDate} ${dueTime}` : ""),
      metric_target: taskData.metric_target,
      metric_current: taskData.metric_current,
      target_note: taskData.target_note || null,
      notes: taskData.notes || taskData.target_note || "",
      start_at: `${selectedDate}T${dueTime || "17:00"}:00+05:30`,
      end_at: `${endDate}T${dueTime || "17:00"}:00+05:30`,
      all_day: false,
      status: "Planned",
      visibility: "PRIVATE",
    };

    setCustomTasks((prev) => [newTask, ...prev]);
    try {
      const r = await api.post("/calendar/events", newTask);
      if (r.data?.id) {
        let saved = r.data;
        const pending = pendingMutationsRef.current[tempId];
        delete pendingMutationsRef.current[tempId];
        if (pending && (pending.status || pending.metric_current !== undefined)) {
          try {
            const pRes = await api.patch(`/calendar/events/${saved.id}/task-progress`, pending);
            if (pRes.data?.id) saved = pRes.data;
          } catch {}
        }
        setCustomTasks((prev) => prev.filter((x) => x.id !== tempId));
        setBackendEvents((prev) => [saved, ...prev]);
        loadMissed();
      }
    } catch (e) {
      delete pendingMutationsRef.current[tempId];
      setCustomTasks((prev) => prev.filter((x) => x.id !== tempId));
      toast.error(errMsg(e));
      loadMissed();
    }
  }, [selectedDate, loadMissed]);

  const handleSubmitTaskProgress = useCallback(async (tasksPayload) => {
    setSubmittingTasks(true);
    setSubmitTaskError("");
    try {
      const r = await api.post("/calendar/tasks/submit", {
        date: selectedDate,
        tasks: tasksPayload,
      });
      setSubmissionData({
        latest: r.data.latest,
        history: r.data.history || [],
        report_state: r.data.report_state || null,
      });
      toast.success(
        `${r.data.report_state?.status || "Submitted"}: ${r.data.latest.completed_tasks}/${r.data.latest.total_tasks} tasks (${r.data.latest.completion_pct}%)`
      );
      loadEvents();
      loadMissed();
    } catch (e) {
      const msg = errMsg(e);
      setSubmitTaskError(msg);
      toast.error(msg);
      loadMissed();
    } finally {
      setSubmittingTasks(false);
    }
  }, [selectedDate, loadEvents, loadMissed]);

  const handleRequestLateApproval = useCallback(async (task, details, reason) => {
    const cleanDetails = (details || task?.title || `Daily activity report for ${selectedDate}`).trim();
    const cleanReason = (reason || "").trim();
    if (cleanReason.length < 3) {
      toast.error("Please provide a reason of at least 3 characters.");
      return false;
    }
    try {
      await api.post("/calendar/missed-approvals", {
        task_id: task?.id || null,
        activity_date: selectedDate,
        activity_details: cleanDetails,
        timeframe: task?.timeframe || `${selectedDate} 23:00`,
        reason: cleanReason,
      });
      toast.success("Late approval request sent to Manoj Mohan & Kiran Kulkarni");
      loadSubmissions();
      loadMissed();
      return true;
    } catch (e) {
      toast.error(errMsg(e));
      return false;
    }
  }, [selectedDate, loadSubmissions, loadMissed]);

  // Fast date selection
  const handleSelectDate = useCallback((dateKey) => {
    setSelectedDate(dateKey);
  }, []);

  // Stepping
  const handleStep = useCallback((direction) => {
    const nextAnchor = step(view, anchor, direction);
    setAnchor(nextAnchor);
    if (view === "month") {
      const dayNumStr = selectedDate.slice(8);
      setSelectedDate(`${nextAnchor.slice(0, 7)}-${dayNumStr}`);
    } else {
      setSelectedDate(nextAnchor);
    }
  }, [view, anchor, selectedDate]);

  const handleToday = useCallback(() => {
    const t = todayKey();
    setAnchor(t);
    setSelectedDate(t);
  }, []);

  const sharedViewProps = {
    anchor,
    events: filteredEvents,
    onOpen: (e) => setDlg({ event: e }),
    onNew: (day, hour) => setDlg({ day: day || selectedDate, hour: hour || 10 }),
  };

  return (
    <div className="space-y-5" data-testid="calendar-page">
      {/* ────────────────── STANDARDIZED PAGE HEADER ────────────────── */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl lg:text-3xl font-extrabold tracking-tight bg-gradient-to-r from-[#262262] via-[#264494] to-[#4F46E5] bg-clip-text text-transparent">
            Calendar &amp; Activities
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-1 font-medium">
            Meetings, appointments, customer calls, follow-ups, and action checklists.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap self-start sm:self-auto">
          {(canApproveMissedCalendar(user) || lateRequests.length > 0) && (
            <div className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 shadow-xs">
              <button
                type="button"
                onClick={() => setPageTab("calendar")}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                  pageTab === "calendar"
                    ? "bg-[#262262] text-white shadow-xs"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
                data-testid="cal-tab-calendar"
              >
                Calendar
              </button>
              <button
                type="button"
                onClick={() => {
                  setPageTab("approvals");
                  loadMissed();
                }}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer inline-flex items-center gap-1.5 ${
                  pageTab === "approvals"
                    ? "bg-[#262262] text-white shadow-xs"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
                data-testid="cal-tab-approvals"
              >
                <ShieldAlert size={13} />
                <span>Late Approvals</span>
                {lateRequests.filter((r) => r.status === "PENDING").length > 0 && (
                  <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-500 text-white">
                    {lateRequests.filter((r) => r.status === "PENDING").length}
                  </span>
                )}
              </button>
            </div>
          )}
          <button
            onClick={() => setDlg({ day: selectedDate, hour: 10 })}
            className="fe-btn-primary shrink-0"
            data-testid="cal-new"
          >
            <Plus size={16} />
            <span>New activity</span>
          </button>
        </div>
      </div>

      {pageTab === "approvals" ? (
        <MissedApprovalsPanel requests={lateRequests} onReload={loadMissed} />
      ) : (
        <>

      {/* ────────────────── STANDARDIZED TOP CONTROLS & NAVIGATION BAR ────────────────── */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 bg-white p-3.5 sm:p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        {/* Left: Search input */}
        <div className="w-full lg:w-80 relative">
          <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            placeholder="Search activities, people, leads..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-7 py-1.5 rounded-xl text-xs sm:text-sm border border-slate-200 bg-slate-50/70 focus:bg-white focus:border-[#007AFF] outline-none transition-all"
            data-testid="cal-search-input"
          />
          {searchQuery && (
            <button
              onClick={() => setSearchQuery("")}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-slate-400 hover:text-slate-600"
            >
              ×
            </button>
          )}
        </div>

        {/* Right: Scope, Category, Google Calendar View, Stepper */}
        <div className="flex flex-wrap items-center gap-2.5 justify-between lg:justify-end">
          {/* Scope Dropdown */}
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value)}
            className="fe-input py-1.5 text-xs sm:text-sm w-auto"
            data-testid="cal-scope-select"
          >
            <option value="mine">Individual Employee</option>
            <option value="team">Department / Team</option>
          </select>

          {/* Activity Category Filter */}
          <select
            value={activityTypeFilter}
            onChange={(e) => setActivityTypeFilter(e.target.value)}
            className="fe-input py-1.5 text-xs sm:text-sm w-auto"
            data-testid="cal-type-select"
          >
            <option value="All">All Types</option>
            <option value="Appointment">Appointments</option>
            <option value="Task">Tasks</option>
            <option value="Follow-up">Follow-ups</option>
            <option value="Customer Meeting">Customer Meets</option>
            <option value="Sales Call">Sales Calls</option>
            <option value="Meeting">Meetings</option>
          </select>

          {/* Google Calendar View Switcher (iOS Segmented Control) */}
          <div
            className="p-1 bg-slate-200/60 backdrop-blur-md rounded-2xl inline-flex gap-1 border border-slate-200/80 shadow-inner"
            data-testid="cal-views"
          >
            {GOOGLE_VIEWS.map((v) => (
              <button
                key={v}
                onClick={() => setView(v)}
                className={`px-3 py-1 text-xs font-semibold rounded-xl capitalize transition-all duration-200 shrink-0 whitespace-nowrap active:scale-95 ${
                  view === v
                    ? "bg-white text-[#262262] shadow-sm font-bold"
                    : "text-slate-600 hover:text-slate-900 hover:bg-white/40"
                }`}
                data-testid={`cal-view-${v}`}
              >
                {v}
              </button>
            ))}
          </div>

          {/* Stepper Navigation: Today, <, >, Month/Year Title */}
          <div className="flex items-center gap-1.5">
            <button
              onClick={handleToday}
              className="fe-btn-secondary text-xs px-3 py-1.5"
              data-testid="cal-today-btn"
            >
              Today
            </button>
            <div className="flex items-center border border-slate-200 rounded-xl overflow-hidden bg-white shadow-2xs">
              <button
                onClick={() => handleStep(-1)}
                className="p-1.5 hover:bg-slate-50 text-slate-600"
                title="Previous"
                data-testid="cal-prev"
              >
                <ChevronLeft size={16} />
              </button>
              <button
                onClick={() => handleStep(1)}
                className="p-1.5 border-l border-slate-200 hover:bg-slate-50 text-slate-600"
                title="Next"
                data-testid="cal-next"
              >
                <ChevronRight size={16} />
              </button>
            </div>
            <span className="text-xs sm:text-sm font-bold text-[#262262] ml-1 whitespace-nowrap">
              {title(view, anchor)}
            </span>
          </div>
        </div>
      </div>

      {/* ────────────────── MAIN 2-COLUMN LAYOUT ────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* ── LEFT COLUMN (~74% width: Month Grid + Day Agenda Timeline) ── */}
        <div className="lg:col-span-8 xl:col-span-9 space-y-5">
          {view === "month" && (
            <>
              {/* 1. Month Calendar Grid (Top) */}
              <MonthGrid
                anchor={anchor}
                selectedDate={selectedDate}
                onSelectDate={handleSelectDate}
                eventsByDay={eventsByDay}
                onOpenEvent={(e) => setDlg({ event: e })}
                onNewEvent={(day, hour) => setDlg({ day, hour })}
              />

              {/* 2. Selected Day Agenda Timeline (Bottom) */}
              <DayAgendaTimeline
                selectedDate={selectedDate}
                events={filteredEvents}
                onOpenEvent={(e) => setDlg({ event: e })}
                onNewEvent={(day, hour) => setDlg({ day, hour })}
              />
            </>
          )}

          {view === "week" && <WeekView {...sharedViewProps} />}
          {view === "day" && <DayView {...sharedViewProps} />}
          {view === "agenda" && <AgendaView {...sharedViewProps} />}
          {view === "year" && (
            <YearView
              {...sharedViewProps}
              onPick={(k) => {
                setAnchor(k);
                setSelectedDate(k);
                setView("day");
              }}
            />
          )}
        </div>

        {/* ── RIGHT COLUMN (~26% width: Tasks & Action Checklist) ── */}
        <div className="lg:col-span-4 xl:col-span-3">
          <div className="sticky top-20">
            <ActionChecklist
              tasks={checklistTasks}
              selectedDate={selectedDate}
              submissionData={submissionData}
              reportState={reportState}
              missedTasks={missedStatus.missed_tasks}
              lateApprovals={missedStatus.approvals}
              submitting={submittingTasks}
              submitError={submitTaskError}
              onToggleComplete={handleToggleComplete}
              onUpdateMetric={handleUpdateMetric}
              onAddTask={handleAddChecklistTask}
              onSubmitProgress={handleSubmitTaskProgress}
              onRequestLateApproval={handleRequestLateApproval}
            />
          </div>
        </div>
      </div>
        </>
      )}

      {/* Activity Create / Edit Dialog */}
      {dlg && (
        <EventDialog
          {...dlg}
          meta={meta || { types: [], statuses: [], people: [] }}
          onClose={() => setDlg(null)}
          onSaved={() => {
            setDlg(null);
            loadEvents();
            loadMissed();
          }}
        />
      )}
    </div>
  );
}
