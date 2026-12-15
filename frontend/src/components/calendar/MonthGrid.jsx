import React, { useMemo, useState } from "react";
import { Plus, X } from "lucide-react";
import {
  dayNum,
  formatDayHeader,
  getEventVisualStyle,
  monthGridSun,
  ownerShortName,
  timeOf,
  todayKey,
} from "./utils";

const DOW_SUN = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];

export default function MonthGrid({
  anchor,
  selectedDate,
  onSelectDate,
  eventsByDay = {},
  onOpenEvent,
  onNewEvent,
  colorMode = "type",
  memberColorMap = {},
  showOwner = false,
}) {
  const days = useMemo(() => monthGridSun(anchor), [anchor]);
  const currentMonthPrefix = anchor.slice(0, 7);
  const today = todayKey();
  const [overflowDay, setOverflowDay] = useState(null);

  const overflowEvents = overflowDay ? eventsByDay[overflowDay] || [] : [];

  return (
    <div
      className="bg-white rounded-2xl border border-slate-200/90 shadow-2xs overflow-hidden relative"
      data-testid="month-grid-container"
    >
      {/* Weekday Header Strip */}
      <div className="grid grid-cols-7 border-b border-slate-200 bg-slate-50/60">
        {DOW_SUN.map((d) => (
          <div
            key={d}
            className="text-center font-semibold text-[11px] tracking-wider text-slate-500 py-2 border-r last:border-r-0 border-slate-200/70"
          >
            {d}
          </div>
        ))}
      </div>

      {/* 42 Day Cells Grid */}
      <div className="grid grid-cols-7">
        {days.map((k, idx) => {
          const isSelected = k === selectedDate;
          const isToday = k === today;
          const isCurrentMonth = k.startsWith(currentMonthPrefix);
          const dayEvents = eventsByDay[k] || [];
          const isLastRow = idx >= 35;
          const isLastCol = (idx + 1) % 7 === 0;

          return (
            <div
              key={k}
              onClick={() => onSelectDate(k)}
              onDoubleClick={() => onNewEvent(k, 10)}
              data-testid={`day-cell-${k}`}
              className={`group min-h-[104px] sm:min-h-[116px] p-1.5 cursor-pointer transition-colors flex flex-col select-none ${
                !isLastCol ? "border-r border-slate-200/80" : ""
              } ${!isLastRow ? "border-b border-slate-200/80" : ""} ${
                isSelected
                  ? "bg-blue-50/60 ring-1 ring-inset ring-[#1A73E8]/50"
                  : isCurrentMonth
                  ? "bg-white hover:bg-slate-50/70"
                  : "bg-slate-50/45 text-slate-400"
              }`}
            >
              {/* Day Number Header */}
              <div className="flex items-center justify-between mb-1 px-0.5">
                <span
                  className={`w-6 h-6 rounded-full inline-flex items-center justify-center text-xs transition-colors ${
                    isToday
                      ? "bg-[#1A73E8] text-white font-bold shadow-2xs"
                      : isSelected
                      ? "bg-blue-100 text-[#1A73E8] font-bold"
                      : isCurrentMonth
                      ? "text-slate-700 font-semibold"
                      : "text-slate-400 font-medium"
                  }`}
                >
                  {dayNum(k)}
                </span>

                <button
                  type="button"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    onNewEvent(k, 10);
                  }}
                  className="opacity-0 group-hover:opacity-100 p-0.5 rounded-full hover:bg-slate-200/80 text-slate-500 transition-opacity cursor-pointer"
                  title={`New activity on ${k}`}
                  aria-label={`New activity on ${k}`}
                >
                  <Plus size={13} />
                </button>
              </div>

              {/* Event Pills */}
              <div className="space-y-0.5 flex-1 overflow-hidden">
                {dayEvents.slice(0, 3).map((e) => {
                  const st = getEventVisualStyle(e, colorMode, memberColorMap);
                  const ownerTag =
                    showOwner && e.assigned_to_name && !e.system
                      ? ownerShortName(e.assigned_to_name)
                      : "";
                  const timePrefix = !e.all_day && e.start_at ? timeOf(e.start_at).replace(":00 ", " ") : "";

                  return (
                    <button
                      key={e.id}
                      type="button"
                      onClick={(ev) => {
                        ev.stopPropagation();
                        onOpenEvent(e);
                      }}
                      data-testid={`event-${e.id}`}
                      className={`w-full text-left rounded px-1.5 py-0.5 text-[11px] leading-tight flex items-center gap-1 transition-all hover:brightness-95 cursor-pointer ${
                        e.status === "Cancelled" || e.status === "Completed"
                          ? "opacity-70"
                          : ""
                      }`}
                      style={{
                        backgroundColor: st.bg,
                        color: st.text,
                        borderLeft: `3px solid ${st.accent}`,
                      }}
                      title={`${e.title}${e.assigned_to_name ? ` — ${e.assigned_to_name}` : ""} (${e.activity_type}${e.status ? `, ${e.status}` : ""})`}
                    >
                      {timePrefix && (
                        <span className="text-[10px] font-semibold opacity-75 shrink-0 hidden sm:inline">
                          {timePrefix}
                        </span>
                      )}
                      <span
                        className={`truncate font-medium flex-1 ${
                          e.status === "Completed" || e.status === "Cancelled" ? "line-through" : ""
                        }`}
                      >
                        {e.title}
                      </span>
                      {ownerTag && (
                        <span className="text-[9px] font-bold px-1 rounded bg-white/70 text-slate-700 shrink-0 hidden md:inline">
                          {ownerTag}
                        </span>
                      )}
                    </button>
                  );
                })}
                {dayEvents.length > 3 && (
                  <button
                    type="button"
                    onClick={(ev) => {
                      ev.stopPropagation();
                      setOverflowDay(k);
                    }}
                    className="w-full text-left text-[10px] font-semibold text-[#1A73E8] hover:bg-blue-50 rounded px-1.5 py-0.5 cursor-pointer"
                    data-testid={`day-more-${k}`}
                  >
                    +{dayEvents.length - 3} more
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Day Overflow Modal */}
      {overflowDay && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setOverflowDay(null)}
          data-testid="month-overflow-modal"
        >
          <div
            className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-md overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-[#262262]">{formatDayHeader(overflowDay)}</h4>
                <p className="text-[11px] text-slate-500">
                  {overflowEvents.length} scheduled {overflowEvents.length === 1 ? "activity" : "activities"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOverflowDay(null)}
                className="p-1 rounded-full hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>
            <div className="p-3 max-h-80 overflow-y-auto fe-scroll space-y-1.5">
              {overflowEvents.map((e) => {
                const st = getEventVisualStyle(e, colorMode, memberColorMap);
                return (
                  <button
                    key={e.id}
                    type="button"
                    onClick={() => {
                      setOverflowDay(null);
                      onOpenEvent(e);
                    }}
                    className="w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 hover:brightness-95 transition-all cursor-pointer"
                    style={{
                      backgroundColor: st.bg,
                      color: st.text,
                      borderLeft: `3px solid ${st.accent}`,
                    }}
                  >
                    <div className="min-w-0">
                      <div className={`text-xs font-semibold truncate ${e.status === "Completed" ? "line-through" : ""}`}>
                        {e.title}
                      </div>
                      <div className="text-[10px] opacity-80 truncate">
                        {e.all_day ? "All day" : timeOf(e.start_at)} · {e.activity_type}
                        {e.assigned_to_name ? ` · ${e.assigned_to_name}` : ""}
                      </div>
                    </div>
                    {e.status && (
                      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-white/80 text-slate-700 shrink-0">
                        {e.status}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
