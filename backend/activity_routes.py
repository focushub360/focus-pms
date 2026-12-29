"""Calendar & Activities: events stored in `activities` (feeds dashboard metrics) + system meeting schedule."""
from __future__ import annotations

import csv
import io
import re
from urllib.parse import quote
import uuid
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from auth import can_approve_missed_calendar, can_edit_archive_records, get_current_user, has_permission, require_edit_archive, require_missed_calendar_approver
from core import audit, db, now_iso

router = APIRouter(prefix="/api")
IST = ZoneInfo("Asia/Kolkata")
TYPES = ["Meeting", "Customer Meeting", "Sales Call", "Follow-up", "Task", "Project Deadline", "Reminder", "Appointment"]
STATUSES = ["Planned", "In Progress", "Pending", "On Hold", "Completed", "Cancelled"]


def timeof_ist(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(IST).strftime("%d %b %I:%M %p")


def is_super_admin(user: dict) -> bool:
    return bool(user.get("is_super_admin"))


def full_view(user: dict) -> bool:
    return bool(user.get("is_super_admin")) or has_permission(user, "HOD_VIEW")


def is_second_saturday(d: date) -> bool:
    """Return True when calendar date `d` is the 2nd Saturday of its month."""
    return d.weekday() == 5 and ((d.day - 1) // 7) + 1 == 2


def is_working_day(d: date) -> bool:
    """Working days are Mon-Sat excluding the 2nd Saturday (Sunday is off)."""
    return d.weekday() < 5 or (d.weekday() == 5 and not is_second_saturday(d))


def ist_dt(d: date, h: int, m: int) -> str:
    return datetime.combine(d, time(h, m), IST).astimezone(ZoneInfo("UTC")).isoformat()


def system_events(start: date, end: date) -> list[dict]:
    out, d = [], start
    while d <= end:
        if is_working_day(d):
            out.append({
                "id": f"sys-dsm-{d}",
                "title": "Daily Sales Meet",
                "activity_type": "Meeting",
                "start_at": ist_dt(d, 10, 0),
                "end_at": ist_dt(d, 10, 30),
                "visibility": "TEAM",
                "status": "Planned",
                "system": True,
                "notes": "Mon–Sat (except 2nd Saturday), 10:00–10:30 AM IST",
            })
        d += timedelta(days=1)
    return out


def _busy(e: dict) -> dict:
    return {"id": e["id"], "title": "Busy", "busy": True, "start_at": e["start_at"], "end_at": e["end_at"], "all_day": e.get("all_day", False),
            "assigned_to": e["assigned_to"], "activity_type": "Busy", "visibility": "PRIVATE"}


def can_edit(user: dict, e: dict) -> bool:
    return e["assigned_to"] == user["id"] or e.get("created_by") == user["id"]


async def _users_lookup() -> tuple[list[dict], dict[str, dict]]:
    """Fetch non-test, non-duplicate users for metadata and owner/creator enrichment."""
    all_users = [
        u async for u in db.users.find(
            {"is_test": {"$ne": True}, "is_duplicate": {"$ne": True}},
            {
                "_id": 0,
                "id": 1,
                "name": 1,
                "email": 1,
                "department": 1,
                "team": 1,
                "designation": 1,
                "reporting_manager_id": 1,
                "data_visibility": 1,
                "is_active": 1,
                "is_archived": 1,
                "is_super_admin": 1,
            },
        )
    ]
    umap = {u["id"]: u for u in all_users}
    active_people = [
        u for u in all_users if u.get("is_active", True) and not u.get("is_archived")
    ]
    active_people.sort(key=lambda u: (u.get("name") or "").lower())
    return active_people, umap


def _enrich_event(x: dict, umap: dict[str, dict]) -> dict:
    owner = umap.get(x.get("assigned_to") or "")
    creator = umap.get(x.get("created_by") or "")
    att_names = [umap[aid]["name"] for aid in (x.get("attendee_ids") or []) if aid in umap]
    return {
        **x,
        "assigned_to_name": (owner or {}).get("name") or x.get("assigned_to_name") or "",
        "assigned_to_department": (owner or {}).get("department") or x.get("assigned_to_department") or "",
        "assigned_to_team": (owner or {}).get("team") or x.get("assigned_to_team") or "",
        "created_by_name": (creator or {}).get("name") or x.get("created_by_name") or "",
        "attendee_names": att_names,
    }


def _parse_csv_param(raw: Optional[str]) -> Optional[list[str]]:
    if not raw:
        return None
    vals = [v.strip() for v in raw.split(",") if v.strip()]
    return vals or None


def _matches_user_filter(x: dict, target_uids: Optional[set[str]]) -> bool:
    if target_uids is None:
        return True
    if not target_uids:
        return False
    if x.get("assigned_to") in target_uids:
        return True
    return bool(set(x.get("attendee_ids") or []) & target_uids)


async def _query_calendar_events(
    *,
    user: dict,
    start: str,
    end: str,
    scope: str = "mine",
    user_id: Optional[str] = None,
    user_ids: Optional[str] = None,
    department: Optional[str] = None,
    team: Optional[str] = None,
    activity_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    max_days: int = 400,
) -> tuple[date, date, list[dict], dict[str, dict]]:
    if scope not in ("mine", "team", "all"):
        raise HTTPException(status_code=400, detail="Invalid calendar scope")
    if scope == "all" and not is_super_admin(user):
        raise HTTPException(status_code=403, detail="Super Admin access is required for All Team calendar visibility")
    try:
        s, e = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid start or end date")
    if e < s:
        raise HTTPException(status_code=400, detail="End date must be on or after start date")
    if (e - s).days > max_days:
        raise HTTPException(status_code=400, detail="Range too large")

    _, umap = await _users_lookup()

    if user_ids == "__NONE__":
        return s, e, [], umap

    target_uids: Optional[set[str]] = None
    parsed_uids = _parse_csv_param(user_ids)
    if parsed_uids:
        target_uids = set(parsed_uids)
    elif user_id:
        target_uids = {user_id.strip()}

    dept_filter = (department or "").strip()
    team_filter = (team or "").strip()
    if (dept_filter or team_filter) and (scope == "all" or full_view(user)):
        matched_dept_uids = {
            uid
            for uid, u in umap.items()
            if (not dept_filter or (u.get("department") or "").strip().lower() == dept_filter.lower())
            and (not team_filter or (u.get("team") or "").strip().lower() == team_filter.lower())
        }
        target_uids = matched_dept_uids if target_uids is None else (target_uids & matched_dept_uids)

    type_list = _parse_csv_param(activity_type)
    status_list = _parse_csv_param(status)

    rs, re_ = ist_dt(s, 0, 0), ist_dt(e + timedelta(days=1), 0, 0)
    flt: dict = {"start_at": {"$lt": re_}, "end_at": {"$gte": rs}, "is_deleted": {"$ne": True}}
    if type_list:
        flt["activity_type"] = {"$in": type_list}
    if status_list:
        flt["status"] = {"$in": status_list}

    rows = [x async for x in db.activities.find(flt, {"_id": 0}).sort("start_at", 1)]
    mine = lambda x: x.get("assigned_to") == user["id"] or user["id"] in (x.get("attendee_ids") or []) or x.get("created_by") == user["id"]  # noqa: E731
    q_lower = (q or "").strip().lower()

    out: list[dict] = []
    for x in rows:
        if not _matches_user_filter(x, target_uids):
            continue

        if (scope == "all" and is_super_admin(user)) or mine(x) or (full_view(user) and scope == "team"):
            item = _enrich_event(x, umap)
        elif scope == "team":
            if x.get("visibility") == "TEAM":
                item = _enrich_event(x, umap)
            else:
                b = _busy(x)
                owner = umap.get(x.get("assigned_to") or "")
                b["assigned_to_name"] = (owner or {}).get("name") or ""
                item = b
        elif x.get("visibility") == "TEAM" and user["id"] in (x.get("attendee_ids") or []):
            item = _enrich_event(x, umap)
        else:
            continue

        # Apply text/type/status filters AFTER visibility resolution so private Busy blocks do not leak details
        if item.get("busy"):
            if q_lower or type_list or status_list:
                continue
        else:
            if type_list and item.get("activity_type") not in type_list:
                continue
            if status_list and item.get("status") not in status_list:
                continue
            if q_lower:
                haystack = " ".join(
                    str(item.get(k) or "")
                    for k in ("title", "activity_type", "notes", "outcome", "location", "assigned_to_name", "assigned_to_department", "status")
                ).lower()
                if q_lower not in haystack:
                    continue

        out.append(item)

    return s, e, out, umap


@router.get("/calendar/meta")
async def calendar_meta(user: dict = Depends(get_current_user)):
    active_people, _ = await _users_lookup()
    people = [
        {
            "id": u["id"],
            "name": u["name"],
            "department": u.get("department") or "",
            "team": u.get("team") or "",
            "designation": u.get("designation") or "",
            "is_super_admin": bool(u.get("is_super_admin")),
        }
        for u in active_people
    ]
    departments = sorted({p["department"].strip() for p in people if p["department"].strip()})
    teams = sorted({p["team"].strip() for p in people if p["team"].strip()})
    super_admin = is_super_admin(user)
    return {
        "types": TYPES,
        "statuses": STATUSES,
        "people": people,
        "departments": departments,
        "teams": teams,
        "full_view": full_view(user),
        "is_super_admin": super_admin,
        "all_team_access": super_admin,
        "can_export": super_admin,
    }


@router.get("/calendar/events")
async def list_events(
    start: str,
    end: str,
    scope: str = "mine",
    user_id: Optional[str] = None,
    user_ids: Optional[str] = None,
    department: Optional[str] = None,
    team: Optional[str] = None,
    activity_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    include_system: bool = True,
    user: dict = Depends(get_current_user),
):
    s, e, out, _ = await _query_calendar_events(
        user=user,
        start=start,
        end=end,
        scope=scope,
        user_id=user_id,
        user_ids=user_ids,
        department=department,
        team=team,
        activity_type=activity_type,
        status=status,
        q=q,
        max_days=400,
    )
    # Trigger real-time missed-activity notification detection for current user's open tasks
    await detect_missed_calendar_activities(user_id=user["id"])

    sys_out: list[dict] = []
    if include_system and user_ids != "__NONE__":
        type_list = _parse_csv_param(activity_type)
        status_list = _parse_csv_param(status)
        q_lower = (q or "").strip().lower()
        for se in system_events(s, e):
            if type_list and se["activity_type"] not in type_list:
                continue
            if status_list and se["status"] not in status_list:
                continue
            if q_lower and q_lower not in f"{se['title']} {se['activity_type']} {se.get('notes', '')}".lower():
                continue
            sys_out.append(se)

    return out + sys_out


def _fmt_ist_date(doc: dict) -> str:
    cd = (doc.get("calendar_date") or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", cd):
        return cd
    sa = doc.get("start_at") or ""
    if sa:
        try:
            return datetime.fromisoformat(sa).astimezone(IST).date().isoformat()
        except ValueError:
            pass
    return ""


def _fmt_ist_time(iso: Optional[str], all_day: bool = False) -> str:
    if all_day:
        return "All Day"
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(IST).strftime("%I:%M %p")
    except ValueError:
        return ""


def _fmt_ist_timestamp(iso: Optional[str]) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(IST).strftime("%Y-%m-%d %I:%M %p IST")
    except ValueError:
        return str(iso)


@router.get("/calendar/export")
async def export_calendar(
    start: str,
    end: str,
    format: str = "xlsx",
    scope: str = "all",
    user_id: Optional[str] = None,
    user_ids: Optional[str] = None,
    department: Optional[str] = None,
    team: Optional[str] = None,
    activity_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    if not is_super_admin(user):
        raise HTTPException(status_code=403, detail="Only Super Admin can download calendar and activity data")
    fmt = (format or "xlsx").strip().lower()
    if fmt not in ("csv", "xlsx", "pdf"):
        raise HTTPException(status_code=400, detail="Unsupported export format. Allowed: csv, xlsx, pdf")

    s, e, events, umap = await _query_calendar_events(
        user=user,
        start=start,
        end=end,
        scope=scope,
        user_id=user_id,
        user_ids=user_ids,
        department=department,
        team=team,
        activity_type=activity_type,
        status=status,
        q=q,
        max_days=730,
    )

    headers = [
        "Date",
        "Start Time",
        "End Time",
        "Activity / Task Title",
        "Description / Notes",
        "Employee Name",
        "Department/Team",
        "Activity Type",
        "Status",
        "Created By",
        "Last Updated",
    ]

    rows: list[list[str]] = []
    for ev in events:
        dept = (ev.get("assigned_to_department") or "").strip()
        tm = (ev.get("assigned_to_team") or "").strip()
        if dept and tm and dept != tm:
            dept_team = f"{dept} / {tm}"
        else:
            dept_team = dept or tm

        notes_val = (ev.get("notes") or "").strip()
        outcome_val = (ev.get("outcome") or "").strip()
        if notes_val and outcome_val and outcome_val not in notes_val:
            desc = f"{notes_val} | Outcome: {outcome_val}"
        else:
            desc = notes_val or outcome_val

        rows.append([
            _fmt_ist_date(ev),
            _fmt_ist_time(ev.get("start_at"), bool(ev.get("all_day"))),
            _fmt_ist_time(ev.get("end_at"), bool(ev.get("all_day"))),
            ev.get("title") or "",
            desc,
            ev.get("assigned_to_name") or "",
            dept_team,
            ev.get("activity_type") or "",
            ev.get("status") or "",
            ev.get("created_by_name") or "",
            _fmt_ist_timestamp(ev.get("updated_at") or ev.get("created_at")),
        ])

    scope_labels = {"all": "All Team", "team": "Department / Team", "mine": "Own Calendar"}
    filter_parts = [f"Date Range: {s.isoformat()} to {e.isoformat()}", f"Scope: {scope_labels.get(scope, scope)}"]
    if user_ids == "__NONE__":
        filter_parts.append("Employees: None selected")
    elif user_ids:
        names = [umap[uid]["name"] for uid in _parse_csv_param(user_ids) or [] if uid in umap]
        if names:
            filter_parts.append(f"Employees: {', '.join(names)}")
    elif user_id and user_id in umap:
        filter_parts.append(f"Employee: {umap[user_id]['name']}")
    if department:
        filter_parts.append(f"Department: {department}")
    if team:
        filter_parts.append(f"Team: {team}")
    if activity_type:
        filter_parts.append(f"Activity Type: {activity_type}")
    if status:
        filter_parts.append(f"Status: {status}")
    if q and q.strip():
        filter_parts.append(f"Search: {q.strip()}")
    filter_parts.append(f"Records: {len(rows)}")
    filter_summary = " | ".join(filter_parts)

    filename = f"TaskBoard_Calendar_{s.isoformat()}_to_{e.isoformat()}.{fmt}"

    await audit(
        user,
        "CALENDAR_DATA_EXPORTED",
        "calendar",
        f"{s.isoformat()}:{e.isoformat()}",
        details={
            "format": fmt,
            "scope": scope,
            "start": s.isoformat(),
            "end": e.isoformat(),
            "record_count": len(rows),
            "filters": {
                "user_id": user_id,
                "user_ids": user_ids,
                "department": department,
                "team": team,
                "activity_type": activity_type,
                "status": status,
                "q": q,
            },
        },
    )

    if fmt == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["TaskBoard — Calendar & Activities Export"])
        writer.writerow([filter_summary])
        writer.writerow([])
        writer.writerow(headers)
        writer.writerows(rows)
        return Response(
            content="\ufeff" + out.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "Calendar Activities"
        ws.append(["TaskBoard — Calendar & Activities Export"])
        ws["A1"].font = Font(bold=True, size=13, color="262262")
        ws.append([filter_summary])
        ws["A2"].font = Font(italic=True, size=10, color="475569")
        ws.append([])
        ws.append(headers)

        header_fill = PatternFill(start_color="262262", end_color="262262", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF", size=10)
        for cell in ws[4]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")

        for r in rows:
            ws.append(r)

        ws.freeze_panes = "A5"
        for idx, col_title in enumerate(headers, start=1):
            max_len = len(col_title)
            for row_idx in range(5, ws.max_row + 1):
                val = str(ws.cell(row=row_idx, column=idx).value or "")
                max_len = max(max_len, min(len(val), 48))
                ws.cell(row=row_idx, column=idx).alignment = Alignment(vertical="top", wrap_text=True)
            ws.column_dimensions[get_column_letter(idx)].width = max(max_len + 4, 12)

        buf = io.BytesIO()
        wb.save(buf)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # PDF export
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    pdf_rows = [headers] + [
        [Paragraph(str(cell or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), styles["BodyText"]) if i in (3, 4) else str(cell or "") for i, cell in enumerate(r)]
        for r in rows
    ]
    styles["BodyText"].fontSize = 6.5
    styles["BodyText"].leading = 8
    tbl = Table(pdf_rows, repeatRows=1, colWidths=[52, 46, 46, 110, 130, 75, 75, 65, 48, 65, 72])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#262262")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
    ]))
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=22, bottomMargin=20, title="TaskBoard Calendar Export").build([
        Paragraph("TaskBoard — Calendar &amp; Activities Export", styles["Title"]),
        Paragraph(filter_summary, styles["Normal"]),
        Spacer(1, 8),
        tbl,
    ])
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class RecurrenceIn(BaseModel):
    freq: str = Field(pattern="^(WEEKLY|MONTHLY)$")
    until: str
    interval: int = Field(default=1, ge=1, le=4)


def _shift(dt: datetime, freq: str, k: int) -> datetime:
    if freq == "WEEKLY":
        return dt + timedelta(weeks=k)
    m = dt.month - 1 + k
    y, m = dt.year + m // 12, m % 12 + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return dt.replace(year=y, month=m, day=min(dt.day, last))


class EventIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    activity_type: str
    start_at: str
    end_at: str
    all_day: bool = False
    visibility: str = "PRIVATE"
    status: str = "Planned"
    priority: Optional[str] = "Normal"
    due_date: Optional[str] = None
    due_time: Optional[str] = None
    timeframe: Optional[str] = None
    calendar_date: Optional[str] = None
    metric_target: Optional[int] = None
    metric_current: Optional[int] = None
    target_note: Optional[str] = None
    assigned_to: Optional[str] = None
    attendee_ids: list[str] = Field(default_factory=list)
    location: str = ""
    notes: str = ""
    outcome: str = ""
    lead_id: Optional[str] = None
    account_id: Optional[str] = None
    opportunity_id: Optional[str] = None
    reminder_minutes: Optional[int] = Field(default=None, ge=0, le=10080)
    recurrence: Optional[RecurrenceIn] = None


class TaskProgressIn(BaseModel):
    status: Optional[str] = None
    metric_current: Optional[int] = None
    metric_target: Optional[int] = None


def _validate(p: EventIn) -> None:
    if p.activity_type not in TYPES or p.status not in STATUSES or p.visibility not in ("TEAM", "PRIVATE"):
        raise HTTPException(status_code=400, detail="Invalid type, status or visibility")
    try:
        sa, ea = datetime.fromisoformat(p.start_at), datetime.fromisoformat(p.end_at)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date/time")
    if ea < sa:
        raise HTTPException(status_code=400, detail="End must be after start")


async def _norm(p: EventIn, user: dict, current_owner: Optional[str] = None) -> dict:
    d = p.model_dump(exclude={"recurrence"})
    owner = d.pop("assigned_to") or current_owner or user["id"]
    if owner not in (user["id"], current_owner) and not full_view(user):
        raise HTTPException(status_code=403, detail="You can only create activities for yourself")
    d["start_at"] = datetime.fromisoformat(p.start_at).astimezone(ZoneInfo("UTC")).isoformat()
    d["end_at"] = datetime.fromisoformat(p.end_at).astimezone(ZoneInfo("UTC")).isoformat()
    d["assigned_to"] = owner
    d["attendee_ids"] = sorted(set(p.attendee_ids) - {owner})
    return d


@router.post("/calendar/events")
async def create_event(payload: EventIn, user: dict = Depends(get_current_user)):
    _validate(payload)
    base = await _norm(payload, user)
    act_date = _date_of_activity({**base, "calendar_date": payload.calendar_date})
    if payload.activity_type == "Task":
        base["calendar_date"] = act_date
        await _ensure_date_writable({"id": base["assigned_to"]}, act_date)
    rec = payload.recurrence
    sa, ea = datetime.fromisoformat(base["start_at"]), datetime.fromisoformat(base["end_at"])
    starts = [sa]
    series_id = None
    if rec:
        until = datetime.combine(date.fromisoformat(rec.until[:10]), time(23, 59), IST)
        k = rec.interval
        while len(starts) < 60 and _shift(sa, rec.freq, k) <= until:
            starts.append(_shift(sa, rec.freq, k))
            k += rec.interval
        if len(starts) < 2:
            raise HTTPException(status_code=400, detail="Repeat-until date must allow at least two occurrences")
        series_id = str(uuid.uuid4())
    docs = []
    for st in starts:
        ev_date = st.astimezone(IST).date().isoformat() if not payload.calendar_date or len(starts) > 1 else act_date
        docs.append({
            "id": str(uuid.uuid4()),
            **base,
            "calendar_date": ev_date,
            "start_at": st.isoformat(),
            "end_at": (st + (ea - sa)).isoformat(),
            "series_id": series_id,
            "recurrence": rec.model_dump() if rec else None,
            "created_by": user["id"],
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "completed_at": now_iso() if payload.status == "Completed" else None,
        })
    await db.activities.insert_many(docs)
    for d in docs:
        d.pop("_id", None)
    if payload.activity_type == "Task":
        await _touch_report_modified(base["assigned_to"], act_date)
    await audit(user, "ACTIVITY_CREATED", "activity", docs[0]["id"], new={"title": base["title"], "type": base["activity_type"], "start_at": docs[0]["start_at"],
                                                                         "occurrences": len(docs), "series_id": series_id})
    return docs[0]


@router.patch("/calendar/events/{eid}")
async def update_event(eid: str, payload: EventIn, scope: str = "this", user: dict = Depends(require_edit_archive())):
    old = await db.activities.find_one({"id": eid}, {"_id": 0})
    if not old:
        raise HTTPException(status_code=404, detail="Activity not found")
    if old.get("source_type") == "LEAD_FOLLOWUP":
        raise HTTPException(status_code=400, detail="Lead follow-up activities are managed from the Lead record")
    _validate(payload)
    d = await _norm(payload, user, old["assigned_to"])
    if not d.get("calendar_date"):
        d["calendar_date"] = datetime.fromisoformat(d["start_at"]).astimezone(IST).date().isoformat()
    d["updated_at"] = now_iso()
    if d["start_at"] != old["start_at"] or d.get("reminder_minutes") != old.get("reminder_minutes"):
        d["reminder_sent"] = False
    if scope == "series" and old.get("series_id"):
        delta = datetime.fromisoformat(d["start_at"]) - datetime.fromisoformat(old["start_at"])
        dur = datetime.fromisoformat(d["end_at"]) - datetime.fromisoformat(d["start_at"])
        common = {k: v for k, v in d.items() if k not in ("start_at", "end_at", "status", "outcome")}
        n = 0
        async for o in db.activities.find({"series_id": old["series_id"], "status": {"$ne": "Completed"}}, {"_id": 0}):
            st = datetime.fromisoformat(o["start_at"]) + delta
            await db.activities.update_one({"id": o["id"]}, {"$set": {**common, "start_at": st.isoformat(), "end_at": (st + dur).isoformat()}})
            n += 1
        await audit(user, "ACTIVITY_SERIES_UPDATED", "activity", old["series_id"], details={"occurrences": n}, new={"title": d["title"]})
        return await db.activities.find_one({"id": eid}, {"_id": 0})
    if d["status"] == "Completed" and old.get("status") != "Completed":
        d["completed_at"] = now_iso()
    if old.get("series_id"):
        d["series_exception"] = True
    await db.activities.update_one({"id": eid}, {"$set": d})
    changed = {k: old.get(k) for k in d if k != "updated_at" and old.get(k) != d[k]}
    await audit(user, "ACTIVITY_UPDATED", "activity", eid, previous=changed, new={k: d[k] for k in changed})
    return await db.activities.find_one({"id": eid}, {"_id": 0})


@router.patch("/calendar/events/{eid}/task-progress")
async def update_task_progress(eid: str, payload: TaskProgressIn, user: dict = Depends(get_current_user)):
    old = await db.activities.find_one({"id": eid}, {"_id": 0})
    if not old:
        raise HTTPException(status_code=404, detail="Activity not found")
    if not can_edit(user, old) and not full_view(user):
        raise HTTPException(status_code=403, detail="Not authorized to edit this")
    act_date = _date_of_activity(old)
    owner_uid = old.get("assigned_to") or user["id"]
    if old.get("activity_type") == "Task" or old.get("metric_target") is not None:
        await _ensure_date_writable({"id": owner_uid}, act_date)

    ts = now_iso()
    up = {"updated_at": ts}
    if payload.status:
        if payload.status not in STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status. Allowed: {', '.join(STATUSES)}",
            )
        up["status"] = payload.status
        if payload.status == "Completed":
            up["completed_at"] = old.get("completed_at") or ts
        else:
            up["completed_at"] = None
    if payload.metric_current is not None:
        up["metric_current"] = payload.metric_current
    if payload.metric_target is not None:
        up["metric_target"] = payload.metric_target
    await db.activities.update_one({"id": eid}, {"$set": up})
    if old.get("activity_type") == "Task" or old.get("metric_target") is not None:
        await _touch_report_modified(owner_uid, act_date)
    await audit(
        user,
        "DAILY_TASK_PROGRESS_UPDATED",
        "activity",
        eid,
        details={"date": act_date, "title": old.get("title")},
        previous={"status": old.get("status"), "metric_current": old.get("metric_current")},
        new={k: up[k] for k in up if k != "updated_at"},
    )
    return await db.activities.find_one({"id": eid}, {"_id": 0})


