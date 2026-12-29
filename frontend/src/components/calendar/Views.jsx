import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  addDays,
  addMonths,
  currentTimeMinutesIST,
  dayNum,
  eventsOn,
  formatTimeRange,
  getEventVisualStyle,
  label,
  layoutTimedEvents,
  monthGridSun,
  ownerShortName,
  timeOf,
  todayKey,
  weekStartSun,
} from "./utils";
import { CheckCircle2, Clock, MapPin, Plus } from "lucide-react";

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const HOURS = Array.from({ length: 24 }, (_, i) => i);
const HOUR_HEIGHT = 48; // 48px per hour

export function Chip({ e, onOpen, compact, colorMode = "type", memberColorMap = {}, showOwner = false }) {
  const st = getEventVisualStyle(e, colorMode, memberColorMap);
  const ownerTag = showOwner && e.assigned_to_name && !e.system ? ownerShortName(e.assigned_to_name) : "";

  return (
    <button
      type="button"
      onClick={(ev) => {
        ev.stopPropagation();
        onOpen(e);
      }}
      data-testid={`event-${e.id}`}
      className={`w-full text-left truncate rounded-md px-2 font-medium transition-all flex items-center gap-1 cursor-pointer ${
        compact ? "text-[11px] py-0.5" : "text-xs py-1"
      } hover:brightness-95 shadow-2xs ${
        e.status === "Cancelled" || e.status === "Completed" ? "opacity-70" : ""
      }`}
      style={{
        backgroundColor: st.bg,
        color: st.text,
        borderLeft: `3px solid ${st.accent}`,
      }}
      title={`${e.title}${e.assigned_to_name ? ` — ${e.assigned_to_name}` : ""} (${e.activity_type})`}
    >
      {!e.all_day && e.start_at && (
        <span className="font-semibold opacity-75 text-[10px] shrink-0">{timeOf(e.start_at)}</span>
      )}
      <span className={`truncate flex-1 ${e.status === "Completed" || e.status === "Cancelled" ? "line-through" : ""}`}>
        {e.title}
      </span>
      {ownerTag && (
        <span className="text-[9px] font-bold px-1 rounded bg-white/75 text-slate-700 shrink-0">
          {ownerTag}
        </span>
      )}
    </button>
  );
}

