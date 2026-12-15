const TZ = "Asia/Kolkata";
export const todayKey = () => new Date().toLocaleDateString("en-CA", { timeZone: TZ });
export const keyOf = (iso) => new Date(iso).toLocaleDateString("en-CA", { timeZone: TZ });
export const timeOf = (iso) => new Date(iso).toLocaleTimeString("en-IN", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
export const hourOf = (iso) => { const [h, m] = new Date(iso).toLocaleTimeString("en-GB", { timeZone: TZ, hour12: false }).split(":"); return Number(h) + Number(m) / 60; };
const parse = (k) => { const [y, m, d] = (k || todayKey()).split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
const fmt = (dt) => dt.toISOString().slice(0, 10);
export const addDays = (k, n) => { const d = parse(k); d.setUTCDate(d.getUTCDate() + n); return fmt(d); };
export const addMonths = (k, n) => { const d = parse(k); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + n); return fmt(d); };
export const weekStart = (k) => addDays(k, -((parse(k).getUTCDay() + 6) % 7));
export const weekStartSun = (k) => addDays(k, -parse(k).getUTCDay());
export const monthStart = (k) => `${k.slice(0, 7)}-01`;
export const monthEnd = (k) => addDays(addMonths(monthStart(k), 1), -1);
export const dayNum = (k) => Number(k.slice(8));
export const label = (k, opts) => parse(k).toLocaleDateString("en-IN", { timeZone: "UTC", ...opts });
export const formatDayHeader = (k) => {
  const d = parse(k);
  const weekday = d.toLocaleDateString("en-US", { timeZone: "UTC", weekday: "short" });
  const month = d.toLocaleDateString("en-US", { timeZone: "UTC", month: "short" });
  const day = d.getUTCDate();
  const year = d.getUTCFullYear();
  return `${weekday} ${month} ${day} ${year}`;
};
export const toLocalInput = (iso) => { const d = new Date(iso); return `${keyOf(iso)}T${d.toLocaleTimeString("en-GB", { timeZone: TZ, hour12: false }).slice(0, 5)}`; };
export const fromLocalInput = (v) => `${v}:00+05:30`;

export function monthGrid(k) {
  const start = weekStart(monthStart(k));
  return Array.from({ length: 42 }, (_, i) => addDays(start, i));
}

export function monthGridSun(k) {
  const start = weekStartSun(monthStart(k));
  return Array.from({ length: 42 }, (_, i) => addDays(start, i));
}

export function rangeFor(view, k) {
  if (view === "year") return [`${k.slice(0, 4)}-01-01`, `${k.slice(0, 4)}-12-31`];
  if (view === "month") { const g = monthGridSun(k); return [g[0], g[41]]; }
  if (view === "week") return [weekStartSun(k), addDays(weekStartSun(k), 6)];
  if (view === "day") return [k, k];
  return [k, addDays(k, 30)];
}

export function step(view, k, dir) {
  if (view === "year") return addMonths(k, 12 * dir);
  if (view === "month") return addMonths(k, dir);
  if (view === "week") return addDays(k, 7 * dir);
  if (view === "agenda") return addDays(k, 30 * dir);
  return addDays(k, dir);
}

export function title(view, k) {
  if (view === "year") return k.slice(0, 4);
  if (view === "month") return label(k, { month: "long", year: "numeric" });
  if (view === "week") { const s = weekStartSun(k); return `${label(s, { day: "numeric", month: "short" })} – ${label(addDays(s, 6), { day: "numeric", month: "short", year: "numeric" })}`; }
  if (view === "agenda") return `${label(k, { day: "numeric", month: "short" })} – ${label(addDays(k, 30), { day: "numeric", month: "short", year: "numeric" })}`;
  return label(k, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
}

export const TYPE_COLORS = {
  Meeting: "#4F46E5",
  "Customer Meeting": "#0891B2",
  "Sales Call": "#059669",
  "Follow-up": "#2563EB",
  Task: "#D97706",
  Appointment: "#0D9488",
  "Project Deadline": "#E11D48",
  Reminder: "#7C3AED",
  Busy: "#64748B",
};

export const ACTIVITY_TYPE_STYLES = {
  Meeting: { accent: "#4F46E5", bg: "#EEF2FF", text: "#312E81", dot: "#4F46E5" },
  "Customer Meeting": { accent: "#0891B2", bg: "#ECFEFF", text: "#155E75", dot: "#0891B2" },
  "Sales Call": { accent: "#059669", bg: "#ECFDF5", text: "#065F46", dot: "#059669" },
  "Follow-up": { accent: "#2563EB", bg: "#EFF6FF", text: "#1E40AF", dot: "#2563EB" },
  Task: { accent: "#D97706", bg: "#FFFBEB", text: "#92400E", dot: "#D97706" },
  Appointment: { accent: "#0D9488", bg: "#F0FDFA", text: "#115E59", dot: "#0D9488" },
  "Project Deadline": { accent: "#E11D48", bg: "#FFF1F2", text: "#9F1239", dot: "#E11D48" },
  Reminder: { accent: "#7C3AED", bg: "#F5F3FF", text: "#5B21B6", dot: "#7C3AED" },
  Busy: { accent: "#64748B", bg: "#F1F5F9", text: "#475569", dot: "#64748B" },
};

export const MEMBER_PALETTE = [
  { accent: "#1A73E8", bg: "#E8F0FE", text: "#174EA6", dot: "#1A73E8" },
  { accent: "#0B8043", bg: "#E6F4EA", text: "#0D652D", dot: "#0B8043" },
  { accent: "#8E24AA", bg: "#F3E8FD", text: "#6A1B9A", dot: "#8E24AA" },
  { accent: "#D50000", bg: "#FCE8E6", text: "#A50E0E", dot: "#D50000" },
  { accent: "#EF6C00", bg: "#FEF7E0", text: "#B06000", dot: "#EF6C00" },
  { accent: "#00897B", bg: "#E4F7FB", text: "#00695C", dot: "#00897B" },
  { accent: "#3949AB", bg: "#E8EAF6", text: "#283593", dot: "#3949AB" },
  { accent: "#C2185B", bg: "#FCE4EC", text: "#880E4F", dot: "#C2185B" },
  { accent: "#616161", bg: "#F1F3F4", text: "#3C4043", dot: "#616161" },
  { accent: "#039BE5", bg: "#E1F5FE", text: "#01579B", dot: "#039BE5" },
];

export function buildMemberColorMap(people = []) {
  const map = {};
  (people || []).forEach((p, idx) => {
    map[p.id] = MEMBER_PALETTE[idx % MEMBER_PALETTE.length];
  });
  return map;
}

export function getEventVisualStyle(e, colorMode = "type", memberColorMap = {}) {
  if (e?.busy) return ACTIVITY_TYPE_STYLES.Busy;
  if (e?.system) return { accent: "#264494", bg: "#EEF2FF", text: "#262262", dot: "#264494" };
  if (colorMode === "member" && e?.assigned_to && memberColorMap[e.assigned_to]) {
    return memberColorMap[e.assigned_to];
  }
  return ACTIVITY_TYPE_STYLES[e?.activity_type] || ACTIVITY_TYPE_STYLES.Meeting;
}

export function ownerShortName(name) {
  if (!name) return "";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0];
  return `${parts[0]} ${parts[1][0]}.`;
}

export function formatTimeRange(e) {
  if (!e) return "";
  if (e.all_day) return "All day";
  if (!e.start_at) return "";
  if (!e.end_at || e.end_at === e.start_at) return timeOf(e.start_at);
  return `${timeOf(e.start_at)} – ${timeOf(e.end_at)}`;
}

export function currentTimeMinutesIST() {
  const parts = new Date()
    .toLocaleTimeString("en-GB", { timeZone: TZ, hour12: false })
    .split(":");
  return Number(parts[0]) * 60 + Number(parts[1]);
}

export function layoutTimedEvents(dayEvents, dayKey, minHour = 0, maxHour = 24) {
  const items = (dayEvents || [])
    .filter((e) => !e.all_day && e.start_at)
    .map((e) => {
      const s = keyOf(e.start_at) < dayKey ? minHour : Math.max(hourOf(e.start_at), minHour);
      const rawEnd = e.end_at ? hourOf(e.end_at) : s + 0.5;
      const en = keyOf(e.end_at || e.start_at) > dayKey ? maxHour : Math.min(Math.max(rawEnd, s + 0.5), maxHour);
      return { event: e, start: s, end: en };
    })
    .sort((a, b) => a.start - b.start || b.end - a.end);

  const clusters = [];
  let currentCluster = [];
  let clusterEnd = -1;

  for (const item of items) {
    if (currentCluster.length === 0 || item.start < clusterEnd) {
      currentCluster.push(item);
      clusterEnd = Math.max(clusterEnd, item.end);
    } else {
      clusters.push(currentCluster);
      currentCluster = [item];
      clusterEnd = item.end;
    }
  }
  if (currentCluster.length) clusters.push(currentCluster);

  const positioned = [];
  for (const cluster of clusters) {
    const colEnds = [];
    for (const item of cluster) {
      let col = colEnds.findIndex((endVal) => endVal <= item.start);
      if (col === -1) {
        col = colEnds.length;
        colEnds.push(item.end);
      } else {
        colEnds[col] = item.end;
      }
      item.col = col;
    }
    const totalCols = Math.max(colEnds.length, 1);
    for (const item of cluster) {
      positioned.push({
        ...item,
        cols: totalCols,
      });
    }
  }
  return positioned;
}

export const TYPE_BADGE_CLASSES = {
  Appointment: "bg-teal-50 text-teal-700 border-teal-200",
  Task: "bg-amber-50 text-amber-800 border-amber-200",
  "Follow-up": "bg-blue-50 text-blue-700 border-blue-200",
  Meeting: "bg-indigo-50 text-indigo-700 border-indigo-200",
  "Customer Meeting": "bg-cyan-50 text-cyan-800 border-cyan-200",
  "Sales Call": "bg-emerald-50 text-emerald-700 border-emerald-200",
  "Project Deadline": "bg-rose-50 text-rose-700 border-rose-200",
  Reminder: "bg-purple-50 text-purple-700 border-purple-200",
};

export const eventsOn = (events, k) => (events || []).filter((e) => keyOf(e.start_at) <= k && keyOf(e.end_at) >= k)
  .sort((a, b) => a.start_at.localeCompare(b.start_at));
