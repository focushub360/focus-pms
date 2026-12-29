import React, { useMemo, useState } from "react";
import {
  Plus,
  Users,
  Filter,
  RotateCcw,
  ChevronDown,
  ChevronRight,
  Check,
  Palette,
} from "lucide-react";
import MiniCalendar from "./MiniCalendar";
import { ACTIVITY_TYPE_STYLES } from "./utils";

const ALL_TYPES = [
  "Meeting",
  "Customer Meeting",
  "Sales Call",
  "Follow-up",
  "Task",
  "Appointment",
  "Project Deadline",
  "Reminder",
];

const DEFAULT_STATUSES = ["Planned", "In Progress", "Pending", "On Hold", "Completed", "Cancelled"];

export default function CalendarSidebar({
  anchor,
  selectedDate,
  eventsByDay,
  onSelectDate,
  onNewActivity,
  isSuperAdmin,
  fullView,
  scope,
  onScopeChange,
  people = [],
  departments = [],
  selectedMemberIds,
  onToggleMember,
  onSelectAllMembers,
  onClearAllMembers,
  onSelectOnlyMember,
  memberColorMap = {},
  colorMode,
  onColorModeChange,
  departmentFilter,
  onDepartmentChange,
  activityTypeFilter,
  onActivityTypeChange,
  statusFilter,
  onStatusChange,
  dateFrom,
  dateTo,
  onDateRangeChange,
  onResetFilters,
  hasActiveFilters,
  metaTypes = ALL_TYPES,
  metaStatuses = DEFAULT_STATUSES,
}) {
  const [teamOpen, setTeamOpen] = useState(true);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [memberSearch, setMemberSearch] = useState("");

  const typeList = useMemo(() => {
    const base = metaTypes?.length ? metaTypes : ALL_TYPES;
    return base;
  }, [metaTypes]);

  const filteredPeople = useMemo(() => {
    const q = memberSearch.trim().toLowerCase();
    return (people || []).filter((p) => {
      if (departmentFilter && departmentFilter !== "All" && (p.department || "") !== departmentFilter) {
        return false;
      }
      if (q && !(p.name || "").toLowerCase().includes(q) && !(p.department || "").toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [people, departmentFilter, memberSearch]);

  const showMemberCheckboxes = (isSuperAdmin && (scope === "all" || scope === "team")) || (fullView && scope === "team");

  return (
    <aside
      className="flex flex-col gap-4 select-none"
      data-testid="calendar-sidebar"
    >
      {/* Google Calendar-style Create Activity CTA */}
      <button
        type="button"
        onClick={onNewActivity}
        data-testid="cal-new"
        className="w-full sm:w-auto self-start inline-flex items-center gap-2.5 px-5 py-2.5 rounded-2xl bg-white hover:bg-blue-50/70 text-[#262262] border border-slate-200/90 shadow-sm hover:shadow-md font-semibold text-sm transition-all active:scale-98 cursor-pointer"
      >
        <span className="w-6 h-6 rounded-lg bg-gradient-to-tr from-[#264494] to-[#007AFF] text-white flex items-center justify-center shadow-xs">
          <Plus size={15} strokeWidth={2.5} />
        </span>
        <span>New Activity</span>
      </button>

      {/* Compact Monthly Date Picker */}
      <div className="bg-white rounded-2xl border border-slate-200/80 p-3 shadow-2xs">
        <MiniCalendar
          anchor={anchor}
          selectedDate={selectedDate}
          eventsByDay={eventsByDay}
          onSelectDate={onSelectDate}
        />
      </div>

      {/* Calendar Scope */}
      <div className="bg-white rounded-2xl border border-slate-200/80 p-3 shadow-2xs space-y-2">
        <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
          Calendar Scope
        </div>
        <select
          value={scope}
          onChange={(e) => onScopeChange(e.target.value)}
          className="fe-input !py-1.5 !text-xs bg-slate-50/70"
          data-testid="cal-scope-select"
        >
          {isSuperAdmin && <option value="all">All Team (All Employees)</option>}
          <option value="mine">My Calendar</option>
          <option value="team">{fullView ? "Department / Team" : "Team Shared"}</option>
        </select>

        {(scope === "all" || scope === "team") && (
          <div className="flex items-center justify-between pt-1 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1 font-medium">
              <Palette size={12} className="text-slate-400" />
              Colour by
            </span>
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
              <button
                type="button"
                onClick={() => onColorModeChange("member")}
                className={`px-2 py-0.5 rounded-md text-[10px] font-semibold cursor-pointer ${
                  colorMode === "member" ? "bg-white text-[#262262] shadow-2xs" : "text-slate-500"
                }`}
              >
                Employee
              </button>
              <button
                type="button"
                onClick={() => onColorModeChange("type")}
                className={`px-2 py-0.5 rounded-md text-[10px] font-semibold cursor-pointer ${
                  colorMode === "type" ? "bg-white text-[#262262] shadow-2xs" : "text-slate-500"
                }`}
              >
                Type
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Team Member Calendars Checklist (Kiran All-Team / HOD Team) */}
      {showMemberCheckboxes && people.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200/80 p-3 shadow-2xs space-y-2" data-testid="team-calendars-list">
          <button
            type="button"
            onClick={() => setTeamOpen((v) => !v)}
            className="w-full flex items-center justify-between text-left cursor-pointer"
          >
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 inline-flex items-center gap-1.5">
              <Users size={12} />
              Team Calendars ({selectedMemberIds ? selectedMemberIds.length : people.length}/{people.length})
            </span>
            {teamOpen ? <ChevronDown size={14} className="text-slate-400" /> : <ChevronRight size={14} className="text-slate-400" />}
          </button>

          {teamOpen && (
            <div className="space-y-2 pt-1">
              {people.length > 6 && (
                <input
                  type="text"
                  value={memberSearch}
                  onChange={(e) => setMemberSearch(e.target.value)}
                  placeholder="Find team member..."
                  className="w-full px-2.5 py-1 text-[11px] rounded-lg border border-slate-200 bg-slate-50 focus:bg-white outline-none focus:border-[#1A73E8]"
                />
              )}

              <div className="flex items-center justify-between text-[10px] font-semibold text-[#1A73E8] px-0.5">
                <button type="button" onClick={onSelectAllMembers} className="hover:underline cursor-pointer" data-testid="members-select-all">
                  Select all
                </button>
                <button type="button" onClick={onClearAllMembers} className="text-slate-500 hover:underline cursor-pointer" data-testid="members-clear-all">
                  Clear
                </button>
              </div>

              <div className="max-h-52 overflow-y-auto fe-scroll space-y-1 pr-0.5">
                {filteredPeople.map((p) => {
                  const checked = selectedMemberIds ? selectedMemberIds.includes(p.id) : true;
                  const mc = memberColorMap[p.id] || { dot: "#1A73E8" };
                  return (
                    <div
                      key={p.id}
                      className="group flex items-center justify-between gap-1.5 px-1.5 py-1 rounded-lg hover:bg-slate-50 transition-colors"
                    >
                      <label className="flex items-center gap-2 min-w-0 flex-1 cursor-pointer">
                        <button
                          type="button"
                          onClick={() => onToggleMember(p.id)}
                          data-testid={`member-checkbox-${p.id}`}
                          aria-pressed={checked}
                          className="w-4 h-4 rounded flex items-center justify-center shrink-0 border transition-all cursor-pointer"
                          style={{
                            backgroundColor: checked ? mc.dot : "#FFFFFF",
                            borderColor: checked ? mc.dot : "#CBD5E1",
                          }}
                        >
                          {checked && <Check size={11} strokeWidth={3} className="text-white" />}
                        </button>
                        <div className="min-w-0">
                          <div className="text-xs font-medium text-slate-800 truncate leading-tight">
                            {p.name}
                          </div>
                          {p.department && (
                            <div className="text-[10px] text-slate-400 truncate leading-tight">
                              {p.department}
                            </div>
                          )}
                        </div>
                      </label>
                      <button
                        type="button"
                        onClick={() => onSelectOnlyMember(p.id)}
                        className="opacity-0 group-hover:opacity-100 text-[10px] font-semibold text-[#1A73E8] hover:underline px-1 shrink-0 cursor-pointer transition-opacity"
                        title={`Show only ${p.name}`}
                        data-testid={`member-only-${p.id}`}
                      >
                        Only
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Filters & Legend */}
      <div className="bg-white rounded-2xl border border-slate-200/80 p-3 shadow-2xs space-y-2.5" data-testid="calendar-filters-panel">
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => setFiltersOpen((v) => !v)}
            className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500 cursor-pointer"
          >
            <Filter size={12} />
            <span>Filters</span>
            {filtersOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={onResetFilters}
              className="text-[11px] font-semibold text-[#1A73E8] hover:underline inline-flex items-center gap-1 cursor-pointer"
              data-testid="cal-reset-filters"
            >
              <RotateCcw size={11} />
              Reset
            </button>
          )}
        </div>

        {filtersOpen && (
          <div className="space-y-2.5 pt-0.5">
            {(isSuperAdmin || fullView) && departments.length > 0 && (
              <div>
                <label className="block text-[10px] font-semibold uppercase text-slate-400 mb-1">
                  Department
                </label>
                <select
                  value={departmentFilter}
                  onChange={(e) => onDepartmentChange(e.target.value)}
                  className="fe-input !py-1.5 !text-xs bg-slate-50/70"
                  data-testid="cal-dept-select"
                >
                  <option value="All">All Departments</option>
                  {departments.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-400 mb-1">
                Activity Type
              </label>
              <select
                value={activityTypeFilter}
                onChange={(e) => onActivityTypeChange(e.target.value)}
                className="fe-input !py-1.5 !text-xs bg-slate-50/70"
                data-testid="cal-type-select"
              >
                <option value="All">All Types</option>
                {typeList.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-400 mb-1">
                Status
              </label>
              <select
                value={statusFilter}
                onChange={(e) => onStatusChange(e.target.value)}
                className="fe-input !py-1.5 !text-xs bg-slate-50/70"
                data-testid="cal-status-select"
              >
                {["All", ...(metaStatuses?.length ? metaStatuses : DEFAULT_STATUSES)].map((s) => (
                  <option key={s} value={s}>
                    {s === "All" ? "All Statuses" : s}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-400 mb-1">
                Custom Date Range (View &amp; Export)
              </label>
              <div className="grid grid-cols-2 gap-1.5">
                <input
                  type="date"
                  value={dateFrom}
                  onChange={(e) => onDateRangeChange(e.target.value, dateTo)}
                  className="w-full px-2 py-1 text-[11px] rounded-lg border border-slate-200 bg-slate-50 focus:bg-white outline-none focus:border-[#1A73E8]"
                  title="From date"
                  data-testid="cal-date-from"
                />
                <input
                  type="date"
                  value={dateTo}
                  onChange={(e) => onDateRangeChange(dateFrom, e.target.value)}
                  className="w-full px-2 py-1 text-[11px] rounded-lg border border-slate-200 bg-slate-50 focus:bg-white outline-none focus:border-[#1A73E8]"
                  title="To date"
                  data-testid="cal-date-to"
                />
              </div>
            </div>

            {/* Category Color Legend */}
            <div className="pt-1.5 border-t border-slate-100">
              <div className="text-[10px] font-semibold uppercase text-slate-400 mb-1.5">
                Activity Legend
              </div>
              <div className="grid grid-cols-2 gap-x-2 gap-y-1">
                {typeList.slice(0, 8).map((t) => {
                  const st = ACTIVITY_TYPE_STYLES[t] || ACTIVITY_TYPE_STYLES.Meeting;
                  return (
                    <div key={t} className="flex items-center gap-1.5 min-w-0">
                      <span
                        className="w-2 h-2 rounded-full shrink-0"
                        style={{ backgroundColor: st.dot }}
                      />
                      <span className="text-[10px] text-slate-600 truncate">{t}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
