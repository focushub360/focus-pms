import React, { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { addMonths, dayNum, label, monthGridSun, todayKey } from "./utils";

const DOW = ["S", "M", "T", "W", "T", "F", "S"];

export default function MiniCalendar({
  anchor,
  selectedDate,
  eventsByDay = {},
  onSelectDate,
}) {
  const [miniAnchor, setMiniAnchor] = useState(() => anchor || todayKey());
  const today = todayKey();

  useEffect(() => {
    if (anchor && anchor.slice(0, 7) !== miniAnchor.slice(0, 7)) {
      setMiniAnchor(anchor);
    }
  }, [anchor]); // eslint-disable-line react-hooks/exhaustive-deps

  const days = useMemo(() => monthGridSun(miniAnchor), [miniAnchor]);
  const monthPrefix = miniAnchor.slice(0, 7);

  return (
    <div className="select-none" data-testid="mini-calendar">
      <div className="flex items-center justify-between mb-2 px-1">
        <span className="text-xs font-semibold text-slate-800">
          {label(miniAnchor, { month: "long", year: "numeric" })}
        </span>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => setMiniAnchor((prev) => addMonths(prev, -1))}
            className="p-1 rounded-full hover:bg-slate-100 text-slate-500 hover:text-slate-800 transition-colors cursor-pointer"
            title="Previous month"
            data-testid="mini-cal-prev"
          >
            <ChevronLeft size={14} />
          </button>
          <button
            type="button"
            onClick={() => setMiniAnchor((prev) => addMonths(prev, 1))}
            className="p-1 rounded-full hover:bg-slate-100 text-slate-500 hover:text-slate-800 transition-colors cursor-pointer"
            title="Next month"
            data-testid="mini-cal-next"
          >
            <ChevronRight size={14} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-7 text-center mb-1">
        {DOW.map((d, idx) => (
          <div key={idx} className="text-[10px] font-semibold text-slate-400 py-0.5">
            {d}
          </div>
        ))}
      </div>

      <div className="grid grid-cols-7 gap-y-0.5 text-center">
        {days.map((k) => {
          const isCurrentMonth = k.startsWith(monthPrefix);
          const isToday = k === today;
          const isSelected = k === selectedDate;
          const hasEvents = (eventsByDay[k] || []).length > 0;

          return (
            <button
              key={k}
              type="button"
              onClick={() => onSelectDate(k)}
              data-testid={`mini-day-${k}`}
              className={`relative mx-auto w-7 h-7 rounded-full flex flex-col items-center justify-center text-[11px] transition-colors cursor-pointer ${
                isToday
                  ? "bg-[#1A73E8] text-white font-bold shadow-2xs"
                  : isSelected
                  ? "bg-blue-100 text-[#1A73E8] font-bold ring-1 ring-[#1A73E8]/40"
                  : isCurrentMonth
                  ? "text-slate-700 hover:bg-slate-100 font-medium"
                  : "text-slate-300 hover:bg-slate-50"
              }`}
            >
              <span className="leading-none">{dayNum(k)}</span>
              {hasEvents && !isToday && (
                <span className="w-1 h-1 rounded-full bg-[#1A73E8] mt-0.5" />
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