@router.delete("/calendar/events/{eid}")
async def delete_event(eid: str, scope: str = "this", user: dict = Depends(require_edit_archive())):
    old = await db.activities.find_one({"id": eid}, {"_id": 0})
    if not old:
        raise HTTPException(status_code=404, detail="Activity not found")
    if old.get("source_type") == "LEAD_FOLLOWUP":
        raise HTTPException(status_code=400, detail="Lead follow-up activities are managed from the Lead record")
    if scope == "series" and old.get("series_id"):
        res = await db.activities.delete_many({"series_id": old["series_id"], "status": {"$ne": "Completed"}})
        await audit(user, "ACTIVITY_SERIES_DELETED", "activity", old["series_id"], details={"deleted": res.deleted_count, "title": old["title"]})
        return {"ok": True, "deleted": res.deleted_count}
    if old.get("status") == "Completed":
        raise HTTPException(status_code=400, detail="Completed activities count toward KPIs and cannot be deleted; cancel instead")
    await db.activities.delete_one({"id": eid})
    await audit(user, "ACTIVITY_DELETED", "activity", eid, previous={"title": old["title"], "start_at": old["start_at"]})
    return {"ok": True, "deleted": 1}


# ──────────────── DATE-WISE 11:00 PM IST DAILY REPORTING & APPROVAL ENGINE ────────────────
def _now_ist() -> datetime:
    return datetime.now(IST)