export function MonthView({ anchor, events, onOpen, onNew, colorMode = "type", memberColorMap = {}, showOwner = false }) {
  const days = monthGridSun(anchor);
  const t = todayKey();
  return (
    <div
      className="grid grid-cols-7 border-l border-t border-slate-200/80 rounded-2xl overflow-hidden bg-white shadow-2xs"
      data-testid="month-view"
    >
      {DOW.map((d) => (
        <div
          key={d}
          className="text-[11px] font-bold uppercase text-slate-500 px-2 py-2 border-r border-b border-slate-200/80 bg-slate-50/80 text-center"
        >
          {d}
        </div>
      ))}
      {days.map((k) => {
        const ev = eventsOn(events, k);
        const isCurrent = k.slice(0, 7) === anchor.slice(0, 7);
        return (
          <div
            key={k}
            onClick={() => onNew(k)}
            data-testid={`day-cell-${k}`}
            className={`min-h-[104px] border-r border-b border-slate-200/80 p-2 cursor-pointer hover:bg-slate-50/80 transition-colors ${
              !isCurrent ? "bg-slate-50/50 text-slate-400 opacity-60" : ""
            }`}
          >
            <div
              className={`text-xs mb-1 w-6 h-6 flex items-center justify-center rounded-full ${
                k === t ? "bg-[#1A73E8] text-white font-bold" : "text-slate-700"
              }`}
            >
              {dayNum(k)}
            </div>
            <div className="space-y-0.5">
              {ev.slice(0, 3).map((e) => (
                <Chip
                  key={e.id}
                  e={e}
                  onOpen={onOpen}
                  compact
                  colorMode={colorMode}
                  memberColorMap={memberColorMap}
                  showOwner={showOwner}
                />
              ))}
              {ev.length > 3 && (
                <div className="text-[10px] text-[#1A73E8] px-1 font-semibold">
                  +{ev.length - 3} more
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function TimeGrid({
  days,
  events,
  onOpen,
  onNew,
  selectedDate,
  onSelectDate,
  colorMode = "type",
  memberColorMap = {},
  showOwner = false,
}) {
  const t = todayKey();
  const scrollRef = useRef(null);
  const [nowMin, setNowMin] = useState(() => currentTimeMinutesIST());

  // Auto-scroll to 7:30 AM IST on mount
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = 7.5 * HOUR_HEIGHT;
    }
  }, []);

  // Update current time horizontal indicator every minute
  useEffect(() => {
    const iv = setInterval(() => setNowMin(currentTimeMinutesIST()), 60000);
    return () => clearInterval(iv);
  }, []);

  const nowTopPx = (nowMin / 60) * HOUR_HEIGHT;

  const allDayByDay = useMemo(() => {
    const map = {};
    days.forEach((k) => {
      map[k] = eventsOn(events, k).filter((e) => e.all_day);
    });
    return map;
  }, [days, events]);

  const hasAnyAllDay = days.some((k) => (allDayByDay[k] || []).length > 0);

  return (
    <div
      className="rounded-2xl border border-slate-200/90 bg-white shadow-2xs overflow-hidden flex flex-col"
      data-testid={days.length === 1 ? "day-view" : "week-view"}
    >
      {/* Sticky Day Column Headers + All-Day Row */}
      <div className="overflow-x-auto border-b border-slate-200 bg-white">
        <div
          className="grid min-w-[680px]"
          style={{ gridTemplateColumns: `60px repeat(${days.length}, minmax(0, 1fr))` }}
        >
          <div className="py-3 px-2 text-[10px] font-semibold text-slate-400 flex items-end justify-end border-r border-slate-200/80">
            IST
          </div>
          {days.map((k) => {
            const isToday = k === t;
            const isSel = k === selectedDate;
            return (
              <div
                key={k}
                onClick={() => onSelectDate?.(k)}
                className={`text-center py-2.5 px-1 border-r last:border-r-0 border-slate-200/80 cursor-pointer transition-colors ${
                  isToday ? "bg-blue-50/40" : isSel ? "bg-slate-50" : "bg-white hover:bg-slate-50/60"
                }`}
              >
                <div
                  className={`text-[10px] font-bold uppercase tracking-wider ${
                    isToday ? "text-[#1A73E8]" : "text-slate-500"
                  }`}
                >
                  {label(k, { weekday: "short" })}
                </div>
                <div
                  className={`mt-1 mx-auto w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold ${
                    isToday
                      ? "bg-[#1A73E8] text-white shadow-2xs"
                      : isSel
                      ? "bg-blue-100 text-[#1A73E8]"
                      : "text-slate-800"
                  }`}
                >
                  {dayNum(k)}
                </div>
              </div>
            );
          })}

          {hasAnyAllDay && (
            <>
              <div className="py-1.5 px-2 text-[10px] font-medium text-slate-400 text-right border-t border-r border-slate-200/80 bg-slate-50/50">
                All day
              </div>
              {days.map((k) => (
                <div
                  key={`allday-${k}`}
                  className="p-1 space-y-0.5 border-t border-r last:border-r-0 border-slate-200/80 bg-slate-50/40"
                >
                  {(allDayByDay[k] || []).map((e) => (
                    <Chip
                      key={e.id}
                      e={e}
                      onOpen={onOpen}
                      compact
                      colorMode={colorMode}
                      memberColorMap={memberColorMap}
                      showOwner={showOwner}
                    />
                  ))}
                </div>
              ))}
            </>
          )}
        </div>
      </div>

      {/* Scrollable 24-hour Time Grid */}
      <div ref={scrollRef} className="overflow-auto max-h-[640px] fe-scroll">
        <div
          className="grid min-w-[680px] relative"
          style={{ gridTemplateColumns: `60px repeat(${days.length}, minmax(0, 1fr))` }}
        >
          {/* Left Time Labels Column */}
          <div className="relative border-r border-slate-200/80 bg-white select-none">
            {HOURS.map((h) => (
              <div
                key={h}
                className="text-[10px] font-medium text-slate-400 text-right pr-2 relative"
                style={{ height: HOUR_HEIGHT }}
              >
                {h > 0 && (
                  <span className="-top-2 relative">
                    {`${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`}
                  </span>
                )}
              </div>
            ))}
          </div>

          {/* Day Time Columns */}
          {days.map((k) => {
            const isToday = k === t;
            const dayEvts = eventsOn(events, k);
            const positioned = layoutTimedEvents(dayEvts, k, 0, 24);

            return (
              <div
                key={k}
                className={`relative border-r last:border-r-0 border-slate-200/80 ${
                  isToday ? "bg-blue-50/15" : "bg-white"
                }`}
              >
                {/* Hourly Slots */}
                {HOURS.map((h) => (
                  <div
                    key={h}
                    onClick={() => onNew(k, h)}
                    style={{ height: HOUR_HEIGHT }}
                    className="border-b border-slate-100 hover:bg-blue-50/30 cursor-pointer transition-colors relative"
                  >
                    <div className="absolute inset-x-0 top-1/2 border-b border-dashed border-slate-100/80 pointer-events-none" />
                  </div>
                ))}

                {/* Current Time Horizontal Indicator (IST) */}
                {isToday && (
                  <div
                    className="absolute inset-x-0 z-20 pointer-events-none flex items-center"
                    style={{ top: nowTopPx }}
                    data-testid="current-time-indicator"
                  >
                    <span className="w-2.5 h-2.5 rounded-full bg-[#EA4335] -ml-1.5 shadow-xs" />
                    <div className="flex-1 h-[2px] bg-[#EA4335]" />
                  </div>
                )}

                {/* Positioned Non-Overlapping Event Blocks */}
                {positioned.map(({ event: e, start, end, col, cols }) => {
                  const st = getEventVisualStyle(e, colorMode, memberColorMap);
                  const topPx = start * HOUR_HEIGHT + 1;
                  const heightPx = Math.max((end - start) * HOUR_HEIGHT - 3, 24);
                  const widthPct = 100 / cols;
                  const leftPct = col * widthPct;
                  const isShort = heightPx < 42;

                  return (
                    <button
                      key={e.id}
                      type="button"
                      onClick={(ev) => {
                        ev.stopPropagation();
                        onOpen(e);
                      }}
                      data-testid={`event-${e.id}`}
                      style={{
                        top: topPx,
                        height: heightPx,
                        left: `calc(${leftPct}% + 2px)`,
                        width: `calc(${widthPct}% - 4px)`,
                        backgroundColor: st.bg,
                        color: st.text,
                        borderLeft: `3px solid ${st.accent}`,
                      }}
                      className={`absolute z-10 rounded-lg px-2 py-1 text-left overflow-hidden shadow-xs hover:brightness-95 transition-all cursor-pointer border border-white/60 ${
                        e.status === "Completed" || e.status === "Cancelled" ? "opacity-75" : ""
                      }`}
                      title={`${e.title} (${formatTimeRange(e)})${e.assigned_to_name ? ` — ${e.assigned_to_name}` : ""}`}
                    >
                      <div className="flex items-center justify-between gap-1 leading-tight">
                        <span
                          className={`text-[11px] font-bold truncate ${
                            e.status === "Completed" || e.status === "Cancelled" ? "line-through" : ""
                          }`}
                        >
                          {e.title}
                        </span>
                      </div>
                      {!isShort && (
                        <div className="text-[10px] opacity-85 truncate leading-tight mt-0.5">
                          {formatTimeRange(e)}
                          {showOwner && e.assigned_to_name && !e.system
                            ? ` · ${ownerShortName(e.assigned_to_name)}`
                            : ` · ${e.activity_type}`}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export const WeekView = (p) => (
  <TimeGrid {...p} days={Array.from({ length: 7 }, (_, i) => addDays(weekStartSun(p.anchor), i))} />
);

export const DayView = (p) => <TimeGrid {...p} days={[p.anchor]} />;

export function AgendaView({
  anchor,
  events,
  onOpen,
  onNew,
  onSelectDate,
  dateFrom,
  dateTo,
  colorMode = "type",
  memberColorMap = {},
  showOwner = false,
}) {
  const days = useMemo(() => {
    let dayKeys = [];
    if (dateFrom && dateTo && dateTo >= dateFrom) {
      let cur = dateFrom;
      let guard = 0;
      while (cur <= dateTo && guard < 120) {
        dayKeys.push(cur);
        cur = addDays(cur, 1);
        guard += 1;
      }
    } else {
      dayKeys = Array.from({ length: 31 }, (_, i) => addDays(anchor, i));
    }
    return dayKeys.map((k) => [k, eventsOn(events, k)]).filter(([, ev]) => ev.length > 0);
  }, [anchor, events, dateFrom, dateTo]);

  const today = todayKey();

  if (!days.length) {
    return (
      <div
        className="bg-white rounded-2xl border border-slate-200/90 p-12 text-center space-y-3 shadow-2xs"
        data-testid="agenda-view"
      >
        <p className="text-sm font-medium text-slate-500">
          No activities scheduled for the selected filters and date range.
        </p>
        {onNew && (
          <button
            type="button"
            onClick={() => onNew(anchor, 10)}
            className="fe-btn-secondary text-xs inline-flex items-center gap-1.5"
          >
            <Plus size={14} /> Schedule Activity
          </button>
        )}
      </div>
    );
  }

  return (
    <div
      className="bg-white rounded-2xl border border-slate-200/90 divide-y divide-slate-200/80 shadow-2xs overflow-hidden"
      data-testid="agenda-view"
    >
      {days.map(([k, ev]) => {
        const isToday = k === today;
        return (
          <div key={k} className="flex flex-col sm:flex-row gap-3 sm:gap-5 px-4 sm:px-5 py-4">
            {/* Left Date Badge */}
            <button
              type="button"
              onClick={() => onSelectDate?.(k)}
              className="w-36 shrink-0 flex items-start gap-2.5 text-left cursor-pointer hover:opacity-80 transition-opacity"
            >
              <div
                className={`w-9 h-9 rounded-full flex items-center justify-center text-sm font-bold shrink-0 ${
                  isToday ? "bg-[#1A73E8] text-white" : "bg-slate-100 text-slate-700"
                }`}
              >
                {dayNum(k)}
              </div>
              <div className="pt-0.5">
                <div className={`text-xs font-bold uppercase ${isToday ? "text-[#1A73E8]" : "text-slate-700"}`}>
                  {label(k, { weekday: "short" })}
                </div>
                <div className="text-[11px] text-slate-500">
                  {label(k, { month: "short", year: "numeric" })}
                </div>
              </div>
            </button>

            {/* Right Chronological Activities */}
            <div className="flex-1 space-y-2">
              {ev.map((e) => {
                const st = getEventVisualStyle(e, colorMode, memberColorMap);
                return (
                  <div
                    key={e.id}
                    onClick={() => onOpen(e)}
                    data-testid={`event-${e.id}`}
                    className="flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-3 p-2.5 rounded-xl border border-slate-100 hover:border-slate-200 hover:bg-slate-50/70 transition-colors cursor-pointer"
                  >
                    <div className="flex items-center gap-2 w-40 shrink-0 text-xs text-slate-600 font-medium">
                      <span
                        className="w-2.5 h-2.5 rounded-full shrink-0"
                        style={{ backgroundColor: st.dot }}
                      />
                      <Clock size={12} className="text-slate-400 shrink-0" />
                      <span className="truncate">{formatTimeRange(e)}</span>
                    </div>

                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span
                          className={`text-xs sm:text-sm font-semibold text-slate-900 ${
                            e.status === "Completed" || e.status === "Cancelled" ? "line-through opacity-60" : ""
                          }`}
                        >
                          {e.title}
                        </span>
                        <span
                          className="text-[10px] font-semibold px-2 py-0.5 rounded-full"
                          style={{ backgroundColor: st.bg, color: st.text }}
                        >
                          {e.activity_type}
                        </span>
                        {e.status === "Completed" && (
                          <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">
                            <CheckCircle2 size={10} /> Completed
                          </span>
                        )}
                        {e.status === "Cancelled" && (
                          <span className="text-[10px] font-semibold text-slate-500 bg-slate-100 px-2 py-0.5 rounded-full">
                            Cancelled
                          </span>
                        )}
                      </div>

                      {(e.location || e.notes) && (
                        <div className="text-[11px] text-slate-500 flex items-center gap-3 mt-1 truncate">
                          {e.location && (
                            <span className="inline-flex items-center gap-1 truncate">
                              <MapPin size={10} /> {e.location}
                            </span>
                          )}
                          {e.notes && <span className="truncate">{e.notes}</span>}
                        </div>
                      )}
                    </div>

                    {showOwner && e.assigned_to_name && !e.system && (
                      <div className="text-[11px] font-semibold text-slate-700 bg-slate-100 px-2.5 py-1 rounded-lg shrink-0 self-start sm:self-center">
                        {e.assigned_to_name}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function YearView({ anchor, events, onPick }) {
  const t = todayKey();
  const months = Array.from({ length: 12 }, (_, i) => addMonths(`${anchor.slice(0, 4)}-01-01`, i));
  return (
    <div
      className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5 p-5 bg-white rounded-2xl border border-slate-200/80 shadow-xs"
      data-testid="year-view"
    >
      {months.map((m) => (
        <div key={m} className="p-3.5 rounded-xl bg-slate-50/70 border border-slate-200/70">
          <div className="text-sm font-bold text-[#262262] mb-2">{label(m, { month: "long" })}</div>
          <div className="grid grid-cols-7 text-[10px] text-center gap-y-1">
            {DOW.map((d) => (
              <div key={d} className="text-slate-400 font-semibold">
                {d[0]}
              </div>
            ))}
            {monthGridSun(m).map((k) => {
              const n = eventsOn(events, k).length;
              const other = k.slice(0, 7) !== m.slice(0, 7);
              return (
                <button
                  key={k}
                  onClick={() => onPick(k)}
                  className={`h-6 rounded-lg text-xs transition-all ${
                    other
                      ? "text-slate-300 opacity-40"
                      : "text-slate-700 hover:bg-slate-200/80"
                  } ${k === t ? "bg-[#1A73E8] text-white font-bold" : ""}`}
                >
                  {dayNum(k)}
                  {n > 0 && !other && (
                    <span className="block w-1 h-1 mx-auto -mt-0.5 rounded-full bg-[#1A73E8]" />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
