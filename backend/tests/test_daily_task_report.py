"""End-to-end verification for Daily Task Report Copy & WhatsApp Sharing feature.
Covers role-based employee scoping (Super Admin, HOD, Management, Individual),
backend 403 enforcement, configured/mixed statuses, summary reconciliation,
empty dates, remarks, cross-date due timeframe, latest-saved regeneration,
exact WhatsApp URL encoding, and audit trail integrity.
Execute via: python backend/tests/test_daily_task_report.py
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import activity_routes as act_mod
import auth as auth_mod
import core as core_mod
import daily_routes as daily_mod
import lead_followup_service as lf_mod
import phase2_routes as p2_mod
import server as srv_mod
from permissions_catalog import PERMISSIONS, SEED_ROLES
from test_calendar_redesign_and_export import FakeDB, H


async def seed_db(db: FakeDB) -> dict[str, str]:
    for r in SEED_ROLES:
        await db.roles.insert_one({"id": f"role-{r['code']}", **r})

    users = [
        {
            "id": "u-super",
            "name": "Kiran Kulkarni",
            "email": "kiran@focusengineering.in",
            "department": "Operations",
            "team": "Executive Operations",
            "designation": "Super Admin",
            "is_active": True,
            "is_super_admin": True,
            "role_codes": ["SYSTEM_ADMINISTRATOR"],
            "permissions": sorted(PERMISSIONS.keys()),
            "data_visibility": "ALL",
            "reporting_manager_id": None,
        },
        {
            "id": "u-hod-sales",
            "name": "Manoj Mohan",
            "email": "manoj@focusengineering.in",
            "department": "Sales & Marketing",
            "team": "Integrated Sales & Marketing",
            "designation": "HOD Sales",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["HEAD_OF_DEPARTMENT"],
            "permissions": [],
            "data_visibility": "DEPARTMENT",
            "reporting_manager_id": "u-super",
        },
        {
            "id": "u-mgmt-all",
            "name": "DJ Sir",
            "email": "dj@focusengineering.in",
            "department": "Management Board",
            "team": "Management Board",
            "designation": "Director",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["MANAGEMENT_BOARD"],
            "permissions": [],
            "data_visibility": "ALL",
            "reporting_manager_id": None,
        },
        {
            "id": "u-mgmt-dept",
            "name": "Ops Director",
            "email": "opsdir@focusengineering.in",
            "department": "Operations",
            "team": "Executive Operations",
            "designation": "Director Ops",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["MANAGEMENT_BOARD"],
            "permissions": [],
            "data_visibility": "DEPARTMENT",
            "reporting_manager_id": None,
        },
        {
            "id": "u-emp-sales",
            "name": "Kriti Singh",
            "email": "kriti@focusengineering.in",
            "department": "Sales & Marketing",
            "team": "Business Development",
            "designation": "BD Executive",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["SALES_MARKETING_CONTRIBUTOR"],
            "permissions": [],
            "data_visibility": "OWN",
            "reporting_manager_id": "u-hod-sales",
        },
        {
            "id": "u-emp-sub",
            "name": "Riya Patel",
            "email": "riya@focusengineering.in",
            "department": "Special Projects",
            "team": "Special",
            "designation": "Coordinator",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["SALES_MARKETING_CONTRIBUTOR"],
            "permissions": [],
            "data_visibility": "OWN",
            "reporting_manager_id": "u-emp-sales",  # indirect report under Manoj
        },
        {
            "id": "u-emp-mis",
            "name": "Vijay Devadas",
            "email": "vijay@focusengineering.in",
            "department": "MIS & Analytics",
            "team": "Business Analysis",
            "designation": "Analyst",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["MIS_BUSINESS_ANALYST"],
            "permissions": [],
            "data_visibility": "OWN",
            "reporting_manager_id": "u-super",
        },
    ]
    for u in users:
        await db.users.insert_one(u)

    return {
        "super": auth_mod.create_access_token("u-super"),
        "hod": auth_mod.create_access_token("u-hod-sales"),
        "mgmt_all": auth_mod.create_access_token("u-mgmt-all"),
        "mgmt_dept": auth_mod.create_access_token("u-mgmt-dept"),
        "kriti": auth_mod.create_access_token("u-emp-sales"),
        "riya": auth_mod.create_access_token("u-emp-sub"),
        "vijay": auth_mod.create_access_token("u-emp-mis"),
    }


async def run_tests():
    db = FakeDB()
    for mod in (core_mod, srv_mod, act_mod, daily_mod, lf_mod, p2_mod):
        mod.db = db
    auth_mod.set_db(db)

    tok = await seed_db(db)
    transport = httpx.ASGITransport(app=srv_mod.app)

    orig_now_ist = act_mod._now_ist
    try:
        act_mod._now_ist = lambda: datetime(2026, 12, 23, 14, 0, 0, tzinfo=act_mod.IST)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            # 1. Employee selector scoping
            e_super = (await c.get("/api/calendar/daily-tasks/employees", headers=H(tok["super"]))).json()
            assert e_super["can_select"] is True
            assert e_super["role_scope"] == "ALL"
            assert e_super["default_employee_id"] == "u-super"
            assert len(e_super["employees"]) == 7

            e_hod = (await c.get("/api/calendar/daily-tasks/employees", headers=H(tok["hod"]))).json()
            assert e_hod["can_select"] is True
            assert e_hod["role_scope"] == "DEPARTMENT"
            hod_ids = {x["id"] for x in e_hod["employees"]}
            # Includes self + same dept (Kriti) + indirect report (Riya), excludes Vijay & DJ Sir & Ops Director
            assert hod_ids == {"u-hod-sales", "u-emp-sales", "u-emp-sub"}

            e_mgmt_all = (await c.get("/api/calendar/daily-tasks/employees", headers=H(tok["mgmt_all"]))).json()
            assert e_mgmt_all["can_select"] is True
            assert e_mgmt_all["role_scope"] == "ALL"
            assert len(e_mgmt_all["employees"]) == 7

            e_mgmt_dept = (await c.get("/api/calendar/daily-tasks/employees", headers=H(tok["mgmt_dept"]))).json()
            assert e_mgmt_dept["can_select"] is True
            assert e_mgmt_dept["role_scope"] == "DEPARTMENT"
            assert {x["id"] for x in e_mgmt_dept["employees"]} == {"u-mgmt-dept", "u-super"}

            e_kriti = (await c.get("/api/calendar/daily-tasks/employees", headers=H(tok["kriti"]))).json()
            assert e_kriti["can_select"] is False
            assert e_kriti["role_scope"] == "OWN"
            assert [x["id"] for x in e_kriti["employees"]] == ["u-emp-sales"]

            # 2. Seed mixed-status tasks for Kriti on 2026-12-23
            t1 = (await c.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Follow up Acme chiller quote",
                "activity_type": "Task",
                "status": "Completed",
                "priority": "High",
                "calendar_date": "2026-12-23",
                "due_date": "2026-12-25",  # differs from selected date!
                "due_time": "17:00",
                "timeframe": "2026-12-25 17:00",
                "target_note": "Client approved revised BOM",
                "notes": "Client approved revised BOM",
                "start_at": "2026-12-23T10:00:00+05:30",
                "end_at": "2026-12-23T10:30:00+05:30",
            })).json()
            t2 = (await c.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Prepare technical datasheet",
                "activity_type": "Task",
                "status": "In Progress",
                "priority": "Medium",
                "calendar_date": "2026-12-23",
                "due_date": "2026-12-23",
                "due_time": "18:00",
                "timeframe": "2026-12-23 18:00",
                "start_at": "2026-12-23T11:00:00+05:30",
                "end_at": "2026-12-23T11:30:00+05:30",
            })).json()  # No remarks added
            t3 = (await c.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Submit tender documents",
                "activity_type": "Task",
                "status": "Pending",
                "priority": "High",
                "calendar_date": "2026-12-23",
                "due_date": "2026-12-23",
                "due_time": "19:00",
                "timeframe": "2026-12-23 19:00",
                "start_at": "2026-12-23T12:00:00+05:30",
                "end_at": "2026-12-23T12:30:00+05:30",
            })).json()
            t4 = (await c.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Vendor pricing confirmation",
                "activity_type": "Task",
                "status": "On Hold",
                "priority": "Low",
                "calendar_date": "2026-12-23",
                "due_date": "2026-12-24",
                "due_time": "15:00",
                "timeframe": "2026-12-24 15:00",
                "target_note": "Awaiting factory response",
                "start_at": "2026-12-23T13:00:00+05:30",
                "end_at": "2026-12-23T13:30:00+05:30",
            })).json()
            # Insert a task with a custom PMS status directly in DB to ensure non-hardcoded handling
            await db.activities.insert_one({
                "id": "t-custom-status",
                "title": "Site safety review",
                "activity_type": "Task",
                "status": "Awaiting Client",
                "priority": "Medium",
                "calendar_date": "2026-12-23",
                "timeframe": "2026-12-23 20:00",
                "assigned_to": "u-emp-sales",
                "start_at": "2026-12-23T14:00:00+05:30",
                "end_at": "2026-12-23T14:30:00+05:30",
                "created_at": act_mod.now_iso(),
                "updated_at": act_mod.now_iso(),
            })

            # Non-task meeting on same day should NOT appear in daily task list
            await c.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Team sync meeting",
                "activity_type": "Meeting",
                "status": "Planned",
                "calendar_date": "2026-12-23",
                "start_at": "2026-12-23T09:00:00+05:30",
                "end_at": "2026-12-23T09:30:00+05:30",
            })

            # Vijay's task on same date (outside HOD Manoj's scope)
            await c.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "MIS weekly export",
                "activity_type": "Task",
                "status": "Planned",
                "calendar_date": "2026-12-23",
                "timeframe": "2026-12-23 17:00",
                "start_at": "2026-12-23T16:00:00+05:30",
                "end_at": "2026-12-23T16:30:00+05:30",
            })

            # 3. Backend 403 enforcement (never rely on UI hiding!)
            assert (await c.get("/api/calendar/daily-tasks?date=2026-12-23&employee_id=u-emp-mis", headers=H(tok["kriti"]))).status_code == 403
            assert (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-mis", headers=H(tok["kriti"]))).status_code == 403
            assert (await c.get("/api/calendar/daily-tasks?date=2026-12-23&employee_id=u-emp-mis", headers=H(tok["hod"]))).status_code == 403
            assert (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-mis", headers=H(tok["hod"]))).status_code == 403
            assert (await c.get("/api/calendar/daily-tasks?date=2026-12-23&employee_id=u-emp-sales", headers=H(tok["mgmt_dept"]))).status_code == 403

            # Invalid date returns 400
            assert (await c.get("/api/calendar/daily-tasks?date=bad-date", headers=H(tok["super"]))).status_code == 400

            # Invalid status update returns 400
            assert (await c.patch(f"/api/calendar/events/{t2['id']}/task-progress", headers=H(tok["kriti"]), json={"status": "Bogus"})).status_code == 400

            # 4. Authorized access checks
            for who in ("super", "hod", "mgmt_all", "kriti"):
                res = await c.get("/api/calendar/daily-tasks?date=2026-12-23&employee_id=u-emp-sales", headers=H(tok[who]))
                assert res.status_code == 200, f"{who}: {res.text}"
                data = res.json()
                assert data["has_tasks"] is True
                assert data["summary"]["total"] == 5
                assert sum(data["summary"]["status_counts"].values()) == data["summary"]["total"]
                assert data["summary"]["core_counts"] == {
                    "Completed": 1,
                    "In Progress": 1,
                    "Pending": 1,
                    "On Hold": 1,
                }
                assert data["summary"]["other_counts"] == {"Awaiting Client": 1}
                assert "Awaiting Client" in data["configured_statuses"]
                assert "In Progress" in data["configured_statuses"]

            # 5. Empty date handling
            empty = (await c.get("/api/calendar/daily-tasks?date=2026-12-20&employee_id=u-emp-sales", headers=H(tok["super"]))).json()
            assert empty["has_tasks"] is False
            assert empty["tasks"] == []
            assert empty["report_text"] == ""
            assert empty["whatsapp_url"] == ""

            # 6. Copy & WhatsApp report formatting & URL encoding
            rep_copy = (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-sales&action=copy", headers=H(tok["hod"]))).json()
            rep_wa = (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-sales&action=whatsapp", headers=H(tok["hod"]))).json()
            assert rep_copy["report_text"] == rep_wa["report_text"], "Copy and WhatsApp must share identical report text"
            text = rep_copy["report_text"]
            assert "DAILY WORK REPORT" in text
            assert "Date: 2026-12-23" in text
            assert "Employee: Kriti Singh" in text
            assert "Department: Sales & Marketing" in text
            assert "Report Status: Draft (Unsubmitted)" in text
            assert "Follow up Acme chiller quote – Completed" in text
            assert "Due: 2026-12-25 17:00" in text  # cross-date due preserved
            assert "Progress / Remarks: Client approved revised BOM" in text
            assert "Progress / Remarks: No remarks added" in text
            assert "Total tasks: 5" in text
            assert "Completed: 1 | In Progress: 1 | Pending: 1 | On Hold: 1" in text
            assert "Other statuses: Awaiting Client: 1" in text
            assert "Generated from Focus Engineering TaskBoard PMS." in text

            parsed_wa = urlparse(rep_wa["whatsapp_url"])
            assert parsed_wa.scheme == "https" and parsed_wa.netloc == "wa.me"
            assert unquote(parse_qs(parsed_wa.query)["text"][0]) == text

            # Audit log records share initiation without claiming delivery
            copy_audits = [a for a in db.audit_logs.docs if a["action"] == "DAILY_TASK_REPORT_COPIED"]
            wa_audits = [a for a in db.audit_logs.docs if a["action"] == "DAILY_TASK_REPORT_WHATSAPP_OPENED"]
            assert len(copy_audits) == 1 and copy_audits[0]["details"]["delivery_confirmed"] is False
            assert len(wa_audits) == 1 and wa_audits[0]["details"]["delivery_confirmed"] is False

            # 7. Task updated just before sharing is immediately reflected
            upd = await c.patch(f"/api/calendar/events/{t2['id']}/task-progress", headers=H(tok["kriti"]), json={"status": "Completed"})
            assert upd.status_code == 200
            rep_after = (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-sales", headers=H(tok["super"]))).json()
            assert rep_after["summary"]["core_counts"]["Completed"] == 2
            assert rep_after["summary"]["core_counts"]["In Progress"] == 0
            assert "Completed: 2 | In Progress: 0 | Pending: 1 | On Hold: 1" in rep_after["report_text"]

            # 8. Super Admin can access Vijay's tasks & report too
            v_rep = (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-mis", headers=H(tok["super"]))).json()
            assert v_rep["has_tasks"] is True
            assert "Employee: Vijay Devadas" in v_rep["report_text"]
            assert "MIS weekly export – Planned" in v_rep["report_text"]
            assert "Other statuses: Planned: 1" in v_rep["report_text"]

            # 9. Verify daily report submission updates Report Status label
            sub = await c.post("/api/calendar/tasks/submit", headers=H(tok["kriti"]), json={
                "date": "2026-12-23",
                "tasks": [
                    {"task_id": t1["id"], "description": t1["title"], "timeframe": "2026-12-25 17:00", "completed": True},
                    {"task_id": t2["id"], "description": t2["title"], "timeframe": "2026-12-23 18:00", "completed": True},
                ],
            })
            assert sub.status_code == 200, sub.text
            rep_sub = (await c.get("/api/calendar/daily-tasks/report?date=2026-12-23&employee_id=u-emp-sales", headers=H(tok["super"]))).json()
            assert "Report Status: Submitted" in rep_sub["report_text"]

        print("ALL_DAILY_TASK_REPORT_TESTS_PASSED")
    finally:
        act_mod._now_ist = orig_now_ist


if __name__ == "__main__":
    asyncio.run(run_tests())
