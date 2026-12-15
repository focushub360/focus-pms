"""End-to-end verification for Calendar UI Redesign backend APIs, Super Admin All-Team visibility,
filtering, CSV/XLSX/PDF export, RBAC enforcement, and regression preservation of existing workflows.
Execute via: python backend/tests/test_calendar_redesign_and_export.py
"""
from __future__ import annotations

import asyncio
import copy
import csv
import io
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path

import httpx
from openpyxl import load_workbook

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


def _match(doc: dict, flt: dict) -> bool:
    if not flt:
        return True
    for k, v in flt.items():
        if k == "$or":
            if not any(_match(doc, sub) for sub in v):
                return False
            continue
        if k == "$and":
            if not all(_match(doc, sub) for sub in v):
                return False
            continue
        val = doc
        for part in k.split("."):
            val = val.get(part) if isinstance(val, dict) else None
        if isinstance(v, dict):
            for op, arg in v.items():
                if op == "$ne" and val == arg:
                    return False
                elif op == "$in":
                    if isinstance(val, list):
                        if not (set(val) & set(arg)):
                            return False
                    elif val not in arg:
                        return False
                elif op == "$nin":
                    if isinstance(val, list):
                        if set(val) & set(arg):
                            return False
                    elif val in arg:
                        return False
                elif op == "$lt" and (val is None or not (val < arg)):
                    return False
                elif op == "$lte" and (val is None or not (val <= arg)):
                    return False
                elif op == "$gt" and (val is None or not (val > arg)):
                    return False
                elif op == "$gte" and (val is None or not (val >= arg)):
                    return False
                elif op == "$exists" and (k in doc) != bool(arg):
                    return False
                elif op == "$regex":
                    flags = re.IGNORECASE if "i" in v.get("$options", "") else 0
                    if not isinstance(val, str) or not re.search(arg, val, flags):
                        return False
        else:
            if isinstance(val, list):
                if v not in val:
                    return False
            elif val != v:
                return False
    return True


def _project(doc: dict, proj: dict | None) -> dict:
    out = copy.deepcopy(doc)
    if not proj:
        return out
    incl = {k for k, v in proj.items() if v and k != "_id"}
    excl = {k for k, v in proj.items() if not v}
    if incl:
        return {k: v for k, v in out.items() if k in incl}
    for k in excl:
        out.pop(k, None)
    return out


class FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs

    def sort(self, field, direction=1):
        self._docs.sort(key=lambda d: (d.get(field) is None, d.get(field) or ""), reverse=(direction == -1))
        return self

    def limit(self, n: int):
        self._docs = self._docs[:n]
        return self

    def __aiter__(self):
        self._idx = 0
        return self

    async def __anext__(self):
        if self._idx >= len(self._docs):
            raise StopAsyncIteration
        d = self._docs[self._idx]
        self._idx += 1
        return d


class FakeCollection:
    def __init__(self):
        self.docs: list[dict] = []

    async def find_one(self, flt: dict | None = None, proj: dict | None = None):
        for d in self.docs:
            if _match(d, flt or {}):
                return _project(d, proj)
        return None

    def find(self, flt: dict | None = None, proj: dict | None = None):
        return FakeCursor([_project(d, proj) for d in self.docs if _match(d, flt or {})])

    async def insert_one(self, doc: dict):
        d = copy.deepcopy(doc)
        d.setdefault("_id", str(uuid.uuid4()))
        self.docs.append(d)
        return type("Res", (), {"inserted_id": d["_id"]})()

    async def insert_many(self, docs: list[dict]):
        for doc in docs:
            await self.insert_one(doc)
        return type("Res", (), {"inserted_ids": [d.get("id") for d in docs]})()

    async def update_one(self, flt: dict, upd: dict, upsert: bool = False):
        for d in self.docs:
            if _match(d, flt):
                for k, v in (upd.get("$set") or {}).items():
                    d[k] = copy.deepcopy(v)
                for k, v in (upd.get("$push") or {}).items():
                    d.setdefault(k, []).append(copy.deepcopy(v))
                return type("Res", (), {"modified_count": 1})()
        if upsert:
            base = {k: v for k, v in flt.items() if not isinstance(v, dict)}
            base.update(copy.deepcopy(upd.get("$set") or {}))
            await self.insert_one(base)
        return type("Res", (), {"modified_count": 0})()

    async def update_many(self, flt: dict, upd: dict):
        cnt = 0
        for d in self.docs:
            if _match(d, flt):
                for k, v in (upd.get("$set") or {}).items():
                    d[k] = copy.deepcopy(v)
                cnt += 1
        return type("Res", (), {"modified_count": cnt})()

    async def delete_one(self, flt: dict):
        for i, d in enumerate(self.docs):
            if _match(d, flt):
                self.docs.pop(i)
                return type("Res", (), {"deleted_count": 1})()
        return type("Res", (), {"deleted_count": 0})()

    async def delete_many(self, flt: dict):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _match(d, flt)]
        return type("Res", (), {"deleted_count": before - len(self.docs)})()

    async def count_documents(self, flt: dict | None = None):
        return sum(1 for d in self.docs if _match(d, flt or {}))