def _date_deadline_ist(date_str: str) -> datetime:
    return datetime.combine(date.fromisoformat(date_str[:10]), time(23, 0, 0), IST)


def _date_of_activity(doc: dict) -> str:
    cd = (doc.get("calendar_date") or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", cd):
        return cd
    sa = doc.get("start_at") or ""
    if sa:
        try:
            return datetime.fromisoformat(sa).astimezone(IST).date().isoformat()
        except ValueError:
            pass
    return _now_ist().date().isoformat()


async def _append_report_audit(user_id: str, activity_date: str, event: dict, updates: Optional[dict] = None) -> None:
    ts = now_iso()
    existing = await db.daily_calendar_reports.find_one(
        {"user_id": user_id, "activity_date": activity_date},
        {"_id": 0},
    )
    if existing:
        set_fields = {"updated_at": ts, **(updates or {})}
        await db.daily_calendar_reports.update_one(
            {"user_id": user_id, "activity_date": activity_date},
            {"$set": set_fields, "$push": {"audit_trail": {**event, "at": ts}}},
        )
    else:
        doc = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "activity_date": activity_date,
            "status": "Draft",
            "deadline_ist": _date_deadline_ist(activity_date).isoformat(),
            "created_at": ts,
            "last_modified_at": ts,
            "updated_at": ts,
            **(updates or {}),
            "audit_trail": [{**event, "at": ts}],
        }
        await db.daily_calendar_reports.insert_one(doc)


