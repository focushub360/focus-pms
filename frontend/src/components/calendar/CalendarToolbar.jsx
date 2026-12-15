import React, { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FileText,
  PanelLeft,
  PanelRight,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import { dayNum, title as formatRangeTitle, todayKey } from "./utils";

const GOOGLE_VIEWS = [
  { id: "month", label: "Month" },
  { id: "week", label: "Week" },
  { id: "day", label: "Day" },
  { id: "agenda", label: "Agenda" },
];

export default function CalendarToolbar({
  view,
  onViewChange,
  anchor,
  onStep,
  onToday,
  searchQuery,
  onSearchChange,
  sidebarOpen,
  onToggleSidebar,
  rightPanelOpen,
  onToggleRightPanel,
  checklistCount = 0,
  isSuperAdmin = false,
  onExport,
  exporting = false,
  exportRangeLabel = "",
  showApprovalsTab = false,
  pageTab = "calendar",
  onTabChange,
  pendingApprovalsCount = 0,
}) {
  const [exportOpen, setExportOpen] = useState(false);
  const exportRef = useRef(null);
  const todayDayNum = dayNum(todayKey());

  useEffect(() => {
    const onDocClick = (e) => {
      if (exportRef.current && !exportRef.current.contains(e.target)) {
        setExportOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  return (
    <div
      className="bg-white rounded-2xl border border-slate-200/85 shadow-2xs px-3 sm:px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5"
      data-testid="calendar-toolbar"
    >
      {/* Left Cluster: Sidebar Toggle, TaskBoard Calendar Title, Today, < >, Range Title */}
      <div className="flex items-center gap-2 sm:gap-3 flex-wrap">
        <button
          type="button"
          onClick={onToggleSidebar}
          className="p-2 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition-colors cursor-pointer"
          title={sidebarOpen ? "Hide calendar sidebar" : "Show calendar sidebar"}
          aria-label="Toggle calendar sidebar"
          data-testid="cal-sidebar-toggle"
        >
          <PanelLeft size={18} />
        </button>

        {/* TaskBoard Calendar Identity */}
        <div className="flex items-center gap-2 pr-1">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-[#262262] to-[#1A73E8] text-white flex flex-col items-center justify-center shadow-2xs leading-none">
            <span className="text-[8px] uppercase tracking-wider opacity-85 font-bold">IST</span>
            <span className="text-xs font-extrabold">{todayDayNum}</span>
          </div>
          <div className="hidden sm:block">
            <h1 className="text-sm sm:text-base font-bold text-[#262262] leading-tight">
              Calendar &amp; Activities
            </h1>
            <p className="text-[10px] text-slate-400 font-medium leading-tight">
              TaskBoard Workspace
            </p>
          </div>
        </div>

        <div className="h-6 w-px bg-slate-200 hidden md:block" />

        {/* Today + Prev/Next + Visible Range */}
        {pageTab === "calendar" && (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onToday}
              className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold transition-colors cursor-pointer"
              data-testid="cal-today-btn"
            >
              Today
            </button>
            <div className="inline-flex items-center">
              <button
                type="button"
                onClick={() => onStep(-1)}
                className="p-1.5 rounded-full hover:bg-slate-100 text-slate-600 transition-colors cursor-pointer"
                title="Previous"
                aria-label="Previous period"
                data-testid="cal-prev"
              >
                <ChevronLeft size={18} />
              </button>
              <button
                type="button"
                onClick={() => onStep(1)}
                className="p-1.5 rounded-full hover:bg-slate-100 text-slate-600 transition-colors cursor-pointer"
                title="Next"
                aria-label="Next period"
                data-testid="cal-next"
              >
                <ChevronRight size={18} />
              </button>
            </div>
            <h2
              className="text-sm sm:text-base font-bold text-[#262262] ml-0.5 whitespace-nowrap"
              data-testid="cal-range-title"
            >
              {formatRangeTitle(view, anchor)}
            </h2>
          </div>
        )}
      </div>

      {/* Right Cluster: Search, View Switcher, Export (Super Admin), Utility Panel Toggle, Late Approvals */}
      <div className="flex items-center gap-2 flex-wrap justify-end flex-1 sm:flex-initial">
        {pageTab === "calendar" && (
          <>
            {/* Search Input */}
            <div className="relative w-full sm:w-52 md:w-60">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                placeholder="Search title, employee, notes..."
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                className="w-full pl-8 pr-7 py-1.5 rounded-xl text-xs border border-slate-200 bg-slate-50/80 focus:bg-white focus:border-[#1A73E8] outline-none transition-all"
                data-testid="cal-search-input"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => onSearchChange("")}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 cursor-pointer"
                  aria-label="Clear search"
                >
                  <X size={13} />
                </button>
              )}
            </div>

            {/* View Switcher: Month / Week / Day / Agenda */}
            <div
              className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-100/70 p-0.5"
              data-testid="cal-views"
            >
              {GOOGLE_VIEWS.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => onViewChange(v.id)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
                    view === v.id
                      ? "bg-white text-[#262262] shadow-2xs font-bold"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                  data-testid={`cal-view-${v.id}`}
                >
                  {v.label}
                </button>
              ))}
            </div>

            {/* Super Admin Export / Download Menu */}
            {isSuperAdmin && (
              <div className="relative" ref={exportRef}>
                <button
                  type="button"
                  disabled={exporting}
                  onClick={() => setExportOpen((o) => !o)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#262262] hover:bg-[#1e1a52] text-white text-xs font-semibold shadow-2xs transition-colors cursor-pointer disabled:opacity-60"
                  data-testid="cal-export-btn"
                >
                  <Download size={13} />
                  <span>{exporting ? "Exporting..." : "Download"}</span>
                </button>
                {exportOpen && (
                  <div
                    className="absolute right-0 mt-1.5 w-60 bg-white rounded-2xl border border-slate-200 shadow-xl z-40 overflow-hidden py-1.5"
                    data-testid="cal-export-menu"
                  >
                    <div className="px-3 py-1.5 border-b border-slate-100">
                      <div className="text-[11px] font-bold text-[#262262]">Export Calendar Data</div>
                      <div className="text-[10px] text-slate-500 truncate">{exportRangeLabel}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setExportOpen(false);
                        onExport("xlsx");
                      }}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 flex items-center gap-2 cursor-pointer"
                      data-testid="cal-export-xlsx"
                    >
                      <FileSpreadsheet size={14} className="text-emerald-600" />
                      <span>Download Excel (.xlsx)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setExportOpen(false);
                        onExport("csv");
                      }}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 flex items-center gap-2 cursor-pointer"
                      data-testid="cal-export-csv"
                    >
                      <FileText size={14} className="text-blue-600" />
                      <span>Download CSV (.csv)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setExportOpen(false);
                        onExport("pdf");
                      }}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 flex items-center gap-2 cursor-pointer"
                      data-testid="cal-export-pdf"
                    >
                      <FileText size={14} className="text-rose-600" />
                      <span>Download PDF (.pdf)</span>
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Right Utility Panel Toggle (Tasks & Checklist) */}
            <button
              type="button"
              onClick={onToggleRightPanel}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs font-semibold transition-colors cursor-pointer ${
                rightPanelOpen
                  ? "bg-blue-50 border-blue-200 text-[#1A73E8]"
                  : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
              title={rightPanelOpen ? "Hide Tasks & Checklist panel" : "Show Tasks & Checklist panel"}
              data-testid="cal-right-panel-toggle"
            >
              <PanelRight size={14} />
              <span className="hidden md:inline">Tasks</span>
              {checklistCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-[#1A73E8] text-white">
                  {checklistCount}
                </span>
              )}
            </button>
          </>
        )}

        {/* Calendar / Late Approvals Switcher */}
        {showApprovalsTab && (
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-0.5">
            <button
              type="button"
              onClick={() => onTabChange("calendar")}
              className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                pageTab === "calendar"
                  ? "bg-[#262262] text-white shadow-2xs"
                  : "text-slate-600 hover:bg-white"
              }`}
              data-testid="cal-tab-calendar"
            >
              Calendar
            </button>
            <button
              type="button"
              onClick={() => onTabChange("approvals")}
              className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer inline-flex items-center gap-1 ${
                pageTab === "approvals"
                  ? "bg-[#262262] text-white shadow-2xs"
                  : "text-slate-600 hover:bg-white"
              }`}
              data-testid="cal-tab-approvals"
            >
              <ShieldAlert size={13} />
              <span>Late Approvals</span>
              {pendingApprovalsCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-500 text-white">
                  {pendingApprovalsCount}
                </span>
              )}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