class FakeDB:
    def __init__(self):
        self._colls: dict[str, FakeCollection] = {}

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._colls.setdefault(name, FakeCollection())


async def seed_fake_db(db: FakeDB) -> dict[str, str]:
    for r in SEED_ROLES:
        await db.roles.insert_one({"id": f"role-{r['code']}", **r})

    users = [
        {
            "id": "u-kiran",
            "employee_id": "FE-ADMIN-001",
            "name": "Kiran Kulkarni",
            "email": "kiran@focusengineering.in",
            "designation": "Sales, Marketing & Operations",
            "department": "Operations",
            "team": "Executive Operations",
            "is_active": True,
            "is_super_admin": True,
            "role_codes": ["SYSTEM_ADMINISTRATOR"],
            "permissions": sorted(PERMISSIONS.keys()),
            "data_visibility": "ALL",
        },
        {
            "id": "u-manoj",
            "employee_id": "FE-MANOJ",
            "name": "Manoj Mohan",
            "email": "manoj.mohan@focusengineering.in",
            "designation": "Head of Sales & Marketing",
            "department": "Sales & Marketing",
            "team": "Integrated Sales & Marketing",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["HEAD_OF_DEPARTMENT"],
            "permissions": [],
            "data_visibility": "DEPARTMENT",
        },
        {
            "id": "u-kriti",
            "employee_id": "FE-KRITI",
            "name": "Kriti Singh",
            "email": "kriti.singh@focusengineering.in",
            "designation": "Business Development",
            "department": "Sales & Marketing",
            "team": "Business Development",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["SALES_MARKETING_CONTRIBUTOR"],
            "permissions": [],
            "data_visibility": "OWN",
        },
        {
            "id": "u-vijay",
            "employee_id": "FE-VIJAY",
            "name": "Vijay Devadas",
            "email": "vijay.devadas@focusengineering.in",
            "designation": "Business Analysis & MIS",
            "department": "MIS & Analytics",
            "team": "Business Analysis",
            "is_active": True,
            "is_super_admin": False,
            "role_codes": ["MIS_BUSINESS_ANALYST"],
            "permissions": [],
            "data_visibility": "OWN",
        },
    ]
    for u in users:
        await db.users.insert_one(u)

    return {
        "kiran": auth_mod.create_access_token("u-kiran"),
        "manoj": auth_mod.create_access_token("u-manoj"),
        "kriti": auth_mod.create_access_token("u-kriti"),
        "vijay": auth_mod.create_access_token("u-vijay"),
    }