async def _touch_report_modified(user_id: str, activity_date: str) -> None:
    ts = now_iso()
    existing = await db.daily_calendar_reports.find_one(
        {"user_id": user_id, "activity_date": activity_date},
        {"_id": 0},
    )
    if existing:
        await db.daily_calendar_reports.update_one(
            {"user_id": user_id, "activity_date": activity_date},
            {"$set": {"last_modified_at": ts, "updated_at": ts}},
        )
    else:
        await db.daily_calendar_reports.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "activity_date": activity_date,
            "status": "Draft",
            "deadline_ist": _date_deadline_ist(activity_date).isoformat(),
            "created_at": ts,
            "last_modified_at": ts,
            "updated_at": ts,
            "audit_trail": [{"action": "REPORT_CREATED", "at": ts}],
        })


async def _get_date_report_state(user_id: str, activity_date: str, now_ist: Optional[datetime] = None) -> dict:
    cur_ist = now_ist or _now_ist()
    deadline_dt = _date_deadline_ist(activity_date)
    report = await db.daily_calendar_reports.find_one(
        {"user_id": user_id, "activity_date": activity_date},
        {"_id": 0},
    )
    subs = [
        s async for s in db.daily_task_submissions.find(
            {"user_id": user_id, "date": activity_date},
            {"_id": 0},
        ).sort("submitted_at", -1)
    ]
    latest_sub = subs[0] if subs else None
    reqs = [
        r async for r in db.calendar_late_approvals.find(
            {"user_id": user_id, "activity_date": activity_date},
            {"_id": 0},
        ).sort("requested_at", -1)
    ]
    latest_req = reqs[0] if reqs else None

    if (report and report.get("status") == "Late Submitted") or (latest_req and latest_req.get("status") == "CONSUMED"):
        status = "Late Submitted"
        editable = False
        can_submit = False
        can_req = False
    elif report and report.get("status") == "Submitted":
        status = "Submitted"
        editable = False
        can_submit = False
        can_req = False
    elif latest_sub and not (report and report.get("status") == "Approved"):
        status = "Submitted"
        editable = False
        can_submit = False
        can_req = False
    elif latest_req and latest_req.get("status") == "APPROVED":
        status = "Approved"
        editable = True
        can_submit = True
        can_req = False
    elif report and report.get("status") == "Approved":
        status = "Approved"
        editable = True
        can_submit = True
        can_req = False
    elif cur_ist < deadline_dt:
        status = "Draft"
        editable = True
        can_submit = True
        can_req = False
    elif latest_req and latest_req.get("status") == "PENDING":
        status = "Approval Requested"
        editable = False
        can_submit = False
        can_req = False
    elif latest_req and latest_req.get("status") == "REJECTED":
        status = "Rejected"
        editable = False
        can_submit = False
        can_req = True
    else:
        status = "Deadline Missed"
        editable = False
        can_submit = False
        can_req = True

    return {
        "activity_date": activity_date,
        "status": status,
        "deadline_ist": deadline_dt.isoformat(),
        "editable": editable,
        "can_submit": can_submit,
        "can_request_approval": can_req,
        "submitted_at": (report or {}).get("submitted_at") or (latest_sub or {}).get("submitted_at"),
        "late_submitted_at": (report or {}).get("late_submitted_at"),
        "deadline_missed_at": (report or {}).get("deadline_missed_at"),
        "approval_request": latest_req,
        "approval_history": reqs,
    }


async def _ensure_date_writable(user: dict, activity_date: str) -> dict:
    state = await _get_date_report_state(user["id"], activity_date)
    if not state["editable"]:
        st = state["status"]
        if st in ("Submitted", "Late Submitted"):
            raise HTTPException(
                status_code=403,
                detail=f"Daily report for {activity_date} is {st} and locked. Request an authorised approver to reopen if changes are needed.",
            )
        if st == "Approval Requested":
            raise HTTPException(
                status_code=403,
                detail=f"Reporting deadline missed for {activity_date}. Late approval request is pending decision from Manoj Mohan or Kiran Kulkarni.",
            )
        raise HTTPException(
            status_code=403,
            detail=f"Reporting deadline (11:00 PM IST) passed for {activity_date} ({st}). Request approval from Manoj Mohan or Kiran Kulkarni to unlock.",
        )
    return state


# ──────────────── DAILY TASK PROGRESS SUBMISSION (SRD + 11 PM IST PRD) ────────────────
class TaskSubmitItemIn(BaseModel):
    task_id: str
    description: str = Field(min_length=1, max_length=300)
    timeframe: Optional[str] = None
    priority: str = "Normal"
    target_note: Optional[str] = None
    completed: bool = False


class TaskSubmissionIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    tasks: list[TaskSubmitItemIn] = Field(default_factory=list)


