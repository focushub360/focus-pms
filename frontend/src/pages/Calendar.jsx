import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { X, CheckSquare, Clock } from "lucide-react";
import { api, canApproveMissedCalendar, errMsg } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import CalendarToolbar from "@/components/calendar/CalendarToolbar";
import CalendarSidebar from "@/components/calendar/CalendarSidebar";
import MonthGrid from "@/components/calendar/MonthGrid";
import DayAgendaTimeline from "@/components/calendar/DayAgendaTimeline";
import ActionChecklist from "@/components/calendar/ActionChecklist";
import { copyTextToClipboard } from "@/components/calendar/dailyReport";
import MissedApprovalsPanel from "@/components/calendar/MissedApprovalsPanel";
import { WeekView, DayView, AgendaView, YearView } from "@/components/calendar/Views";
import EventDialog from "@/components/calendar/EventDialog";
import {
  buildMemberColorMap,
  keyOf,
  monthEnd,
  monthStart,
  rangeFor,
  step,
  todayKey,
} from "@/components/calendar/utils";

export default function CalendarPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const urlDate = searchParams.get("date");
  const initialTab = searchParams.get("tab") === "approvals" ? "approvals" : "calendar";

  const isSuperAdmin = Boolean(user?.is_super_admin);

  // Page tab & Google Calendar-style view state
  const [pageTab, setPageTab] = useState(initialTab);
  const [view, setView] = useState("month");
  const [anchor, setAnchor] = useState(() => urlDate || todayKey());
  const [selectedDate, setSelectedDate] = useState(() => urlDate || todayKey());

  // Layout panels
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [rightPanelOpen, setRightPanelOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1280 : true
  );
  const [rightPanelTab, setRightPanelTab] = useState("checklist"); // "checklist" | "schedule"

  // Search & Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [scope, setScope] = useState(() => (user?.is_super_admin ? "all" : "mine"));
  const scopeInitializedRef = useRef(Boolean(user));
  const [selectedMemberIds, setSelectedMemberIds] = useState(null); // null = all members
  const [departmentFilter, setDepartmentFilter] = useState("All");
  const [activityTypeFilter, setActivityTypeFilter] = useState("All");
  const [statusFilter, setStatusFilter] = useState("All");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [colorMode, setColorMode] = useState(() => (user?.is_super_admin ? "member" : "type"));

  // Data states
  const [backendEvents, setBackendEvents] = useState([]);
  const [customTasks, setCustomTasks] = useState([]);
  const [submissionData, setSubmissionData] = useState({ latest: null, history: [], report_state: null });
  const [missedStatus, setMissedStatus] = useState({ missed_tasks: [], approvals: [], report_state: null });
  const [lateRequests, setLateRequests] = useState([]);
  const [submittingTasks, setSubmittingTasks] = useState(false);
  const [submitTaskError, setSubmitTaskError] = useState("");
  const [exporting, setExporting] = useState(false);
  const [meta, setMeta] = useState(null);
  const [dlg, setDlg] = useState(null);
  const pendingMutationsRef = useRef({});

  // Daily Task Report: role-scoped employee selector & persisted daily task list
  const [dailyEmpMeta, setDailyEmpMeta] = useState({
    can_select: false,
    role_scope: "OWN",
    default_employee_id: null,
    employees: [],
  });
  const [selectedEmployeeId, setSelectedEmployeeId] = useState(() => user?.id || null);
  const [dailyTasksData, setDailyTasksData] = useState({
    tasks: [],
    summary: null,
    report_state: null,
    employee: null,
    configured_statuses: ["Planned", "In Progress", "Pending", "On Hold", "Completed", "Cancelled"],
    latest_submission: null,
    submission_history: [],
  });
  const [loadingDailyTasks, setLoadingDailyTasks] = useState(false);
  const [dailyTaskError, setDailyTaskError] = useState("");
  const dailyReqSeqRef = useRef(0);

  // Ensure Super Admin defaults to All Team scope once user profile hydrates
  useEffect(() => {
    if (user && !scopeInitializedRef.current) {
      scopeInitializedRef.current = true;
      if (user.is_super_admin) {
        setScope("all");
        setColorMode("member");
      }
    }
  }, [user]);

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
          types: ["Meeting", "Customer Meeting", "Sales Call", "Follow-up", "Task", "Appointment", "Project Deadline", "Reminder"],
          statuses: ["Planned", "In Progress", "Pending", "On Hold", "Completed", "Cancelled"],
          people: [],
          departments: [],
          teams: [],
        });
      });
  }, []);

  // Load role-scoped employee list for Daily Task Report selector
  useEffect(() => {
    if (!user?.id) return;
    api
      .get("/calendar/daily-tasks/employees")
      .then((r) => {
        const d = r.data || {};
        const employees = Array.isArray(d.employees) ? d.employees : [];
        const canSelect = Boolean(d.can_select);
        const defId = d.default_employee_id || user.id;
        setDailyEmpMeta({
          can_select: canSelect,
          role_scope: d.role_scope || "OWN",
          default_employee_id: defId,
          employees,
        });
        setSelectedEmployeeId((prev) => {
          if (!canSelect) return user.id;
          if (prev && employees.some((e) => e.id === prev)) return prev;
          return defId;
        });
      })
      .catch(() => {
        setDailyEmpMeta({
          can_select: false,
          role_scope: "OWN",
          default_employee_id: user.id,
          employees: [],
        });
        setSelectedEmployeeId(user.id);
      });
  }, [user?.id]);

  const effectiveEmployeeId = useMemo(() => {
    if (!dailyEmpMeta.can_select) return user?.id || null;
    return selectedEmployeeId || dailyEmpMeta.default_employee_id || user?.id || null;
  }, [dailyEmpMeta.can_select, dailyEmpMeta.default_employee_id, selectedEmployeeId, user?.id]);

  const isViewingOwn = !effectiveEmployeeId || !user?.id || effectiveEmployeeId === user.id;

  const selectedEmployeeObj = useMemo(() => {
    if (dailyTasksData.employee && dailyTasksData.employee.id === effectiveEmployeeId) {
      return dailyTasksData.employee;
    }
    const found = dailyEmpMeta.employees.find((e) => e.id === effectiveEmployeeId);
    if (found) return found;
    if (isViewingOwn && user) {
      return {
        id: user.id,
        name: user.name,
        department: user.department || "",
        designation: user.designation || "",
      };
    }
    return null;
  }, [dailyTasksData.employee, dailyEmpMeta.employees, effectiveEmployeeId, isViewingOwn, user]);

  const people = useMemo(() => meta?.people || [], [meta]);
  const departments = useMemo(() => meta?.departments || [], [meta]);
  const fullView = Boolean(meta?.full_view || isSuperAdmin);
  const memberColorMap = useMemo(() => buildMemberColorMap(people), [people]);

  const effectiveQueryRange = useMemo(() => {
    const [viewStart, viewEnd] = rangeFor(view, anchor);
    if (view === "agenda" && dateFrom && dateTo && dateTo >= dateFrom) {
      return [dateFrom, dateTo];
    }
    return [viewStart, viewEnd];
  }, [view, anchor, dateFrom, dateTo]);

  const exportRange = useMemo(() => {
    if (dateFrom && dateTo && dateTo >= dateFrom) {
      return [dateFrom, dateTo];
    }
    if (view === "month") {
      return [monthStart(anchor), monthEnd(anchor)];
    }
    return rangeFor(view, anchor);
  }, [view, anchor, dateFrom, dateTo]);

  const buildFilterParams = useCallback(() => {
    const params = { scope };
    if ((scope === "all" || (fullView && scope === "team")) && selectedMemberIds !== null) {
      params.user_ids = selectedMemberIds.length === 0 ? "__NONE__" : selectedMemberIds.join(",");
    }
    if (departmentFilter && departmentFilter !== "All") {
      params.department = departmentFilter;
    }
    if (activityTypeFilter && activityTypeFilter !== "All") {
      params.activity_type = activityTypeFilter;
    }
    if (statusFilter && statusFilter !== "All") {
      params.status = statusFilter;
    }
    if (searchQuery.trim()) {
      params.q = searchQuery.trim();
    }
    return params;
  }, [scope, fullView, selectedMemberIds, departmentFilter, activityTypeFilter, statusFilter, searchQuery]);

  // Fetch events when view, anchor, scope, or backend filters change
  const loadEvents = useCallback(() => {
    const [start, end] = effectiveQueryRange;
    const params = {
      start,
      end,
      ...buildFilterParams(),
    };
    api
      .get("/calendar/events", { params })
      .then((r) => {
        setBackendEvents(r.data || []);
      })
      .catch(() => {
        setBackendEvents([]);
      });
  }, [effectiveQueryRange, buildFilterParams]);

  useEffect(() => {
    loadEvents();
  }, [loadEvents]);

  const loadSubmissions = useCallback(() => {
    api
      .get("/calendar/tasks/submissions", { params: { date: selectedDate } })
      .then((r) =>
        setSubmissionData({
          latest: r.data?.latest || null,
          history: r.data?.history || [],
          report_state: r.data?.report_state || null,
        })
      )
      .catch(() => setSubmissionData({ latest: null, history: [], report_state: null }));
  }, [selectedDate]);

  const loadMissed = useCallback(() => {
    api
      .get("/calendar/missed-status", { params: { date: selectedDate } })
      .then((r) =>
        setMissedStatus({
          missed_tasks: r.data?.missed_tasks || [],
          approvals: r.data?.approvals || [],
          report_state: r.data?.report_state || null,
        })
      )
      .catch(() => setMissedStatus({ missed_tasks: [], approvals: [], report_state: null }));
    api
      .get("/calendar/missed-approvals")
      .then((r) => setLateRequests(r.data || []))
      .catch(() => setLateRequests([]));
  }, [selectedDate]);

  const loadDailyTasks = useCallback(() => {
    if (!selectedDate || !user?.id) return;
    const seq = ++dailyReqSeqRef.current;
    setLoadingDailyTasks(true);
    setDailyTaskError("");
    const params = { date: selectedDate };
    if (effectiveEmployeeId) {
      params.employee_id = effectiveEmployeeId;
    }
    api
      .get("/calendar/daily-tasks", { params })
      .then((r) => {
        if (seq !== dailyReqSeqRef.current) return;
        const d = r.data || {};
        setDailyTasksData({
          tasks: Array.isArray(d.tasks) ? d.tasks : [],
          summary: d.summary || null,
          report_state: d.report_state || null,
          employee: d.employee || null,
          configured_statuses:
            d.configured_statuses || meta?.statuses || ["Planned", "In Progress", "Pending", "On Hold", "Completed", "Cancelled"],
          latest_submission: d.latest_submission || null,
          submission_history: d.submission_history || [],
        });
      })
      .catch((e) => {
        if (seq !== dailyReqSeqRef.current) return;
        setDailyTasksData((prev) => ({
          ...prev,
          tasks: [],
          summary: null,
          report_state: null,
          latest_submission: null,
          submission_history: [],
        }));
        setDailyTaskError(errMsg(e));
      })
      .finally(() => {
        if (seq === dailyReqSeqRef.current) {
          setLoadingDailyTasks(false);
        }
      });
  }, [selectedDate, effectiveEmployeeId, meta?.statuses]);

  useEffect(() => {
    loadDailyTasks();
  }, [loadDailyTasks]);

  const effectiveSubmissionData = useMemo(() => {
    if (isViewingOwn) return submissionData;
    return {
      latest: dailyTasksData.latest_submission || null,
      history: dailyTasksData.submission_history || [],
      report_state: dailyTasksData.report_state || null,
    };
  }, [isViewingOwn, submissionData, dailyTasksData]);

  const reportState =
    (isViewingOwn
      ? missedStatus.report_state || submissionData.report_state || dailyTasksData.report_state
      : dailyTasksData.report_state) || {
      activity_date: selectedDate,
      status: "Draft",
      editable: isViewingOwn,
      can_submit: isViewingOwn,
      can_request_approval: false,
    };

  useEffect(() => {
    setSubmitTaskError("");
    loadSubmissions();
    loadMissed();
  }, [loadSubmissions, loadMissed]);

  // Combine backend events + locally added optimistic tasks
  const allEvents = useMemo(() => {
    const map = new Map();
    (backendEvents || []).forEach((e) => map.set(e.id, { ...e }));
    customTasks.forEach((e) => map.set(e.id, { ...e }));
    return Array.from(map.values());
  }, [backendEvents, customTasks]);

  // Client-side instant filtering layered cleanly over backend query
  const filteredEvents = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const memberSet =
      (scope === "all" || (fullView && scope === "team")) && selectedMemberIds !== null
        ? new Set(selectedMemberIds)
        : null;

    return allEvents.filter((e) => {
      if (memberSet !== null && !e.system) {
        const matchOwner = memberSet.has(e.assigned_to);
        const matchAttendee = (e.attendee_ids || []).some((id) => memberSet.has(id));
        if (!matchOwner && !matchAttendee) return false;
      }
      if (memberSet !== null && memberSet.size === 0 && e.system) {
        return false;
      }
      if (departmentFilter !== "All" && !e.system) {
        if ((e.assigned_to_department || "") !== departmentFilter) return false;
      }
      if (activityTypeFilter !== "All" && e.activity_type !== activityTypeFilter) {
        return false;
      }
      if (statusFilter !== "All" && !e.busy && e.status !== statusFilter) {
        return false;
      }
      if (dateFrom && dateTo && dateTo >= dateFrom) {
        const eStart = e.start_at ? keyOf(e.start_at) : e.calendar_date || "";
        const eEnd = e.end_at ? keyOf(e.end_at) : eStart;
        if (eEnd < dateFrom || eStart > dateTo) return false;
      }
      if (q) {
        if (e.busy) return false;
        const hay = [
          e.title,
          e.activity_type,
          e.notes,
          e.outcome,
          e.location,
          e.assigned_to_name,
          e.assigned_to_department,
          e.status,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [
    allEvents,
    scope,
    fullView,
    selectedMemberIds,
    departmentFilter,
    activityTypeFilter,
    statusFilter,
    dateFrom,
    dateTo,
    searchQuery,
  ]);

  // O(1) day lookup mapping in IST timezone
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

  // Tasks for Action Checklist: sourced from backend `/calendar/daily-tasks` for strict role-scoped accuracy.
  // Optimistic local additions (temp `task-*` ids) are overlaid only when viewing own calendar.
  const checklistTasks = useMemo(() => {
    const persisted = Array.isArray(dailyTasksData.tasks) ? dailyTasksData.tasks : [];
    if (!isViewingOwn) return persisted;
    const optimistic = customTasks.filter((e) => {
      if (e.system || e.busy) return false;
      const eDate = e.calendar_date || (e.start_at ? keyOf(e.start_at) : "");
      const isTask = e.activity_type === "Task" || (e.metric_target !== null && e.metric_target !== undefined);
      return isTask && eDate === selectedDate && (!e.assigned_to || e.assigned_to === user?.id);
    });
    if (optimistic.length === 0) return persisted;
    const map = new Map();
    persisted.forEach((t) => map.set(t.id, t));
    optimistic.forEach((t) => map.set(t.id, t));
    return Array.from(map.values()).sort((a, b) => {
      if (a.status === "Completed" && b.status !== "Completed") return 1;
      if (a.status !== "Completed" && b.status === "Completed") return -1;
      return (a.start_at || "").localeCompare(b.start_at || "");
    });
  }, [dailyTasksData.tasks, isViewingOwn, customTasks, selectedDate, user?.id]);

  // Status change (supports all PMS-configured statuses on own editable tasks)
  const handleStatusChange = useCallback(
    async (taskId, nextStatus) => {
      if (!isViewingOwn) return;
      if (reportState?.editable === false) {
        toast.error(`Cannot modify tasks for ${selectedDate} (${reportState.status}).`);
        return;
      }
      const updater = (prev) => prev.map((item) => (item.id === taskId ? { ...item, status: nextStatus } : item));
      setBackendEvents(updater);
      setCustomTasks(updater);
      setDailyTasksData((prev) => ({
        ...prev,
        tasks: (prev.tasks || []).map((item) => (item.id === taskId ? { ...item, status: nextStatus } : item)),
      }));

      const sid = String(taskId);
      if (sid.startsWith("task-")) {
        pendingMutationsRef.current[sid] = { ...(pendingMutationsRef.current[sid] || {}), status: nextStatus };
        toast.success(`Status updated to ${nextStatus}`);
        return;
      }
      if (/^(proto-|rel-)/.test(sid)) return;

      try {
        const r = await api.patch(`/calendar/events/${taskId}/task-progress`, { status: nextStatus });
        if (r.data?.id) {
          setBackendEvents((prev) => prev.map((it) => (it.id === taskId ? r.data : it)));
        }
        loadDailyTasks();
        toast.success(`Status updated to ${nextStatus}`);
      } catch (e) {
        toast.error(errMsg(e));
        loadEvents();
        loadMissed();
        loadDailyTasks();
      }
    },
    [isViewingOwn, reportState, selectedDate, loadEvents, loadMissed, loadDailyTasks]
  );

  // Checkbox toggle (11 PM IST lock preserved)
  const handleToggleComplete = useCallback(
    async (taskId, nextStatus) => {
      if (!isViewingOwn) return;
      if (reportState?.editable === false) {
        toast.error(`Cannot modify tasks for ${selectedDate} (${reportState.status}).`);
        return;
      }
      const updater = (prev) => prev.map((item) => (item.id === taskId ? { ...item, status: nextStatus } : item));
      setBackendEvents(updater);
      setCustomTasks(updater);
      setDailyTasksData((prev) => ({
        ...prev,
        tasks: (prev.tasks || []).map((item) => (item.id === taskId ? { ...item, status: nextStatus } : item)),
      }));

      const sid = String(taskId);
      if (sid.startsWith("task-")) {
        pendingMutationsRef.current[sid] = { ...(pendingMutationsRef.current[sid] || {}), status: nextStatus };
        toast.success(nextStatus === "Completed" ? "Marked completed" : "Marked open");
        return;
      }
      if (/^(proto-|rel-)/.test(sid)) return;

      try {
        const r = await api.patch(`/calendar/events/${taskId}/task-progress`, { status: nextStatus });
        if (r.data?.id) {
          setBackendEvents((prev) => prev.map((it) => (it.id === taskId ? r.data : it)));
        }
        loadDailyTasks();
        toast.success(nextStatus === "Completed" ? "Marked completed" : "Marked open");
      } catch (e) {
        toast.error(errMsg(e));
        loadEvents();
        loadMissed();
        loadDailyTasks();
      }
    },
    [isViewingOwn, reportState, selectedDate, loadEvents, loadMissed, loadDailyTasks]
  );

  // Metric update
  const handleUpdateMetric = useCallback(
    async (taskId, currentVal, targetVal) => {
      if (!isViewingOwn) return;
      if (reportState?.editable === false) {
        toast.error(`Cannot update metrics for ${selectedDate} (${reportState.status}).`);
        return;
      }
      const isNowCompleted = targetVal ? currentVal >= targetVal : false;
      const updater = (prev) =>
        prev.map((item) =>
          item.id === taskId
            ? { ...item, metric_current: currentVal, status: isNowCompleted ? "Completed" : item.status }
            : item
        );
      setBackendEvents(updater);
      setCustomTasks(updater);
      setDailyTasksData((prev) => ({
        ...prev,
        tasks: (prev.tasks || []).map((item) =>
          item.id === taskId
            ? { ...item, metric_current: currentVal, status: isNowCompleted ? "Completed" : item.status }
            : item
        ),
      }));

      const sid = String(taskId);
      const body = { metric_current: currentVal, ...(isNowCompleted ? { status: "Completed" } : {}) };
      if (sid.startsWith("task-")) {
        pendingMutationsRef.current[sid] = { ...(pendingMutationsRef.current[sid] || {}), ...body };
        return;
      }
      if (/^(proto-|rel-)/.test(sid)) return;

      try {
        const r = await api.patch(`/calendar/events/${taskId}/task-progress`, body);
        if (r.data?.id) {
          setBackendEvents((prev) => prev.map((it) => (it.id === taskId ? r.data : it)));
        }
        loadDailyTasks();
      } catch (e) {
        toast.error(errMsg(e));
        loadEvents();
        loadMissed();
        loadDailyTasks();
      }
    },
    [isViewingOwn, reportState, selectedDate, loadEvents, loadMissed, loadDailyTasks]
  );

  // Add checklist task
  const handleAddChecklistTask = useCallback(
    async (taskData) => {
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
        assigned_to: user?.id,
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
          loadDailyTasks();
        }
      } catch (e) {
        delete pendingMutationsRef.current[tempId];
        setCustomTasks((prev) => prev.filter((x) => x.id !== tempId));
        toast.error(errMsg(e));
        loadMissed();
        loadDailyTasks();
      }
    },
    [selectedDate, loadMissed, loadDailyTasks, user]
  );

  // Fetch fresh persisted report at click time for Copy Daily Report (FR-08, FR-10, FR-11)
  const handleCopyReport = useCallback(async () => {
    try {
      const params = { date: selectedDate, action: "copy" };
      if (effectiveEmployeeId) params.employee_id = effectiveEmployeeId;
      const r = await api.get("/calendar/daily-tasks/report", { params });
      const data = r.data || {};
      if (!data.has_tasks || !data.report_text) {
        return { ok: false, error: "No tasks recorded for this date." };
      }
      const copyRes = await copyTextToClipboard(data.report_text);
      if (!copyRes.ok) {
        return {
          ok: false,
          error: copyRes.error,
          text: data.report_text,
          whatsappUrl: data.whatsapp_url || "",
        };
      }
      return { ok: true, text: data.report_text, whatsappUrl: data.whatsapp_url || "" };
    } catch (e) {
      return { ok: false, error: errMsg(e) };
    }
  }, [selectedDate, effectiveEmployeeId]);

  // Fetch fresh persisted report at click time for Share on WhatsApp (FR-09, FR-10, FR-11)
  const handleShareWhatsApp = useCallback(async () => {
    try {
      const params = { date: selectedDate, action: "whatsapp" };
      if (effectiveEmployeeId) params.employee_id = effectiveEmployeeId;
      const r = await api.get("/calendar/daily-tasks/report", { params });
      const data = r.data || {};
      if (!data.has_tasks || !data.report_text || !data.whatsapp_url) {
        return { ok: false, error: "No tasks recorded for this date." };
      }
      return { ok: true, text: data.report_text, whatsappUrl: data.whatsapp_url };
    } catch (e) {
      return { ok: false, error: errMsg(e) };
    }
  }, [selectedDate, effectiveEmployeeId]);

  const handleSubmitTaskProgress = useCallback(
    async (tasksPayload) => {
      setSubmittingTasks(true);
      setSubmitTaskError("");
      try {
        const r = await api.post("/calendar/tasks/submit", { date: selectedDate, tasks: tasksPayload });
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
        loadDailyTasks();
      } catch (e) {
        const msg = errMsg(e);
        setSubmitTaskError(msg);
        toast.error(msg);
        loadMissed();
        loadDailyTasks();
      } finally {
        setSubmittingTasks(false);
      }
    },
    [selectedDate, loadEvents, loadMissed, loadDailyTasks]
  );

  const handleRequestLateApproval = useCallback(
    async (task, details, reason) => {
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
    },
    [selectedDate, loadSubmissions, loadMissed]
  );

  // Navigation & date selection: expands Tasks & Action Checklist panel per PRD 5.1
  const handleSelectDate = useCallback((dateKey) => {
    setSelectedDate(dateKey);
    setAnchor(dateKey);
    setRightPanelOpen(true);
    setRightPanelTab("checklist");
    setMobileSidebarOpen(false);
  }, []);

  const handleStep = useCallback(
    (direction) => {
      const nextAnchor = step(view, anchor, direction);
      setAnchor(nextAnchor);
      if (view === "month") {
        const dayNumStr = selectedDate.slice(8);
        setSelectedDate(`${nextAnchor.slice(0, 7)}-${dayNumStr}`);
      } else {
        setSelectedDate(nextAnchor);
      }
    },
    [view, anchor, selectedDate]
  );

  const handleToday = useCallback(() => {
    const t = todayKey();
    setAnchor(t);
    setSelectedDate(t);
  }, []);

  // Member selection controls
  const handleToggleMember = useCallback(
    (uid) => {
      const allIds = people.map((p) => p.id);
      setSelectedMemberIds((prev) => {
        const current = prev === null ? allIds : prev;
        const exists = current.includes(uid);
        const next = exists ? current.filter((x) => x !== uid) : [...current, uid];
        return next.length === allIds.length ? null : next;
      });
    },
    [people]
  );

  const handleSelectAllMembers = useCallback(() => setSelectedMemberIds(null), []);
  const handleClearAllMembers = useCallback(() => setSelectedMemberIds([]), []);
  const handleSelectOnlyMember = useCallback((uid) => setSelectedMemberIds([uid]), []);

  const handleDateRangeChange = useCallback((fromVal, toVal) => {
    setDateFrom(fromVal);
    setDateTo(toVal);
    if (fromVal && (!toVal || toVal >= fromVal)) {
      setAnchor(fromVal);
      setSelectedDate(fromVal);
    }
  }, []);

  const handleResetFilters = useCallback(() => {
    setSearchQuery("");
    setSelectedMemberIds(null);
    setDepartmentFilter("All");
    setActivityTypeFilter("All");
    setStatusFilter("All");
    setDateFrom("");
    setDateTo("");
  }, []);

  const hasActiveFilters = Boolean(
    searchQuery.trim() ||
      selectedMemberIds !== null ||
      departmentFilter !== "All" ||
      activityTypeFilter !== "All" ||
      statusFilter !== "All" ||
      dateFrom ||
      dateTo
  );

  // Export handler (Super Admin only)
  const handleExport = useCallback(
    async (format) => {
      if (!isSuperAdmin) return;
      const [start, end] = exportRange;
      setExporting(true);
      try {
        const params = {
          start,
          end,
          format,
          ...buildFilterParams(),
        };
        const r = await api.get("/calendar/export", { params, responseType: "blob" });
        const blobUrl = URL.createObjectURL(r.data);
        const a = document.createElement("a");
        a.href = blobUrl;
        a.download = `TaskBoard_Calendar_${start}_to_${end}.${format}`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(blobUrl);
        toast.success(`Downloaded ${a.download}`);
      } catch (e) {
        toast.error(errMsg(e));
      } finally {
        setExporting(false);
      }
    },
    [isSuperAdmin, exportRange, buildFilterParams]
  );

  const handleToggleSidebar = useCallback(() => {
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      setMobileSidebarOpen((v) => !v);
    } else {
      setSidebarOpen((v) => !v);
    }
  }, []);

  const showOwner = scope === "all" || scope === "team";
  const pendingApprovalsCount = lateRequests.filter((r) => r.status === "PENDING").length;

  const sidebarProps = {
    anchor,
    selectedDate,
    eventsByDay,
    onSelectDate: handleSelectDate,
    onNewActivity: () => setDlg({ day: selectedDate, hour: 10 }),
    isSuperAdmin,
    fullView,
    scope,
    onScopeChange: (val) => {
      setScope(val);
      setColorMode(val === "all" || val === "team" ? "member" : "type");
    },
    people,
    departments,
    selectedMemberIds,
    onToggleMember: handleToggleMember,
    onSelectAllMembers: handleSelectAllMembers,
    onClearAllMembers: handleClearAllMembers,
    onSelectOnlyMember: handleSelectOnlyMember,
    memberColorMap,
    colorMode,
    onColorModeChange: setColorMode,
    departmentFilter,
    onDepartmentChange: setDepartmentFilter,
    activityTypeFilter,
    onActivityTypeChange: setActivityTypeFilter,
    statusFilter,
    onStatusChange: setStatusFilter,
    dateFrom,
    dateTo,
    onDateRangeChange: handleDateRangeChange,
    onResetFilters: handleResetFilters,
    hasActiveFilters,
    metaTypes: meta?.types,
    metaStatuses: meta?.statuses,
  };

  const sharedViewProps = {
    anchor,
    selectedDate,
    onSelectDate: handleSelectDate,
    events: filteredEvents,
    onOpen: (e) => setDlg({ event: e }),
    onNew: (day, hour) => setDlg({ day: day || selectedDate, hour: hour || 10 }),
    colorMode,
    memberColorMap,
    showOwner,
  };

  // Active filter chips for clarity
  const activeChips = useMemo(() => {
    const chips = [];
    if (selectedMemberIds !== null) {
      const names = selectedMemberIds
        .map((id) => people.find((p) => p.id === id)?.name)
        .filter(Boolean);
      chips.push({
        key: "members",
        label:
          selectedMemberIds.length === 0
            ? "Employees: None selected"
            : names.length <= 2
            ? `Employee: ${names.join(", ")}`
            : `Employees: ${names.length} selected`,
        onRemove: () => setSelectedMemberIds(null),
      });
    }
    if (departmentFilter !== "All") {
      chips.push({
        key: "dept",
        label: `Department: ${departmentFilter}`,
        onRemove: () => setDepartmentFilter("All"),
      });
    }
    if (activityTypeFilter !== "All") {
      chips.push({
        key: "type",
        label: `Type: ${activityTypeFilter}`,
        onRemove: () => setActivityTypeFilter("All"),
      });
    }
    if (statusFilter !== "All") {
      chips.push({
        key: "status",
        label: `Status: ${statusFilter}`,
        onRemove: () => setStatusFilter("All"),
      });
    }
    if (dateFrom || dateTo) {
      chips.push({
        key: "dates",
        label: `Range: ${dateFrom || "…"} to ${dateTo || "…"}`,
        onRemove: () => {
          setDateFrom("");
          setDateTo("");
        },
      });
    }
    if (searchQuery.trim()) {
      chips.push({
        key: "q",
        label: `Search: "${searchQuery.trim()}"`,
        onRemove: () => setSearchQuery(""),
      });
    }
    return chips;
  }, [selectedMemberIds, people, departmentFilter, activityTypeFilter, statusFilter, dateFrom, dateTo, searchQuery]);

  return (
    <div className="space-y-3" data-testid="calendar-page">
      {/* ────────────────── GOOGLE CALENDAR-STYLE TOP TOOLBAR ────────────────── */}
      <CalendarToolbar
        view={view}
        onViewChange={setView}
        anchor={anchor}
        onStep={handleStep}
        onToday={handleToday}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        sidebarOpen={sidebarOpen}
        onToggleSidebar={handleToggleSidebar}
        rightPanelOpen={rightPanelOpen}
        onToggleRightPanel={() => setRightPanelOpen((v) => !v)}
        checklistCount={checklistTasks.length}
        isSuperAdmin={isSuperAdmin}
        onExport={handleExport}
        exporting={exporting}
        exportRangeLabel={`${exportRange[0]} to ${exportRange[1]}`}
        showApprovalsTab={canApproveMissedCalendar(user) || lateRequests.length > 0}
        pageTab={pageTab}
        onTabChange={(t) => {
          setPageTab(t);
          if (t === "approvals") loadMissed();
        }}
        pendingApprovalsCount={pendingApprovalsCount}
      />

      {pageTab === "approvals" ? (
        <MissedApprovalsPanel requests={lateRequests} onReload={loadMissed} />
      ) : (
        <>
          {/* Active Filter Chips Bar */}
          {activeChips.length > 0 && (
            <div
              className="flex flex-wrap items-center gap-1.5 px-3 py-2 bg-white rounded-xl border border-slate-200/80 shadow-2xs"
              data-testid="cal-active-filters"
            >
              <span className="text-[11px] font-semibold text-slate-500 mr-1">Active filters:</span>
              {activeChips.map((c) => (
                <span
                  key={c.key}
                  className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-blue-50 text-[#1A73E8] border border-blue-200/80"
                >
                  {c.label}
                  <button
                    type="button"
                    onClick={c.onRemove}
                    className="hover:text-slate-900 cursor-pointer"
                    aria-label={`Remove ${c.label}`}
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
              <button
                type="button"
                onClick={handleResetFilters}
                className="ml-auto text-[11px] font-semibold text-slate-500 hover:text-[#262262] underline cursor-pointer"
              >
                Reset all
              </button>
            </div>
          )}

          {/* ────────────────── 3-AREA GOOGLE CALENDAR WORKSPACE ────────────────── */}
          <div className="flex items-start gap-4">
            {/* Desktop Left Navigation Rail */}
            {sidebarOpen && (
              <div className="hidden lg:block w-64 shrink-0">
                <CalendarSidebar {...sidebarProps} />
              </div>
            )}

            {/* Mobile Left Sidebar Drawer */}
            {mobileSidebarOpen && (
              <div className="fixed inset-0 z-50 lg:hidden flex">
                <div
                  className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
                  onClick={() => setMobileSidebarOpen(false)}
                />
                <div className="relative w-72 max-w-[85vw] bg-[#F4F6F9] h-full overflow-y-auto p-3 z-10 shadow-2xl fe-scroll">
                  <div className="flex items-center justify-between mb-2 pb-2 border-b border-slate-200">
                    <span className="text-xs font-bold text-[#262262]">Calendar Controls</span>
                    <button
                      type="button"
                      onClick={() => setMobileSidebarOpen(false)}
                      className="p-1 rounded-full hover:bg-slate-200 text-slate-600"
                    >
                      <X size={16} />
                    </button>
                  </div>
                  <CalendarSidebar {...sidebarProps} />
                </div>
              </div>
            )}

            {/* Main Calendar Canvas */}
            <div className="flex-1 min-w-0">
              {view === "month" && (
                <MonthGrid
                  anchor={anchor}
                  selectedDate={selectedDate}
                  onSelectDate={handleSelectDate}
                  eventsByDay={eventsByDay}
                  onOpenEvent={(e) => setDlg({ event: e })}
                  onNewEvent={(day, hour) => setDlg({ day, hour })}
                  colorMode={colorMode}
                  memberColorMap={memberColorMap}
                  showOwner={showOwner}
                />
              )}

              {view === "week" && <WeekView {...sharedViewProps} />}
              {view === "day" && <DayView {...sharedViewProps} />}
              {view === "agenda" && (
                <AgendaView {...sharedViewProps} dateFrom={dateFrom} dateTo={dateTo} />
              )}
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

            {/* Optional Collapsible Right Utility Panel */}
            {rightPanelOpen && (
              <div className="hidden md:block w-80 xl:w-[330px] shrink-0 space-y-2.5" data-testid="calendar-right-panel">
                {/* Compact Tab Toggle between Tasks Checklist & Day Schedule */}
                <div className="bg-white rounded-xl border border-slate-200/80 p-1 grid grid-cols-2 gap-1 shadow-2xs">
                  <button
                    type="button"
                    onClick={() => setRightPanelTab("checklist")}
                    className={`py-1.5 px-2 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
                      rightPanelTab === "checklist"
                        ? "bg-[#262262] text-white shadow-2xs"
                        : "text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    <CheckSquare size={13} />
                    <span>Tasks ({checklistTasks.length})</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setRightPanelTab("schedule")}
                    className={`py-1.5 px-2 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
                      rightPanelTab === "schedule"
                        ? "bg-[#262262] text-white shadow-2xs"
                        : "text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    <Clock size={13} />
                    <span>Day Schedule</span>
                  </button>
                </div>

                {rightPanelTab === "checklist" ? (
                  <ActionChecklist
                    tasks={checklistTasks}
                    selectedDate={selectedDate}
                    submissionData={effectiveSubmissionData}
                    reportState={reportState}
                    missedTasks={isViewingOwn ? missedStatus.missed_tasks : []}
                    lateApprovals={isViewingOwn ? missedStatus.approvals : []}
                    submitting={submittingTasks}
                    submitError={submitTaskError}
                    onToggleComplete={handleToggleComplete}
                    onStatusChange={handleStatusChange}
                    onUpdateMetric={handleUpdateMetric}
                    onAddTask={handleAddChecklistTask}
                    onSubmitProgress={handleSubmitTaskProgress}
                    onRequestLateApproval={handleRequestLateApproval}
                    canSelectEmployee={dailyEmpMeta.can_select}
                    employees={dailyEmpMeta.employees}
                    selectedEmployeeId={effectiveEmployeeId}
                    selectedEmployee={selectedEmployeeObj}
                    currentUserId={user?.id}
                    isViewingOwn={isViewingOwn}
                    loadingDailyTasks={loadingDailyTasks}
                    dailyTaskError={dailyTaskError}
                    configuredStatuses={dailyTasksData.configured_statuses}
                    onSelectEmployee={setSelectedEmployeeId}
                    onCopyReport={handleCopyReport}
                    onShareWhatsApp={handleShareWhatsApp}
                  />
                ) : (
                  <DayAgendaTimeline
                    selectedDate={selectedDate}
                    events={filteredEvents}
                    onOpenEvent={(e) => setDlg({ event: e })}
                    onNewEvent={(day, hour) => setDlg({ day, hour })}
                  />
                )}
              </div>
            )}
          </div>

          {/* Mobile / Small-Screen Action Checklist below calendar when utility panel is open */}
          {rightPanelOpen && (
            <div className="md:hidden">
              <ActionChecklist
                tasks={checklistTasks}
                selectedDate={selectedDate}
                submissionData={effectiveSubmissionData}
                reportState={reportState}
                missedTasks={isViewingOwn ? missedStatus.missed_tasks : []}
                lateApprovals={isViewingOwn ? missedStatus.approvals : []}
                submitting={submittingTasks}
                submitError={submitTaskError}
                onToggleComplete={handleToggleComplete}
                onStatusChange={handleStatusChange}
                onUpdateMetric={handleUpdateMetric}
                onAddTask={handleAddChecklistTask}
                onSubmitProgress={handleSubmitTaskProgress}
                onRequestLateApproval={handleRequestLateApproval}
                canSelectEmployee={dailyEmpMeta.can_select}
                employees={dailyEmpMeta.employees}
                selectedEmployeeId={effectiveEmployeeId}
                selectedEmployee={selectedEmployeeObj}
                currentUserId={user?.id}
                isViewingOwn={isViewingOwn}
                loadingDailyTasks={loadingDailyTasks}
                dailyTaskError={dailyTaskError}
                configuredStatuses={dailyTasksData.configured_statuses}
                onSelectEmployee={setSelectedEmployeeId}
                onCopyReport={handleCopyReport}
                onShareWhatsApp={handleShareWhatsApp}
              />
            </div>
          )}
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
            loadDailyTasks();
          }}
        />
      )}
    </div>
  );
}
