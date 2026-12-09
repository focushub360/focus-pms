"""Calendar & Activities: events stored in `activities` (feeds dashboard metrics) + system meeting schedule."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import can_approve_missed_calendar, can_edit_archive_records, get_current_user, has_permission, require_edit_archive, require_missed_calendar_approver
from core import audit, db, now_iso

router = APIRouter(prefix="/api")
IST = ZoneInfo("Asia/Kolkata")
TYPES = ["Meeting", "Customer Meeting", "Sales Call", "Follow-up", "Task", "Project Deadline", "Reminder", "Appointment"]
STATUSES = ["Planned", "Completed", "Cancelled"]


def timeof_ist(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(IST).strftime("%d %b %I:%M %p")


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


@router.get("/calendar/meta")
async def calendar_meta(user: dict = Depends(get_current_user)):
    people = [{"id": u["id"], "name": u["name"]} async for u in db.users.find(
        {"is_active": True, "is_test": {"$ne": True}, "is_duplicate": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1})]
    return {"types": TYPES, "statuses": STATUSES, "people": people, "full_view": full_view(user)}


@router.get("/calendar/events")
async def list_events(start: str, end: str, scope: str = "mine", user_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    s, e = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    if (e - s).days > 400:
        raise HTTPException(status_code=400, detail="Range too large")
    rs, re_ = ist_dt(s, 0, 0), ist_dt(e + timedelta(days=1), 0, 0)
    flt = {"start_at": {"$lt": re_}, "end_at": {"$gte": rs}}
    rows = [x async for x in db.activities.find(flt, {"_id": 0})]
    mine = lambda x: x["assigned_to"] == user["id"] or user["id"] in (x.get("attendee_ids") or []) or x.get("created_by") == user["id"]  # noqa: E731
    out = []
    for x in rows:
        if user_id and x["assigned_to"] != user_id and user_id not in (x.get("attendee_ids") or []):
            continue
        if mine(x) or (full_view(user) and scope == "team"):
            out.append(x)
        elif scope == "team":
            out.append(x if x.get("visibility") == "TEAM" else _busy(x))
        elif x.get("visibility") == "TEAM" and user["id"] in (x.get("attendee_ids") or []):
            out.append(x)
    # Trigger real-time missed-activity notification detection for current user's open tasks
    await detect_missed_calendar_activities(user_id=user["id"])
    return out + system_events(s, e)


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