@router.get("/calendar/tasks/submissions")
async def list_task_submissions(
    date: str,
    user_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    uid = user_id or user["id"]
    if uid != user["id"] and not full_view(user):
        raise HTTPException(status_code=403, detail="Not authorised to view another employee's task submissions")
    history = [
        s async for s in db.daily_task_submissions.find(
            {"user_id": uid, "date": date},
            {"_id": 0},
        ).sort("submitted_at", -1)
    ]
    report_state = await _get_date_report_state(uid, date)
    return {
        "date": date,
        "user_id": uid,
        "latest": history[0] if history else None,
        "history": history,
        "report_state": report_state,
    }


@router.get("/calendar/tasks/submissions/review")
async def review_task_submissions(
    date: Optional[str] = None,
    user_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    flt: dict = {}
    if date:
        flt["date"] = date
    if not full_view(user):
        flt["user_id"] = user["id"]
    elif user_id:
        flt["user_id"] = user_id
    return [s async for s in db.daily_task_submissions.find(flt, {"_id": 0}).sort("submitted_at", -1).limit(200)]


def _parse_task_deadline_ist(
    timeframe: Optional[str],
    due_date: Optional[str] = None,
    due_time: Optional[str] = None,
    fallback_date: str = "",
    start_at: Optional[str] = None,
) -> Optional[datetime]:
    """Parse a task's due date/time into an IST-aware datetime."""
    tf = (timeframe or "").strip()
    m_full = re.match(r"^(\d{4}-\d{2}-\d{2})[\sT]+(\d{1,2}:\d{2})(?::(\d{2}))?\s*(am|pm)?", tf, re.I)
    if m_full:
        d_str, hm, sec_s, ampm = m_full.groups()
        hh, mm = [int(x) for x in hm.split(":")]
        if ampm:
            if ampm.lower() == "pm" and hh < 12:
                hh += 12
            elif ampm.lower() == "am" and hh == 12:
                hh = 0
        try:
            return datetime.combine(date.fromisoformat(d_str), time(hh, mm, int(sec_s or 0)), IST)
        except ValueError:
            pass

    d_part = (due_date or fallback_date or "").strip()[:10]
    t_part = (due_time or tf or "").strip()
    m_tm = re.match(r"^(\d{1,2}):(\d{2})\s*(am|pm)?$", t_part, re.I)
    if d_part and m_tm:
        hh, mm, ampm = int(m_tm.group(1)), int(m_tm.group(2)), m_tm.group(3)
        if ampm:
            if ampm.lower() == "pm" and hh < 12:
                hh += 12
            elif ampm.lower() == "am" and hh == 12:
                hh = 0
        try:
            return datetime.combine(date.fromisoformat(d_part), time(hh, mm), IST)
        except ValueError:
            pass

    if start_at:
        try:
            return datetime.fromisoformat(start_at).astimezone(IST)
        except ValueError:
            pass
    return None


async def _create_cal_notif(user_id: str, kind: str, title: str, link: str, dedupe_key: str) -> None:
    if await db.notifications.find_one({"dedupe_key": dedupe_key}):
        return
    await db.notifications.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": kind,
        "title": title,
        "link": link,
        "read": False,
        "dedupe_key": dedupe_key,
        "at": now_iso(),
        "email_status": None,
    })


async def _approver_and_superadmin_users() -> list[dict]:
    users = [
        u async for u in db.users.find(
            {"is_active": True, "is_archived": {"$ne": True}, "is_test": {"$ne": True}},
            {"_id": 0, "password_hash": 0},
        )
    ]
    out = []
    for u in users:
        if can_approve_missed_calendar(u):
            out.append(u)
    return out


async def _notify_missed_date(emp_user: dict, activity_date: str, title_summary: str) -> None:
    """Notify employee, Manoj Mohan, and Kiran Kulkarni (Super Admin) when a reporting date misses 11:00 PM IST."""
    emp_id = emp_user["id"]
    emp_name = emp_user.get("name") or "Employee"
    await _create_cal_notif(
        emp_id,
        "CALENDAR_MISSED",
        f"Reporting deadline missed (11:00 PM IST) for {activity_date}: {title_summary}",
        f"/app/calendar?date={activity_date}",
        f"cal-missed-date:{activity_date}:{emp_id}",
    )
    for mgr in await _approver_and_superadmin_users():
        if mgr["id"] == emp_id:
            continue
        await _create_cal_notif(
            mgr["id"],
            "CALENDAR_MISSED",
            f"Missed daily report by {emp_name} ({activity_date}): {title_summary}",
            f"/app/calendar?date={activity_date}&tab=approvals",
            f"cal-missed-date:{activity_date}:{emp_id}:{mgr['id']}",
        )


async def detect_missed_calendar_activities(user_id: Optional[str] = None) -> list[dict]:
    """Identify unsubmitted reporting dates past 11:00 PM IST and emit notifications once."""
    now_ist = _now_ist()
    flt: dict = {"activity_type": "Task", "is_deleted": {"$ne": True}}
    if user_id:
        flt["assigned_to"] = user_id

    tasks = [t async for t in db.activities.find(flt, {"_id": 0})]
    users_map = {
        u["id"]: u async for u in db.users.find({"is_active": True}, {"_id": 0, "password_hash": 0})
    }

    grouped: dict[tuple[str, str], list[dict]] = {}
    for t in tasks:
        uid = t.get("assigned_to")
        emp = users_map.get(uid)
        if not emp or emp.get("is_test") or emp.get("is_duplicate"):
            continue
        act_date = _date_of_activity(t)
        if not act_date:
            continue
        grouped.setdefault((uid, act_date), []).append(t)

    missed_dates: list[dict] = []
    for (uid, act_date), day_tasks in grouped.items():
        emp = users_map[uid]
        deadline_dt = _date_deadline_ist(act_date)
        if now_ist < deadline_dt:
            continue
        state = await _get_date_report_state(uid, act_date, now_ist=now_ist)
        if state["status"] in ("Submitted", "Late Submitted", "Approved"):
            continue
        if not state.get("deadline_missed_at"):
            await _append_report_audit(
                uid,
                act_date,
                {"action": "DEADLINE_MISSED", "by": "system", "deadline_ist": deadline_dt.isoformat()},
                updates={"status": state["status"], "deadline_missed_at": now_iso(), "locked": True},
            )
        summary = day_tasks[0].get("title") or f"{len(day_tasks)} task(s)"
        await _notify_missed_date(emp, act_date, summary)
        for t in day_tasks:
            if t.get("status") != "Completed":
                missed_dates.append({
                    "task_id": t["id"],
                    "user_id": uid,
                    "title": t.get("title"),
                    "activity_date": act_date,
                    "timeframe": f"{act_date} 23:00",
                    "deadline_ist": deadline_dt.isoformat(),
                })
    return missed_dates