def H(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


async def run_tests():
    db = FakeDB()
    for mod in (core_mod, srv_mod, act_mod, daily_mod, lf_mod, p2_mod):
        mod.db = db
    auth_mod.set_db(db)

    tok = await seed_fake_db(db)

    transport = httpx.ASGITransport(app=srv_mod.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Super Admin Permissions Integrity (PRD Section 2 & 7)
        me_kiran = (await client.get("/api/auth/me", headers=H(tok["kiran"]))).json()
        assert me_kiran["is_super_admin"] is True
        assert set(PERMISSIONS.keys()) <= set(me_kiran["permissions"]), "Kiran must retain every Super Admin permission"
        assert me_kiran["can_edit_archive"] is True
        assert me_kiran["can_approve_missed_calendar"] is True

        # Metadata flags
        meta_kiran = (await client.get("/api/calendar/meta", headers=H(tok["kiran"]))).json()
        assert meta_kiran["is_super_admin"] is True
        assert meta_kiran["all_team_access"] is True
        assert meta_kiran["can_export"] is True
        assert "Sales & Marketing" in meta_kiran["departments"]
        assert "MIS & Analytics" in meta_kiran["departments"]

        meta_kriti = (await client.get("/api/calendar/meta", headers=H(tok["kriti"]))).json()
        assert meta_kriti["is_super_admin"] is False
        assert meta_kriti["all_team_access"] is False
        assert meta_kriti["can_export"] is False

        # 2. Seed diverse employee activities across Dec 2026 (within a mock Draft IST clock)
        orig_now_ist = act_mod._now_ist
        try:
            act_mod._now_ist = lambda: datetime(2026, 12, 2, 10, 0, 0, tzinfo=act_mod.IST)

            r_k1 = await client.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Acme Motors Proposal Review",
                "activity_type": "Customer Meeting",
                "status": "Planned",
                "visibility": "PRIVATE",
                "start_at": "2026-12-02T11:00:00+05:30",
                "end_at": "2026-12-02T12:00:00+05:30",
                "notes": "Discuss chiller retrofit quote",
            })
            assert r_k1.status_code == 200, r_k1.text
            ev_k1 = r_k1.json()

            r_k2 = await client.post("/api/calendar/events", headers=H(tok["kriti"]), json={
                "title": "Follow up Zenith Steel",
                "activity_type": "Sales Call",
                "status": "Completed",
                "visibility": "TEAM",
                "start_at": "2026-12-28T14:00:00+05:30",
                "end_at": "2026-12-28T14:30:00+05:30",
                "notes": "Confirmed technical meeting",
            })
            assert r_k2.status_code == 200, r_k2.text
            ev_k2 = r_k2.json()

            r_v1 = await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Monthly MIS Consolidation",
                "activity_type": "Task",
                "status": "Planned",
                "visibility": "PRIVATE",
                "calendar_date": "2026-12-10",
                "timeframe": "2026-12-10 17:00",
                "start_at": "2026-12-10T16:00:00+05:30",
                "end_at": "2026-12-10T17:00:00+05:30",
                "notes": "Compile Q3 pipeline metrics",
            })
            assert r_v1.status_code == 200, r_v1.text
            ev_v1 = r_v1.json()

            r_m1 = await client.post("/api/calendar/events", headers=H(tok["manoj"]), json={
                "title": "Pipeline Governance Sync",
                "activity_type": "Meeting",
                "status": "Planned",
                "visibility": "TEAM",
                "start_at": "2026-12-02T11:00:00+05:30",
                "end_at": "2026-12-02T12:00:00+05:30",
            })
            assert r_m1.status_code == 200, r_m1.text
            ev_m1 = r_m1.json()

            # 3. Backend RBAC for scope=all and /calendar/export
            assert (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all", headers=H(tok["kriti"]))).status_code == 403
            assert (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all", headers=H(tok["vijay"]))).status_code == 403
            assert (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all", headers=H(tok["manoj"]))).status_code == 403

            assert (await client.get("/api/calendar/export?start=2026-12-01&end=2026-12-31&format=xlsx", headers=H(tok["kriti"]))).status_code == 403
            assert (await client.get("/api/calendar/export?start=2026-12-01&end=2026-12-31&format=csv", headers=H(tok["vijay"]))).status_code == 403
            assert (await client.get("/api/calendar/export?start=2026-12-01&end=2026-12-31&format=xlsx", headers=H(tok["manoj"]))).status_code == 403

            # 4. Ordinary Employee privacy & anti-probing check (scope=team)
            v_team = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=team", headers=H(tok["vijay"]))).json()
            v_by_id = {e["id"]: e for e in v_team}
            assert v_by_id[ev_k1["id"]]["title"] == "Busy" and v_by_id[ev_k1["id"]]["busy"] is True
            assert v_by_id[ev_k2["id"]]["title"] == "Follow up Zenith Steel"
            # Filtering by q="Acme" must NOT return Kriti's private event as Busy
            v_probe = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=team&q=Acme", headers=H(tok["vijay"]))).json()
            assert not any(e["id"] == ev_k1["id"] for e in v_probe)

            # 5. Kiran All-Team visibility & rich owner attribution
            kiran_all = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all", headers=H(tok["kiran"]))).json()
            k_by_id = {e["id"]: e for e in kiran_all}
            assert {ev_k1["id"], ev_k2["id"], ev_v1["id"], ev_m1["id"]} <= set(k_by_id.keys())
            assert k_by_id[ev_k1["id"]]["title"] == "Acme Motors Proposal Review"
            assert k_by_id[ev_k1["id"]]["assigned_to_name"] == "Kriti Singh"
            assert k_by_id[ev_k1["id"]]["assigned_to_department"] == "Sales & Marketing"
            assert k_by_id[ev_v1["id"]]["assigned_to_name"] == "Vijay Devadas"

            # Filter combinations on scope=all
            only_vijay = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all&user_ids=u-vijay&include_system=false", headers=H(tok["kiran"]))).json()
            assert [e["id"] for e in only_vijay] == [ev_v1["id"]]

            multi_emp = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all&user_ids=u-kriti,u-vijay&include_system=false", headers=H(tok["kiran"]))).json()
            assert {e["id"] for e in multi_emp} == {ev_k1["id"], ev_k2["id"], ev_v1["id"]}

            none_emp = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all&user_ids=__NONE__", headers=H(tok["kiran"]))).json()
            assert none_emp == []

            by_dept = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all&department=MIS+%26+Analytics&include_system=false", headers=H(tok["kiran"]))).json()
            assert [e["id"] for e in by_dept] == [ev_v1["id"]]

            by_combo = (await client.get("/api/calendar/events?start=2026-12-01&end=2026-12-31&scope=all&department=Sales+%26+Marketing&status=Completed&activity_type=Sales+Call&include_system=false", headers=H(tok["kiran"]))).json()
            assert [e["id"] for e in by_combo] == [ev_k2["id"]]

            # 6. Kiran Export: XLSX, CSV, PDF (all-team + filtered + off-viewport date range)
            exp_xlsx = await client.get("/api/calendar/export?start=2026-12-01&end=2026-12-31&scope=all&format=xlsx", headers=H(tok["kiran"]))
            assert exp_xlsx.status_code == 200
            assert "TaskBoard_Calendar_2026-12-01_to_2026-12-31.xlsx" in exp_xlsx.headers["content-disposition"]
            wb = load_workbook(io.BytesIO(exp_xlsx.content))
            ws = wb.active
            assert "2026-12-01 to 2026-12-31" in str(ws["A2"].value)
            xlsx_headers = [ws.cell(row=4, column=c).value for c in range(1, 12)]
            assert xlsx_headers == [
                "Date", "Start Time", "End Time", "Activity / Task Title", "Description / Notes",
                "Employee Name", "Department/Team", "Activity Type", "Status", "Created By", "Last Updated",
            ]
            titles_exported = [ws.cell(row=r, column=4).value for r in range(5, ws.max_row + 1)]
            assert titles_exported == [
                "Acme Motors Proposal Review",
                "Pipeline Governance Sync",
                "Monthly MIS Consolidation",
                "Follow up Zenith Steel",
            ]
            # Verify IST time formatting on first row (11:00 AM - 12:00 PM)
            assert ws.cell(row=5, column=1).value == "2026-12-02"
            assert ws.cell(row=5, column=2).value == "11:00 AM"
            assert ws.cell(row=5, column=3).value == "12:00 PM"
            assert ws.cell(row=5, column=6).value == "Kriti Singh"

            # Filtered CSV export (only Kriti's Completed Sales Call on Dec 28)
            exp_csv = await client.get(
                "/api/calendar/export?start=2026-12-01&end=2026-12-31&scope=all&format=csv&user_ids=u-kriti&status=Completed",
                headers=H(tok["kiran"]),
            )
            assert exp_csv.status_code == 200
            assert "TaskBoard_Calendar_2026-12-01_to_2026-12-31.csv" in exp_csv.headers["content-disposition"]
            csv_rows = list(csv.reader(io.StringIO(exp_csv.content.decode("utf-8-sig"))))
            assert "2026-12-01 to 2026-12-31" in csv_rows[1][0]
            assert csv_rows[3][3] == "Activity / Task Title"
            assert len(csv_rows) == 5  # 3 header/meta + 1 col header + 1 data row
            assert csv_rows[4][3] == "Follow up Zenith Steel"
            assert csv_rows[4][5] == "Kriti Singh"

            # PDF export smoke check
            exp_pdf = await client.get("/api/calendar/export?start=2026-12-01&end=2026-12-31&scope=all&format=pdf", headers=H(tok["kiran"]))
            assert exp_pdf.status_code == 200
            assert exp_pdf.content.startswith(b"%PDF")

            # Verify audit log recorded exports and source data was not modified
            export_audits = [a for a in db.audit_logs.docs if a["action"] == "CALENDAR_DATA_EXPORTED"]
            assert len(export_audits) == 3
            assert await db.activities.count_documents({}) == 4

            # 7. Verify 11 PM IST reporting lock & approval workflow untouched
            act_mod._now_ist = lambda: datetime(2026, 12, 10, 23, 5, 0, tzinfo=act_mod.IST)
            assert (await client.patch(f"/api/calendar/events/{ev_v1['id']}/task-progress", headers=H(tok["vijay"]), json={"status": "Completed"})).status_code == 403
            req_late = await client.post("/api/calendar/missed-approvals", headers=H(tok["vijay"]), json={
                "task_id": ev_v1["id"],
                "activity_date": "2026-12-10",
                "reason": "Client call ran past 11 PM IST",
            })
            assert req_late.status_code == 200
            dec = await client.post(f"/api/calendar/missed-approvals/{req_late.json()['id']}/decide", headers=H(tok["kiran"]), json={
                "decision": "APPROVED",
                "comments": "Approved by Super Admin",
            })
            assert dec.status_code == 200 and dec.json()["status"] == "APPROVED"
        finally:
            act_mod._now_ist = orig_now_ist

    print("ALL_CALENDAR_REDESIGN_AND_EXPORT_TESTS_PASSED")


if __name__ == "__main__":
    asyncio.run(run_tests())