@router.post("/calendar/tasks/submit")
async def submit_daily_task_progress(
    payload: TaskSubmissionIn,
    user: dict = Depends(get_current_user),
):
    valid_tasks = [t for t in payload.tasks if (t.timeframe or "").strip()]
    if not valid_tasks:
        raise HTTPException(
            status_code=400,
            detail="Add at least one valid task with a defined timeframe before submitting daily progress.",
        )

    state = await _ensure_date_writable(user, payload.date)
    now_ist = _now_ist()
    deadline_dt = _date_deadline_ist(payload.date)
    is_late_approved = state["status"] == "Approved" or now_ist >= deadline_dt

    total_tasks = len(valid_tasks)
    completed_tasks = sum(1 for t in valid_tasks if t.completed)
    uncleared_tasks = total_tasks - completed_tasks
    completion_pct = round((completed_tasks / total_tasks) * 100.0, 2)
    submitted_at = now_iso()
    final_status = "Late Submitted" if is_late_approved else "Submitted"

    # Persist checkbox completion states back on matching calendar tasks
    for t in valid_tasks:
        existing = await db.activities.find_one({"id": t.task_id}, {"_id": 0})
        if existing and (can_edit(user, existing) or full_view(user)):
            next_status = "Completed" if t.completed else "Planned"
            upd = {"status": next_status, "updated_at": submitted_at}
            upd["completed_at"] = (existing.get("completed_at") or submitted_at) if next_status == "Completed" else None
            await db.activities.update_one({"id": t.task_id}, {"$set": upd})

    doc = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "user_name": user["name"],
        "date": payload.date,
        "submission_status": final_status,
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "uncleared_tasks": uncleared_tasks,
        "completion_pct": completion_pct,
        "submitted_at": submitted_at,
        "tasks": [
            {
                "task_id": t.task_id,
                "description": t.description.strip(),
                "timeframe": (t.timeframe or "").strip(),
                "priority": t.priority or "Normal",
                "target_note": (t.target_note or "").strip() or None,
                "completed": bool(t.completed),
            }
            for t in valid_tasks
        ],
    }
    await db.daily_task_submissions.insert_one(doc)
    doc.pop("_id", None)

    consumed_ids: list[str] = []
    if is_late_approved:
        async for req in db.calendar_late_approvals.find(
            {"user_id": user["id"], "activity_date": payload.date, "status": "APPROVED"},
            {"_id": 0},
        ):
            consumed_ids.append(req["id"])
            await db.calendar_late_approvals.update_one(
                {"id": req["id"]},
                {"$set": {"status": "CONSUMED", "consumed_at": submitted_at, "submission_id": doc["id"]}},
            )

    report_updates = {
        "status": final_status,
        "locked": True,
        "submitted_at": state.get("submitted_at") or submitted_at,
        "last_modified_at": submitted_at,
        **({"late_submitted_at": submitted_at, "temporary_unlock_expired_at": submitted_at} if is_late_approved else {}),
    }
    await _append_report_audit(
        user["id"],
        payload.date,
        {
            "action": "LATE_REPORT_SUBMITTED" if is_late_approved else "REPORT_SUBMITTED",
            "by_id": user["id"],
            "by_name": user["name"],
            "completion_pct": completion_pct,
            "consumed_approval_ids": consumed_ids,
        },
        updates=report_updates,
    )

    await audit(
        user,
        "CALENDAR_LATE_REPORT_SUBMITTED" if is_late_approved else "DAILY_TASK_PROGRESS_SUBMITTED",
        "daily_task_submission",
        doc["id"],
        details={
            "date": payload.date,
            "status": final_status,
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "uncleared_tasks": uncleared_tasks,
            "completion_pct": completion_pct,
            "late_approval_ids": consumed_ids,
        },
    )

    history = [
        s async for s in db.daily_task_submissions.find(
            {"user_id": user["id"], "date": payload.date},
            {"_id": 0},
        ).sort("submitted_at", -1)
    ]
    report_state = await _get_date_report_state(user["id"], payload.date, now_ist=now_ist)
    return {"latest": doc, "history": history, "report_state": report_state}


# ──────────────── MISSED SUBMISSION APPROVAL WORKFLOW (PRD 2 Dec 2026) ────────────────
class LateApprovalRequestIn(BaseModel):
    activity_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    task_id: Optional[str] = None
    activity_details: str = Field(default="", max_length=400)
    timeframe: str = ""
    reason: str = Field(min_length=3, max_length=500)


class LateApprovalDecisionIn(BaseModel):
    decision: str = Field(pattern="^(APPROVED|REJECTED)$")
    comments: str = Field(min_length=2, max_length=500)


class ReopenReportIn(BaseModel):
    comments: str = Field(min_length=2, max_length=500)


@router.get("/calendar/missed-status")
async def calendar_missed_status(
    date: str,
    user_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    uid = user_id or user["id"]
    if uid != user["id"] and not full_view(user):
        raise HTTPException(status_code=403, detail="Not authorised")
    missed = [
        m for m in await detect_missed_calendar_activities(user_id=uid)
        if m["activity_date"] == date
    ]
    report_state = await _get_date_report_state(uid, date)
    return {
        "date": date,
        "user_id": uid,
        "report_state": report_state,
        "missed_tasks": missed,
        "approvals": report_state["approval_history"],
    }


@router.get("/calendar/missed-approvals")
async def list_missed_approvals(
    status: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    if can_approve_missed_calendar(user):
        await detect_missed_calendar_activities()
        flt: dict = {}
    else:
        await detect_missed_calendar_activities(user_id=user["id"])
        flt = {"user_id": user["id"]}
    if status:
        flt["status"] = status
    return [
        a async for a in db.calendar_late_approvals.find(flt, {"_id": 0}).sort("requested_at", -1).limit(200)
    ]


@router.post("/calendar/missed-approvals")
async def request_missed_approval(
    payload: LateApprovalRequestIn,
    user: dict = Depends(get_current_user),
):
    now_ist = _now_ist()
    state = await _get_date_report_state(user["id"], payload.activity_date, now_ist=now_ist)
    if state["status"] == "Draft":
        raise HTTPException(status_code=400, detail="Reporting deadline (11:00 PM IST) has not passed yet for this date.")
    if state["status"] in ("Submitted", "Late Submitted", "Approved"):
        raise HTTPException(status_code=400, detail=f"Cannot request late approval when date status is '{state['status']}'.")

    existing_pending = await db.calendar_late_approvals.find_one(
        {"user_id": user["id"], "activity_date": payload.activity_date, "status": "PENDING"},
        {"_id": 0},
    )
    if existing_pending:
        raise HTTPException(status_code=400, detail=f"A pending late-submission request already exists for {payload.activity_date}.")

    clean_details = (payload.activity_details or "").strip() or f"Daily activity report for {payload.activity_date}"
    req_doc = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "employee_name": user["name"],
        "employee_department": user.get("department") or "Sales & Marketing",
        "task_id": payload.task_id,
        "activity_date": payload.activity_date,
        "activity_details": clean_details,
        "timeframe": (payload.timeframe or f"{payload.activity_date} 23:00").strip(),
        "reason": payload.reason.strip(),
        "requested_at": now_iso(),
        "status": "PENDING",
        "approver_id": None,
        "approver_name": None,
        "approver_role": None,
        "approver_comments": "",
        "reviewed_at": None,
    }
    await db.calendar_late_approvals.insert_one(req_doc)
    req_doc.pop("_id", None)

    await _append_report_audit(
        user["id"],
        payload.activity_date,
        {
            "action": "APPROVAL_REQUESTED",
            "by_id": user["id"],
            "by_name": user["name"],
            "request_id": req_doc["id"],
            "reason": req_doc["reason"],
        },
        updates={"status": "Approval Requested", "last_request_id": req_doc["id"], "locked": True},
    )

    for mgr in await _approver_and_superadmin_users():
        if mgr["id"] != user["id"]:
            await _create_cal_notif(
                mgr["id"],
                "CALENDAR_LATE_REQUEST",
                f"Late submission request from {user['name']} ({payload.activity_date}): {req_doc['reason']}",
                f"/app/calendar?date={payload.activity_date}&tab=approvals",
                f"cal-req:{req_doc['id']}:{mgr['id']}",
            )

    await audit(
        user,
        "CALENDAR_LATE_SUBMISSION_REQUESTED",
        "calendar_late_approval",
        req_doc["id"],
        details={
            "activity_date": payload.activity_date,
            "task_id": payload.task_id,
            "reason": req_doc["reason"],
        },
    )
    return req_doc


@router.post("/calendar/missed-approvals/{req_id}/decide")
async def decide_missed_approval(
    req_id: str,
    payload: LateApprovalDecisionIn,
    user: dict = Depends(require_missed_calendar_approver()),
):
    req = await db.calendar_late_approvals.find_one({"id": req_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Late-submission request not found")
    if req.get("user_id") == user["id"]:
        raise HTTPException(status_code=403, detail="Employees cannot approve or reject their own late-submission requests.")
    if req.get("status") != "PENDING":
        raise HTTPException(status_code=400, detail=f"Request is already {req.get('status')}")
    if len(payload.comments.strip()) < 2:
        raise HTTPException(status_code=400, detail="Approver comments are mandatory.")

    reviewed_at = now_iso()
    approver_role = ", ".join(user.get("role_codes") or []) or ("SYSTEM_ADMINISTRATOR" if user.get("is_super_admin") else "")
    comments = payload.comments.strip()
    res = await db.calendar_late_approvals.update_one(
        {"id": req_id, "status": "PENDING"},
        {"$set": {
            "status": payload.decision,
            "approver_id": user["id"],
            "approver_name": user["name"],
            "approver_role": approver_role,
            "approver_comments": comments,
            "reviewed_at": reviewed_at,
        }},
    )
    if getattr(res, "modified_count", 1) == 0:
        raise HTTPException(status_code=400, detail="Request has already been decided")

    updated = await db.calendar_late_approvals.find_one({"id": req_id}, {"_id": 0})

    if payload.decision == "APPROVED":
        await _append_report_audit(
            req["user_id"],
            req["activity_date"],
            {
                "action": "LATE_ACCESS_GRANTED",
                "by_id": user["id"],
                "by_name": user["name"],
                "by_role": approver_role,
                "comments": comments,
                "request_id": req_id,
            },
            updates={"status": "Approved", "temporary_unlock_granted_at": reviewed_at, "temporary_unlock_by": user["name"], "locked": False},
        )
    else:
        await _append_report_audit(
            req["user_id"],
            req["activity_date"],
            {
                "action": "LATE_ACCESS_REJECTED",
                "by_id": user["id"],
                "by_name": user["name"],
                "by_role": approver_role,
                "comments": comments,
                "request_id": req_id,
            },
            updates={"status": "Rejected", "locked": True},
        )

    action_label = "CALENDAR_LATE_SUBMISSION_APPROVED" if payload.decision == "APPROVED" else "CALENDAR_LATE_SUBMISSION_REJECTED"
    status_word = "approved (date unlocked)" if payload.decision == "APPROVED" else "rejected (date remains locked)"
    await _create_cal_notif(
        req["user_id"],
        f"CALENDAR_LATE_{payload.decision}",
        f"Late submission {status_word} by {user['name']} for {req['activity_date']}: {comments}",
        f"/app/calendar?date={req['activity_date']}",
        f"cal-dec:{req_id}:{payload.decision}",
    )
    await audit(
        user,
        action_label,
        "calendar_late_approval",
        req_id,
        details={
            "employee": req.get("employee_name"),
            "activity_date": req.get("activity_date"),
            "approver_role": approver_role,
            "comments": comments,
        },
        previous={"status": "PENDING"},
        new={"status": payload.decision, "comments": comments},
    )
    return updated


@router.post("/calendar/reports/{emp_id}/{activity_date}/reopen")
async def reopen_submitted_report(
    emp_id: str,
    activity_date: str,
    payload: ReopenReportIn,
    user: dict = Depends(require_missed_calendar_approver()),
):
    if emp_id == user["id"]:
        raise HTTPException(status_code=403, detail="Employees cannot reopen their own submitted report.")
    state = await _get_date_report_state(emp_id, activity_date)
    if state["status"] not in ("Submitted", "Late Submitted"):
        raise HTTPException(status_code=400, detail=f"Only Submitted or Late Submitted reports can be reopened (currently {state['status']}).")
    ts = now_iso()
    comments = payload.comments.strip()
    approver_role = ", ".join(user.get("role_codes") or []) or "SYSTEM_ADMINISTRATOR"
    # Expire consumed status / mark report temporarily Approved for re-submission
    await _append_report_audit(
        emp_id,
        activity_date,
        {"action": "REPORT_REOPENED", "by_id": user["id"], "by_name": user["name"], "by_role": approver_role, "comments": comments},
        updates={"status": "Approved", "locked": False, "temporary_unlock_granted_at": ts, "temporary_unlock_by": user["name"]},
    )
    await db.calendar_late_approvals.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": emp_id,
        "employee_name": (await db.users.find_one({"id": emp_id}, {"name": 1}) or {}).get("name", "Employee"),
        "employee_department": (await db.users.find_one({"id": emp_id}, {"department": 1}) or {}).get("department", "Sales & Marketing"),
        "activity_date": activity_date,
        "activity_details": f"Authorised reopening for {activity_date}",
        "timeframe": f"{activity_date} 23:00",
        "reason": f"Reopened by {user['name']}: {comments}",
        "requested_at": ts,
        "status": "APPROVED",
        "approver_id": user["id"],
        "approver_name": user["name"],
        "approver_role": approver_role,
        "approver_comments": comments,
        "reviewed_at": ts,
    })
    await audit(user, "CALENDAR_REPORT_REOPENED", "daily_calendar_report", f"{emp_id}:{activity_date}", details={"comments": comments})
    return await _get_date_report_state(emp_id, activity_date)


# ──────────────── DAILY TASK REPORT: ROLE-SCOPED VIEW, COPY & WHATSAPP SHARING ────────────────
CORE_REPORT_STATUSES = ("Completed", "In Progress", "Pending", "On Hold")


def daily_report_role_scope(user: dict) -> str:
    """Resolve the employee-visibility scope for Daily Task Reports."""
    if is_super_admin(user):
        return "ALL"
    dv = (user.get("data_visibility") or "").strip().upper()
    if has_permission(user, "MANAGEMENT_BOARD_VIEW"):
        if dv in ("DEPARTMENT", "TEAM", "OWN"):
            return dv
        return "ALL"
    if has_permission(user, "HOD_VIEW"):
        if dv == "ALL":
            return "ALL"
        if dv == "TEAM":
            return "TEAM"
        return "DEPARTMENT"
    return "OWN"


def can_select_daily_report_employees(user: dict) -> bool:
    """Only Super Admin, HOD and Management can see/use the employee selector."""
    return bool(
        is_super_admin(user)
        or has_permission(user, "HOD_VIEW")
        or has_permission(user, "MANAGEMENT_BOARD_VIEW")
    )


def _reporting_subtree_ids(manager_id: str, users: list[dict]) -> set[str]:
    """Collect direct and indirect report user IDs under `manager_id` safely (cycle-proof)."""
    children: dict[str, list[str]] = {}
    for u in users:
        mid = u.get("reporting_manager_id")
        if mid:
            children.setdefault(mid, []).append(u["id"])
    visited: set[str] = set()
    stack = list(children.get(manager_id, []))
    while stack:
        uid = stack.pop()
        if uid in visited:
            continue
        visited.add(uid)
        stack.extend(children.get(uid, []))
    return visited


def _public_employee(u: dict) -> dict:
    return {
        "id": u["id"],
        "name": u.get("name") or "",
        "department": u.get("department") or "",
        "team": u.get("team") or "",
        "designation": u.get("designation") or "",
        "is_super_admin": bool(u.get("is_super_admin")),
    }


async def _allowed_daily_report_users(user: dict) -> tuple[bool, str, list[dict], set[str], dict[str, dict]]:
    """Return (can_select, role_scope, allowed_employees_sorted, allowed_ids, umap)."""
    active_people, umap = await _users_lookup()
    can_select = can_select_daily_report_employees(user)
    role_scope = daily_report_role_scope(user)
    self_id = user["id"]

    if not can_select or role_scope == "OWN":
        self_doc = umap.get(self_id) or user
        sub_ids = _reporting_subtree_ids(self_id, active_people) if can_select else set()
        allowed_ids = {self_id, *sub_ids}
        employees = [_public_employee(self_doc)]
        if sub_ids:
            extra = [_public_employee(u) for u in active_people if u["id"] in sub_ids and u["id"] != self_id]
            employees.extend(extra)
            employees.sort(key=lambda e: e["name"].lower())
        return can_select, role_scope, employees, allowed_ids, umap

    if role_scope == "ALL":
        allowed_ids = {u["id"] for u in active_people} | {self_id}
        employees = [_public_employee(u) for u in active_people]
        if self_id not in {e["id"] for e in employees}:
            employees.append(_public_employee(umap.get(self_id) or user))
            employees.sort(key=lambda e: e["name"].lower())
        return True, role_scope, employees, allowed_ids, umap

    sub_ids = _reporting_subtree_ids(self_id, active_people)
    my_dept = (user.get("department") or "").strip().lower()
    my_team = (user.get("team") or "").strip().lower()
    allowed_ids: set[str] = {self_id, *sub_ids}
    for u in active_people:
        if role_scope == "DEPARTMENT":
            if my_dept and (u.get("department") or "").strip().lower() == my_dept:
                allowed_ids.add(u["id"])
        elif role_scope == "TEAM":
            if my_team and (u.get("team") or "").strip().lower() == my_team:
                allowed_ids.add(u["id"])

    employees = [_public_employee(u) for u in active_people if u["id"] in allowed_ids]
    if self_id not in {e["id"] for e in employees}:
        employees.append(_public_employee(umap.get(self_id) or user))
    employees.sort(key=lambda e: e["name"].lower())
    return True, role_scope, employees, allowed_ids, umap


def _is_task_doc(doc: dict) -> bool:
    return doc.get("activity_type") == "Task" or (
        doc.get("metric_target") is not None
    )


def _task_due_label(doc: dict) -> str:
    tf = (doc.get("timeframe") or "").strip()
    if tf:
        return tf
    dd = (doc.get("due_date") or "").strip()
    dt = (doc.get("due_time") or "").strip()
    if dd and dt:
        return f"{dd} {dt}"
    if dt:
        d = (doc.get("calendar_date") or "").strip()[:10] or _fmt_ist_date(doc)
        return f"{d} {dt}".strip()
    if not doc.get("all_day") and doc.get("start_at"):
        d = _fmt_ist_date(doc)
        tm = _fmt_ist_time(doc.get("start_at"), False)
        return f"{d} {tm}".strip()
    return dd


def _task_remarks(doc: dict) -> str:
    target_note = (doc.get("target_note") or "").strip()
    notes = (doc.get("notes") or "").strip()
    outcome = (doc.get("outcome") or "").strip()
    base = target_note or notes
    if notes and target_note and notes.lower() not in target_note.lower() and target_note.lower() not in notes.lower():
        base = f"{notes} | {target_note}"
    if outcome and outcome.lower() not in base.lower():
        return f"{base} | Outcome: {outcome}" if base else outcome
    return base


def _build_daily_report_summary(tasks: list[dict], configured_statuses: list[str]) -> dict:
    status_counts: dict[str, int] = {}
    for t in tasks:
        st = (t.get("status") or "").strip() or "Unspecified"
        status_counts[st] = status_counts.get(st, 0) + 1

    # Preserve configured status order first, then any extra statuses present on saved tasks
    ordered_statuses = list(configured_statuses)
    for st in status_counts:
        if st not in ordered_statuses:
            ordered_statuses.append(st)

    core_counts = {st: status_counts.get(st, 0) for st in CORE_REPORT_STATUSES}
    other_counts = {
        st: count for st, count in status_counts.items() if st not in CORE_REPORT_STATUSES and count > 0
    }
    return {
        "total": len(tasks),
        "status_counts": status_counts,
        "core_counts": core_counts,
        "other_counts": other_counts,
        "configured_statuses": ordered_statuses,
    }


def _format_daily_work_report(
    *,
    date_str: str,
    employee: dict,
    tasks: list[dict],
    summary: dict,
    report_state: Optional[dict] = None,
) -> str:
    if not tasks:
        return ""
    emp_name = (employee.get("name") or "").strip() or "Employee"
    emp_dept = (employee.get("department") or "").strip()
    lines = [
        "DAILY WORK REPORT",
        f"Date: {date_str}",
        f"Employee: {emp_name}",
    ]
    if emp_dept:
        lines.append(f"Department: {emp_dept}")
    rs = (report_state or {}).get("status")
    if rs and rs in ("Draft", "Deadline Missed", "Approval Requested", "Rejected"):
        lines.append(f"Report Status: {rs} (Unsubmitted)")
    elif rs:
        lines.append(f"Report Status: {rs}")
    lines.append("")

    for idx, t in enumerate(tasks, start=1):
        title = (t.get("title") or "").strip() or "Untitled Task"
        status = (t.get("status") or "").strip() or "Unspecified"
        remarks = (t.get("remarks") or "").strip() or "No remarks added"
        due = (t.get("due_label") or "").strip()
        lines.append(f"{idx}. {title} – {status}")
        lines.append(f"   Progress / Remarks: {remarks}")
        if due:
            lines.append(f"   Due: {due}")
        lines.append("")

    core = summary.get("core_counts") or {}
    other = summary.get("other_counts") or {}
    lines.append("SUMMARY")
    lines.append(f"Total tasks: {summary.get('total', len(tasks))}")
    lines.append(
        f"Completed: {core.get('Completed', 0)} | "
        f"In Progress: {core.get('In Progress', 0)} | "
        f"Pending: {core.get('Pending', 0)} | "
        f"On Hold: {core.get('On Hold', 0)}"
    )
    if other:
        other_str = ", ".join(f"{k}: {v}" for k, v in other.items())
        lines.append(f"Other statuses: {other_str}")
    lines.append("")
    lines.append("Generated from Focus Engineering TaskBoard PMS.")
    return "\n".join(lines)


async def _load_daily_tasks_payload(
    user: dict,
    date_str: str,
    employee_id: Optional[str] = None,
) -> dict:
    try:
        d = date.fromisoformat((date_str or "")[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Expected YYYY-MM-DD.")
    norm_date = d.isoformat()

    can_select, role_scope, _, allowed_ids, umap = await _allowed_daily_report_users(user)
    target_uid = (employee_id or "").strip() or user["id"]

    if target_uid not in allowed_ids:
        raise HTTPException(
            status_code=403,
            detail="You are not authorised to view tasks or generate reports for this employee.",
        )

    target_emp = _public_employee(umap.get(target_uid) or (user if target_uid == user["id"] else {"id": target_uid, "name": "Employee"}))

    rs_iso, re_iso = ist_dt(d, 0, 0), ist_dt(d + timedelta(days=1), 0, 0)
    raw_rows = [
        x async for x in db.activities.find(
            {
                "assigned_to": target_uid,
                "is_deleted": {"$ne": True},
                "$or": [
                    {"calendar_date": norm_date},
                    {"start_at": {"$gte": rs_iso, "$lt": re_iso}},
                ],
            },
            {"_id": 0},
        )
    ]

    tasks: list[dict] = []
    seen_ids: set[str] = set()
    for doc in raw_rows:
        did = doc.get("id")
        if did in seen_ids:
            continue
        if not _is_task_doc(doc):
            continue
        if _date_of_activity(doc) != norm_date:
            continue
        seen_ids.add(did)
        enriched = _enrich_event(doc, umap)
        remarks = _task_remarks(doc)
        due_label = _task_due_label(doc)
        tasks.append({
            **enriched,
            "remarks": remarks,
            "due_label": due_label,
            "last_updated_at": doc.get("updated_at") or doc.get("created_at"),
        })

    tasks.sort(
        key=lambda t: (
            1 if (t.get("status") or "") == "Completed" else 0,
            t.get("start_at") or "",
            (t.get("title") or "").lower(),
        )
    )

    # Configured statuses from PMS + any saved status present on records
    summary = _build_daily_report_summary(tasks, STATUSES)
    report_state = await _get_date_report_state(target_uid, norm_date)
    subs = [
        s async for s in db.daily_task_submissions.find(
            {"user_id": target_uid, "date": norm_date},
            {"_id": 0},
        ).sort("submitted_at", -1)
    ]
    report_text = _format_daily_work_report(
        date_str=norm_date,
        employee=target_emp,
        tasks=tasks,
        summary=summary,
        report_state=report_state,
    )
    whatsapp_url = f"https://wa.me/?text={quote(report_text, safe='')}" if report_text else ""

    return {
        "date": norm_date,
        "employee": target_emp,
        "can_select": can_select,
        "role_scope": role_scope,
        "is_own": target_uid == user["id"],
        "configured_statuses": summary["configured_statuses"],
        "tasks": tasks,
        "has_tasks": len(tasks) > 0,
        "summary": summary,
        "report_state": report_state,
        "latest_submission": subs[0] if subs else None,
        "submission_history": subs,
        "report_text": report_text,
        "whatsapp_url": whatsapp_url,
    }


@router.get("/calendar/daily-tasks/employees")
async def list_daily_task_employees(user: dict = Depends(get_current_user)):
    """Return authorised employees for the Calendar Tasks & Action Checklist selector."""
    can_select, role_scope, employees, _, _ = await _allowed_daily_report_users(user)
    return {
        "can_select": can_select,
        "role_scope": role_scope,
        "default_employee_id": user["id"],
        "employees": employees,
    }


@router.get("/calendar/daily-tasks")
async def get_daily_tasks(
    date: str,
    employee_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Fetch saved daily tasks, statuses, summary and report state for a date and authorised employee."""
    return await _load_daily_tasks_payload(user, date, employee_id)


@router.get("/calendar/daily-tasks/report")
async def generate_daily_task_report(
    date: str,
    employee_id: Optional[str] = None,
    action: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Generate the latest saved daily work report for Copy or WhatsApp sharing."""
    payload = await _load_daily_tasks_payload(user, date, employee_id)
    act = (action or "").strip().lower()
    if act in ("copy", "whatsapp") and payload["has_tasks"]:
        await audit(
            user,
            "DAILY_TASK_REPORT_COPIED" if act == "copy" else "DAILY_TASK_REPORT_WHATSAPP_OPENED",
            "daily_task_report",
            f"{payload['employee']['id']}:{payload['date']}",
            details={
                "date": payload["date"],
                "employee_id": payload["employee"]["id"],
                "employee_name": payload["employee"]["name"],
                "total_tasks": payload["summary"]["total"],
                "channel": act,
                "delivery_confirmed": False,
            },
        )
    return {
        "date": payload["date"],
        "employee": payload["employee"],
        "has_tasks": payload["has_tasks"],
        "summary": payload["summary"],
        "report_state": payload["report_state"],
        "report_text": payload["report_text"],
        "whatsapp_url": payload["whatsapp_url"],
    }
