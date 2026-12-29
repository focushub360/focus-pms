"""End-to-end API & calculation verification for Command Center + Employee Monthly KPI Scorecard.
Runs completely in-memory against a MongoDB fake so production Atlas data is never touched.
Execute directly via: python backend/tests/test_command_center_and_monthly_kpis.py
"""
from __future__ import annotations

import asyncio
import copy
import re
import sys
import uuid
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import activity_routes as act_mod
import auth as auth_mod
import alerts_routes as alerts_mod
import core as core_mod
import command_center_routes as cc_mod
import dashboard_routes as dash_mod
import kpi_routes as kpi_mod
import lead_followup_service as lf_mod
import monthly_kpi_routes as mkpi_mod
import phase2_routes as p2_mod
import reports_routes as rep_mod
import server as srv_mod
from kpi_catalog import KPI_CATEGORIES, KPI_DEFINITIONS, LOWER_IS_BETTER, SYSTEM_KPI_MAP, ALL_SALES
from permissions_catalog import PERMISSIONS, SEED_ROLES


# ────────────────────────── IN-MEMORY ASYNC MONGO FAKE ──────────────────────────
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
                if op == "$ne":
                    if val == arg:
                        return False
                elif op == "$in":
                    if isinstance(val, list):
                        if not set(val) & set(arg):
                            return False
                    elif val not in arg:
                        return False
                elif op == "$nin":
                    if isinstance(val, list):
                        if set(val) & set(arg):
                            return False
                    elif val in arg:
                        return False
                elif op == "$lt":
                    if val is None or not (val < arg):
                        return False
                elif op == "$lte":
                    if val is None or not (val <= arg):
                        return False
                elif op == "$gt":
                    if val is None or not (val > arg):
                        return False
                elif op == "$gte":
                    if val is None or not (val >= arg):
                        return False
                elif op == "$exists":
                    exists = k in doc
                    if exists != bool(arg):
                        return False
                elif op == "$regex":
                    flags = re.IGNORECASE if "i" in v.get("$options", "") else 0
                    if not isinstance(val, str) or not re.search(arg, val, flags):
                        return False
                elif op == "$options":
                    continue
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
    includes = [k for k, v in proj.items() if v == 1 and k != "_id"]
    if includes:
        res = {k: out[k] for k in includes if k in out}
        if proj.get("_id", 1) == 1 and "_id" in out:
            res["_id"] = out["_id"]
        return res
    for k, v in proj.items():
        if v == 0:
            out.pop(k, None)
    return out


class FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs
        self._idx = 0

    def sort(self, key, direction=1):
        pairs = key if isinstance(key, list) else [(key, direction)]
        for k, d in reversed(pairs):
            self._docs.sort(key=lambda x: (x.get(k) is None, str(x.get(k) or "")), reverse=(d == -1))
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

    def find(self, flt=None, proj=None):
        matched = [_project(d, proj) for d in self.docs if _match(d, flt or {})]
        return FakeCursor(matched)

    async def find_one(self, flt=None, proj=None):
        for d in self.docs:
            if _match(d, flt or {}):
                return _project(d, proj)
        return None

    async def count_documents(self, flt=None):
        return sum(1 for d in self.docs if _match(d, flt or {}))

    async def insert_one(self, doc: dict):
        d = copy.deepcopy(doc)
        d.setdefault("_id", str(uuid.uuid4()))
        self.docs.append(d)
        return type("Res", (), {"inserted_id": d["_id"]})()

    async def insert_many(self, docs: list[dict]):
        ids = []
        for doc in docs:
            res = await self.insert_one(doc)
            ids.append(res.inserted_id)
        return type("Res", (), {"inserted_ids": ids})()

    async def update_one(self, flt: dict, upd: dict, upsert: bool = False):
        for d in self.docs:
            if _match(d, flt):
                if "$set" in upd:
                    for sk, sv in copy.deepcopy(upd["$set"]).items():
                        if "." in sk:
                            cur = d
                            parts = sk.split(".")
                            for p in parts[:-1]:
                                cur = cur.setdefault(p, {})
                            cur[parts[-1]] = sv
                        else:
                            d[sk] = sv
                if "$push" in upd:
                    for k, v in upd["$push"].items():
                        d.setdefault(k, []).append(copy.deepcopy(v))
                return type("Res", (), {"matched_count": 1, "modified_count": 1})()
        if upsert:
            base = {k: v for k, v in flt.items() if not k.startswith("$")}
            if "$setOnInsert" in upd:
                base.update(copy.deepcopy(upd["$setOnInsert"]))
            if "$set" in upd:
                base.update(copy.deepcopy(upd["$set"]))
            base.setdefault("_id", str(uuid.uuid4()))
            self.docs.append(base)
            return type("Res", (), {"matched_count": 0, "modified_count": 1})()
        return type("Res", (), {"matched_count": 0, "modified_count": 0})()

    async def update_many(self, flt: dict, upd: dict):
        matched = 0
        for d in self.docs:
            if _match(d, flt):
                if "$set" in upd:
                    d.update(copy.deepcopy(upd["$set"]))
                matched += 1
        return type("Res", (), {"matched_count": matched, "modified_count": matched})()

    async def replace_one(self, flt: dict, doc: dict, upsert: bool = False):
        for i, d in enumerate(self.docs):
            if _match(d, flt):
                nd = copy.deepcopy(doc)
                nd["_id"] = d.get("_id", str(uuid.uuid4()))
                self.docs[i] = nd
                return type("Res", (), {"matched_count": 1})()
        if upsert:
            await self.insert_one(doc)
        return type("Res", (), {"matched_count": 0})()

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


class FakeDB:
    def __init__(self):
        self._colls: dict[str, FakeCollection] = {}

    def __getattr__(self, name: str) -> FakeCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._colls:
            self._colls[name] = FakeCollection()
        return self._colls[name]

    def __getitem__(self, name: str) -> FakeCollection:
        return self.__getattr__(name)

    async def command(self, cmd: str):
        return {"ok": 1}


def install_fake_db() -> FakeDB:
    fake = FakeDB()
    for mod in (core_mod, auth_mod, alerts_mod, act_mod, srv_mod, kpi_mod, dash_mod, p2_mod, cc_mod, mkpi_mod, rep_mod, lf_mod):
        if hasattr(mod, "db"):
            mod.db = fake
    auth_mod.set_db(fake)
    return fake


async def seed_fake(db: FakeDB) -> dict:
    for r in SEED_ROLES:
        await db.roles.insert_one({"id": str(uuid.uuid4()), **r})
    for code, label in KPI_CATEGORIES:
        await db.kpi_categories.insert_one({"code": code, "label": label})
    for code, name, cat, unit, formula, freq, roles in KPI_DEFINITIONS:
        await db.kpi_definitions.insert_one({
            "id": str(uuid.uuid4()), "code": code, "name": name, "category": cat,
            "unit": unit, "formula": formula, "frequency": freq,
            "applicable_roles": roles, "applies_to_all_sales": roles == ALL_SALES,
            "direction": "lower" if code in LOWER_IS_BETTER else "higher",
            "data_source": "SYSTEM" if code in SYSTEM_KPI_MAP else "MANUAL",
            "is_active": True,
        })
    await db.settings.insert_one({"key": "kpi_thresholds", "achieved": 100, "on_track": 80, "at_risk": 60})

    def perms_for(role_code: str):
        for r in SEED_ROLES:
            if r["code"] == role_code:
                return r["permissions"]
        return []

    users = {
        "dj": {
            "id": "u-dj", "name": "DJ Sir", "email": "dj.sir@focusengineering.in",
            "designation": "Management Board Member", "functional_responsibility": "Management Board",
            "role_codes": ["MANAGEMENT_BOARD"], "permissions": perms_for("MANAGEMENT_BOARD"),
            "data_visibility": "ALL", "is_active": True, "is_super_admin": False, "is_sales_contributor": False,
        },
        "manoj": {
            "id": "u-manoj", "name": "Manoj Mohan", "email": "manoj.mohan@focusengineering.in",
            "designation": "Head of Sales & Marketing", "functional_responsibility": "Head of Department",
            "role_codes": ["HEAD_OF_DEPARTMENT"], "permissions": perms_for("HEAD_OF_DEPARTMENT"),
            "data_visibility": "DEPARTMENT", "is_active": True, "is_super_admin": False, "is_sales_contributor": True,
        },
        "kriti": {
            "id": "u-kriti", "name": "Kriti Singh", "email": "kriti.singh@focusengineering.in",
            "designation": "Business Development", "functional_responsibility": "Business Development",
            "role_codes": ["SALES_MARKETING_CONTRIBUTOR"], "permissions": perms_for("SALES_MARKETING_CONTRIBUTOR"),
            "data_visibility": "OWN", "is_active": True, "is_super_admin": False, "is_sales_contributor": True,
        },
        "vijay": {
            "id": "u-vijay", "name": "Vijay Devadas", "email": "vijay.devadas@focusengineering.in",
            "designation": "Business Analysis & MIS", "functional_responsibility": "Business Analysis & MIS",
            "role_codes": ["MIS_BUSINESS_ANALYST"], "permissions": perms_for("MIS_BUSINESS_ANALYST"),
            "data_visibility": "OWN", "is_active": True, "is_super_admin": False, "is_sales_contributor": True,
        },
        "satvinder": {
            "id": "u-satvinder", "name": "Satvinder Kaur", "email": "satvinder.kaur@focusengineering.in",
            "designation": "Creative & Marketing", "functional_responsibility": "Creative & Marketing",
            "role_codes": ["MARKETING_MANAGER"], "permissions": perms_for("MARKETING_MANAGER"),
            "data_visibility": "OWN", "is_active": True, "is_super_admin": False, "is_sales_contributor": True,
        },
        "kiran": {
            "id": "u-kiran", "name": "Kiran Kulkarni", "email": "kiran@focusengineering.in",
            "designation": "Sales, Marketing & Operations", "functional_responsibility": "Operations & Process Coordination",
            "role_codes": ["SYSTEM_ADMINISTRATOR"], "permissions": list(PERMISSIONS.keys()),
            "data_visibility": "ALL", "is_active": True, "is_super_admin": True, "is_sales_contributor": True,
        },
    }
    for u in users.values():
        await db.users.insert_one(u)

    await db.targets.insert_one({
        "id": "t-dept", "user_id": "DEPARTMENT", "fy_code": "FY2026-27",
        "sales_target_inr": 24000000,
        "monthly_targets": {f"2026-{m:02d}": 2000000 for m in range(4, 13)} | {f"2027-{m:02d}": 2000000 for m in range(1, 4)},
    })
    return {k: auth_mod.create_access_token(v["id"]) for k, v in users.items()}


def H(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


async def run_tests():
    db = install_fake_db()
    tok = await seed_fake(db)

    transport = httpx.ASGITransport(app=srv_mod.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. RBAC: regular contributor gets Command Center strictly scoped to own data, blocked from others
        r = await client.get("/api/command-center/executive", headers=H(tok["kriti"]))
        assert r.status_code == 200, f"Expected 200 (own-scoped) for contributor, got {r.status_code}"
        r_data = r.json()
        assert r_data["scope"] == "OWN" and r_data["can_filter_employees"] is False
        assert {e["id"] for e in r_data["employees"]} <= {"u-kriti"}
        r_other = await client.get("/api/command-center/executive?employee_id=u-dj", headers=H(tok["kriti"]))
        assert r_other.status_code == 403, f"Expected 403 for cross-user access, got {r_other.status_code}"

        # 2. Create Hot / Warm / Cold Leads & PATCH temperature
        r1 = await client.post("/api/leads", headers=H(tok["kriti"]), json={
            "name": "Aarav Mehta", "company": "Apex Power", "temperature": "Hot",
            "estimated_value_inr": 1500000, "status": "Qualified", "owner_id": "u-kriti",
        })
        assert r1.status_code == 200, r1.text
        lead_hot = r1.json()
        assert lead_hot["temperature"] == "Hot"

        r2 = await client.post("/api/leads", headers=H(tok["kriti"]), json={
            "name": "Neha Rao", "company": "SolarGrid Ltd", "temperature": "Cold",
            "estimated_value_inr": 500000, "status": "New", "owner_id": "u-kriti",
        })
        assert r2.status_code == 200, r2.text
        r2p_denied = await client.patch(f"/api/leads/{r2.json()['id']}", headers=H(tok["kriti"]), json={"temperature": "Warm"})
        assert r2p_denied.status_code == 403
        r2p = await client.patch(f"/api/leads/{r2.json()['id']}", headers=H(tok["manoj"]), json={"temperature": "Warm"})
        assert r2p.status_code == 200 and r2p.json()["temperature"] == "Warm"

        # 3. Create Won Opportunity with Finance figures & Customer Meeting
        ro = await client.post("/api/opportunities", headers=H(tok["kriti"]), json={
            "title": "Substation Automation", "account_name": "Apex Power", "stage": "Won",
            "value_inr": 1200000, "invoiced_inr": 1000000, "collected_inr": 750000,
            "po_reference": "PO-APEX-2026", "primary_owner_id": "u-kriti",
            "contributors": [{"user_id": "u-kriti", "credit_pct": 100}],
        })
        assert ro.status_code == 200, ro.text
        opp_id = ro.json()["id"]

        await db.activities.insert_one({
            "id": str(uuid.uuid4()), "title": "Apex Technical Discovery",
            "activity_type": "Customer Meeting", "status": "Completed",
            "assigned_to": "u-kriti", "start_at": "2026-11-10T10:00:00+05:30",
        })

        # 4. Projects in Hand CRUD across Design -> Execution -> Commissioning
        rp = await client.post("/api/projects", headers=H(tok["manoj"]), json={
            "name": "Apex 33kV Switchgear", "client_name": "Apex Power", "stage": "Design",
            "contract_value_inr": 1200000, "invoiced_inr": 600000, "collected_inr": 400000,
            "progress_pct": 25, "opportunity_id": opp_id, "project_manager_id": "u-kiran",
            "start_date": "2026-11-05",
        })
        assert rp.status_code == 200, rp.text
        proj_id = rp.json()["id"]
        assert rp.json()["stage"] == "Design"

        rp_adv = await client.patch(f"/api/projects/{proj_id}", headers=H(tok["manoj"]), json={
            "stage": "Execution", "progress_pct": 55,
        })
        assert rp_adv.status_code == 200 and rp_adv.json()["stage"] == "Execution"

        # 5. Executive Command Center verification (Leadership DJ Sir)
        rcc = await client.get("/api/command-center/executive?fy_code=FY2026-27", headers=H(tok["dj"]))
        assert rcc.status_code == 200, rcc.text
        cc = rcc.json()
        assert cc["revenue_overview"]["total_revenue_inr"] == 1200000.0
        assert cc["revenue_overview"]["invoiced_inr"] == 600000.0
        assert cc["revenue_overview"]["collected_inr"] == 400000.0
        assert cc["sales_funnel"]["hot_leads"]["count"] == 1
        assert cc["sales_funnel"]["warm_leads"]["count"] == 1
        assert cc["sales_funnel"]["meetings"]["count"] == 1
        assert cc["sales_funnel"]["revenue_won"]["count"] == 1
        assert cc["projects_in_hand"]["active_projects"] == 1
        exec_stage = [s for s in cc["projects_in_hand"]["stages"] if s["stage"] == "Execution"][0]
        assert exec_stage["count"] == 1 and exec_stage["contract_value_inr"] == 1200000.0

        # 6. Monthly KPI Role Templates (Sales, Operations, Operations+Sales, EA/BA, Creative) per PRD v1.0
        rt = await client.get("/api/monthly-kpis/templates", headers=H(tok["kriti"]))
        assert rt.status_code == 200
        tpl_codes = {t["code"] for t in rt.json()}
        assert {"SALES", "OPERATIONS", "OPERATIONS_SALES", "EA_BA", "CREATIVE"} <= tpl_codes

        # Check Kiran -> OPERATIONS (5 regular + 4 optional), Vijay -> EA_BA (7 functional + 7 sales + 5 optional), Satvinder -> CREATIVE (7 creative + 7 sales + 7 optional)
        rkiran = await client.get("/api/monthly-kpis?month=2026-11&user_id=u-kiran", headers=H(tok["kiran"]))
        assert rkiran.status_code == 200 and rkiran.json()["template_code"] == "OPERATIONS"
        assert len([x for x in rkiran.json()["kpis"] if not x["is_optional"]]) == 5
        assert len([x for x in rkiran.json()["kpis"] if x["is_optional"]]) == 4

        rv = await client.get("/api/monthly-kpis?month=2026-11&user_id=u-vijay", headers=H(tok["vijay"]))
        assert rv.status_code == 200 and rv.json()["template_code"] == "EA_BA"
        assert len([x for x in rv.json()["kpis"] if x["kpi_group"] == "Functional"]) == 7
        assert len([x for x in rv.json()["kpis"] if x["kpi_group"] == "Sales & BD"]) == 7
        assert len([x for x in rv.json()["kpis"] if x["is_optional"]]) == 5

        rs = await client.get("/api/monthly-kpis?month=2026-11&user_id=u-satvinder", headers=H(tok["satvinder"]))
        assert rs.status_code == 200 and rs.json()["template_code"] == "CREATIVE"
        assert len([x for x in rs.json()["kpis"] if x["kpi_group"] == "Functional"]) == 7
        assert len([x for x in rs.json()["kpis"] if x["kpi_group"] == "Sales & BD"]) == 7
        assert len([x for x in rs.json()["kpis"] if x["is_optional"]]) == 7

        # 7. Kriti Monthly KPI Sheet: Separate Weekly Progress Log + Monthly Actuals + 120% Cap
        rk = await client.get("/api/monthly-kpis?month=2026-11", headers=H(tok["kriti"]))
        assert rk.status_code == 200
        ksheet = rk.json()
        assert ksheet["template_code"] == "SALES"
        assert ksheet["active_weight_total"] == 100.0

        # Log separate weekly progress + weekly progress notes
        wn = await client.put("/api/monthly-kpis/weekly-notes", headers=H(tok["kriti"]), json={
            "month": "2026-11", "notes": {"w1": "Reached out to 15 prospects", "w2": "Sent 3 proposals"},
        })
        assert wn.status_code == 200 and wn.json()["weekly_notes"]["w1"] == "Reached out to 15 prospects"

        wlog = await client.post("/api/monthly-kpis/weekly-log", headers=H(tok["kriti"]), json={
            "month": "2026-11", "kpi_code": "SP_FU_COMP", "week_label": "Week 1", "progress_value": 92, "remarks": "W1 check",
        })
        assert wlog.status_code == 200, wlog.text
        wlogs = await client.get("/api/monthly-kpis/weekly-logs?month=2026-11&kpi_code=SP_FU_COMP", headers=H(tok["kriti"]))
        assert wlogs.status_code == 200 and len(wlogs.json()) == 1

        # Submit blocked when manual/missing actuals exist -> structured field errors
        rsub_missing = await client.post("/api/monthly-kpis/submit", headers=H(tok["kriti"]), json={"month": "2026-11"})
        assert rsub_missing.status_code == 400 and "errors" in rsub_missing.json()["detail"]

        # Enter monthly actuals (SP_PROP_CONV target=30%, weight=15%, actual=60% -> raw 200%, capped 120%, score=18.0)
        ra = await client.put("/api/monthly-kpis/actuals", headers=H(tok["kriti"]), json={
            "month": "2026-11",
            "entries": [
                {"kpi_code": "SP_NEW_LEADS", "actual": 20},
                {"kpi_code": "SP_QUAL_LEADS", "actual": 12},
                {"kpi_code": "SP_MEETINGS", "actual": 16},
                {"kpi_code": "SP_PROP_SUB", "actual": 6},
                {"kpi_code": "SP_FU_COMP", "actual": 95},
                {"kpi_code": "SP_PROP_CONV", "actual": 60},
                {"kpi_code": "SP_CONF_SALES", "actual": 1000000},
            ],
        })
        assert ra.status_code == 200, ra.text
        conv_row = [x for x in ra.json()["kpis"] if x["kpi_code"] == "SP_PROP_CONV"][0]
        assert conv_row["achievement_pct"] == 200.0
        assert conv_row["capped_achievement_pct"] == 120.0
        assert conv_row["weighted_score"] == 18.0
        assert conv_row["status"] == "On Track"

        # 8. KPI activation/deactivation restricted strictly to Superadmin & HOD (excluded when Deactive, retains target/actual/weight)
        assert (await client.put("/api/monthly-kpis/config", headers=H(tok["kriti"]), json={
            "month": "2026-11",
            "items": [{"kpi_code": "PRJ_HANDOVER", "is_active": True}],
        })).status_code == 403
        assert (await client.put("/api/monthly-kpis/config", headers=H(tok["vijay"]), json={
            "month": "2026-11",
            "items": [{"kpi_code": "MIS_ACC", "is_active": False}],
        })).status_code == 403
        rcfg = await client.put("/api/monthly-kpis/config", headers=H(tok["manoj"]), json={
            "user_id": "u-kriti", "month": "2026-11",
            "items": [{"kpi_code": "PRJ_HANDOVER", "is_active": True}],
        })
        assert rcfg.status_code == 200
        # HOD sets 10% weight on PRJ_HANDOVER -> total becomes 110%, submit blocked
        await client.put("/api/monthly-kpis/config", headers=H(tok["manoj"]), json={
            "user_id": "u-kriti", "month": "2026-11",
            "items": [{"kpi_code": "PRJ_HANDOVER", "weight": 10}],
        })
        rsub_bad = await client.post("/api/monthly-kpis/submit", headers=H(tok["kriti"]), json={"month": "2026-11"})
        assert rsub_bad.status_code == 400 and "100%" in str(rsub_bad.json()["detail"])

        # Superadmin/HOD deactivates KPI -> weight retained as 10 on row, but excluded from 100% active total!
        rdeact = await client.put("/api/monthly-kpis/config", headers=H(tok["kiran"]), json={
            "user_id": "u-kriti", "month": "2026-11",
            "items": [{"kpi_code": "PRJ_HANDOVER", "is_active": False}],
        })
        assert rdeact.status_code == 200 and rdeact.json()["active_weight_total"] == 100.0
        prj_row = [x for x in rdeact.json()["kpis"] if x["kpi_code"] == "PRJ_HANDOVER"][0]
        assert prj_row["status"] == "Deactive" and prj_row["weight"] == 10.0

        # Toggle request workflow (employee requests regular KPI deactivation -> HOD declines)
        rtog = await client.post("/api/monthly-kpis/toggle-request", headers=H(tok["kriti"]), json={
            "month": "2026-11", "kpi_code": "SP_NEW_LEADS", "desired_active": False, "reason": "Test request",
        })
        assert rtog.status_code == 200
        rdec = await client.post(f"/api/monthly-kpis/toggle-requests/{rtog.json()['id']}/decide", headers=H(tok["manoj"]), json={
            "approve": False, "comment": "Keep active",
        })
        assert rdec.status_code == 200 and rdec.json()["status"] == "REJECTED"

        rsub = await client.post("/api/monthly-kpis/submit", headers=H(tok["kriti"]), json={"month": "2026-11"})
        assert rsub.status_code == 200, rsub.text
        sheet_id = rsub.json()["id"]
        assert rsub.json()["status"] == "SUBMITTED" and rsub.json()["locked"] is True

        # 9. Lock check while submitted
        rlock1 = await client.put("/api/monthly-kpis/actuals", headers=H(tok["kriti"]), json={
            "month": "2026-11", "entries": [{"kpi_code": "SP_NEW_LEADS", "actual": 1}],
        })
        assert rlock1.status_code == 400 and "locked" in rlock1.json()["detail"].lower()

        # 10. HOD Queue + Self-Approval Guard + Return for Correction + Resubmit + Approve & Lock
        rq = await client.get("/api/monthly-kpis/queue", headers=H(tok["manoj"]))
        assert rq.status_code == 200 and any(x["id"] == sheet_id for x in rq.json())

        assert (await client.post(f"/api/monthly-kpis/{sheet_id}/approve", headers=H(tok["kriti"]), json={})).status_code == 403

        rret = await client.post(f"/api/monthly-kpis/{sheet_id}/return", headers=H(tok["manoj"]), json={"comment": "Please verify proposals"})
        assert rret.status_code == 200 and rret.json()["status"] == "RETURNED" and rret.json()["locked"] is False

        rsub2 = await client.post("/api/monthly-kpis/submit", headers=H(tok["kriti"]), json={"month": "2026-11"})
        assert rsub2.status_code == 200
        rapp = await client.post(f"/api/monthly-kpis/{sheet_id}/approve", headers=H(tok["manoj"]), json={"comment": "Approved"})
        assert rapp.status_code == 200 and rapp.json()["status"] == "APPROVED" and rapp.json()["locked"] is True

        rlock2 = await client.put("/api/monthly-kpis/actuals", headers=H(tok["kriti"]), json={
            "month": "2026-11", "entries": [{"kpi_code": "SP_NEW_LEADS", "actual": 1}],
        })
        assert rlock2.status_code == 400

        # 11. All 8 PRD KPI Reports + Excel/PDF exports
        for rep_id in (
            "kpi-monthly-scorecards", "kpi-dept-summary", "kpi-score-comparison",
            "kpi-achievement", "kpi-active-deactivated", "kpi-submission-status",
            "kpi-historical", "kpi-weekly-history",
        ):
            rr = await client.get(f"/api/reports/{rep_id}?start=2026-04-01&end=2026-11-30&month=2026-11", headers=H(tok["dj"]))
            assert rr.status_code == 200, (rep_id, rr.text)
            assert len(rr.json()["rows"]) >= 1, rep_id

        rx = await client.get("/api/reports/kpi-monthly-scorecards?start=2026-04-01&end=2026-11-30&format=xlsx", headers=H(tok["dj"]))
        assert rx.status_code == 200 and len(rx.content) > 100
        rp_pdf = await client.get("/api/reports/kpi-score-comparison?start=2026-04-01&end=2026-11-30&format=pdf", headers=H(tok["dj"]))
        assert rp_pdf.status_code == 200 and rp_pdf.content.startswith(b"%PDF")

        # 12. Audit logs & Notifications persisted
        audit_actions = {l["action"] for l in db.audit_logs.docs}
        for exp_act in (
            "PROJECT_CREATED", "PROJECT_STAGE_CHANGED", "WEEKLY_KPI_PROGRESS_LOGGED",
            "MONTHLY_KPI_ACTUAL_UPDATED", "KPI_ACTIVATED", "KPI_DEACTIVATED",
            "KPI_TOGGLE_REQUESTED", "MONTHLY_SCORECARD_SUBMITTED",
            "MONTHLY_SCORECARD_RETURNED", "MONTHLY_SCORECARD_APPROVED",
        ):
            assert exp_act in audit_actions, f"Missing audit action {exp_act}"

        notif_types = {n["type"] for n in db.notifications.docs}
        assert {"SCORECARD_SUBMITTED", "SCORECARD_CONFIRMED", "SCORECARD_RETURNED", "SCORECARD_APPROVED", "KPI_TOGGLE_REQUEST"} <= notif_types

        # 13. Daily Task Planning, Checkmark Persistence & 11 PM IST Reporting Cutoff
        from datetime import datetime, timedelta, timezone
        orig_now_ist = act_mod._now_ist
        try:
            act_mod._now_ist = lambda: datetime(2026, 12, 2, 10, 0, 0, tzinfo=act_mod.IST)
            rep_date = "2026-12-02"

            vijay_sheet_before = await client.get("/api/monthly-kpis?month=2026-11&user_id=u-vijay", headers=H(tok["vijay"]))
            vijay_score_before = vijay_sheet_before.json()["overall_score"]

            # No valid tasks or task without timeframe -> 400
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={"date": rep_date, "tasks": []})).status_code == 400
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={
                "date": rep_date, "tasks": [{"task_id": "t-no-tf", "description": "No timeframe task", "timeframe": "", "completed": True}],
            })).status_code == 400

            # 10:00 AM IST: Create task & toggle checkmark -> persists across calendar reload
            rtask = await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Prepare MIS report", "activity_type": "Task", "due_date": rep_date, "due_time": "11:00",
                "calendar_date": rep_date, "timeframe": f"{rep_date} 11:00", "priority": "High",
                "start_at": f"{rep_date}T11:00:00+05:30", "end_at": f"{rep_date}T11:30:00+05:30",
            })
            assert rtask.status_code == 200
            tid1 = rtask.json()["id"]

            rchk = await client.patch(f"/api/calendar/events/{tid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Completed"})
            assert rchk.status_code == 200 and rchk.json()["status"] == "Completed"
            reloaded = [e for e in (await client.get(f"/api/calendar/events?start={rep_date}&end={rep_date}&scope=mine", headers=H(tok["vijay"]))).json() if e["id"] == tid1]
            assert reloaded and reloaded[0]["status"] == "Completed", "Checkmark must persist across reload"

            # 10:59 PM IST: Update task & submit before 11:00 PM IST -> Submitted & locked
            act_mod._now_ist = lambda: datetime(2026, 12, 2, 22, 59, 0, tzinfo=act_mod.IST)
            assert (await client.patch(f"/api/calendar/events/{tid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Planned"})).status_code == 200
            assert (await client.patch(f"/api/calendar/events/{tid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Completed"})).status_code == 200

            tasks_10 = [{"task_id": tid1, "description": "Prepare MIS report", "timeframe": f"{rep_date} 11:00", "priority": "High", "completed": True}] + [
                {"task_id": f"t-{i}", "description": f"Task {i}", "timeframe": f"{rep_date} {12 + (i % 6)}:00", "priority": "Medium", "completed": (i <= 3)}
                for i in range(2, 11)
            ]
            rs = await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={"date": rep_date, "tasks": tasks_10})
            assert rs.status_code == 200, rs.text
            assert rs.json()["report_state"]["status"] == "Submitted"
            assert rs.json()["report_state"]["editable"] is False
            assert rs.json()["latest"]["completed_tasks"] == 3 and rs.json()["latest"]["completion_pct"] == 30.0

            # Read-only after submission: employee cannot toggle checkmark, add task, or re-submit for submitted date
            assert (await client.patch(f"/api/calendar/events/{tid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Planned"})).status_code == 403
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={"date": rep_date, "tasks": tasks_10})).status_code == 403

            # KPI actual achievement remains unchanged after task submissions
            vijay_sheet_after = await client.get("/api/monthly-kpis?month=2026-11&user_id=u-vijay", headers=H(tok["vijay"]))
            assert vijay_sheet_after.json()["overall_score"] == vijay_score_before
            assert {"DAILY_TASK_PROGRESS_UPDATED", "DAILY_TASK_PROGRESS_SUBMITTED"} <= {l["action"] for l in db.audit_logs.docs}
        finally:
            act_mod._now_ist = orig_now_ist

        # 14. Calendar Default Cleanup & Daily Sales Meet Recurrence + 2nd Saturday Off Day
        # Seed stale system/proto records plus a genuine employee activity, then verify cleanup
        await db.activities.insert_one({"id": "proto-old-1", "title": "Test drive - Old", "activity_type": "Appointment", "start_at": "2026-11-14T10:00:00+00:00", "end_at": "2026-11-14T11:00:00+00:00", "assigned_to": "u-vijay"})
        await db.activities.insert_one({"id": "sys-fr-2026-11-02", "title": "Fortnightly Performance Review", "activity_type": "Meeting", "start_at": "2026-11-02T05:30:00+00:00", "end_at": "2026-11-02T06:30:00+00:00", "system": True})
        from seed import run_migrations
        await run_migrations(db)
        remaining_ids = {d["id"] for d in db.activities.docs}
        assert "proto-old-1" not in remaining_ids and "sys-fr-2026-11-02" not in remaining_ids
        assert tid1 in remaining_ids, "Genuine employee-created activity must be preserved"

        # Check Nov 2026, Dec 2026, Jan 2027, and future month (e.g. Aug 2027 where 2nd Sat = Aug 14, and May 2027 where 2nd Sat = May 8)
        for m_start, m_end, off_2nd_sat, off_sun, on_sats in [
            ("2026-11-01", "2026-11-30", "2026-11-14", "2026-11-15", ["2026-11-07", "2026-11-21", "2026-11-28"]),
            ("2026-12-01", "2026-12-31", "2026-12-12", "2026-12-13", ["2026-12-05", "2026-12-19", "2026-12-26"]),
            ("2027-01-01", "2027-01-31", "2027-01-09", "2027-01-10", ["2027-01-02", "2027-01-16", "2027-01-23", "2027-01-30"]),
            ("2027-05-01", "2027-05-31", "2027-05-08", "2027-05-09", ["2027-05-01", "2027-05-15", "2027-05-22", "2027-05-29"]),
        ]:
            cal_res = await client.get(f"/api/calendar/events?start={m_start}&end={m_end}&scope=mine", headers=H(tok["vijay"]))
            assert cal_res.status_code == 200
            sys_ev = [e for e in cal_res.json() if e.get("system")]
            sys_ids = {e["id"] for e in sys_ev}
            assert all(e["title"] == "Daily Sales Meet" for e in sys_ev), f"Unexpected system events: {sys_ev}"
            assert not any("sys-fr-" in eid for eid in sys_ids)
            assert f"sys-dsm-{off_2nd_sat}" not in sys_ids, f"2nd Saturday {off_2nd_sat} must be off"
            assert f"sys-dsm-{off_sun}" not in sys_ids, f"Sunday {off_sun} must be off"
            for sat in on_sats:
                assert f"sys-dsm-{sat}" in sys_ids, f"Working Saturday {sat} must have Daily Sales Meet"

        # 15. PRD v1.1 Enhancements: Integrated Project+Opportunity, RBAC Edit/Archive/Delete, Open Campaigns + Dashboard, Calendar Lock & Late Approvals
        # 15a. Non-privileged user cannot edit, archive, or delete Projects/Leads
        assert (await client.patch(f"/api/projects/{proj_id}", headers=H(tok["kriti"]), json={"progress_pct": 60})).status_code == 403
        assert (await client.post(f"/api/projects/{proj_id}/archive", headers=H(tok["kriti"]))).status_code == 403
        assert (await client.delete(f"/api/projects/{proj_id}", headers=H(tok["kriti"]))).status_code == 403

        # 15b. Manoj creates an integrated Project + linked Opportunity (defaults to 100% for Primary Owner Kriti)
        rp_int = await client.post("/api/projects", headers=H(tok["manoj"]), json={
            "name": "Integrated Plant Retrofit",
            "client_name": "Apex Manufacturing",
            "stage": "Design",
            "progress_pct": 10,
            "contract_value_inr": 500000,
            "invoiced_inr": 100000,
            "collected_inr": 50000,
            "project_manager_id": "u-kiran",
            "create_opportunity": True,
            "decision_maker": "R. Mehta",
            "opp_stage": "Proposal Submitted",
            "expected_close_date": "2027-02-28",
            "primary_owner_id": "u-kriti",
        })
        assert rp_int.status_code == 200, rp_int.text
        int_proj = rp_int.json()
        assert int_proj.get("opportunity_id"), "Expected linked opportunity_id"
        int_opp_id = int_proj["opportunity_id"]

        # Primary owner exclusive Credit Split editing (sum must equal 100%)
        assert (await client.patch(
            f"/api/opportunities/{int_opp_id}/credit-split",
            headers=H(tok["manoj"]),
            json={"contributors": [{"user_id": "u-kriti", "credit_pct": 50}, {"user_id": "u-satvinder", "credit_pct": 50}]},
        )).status_code == 403
        assert (await client.patch(
            f"/api/opportunities/{int_opp_id}/credit-split",
            headers=H(tok["kriti"]),
            json={"contributors": [{"user_id": "u-kriti", "credit_pct": 50}, {"user_id": "u-satvinder", "credit_pct": 30}]},
        )).status_code == 400
        rcs = await client.patch(
            f"/api/opportunities/{int_opp_id}/credit-split",
            headers=H(tok["kriti"]),
            json={"contributors": [{"user_id": "u-kriti", "credit_pct": 70}, {"user_id": "u-satvinder", "credit_pct": 30}]},
        )
        assert rcs.status_code == 200, rcs.text

        # Kiran archives Project -> excluded from active list & Command Center active_projects; restore -> delete
        assert (await client.post(f"/api/projects/{int_proj['id']}/archive", headers=H(tok["kiran"]))).status_code == 200
        active_ids = {p["id"] for p in (await client.get("/api/projects", headers=H(tok["kriti"]))).json()}
        assert int_proj["id"] not in active_ids
        all_ids = {p["id"] for p in (await client.get("/api/projects?include_archived=true", headers=H(tok["kiran"]))).json()}
        assert int_proj["id"] in all_ids
        assert (await client.post(f"/api/projects/{int_proj['id']}/restore", headers=H(tok["kiran"]))).status_code == 200
        assert (await client.delete(f"/api/projects/{int_proj['id']}", headers=H(tok["manoj"]))).status_code == 200

        # Lead Archive / Restore RBAC & default exclusion
        assert (await client.post(f"/api/leads/{r2.json()['id']}/archive", headers=H(tok["kriti"]))).status_code == 403
        assert (await client.post(f"/api/leads/{r2.json()['id']}/archive", headers=H(tok["kiran"]))).status_code == 200
        active_lead_ids = {l["id"] for l in (await client.get("/api/leads", headers=H(tok["kriti"]))).json()}
        assert r2.json()["id"] not in active_lead_ids
        assert (await client.post(f"/api/leads/{r2.json()['id']}/restore", headers=H(tok["kiran"]))).status_code == 200

        # 15c. Marketing Campaigns: all users can create/edit/delete + live Marketing Activity Dashboard on Command Center
        rc_new = await client.post("/api/campaigns", headers=H(tok["kriti"]), json={
            "name": "Q4 Industrial Expo", "channel": "Events", "status": "Running",
            "budget_inr": 150000, "spend_inr": 45000,
            "start_date": "2026-11-01", "end_date": "2026-12-31", "owner_id": "u-kriti",
        })
        assert rc_new.status_code == 200, rc_new.text
        camp_id = rc_new.json()["id"]
        rc_ed = await client.patch(f"/api/campaigns/{camp_id}", headers=H(tok["vijay"]), json={"status": "Running", "spend_inr": 52000})
        assert rc_ed.status_code == 200 and rc_ed.json()["spend_inr"] == 52000

        cc_mkt = (await client.get("/api/command-center/executive?fy_code=FY2026-27", headers=H(tok["dj"]))).json()["marketing_activity"]
        assert cc_mkt["total_campaigns"] >= 1 and cc_mkt["running_campaigns"] >= 1
        assert any(it["id"] == camp_id and it["name"] == "Q4 Industrial Expo" for it in cc_mkt["items"])
        camps_list = (await client.get("/api/campaigns", headers=H(tok["vijay"]))).json()
        assert any(c["id"] == camp_id and c.get("owner_name") == "Kriti Singh" for c in camps_list)
        assert (await client.delete(f"/api/campaigns/{camp_id}", headers=H(tok["kriti"]))).status_code == 200

        # 15d. Calendar Edit/Delete RBAC + 11:00 PM IST Date-Wise Reporting Lock & Independent Late Approval (Manoj OR Kiran)
        past_date = "2026-11-25"
        other_open_date = "2026-12-03"
        orig_now = act_mod._now_ist
        try:
            # Create tasks for past_date during its Draft window
            act_mod._now_ist = lambda: datetime(2026, 11, 25, 10, 0, 0, tzinfo=act_mod.IST)
            rt_late1 = await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Overdue Client Call", "activity_type": "Task", "due_date": past_date, "due_time": "09:00",
                "calendar_date": past_date, "timeframe": f"{past_date} 09:00", "priority": "High",
                "start_at": f"{past_date}T09:00:00+05:30", "end_at": f"{past_date}T09:30:00+05:30",
            })
            rt_late2 = await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Overdue Follow-up 2", "activity_type": "Task", "due_date": past_date, "due_time": "10:00",
                "calendar_date": past_date, "timeframe": f"{past_date} 10:00", "priority": "Medium",
                "start_at": f"{past_date}T10:00:00+05:30", "end_at": f"{past_date}T10:30:00+05:30",
            })
            assert rt_late1.status_code == 200 and rt_late2.status_code == 200
            ltid1, ltid2 = rt_late1.json()["id"], rt_late2.json()["id"]

            # Advance server IST clock to 11:01 PM IST on past_date (Deadline Missed)
            act_mod._now_ist = lambda: datetime(2026, 11, 25, 23, 1, 0, tzinfo=act_mod.IST)

            # Calendar Edit & Delete restricted to Superadmin, Kiran, Manoj
            assert (await client.patch(f"/api/calendar/events/{ltid1}", headers=H(tok["vijay"]), json={"title": "Hacked", "start_at": f"{past_date}T09:00:00+05:30", "end_at": f"{past_date}T09:30:00+05:30"})).status_code == 403
            assert (await client.delete(f"/api/calendar/events/{ltid1}", headers=H(tok["vijay"]))).status_code == 403
            assert (await client.patch(f"/api/calendar/events/{ltid1}", headers=H(tok["kiran"]), json={
                "title": "Overdue Client Call (Checked)", "activity_type": "Task", "due_date": past_date, "due_time": "09:00",
                "timeframe": f"{past_date} 09:00", "priority": "High",
                "start_at": f"{past_date}T09:00:00+05:30", "end_at": f"{past_date}T09:30:00+05:30",
            })).status_code == 200

            # Date status is Deadline Missed + notifications sent to employee, Manoj, Kiran
            ms = await client.get(f"/api/calendar/missed-status?date={past_date}", headers=H(tok["vijay"]))
            assert ms.status_code == 200 and ms.json()["report_state"]["status"] == "Deadline Missed"
            assert ms.json()["report_state"]["editable"] is False
            missed_notifs = [n for n in db.notifications.docs if n.get("type") == "CALENDAR_MISSED"]
            assert {n["user_id"] for n in missed_notifs} >= {"u-vijay", "u-manoj", "u-kiran"}
            manoj_notifs = (await client.get("/api/notifications", headers=H(tok["manoj"]))).json()
            assert any(n.get("type") == "CALENDAR_MISSED" for n in manoj_notifs)

            # 11:01 PM IST lock: employee CANNOT add task, toggle checkmark, or submit for past_date
            assert (await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Blocked Task", "activity_type": "Task", "due_date": past_date, "due_time": "14:00",
                "calendar_date": past_date, "timeframe": f"{past_date} 14:00",
                "start_at": f"{past_date}T14:00:00+05:30", "end_at": f"{past_date}T14:30:00+05:30",
            })).status_code == 403
            assert (await client.patch(f"/api/calendar/events/{ltid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Completed"})).status_code == 403
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={
                "date": past_date,
                "tasks": [{"task_id": ltid1, "description": "Overdue Client Call", "timeframe": f"{past_date} 09:00", "completed": True}],
            })).status_code == 403

            # Per-date isolation: future/other open date (2026-12-03) remains Draft & unlocked
            assert (await client.post("/api/calendar/events", headers=H(tok["vijay"]), json={
                "title": "Next Week Task", "activity_type": "Task", "due_date": other_open_date, "due_time": "10:00",
                "calendar_date": other_open_date, "timeframe": f"{other_open_date} 10:00",
                "start_at": f"{other_open_date}T10:00:00+05:30", "end_at": f"{other_open_date}T10:30:00+05:30",
            })).status_code == 200

            # Employee requests late approval for past_date -> visible to BOTH Manoj & Kiran; duplicate pending blocked (400)
            req1 = await client.post("/api/calendar/missed-approvals", headers=H(tok["vijay"]), json={
                "task_id": ltid1, "activity_date": past_date,
                "activity_details": "Daily activity report for 2026-11-25",
                "timeframe": f"{past_date} 23:00",
                "reason": "Client visit overran past 11 PM IST",
            })
            assert req1.status_code == 200, req1.text
            req1_id = req1.json()["id"]
            assert req1.json()["employee_department"]
            assert (await client.post("/api/calendar/missed-approvals", headers=H(tok["vijay"]), json={
                "activity_date": past_date, "reason": "Duplicate attempt",
            })).status_code == 400

            manoj_pending = (await client.get("/api/calendar/missed-approvals?status=PENDING", headers=H(tok["manoj"]))).json()
            kiran_pending = (await client.get("/api/calendar/missed-approvals?status=PENDING", headers=H(tok["kiran"]))).json()
            assert any(r["id"] == req1_id for r in manoj_pending) and any(r["id"] == req1_id for r in kiran_pending)

            # Mandatory approver comment & self-approval guard
            assert (await client.post(
                f"/api/calendar/missed-approvals/{req1_id}/decide",
                headers=H(tok["manoj"]),
                json={"decision": "REJECTED", "comments": "   "},
            )).status_code == 400

            # Manoj rejects req1 -> date remains locked, Kiran cannot re-decide already-decided request (400)
            rej = await client.post(
                f"/api/calendar/missed-approvals/{req1_id}/decide",
                headers=H(tok["manoj"]),
                json={"decision": "REJECTED", "comments": "Need call summary first"},
            )
            assert rej.status_code == 200 and rej.json()["status"] == "REJECTED"
            assert (await client.post(
                f"/api/calendar/missed-approvals/{req1_id}/decide",
                headers=H(tok["kiran"]),
                json={"decision": "APPROVED", "comments": "Second approver override"},
            )).status_code == 400
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={
                "date": past_date,
                "tasks": [{"task_id": ltid1, "description": "Overdue Client Call", "timeframe": f"{past_date} 09:00", "completed": True}],
            })).status_code == 403

            # Vijay re-requests & Kiran Kulkarni (Super Admin) approves INDEPENDENTLY (no dual approval needed!)
            req2 = await client.post("/api/calendar/missed-approvals", headers=H(tok["vijay"]), json={
                "task_id": ltid1, "activity_date": past_date,
                "activity_details": "Client call summary attached",
                "timeframe": f"{past_date} 23:00",
                "reason": "Attached MOM after client call",
            })
            assert req2.status_code == 200
            req2_id = req2.json()["id"]
            app2 = await client.post(
                f"/api/calendar/missed-approvals/{req2_id}/decide",
                headers=H(tok["kiran"]),
                json={"decision": "APPROVED", "comments": "Verified MOM with client"},
            )
            assert app2.status_code == 200 and app2.json()["status"] == "APPROVED"

            # Immediately removed from Manoj's pending queue & Manoj cannot act on decided request
            assert not any(r["id"] == req2_id for r in (await client.get("/api/calendar/missed-approvals?status=PENDING", headers=H(tok["manoj"]))).json())
            assert (await client.post(
                f"/api/calendar/missed-approvals/{req2_id}/decide",
                headers=H(tok["manoj"]),
                json={"decision": "REJECTED", "comments": "Too late"},
            )).status_code == 400

            # Now past_date is temporarily unlocked: employee can tick checkmarks & submit -> Late Submitted & re-locked!
            assert (await client.patch(f"/api/calendar/events/{ltid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Completed"})).status_code == 200
            sub_unlocked = await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={
                "date": past_date,
                "tasks": [
                    {"task_id": ltid1, "description": "Overdue Client Call", "timeframe": f"{past_date} 09:00", "completed": True},
                    {"task_id": ltid2, "description": "Overdue Follow-up 2", "timeframe": f"{past_date} 10:00", "completed": True},
                ],
            })
            assert sub_unlocked.status_code == 200, sub_unlocked.text
            assert sub_unlocked.json()["report_state"]["status"] == "Late Submitted"
            assert sub_unlocked.json()["report_state"]["editable"] is False
            # Temporary unlock expired upon submission -> further edit/submit blocked (403)
            assert (await client.patch(f"/api/calendar/events/{ltid1}/task-progress", headers=H(tok["vijay"]), json={"status": "Planned"})).status_code == 403
            assert (await client.post("/api/calendar/tasks/submit", headers=H(tok["vijay"]), json={
                "date": past_date,
                "tasks": [{"task_id": ltid1, "description": "Overdue Client Call", "timeframe": f"{past_date} 09:00", "completed": True}],
            })).status_code == 403

            # Authorised reopening by Manoj + self-approval guard on own request
            assert (await client.post(
                f"/api/calendar/reports/u-vijay/{past_date}/reopen",
                headers=H(tok["manoj"]),
                json={"comments": "Reopened for final correction"},
            )).status_code == 200
            req_manoj = await client.post("/api/calendar/missed-approvals", headers=H(tok["manoj"]), json={
                "activity_date": past_date, "reason": "Manoj missed own date",
            })
            assert req_manoj.status_code == 200
            assert (await client.post(
                f"/api/calendar/missed-approvals/{req_manoj.json()['id']}/decide",
                headers=H(tok["manoj"]),
                json={"decision": "APPROVED", "comments": "Self approve attempt"},
            )).status_code == 403
        finally:
            act_mod._now_ist = orig_now

        final_audits = {l["action"] for l in db.audit_logs.docs}
        assert {
            "CALENDAR_LATE_SUBMISSION_REQUESTED",
            "CALENDAR_LATE_SUBMISSION_REJECTED",
            "CALENDAR_LATE_SUBMISSION_APPROVED",
            "CALENDAR_LATE_REPORT_SUBMITTED",
            "CALENDAR_REPORT_REOPENED",
        } <= final_audits

        # 16. Database cleanup (preserve only users, roles, permissions & catalog metadata) & 100% dynamic zero-state verification
        from scripts.reset_non_user_data import PRESERVED_COLLECTIONS
        for cname, coll in list(db._colls.items()):
            if cname not in PRESERVED_COLLECTIONS:
                await coll.delete_many({})
        assert len(db.users.docs) >= 6 and len(db.roles.docs) >= 1
        assert len(db.leads.docs) == 0 and len(db.opportunities.docs) == 0 and len(db.projects.docs) == 0 and len(db.campaigns.docs) == 0

        cc_empty = (await client.get("/api/command-center/executive?fy_code=FY2026-27", headers=H(tok["dj"]))).json()
        assert cc_empty["revenue_overview"]["total_revenue_inr"] == 0.0
        assert cc_empty["revenue_overview"]["invoiced_inr"] == 0.0
        assert cc_empty["revenue_overview"]["collected_inr"] == 0.0
        assert cc_empty["sales_funnel"]["total_leads"]["count"] == 0
        assert cc_empty["projects_in_hand"]["active_projects"] == 0
        assert cc_empty["marketing_activity"]["total_campaigns"] == 0 and cc_empty["marketing_activity"]["items"] == []
        assert (await client.get("/api/leads", headers=H(tok["kriti"]))).json() == []
        assert (await client.get("/api/projects", headers=H(tok["kriti"]))).json() == []
        assert (await client.get("/api/campaigns", headers=H(tok["kriti"]))).json() == []
        assert (await client.get("/api/dashboard/me?fy_code=FY2026-27", headers=H(tok["kriti"]))).status_code == 200
        assert (await client.get("/api/reports/sales-performance?start=2026-04-01&end=2026-12-31", headers=H(tok["manoj"]))).status_code == 200

        # 17. Super Admin (Kiran) can update his own roles/extra permissions/contributor profile -> OPERATIONS_SALES KPIs
        assert (await client.patch("/api/users/u-kiran", headers=H(tok["manoj"]), json={"designation": "Nope"})).status_code == 403
        assert (await client.patch("/api/users/u-kiran", headers=H(tok["kiran"]), json={"is_active": False})).status_code == 400
        rk_self = await client.patch("/api/users/u-kiran", headers=H(tok["kiran"]), json={
            "role_codes": ["USER_ONBOARDING_ADMIN", "SALES_MARKETING_CONTRIBUTOR", "OPERATIONS_COORDINATOR"],
            "extra_permissions": ["TARGETS_APPROVE", "CALENDAR_MISSED_APPROVE", "RECORDS_EDIT_ARCHIVE"],
            "is_sales_contributor": True,
            "sales_target_eligible": True,
            "activity_kpi_eligible": True,
        })
        assert rk_self.status_code == 200, rk_self.text
        assert "SYSTEM_ADMINISTRATOR" in rk_self.json()["role_codes"]
        assert {"USER_ONBOARDING_ADMIN", "SALES_MARKETING_CONTRIBUTOR", "OPERATIONS_COORDINATOR"} <= set(rk_self.json()["role_codes"])
        assert {"TARGETS_APPROVE", "CALENDAR_MISSED_APPROVE", "RECORDS_EDIT_ARCHIVE"} <= set(rk_self.json()["extra_permissions"])
        from kpi_catalog import template_code_for_user
        assert template_code_for_user(rk_self.json()) == "OPERATIONS_SALES"
        rk_sheet = await client.get("/api/monthly-kpis?month=2026-12&user_id=u-kiran", headers=H(tok["kiran"]))
        assert rk_sheet.status_code == 200 and rk_sheet.json()["template_code"] == "OPERATIONS_SALES"
        assert rk_sheet.json()["active_weight_total"] == 100.0

        # 18. Lead Follow-up Notifications & Calendar Sync (AT-01..AT-14)
        from datetime import datetime, time as dtime, timedelta as dtd
        from zoneinfo import ZoneInfo
        ist = ZoneInfo("Asia/Kolkata")
        now_ist_fixed = datetime(2026, 12, 10, 10, 0, 0, tzinfo=ist)
        f_date = "2026-12-12"

        # Super Admin configures escalation threshold; non-super-admin is blocked (403)
        assert (await client.put("/api/settings/lead-followup", headers=H(tok["manoj"]), json={"overdue_escalation_days": 2})).status_code == 403
        assert (await client.put("/api/settings/lead-followup", headers=H(tok["kiran"]), json={"overdue_escalation_days": 2})).status_code == 200

        # Register mock Web Push subscription & hook for Kriti and Manoj; omit for Kabir (AT-10)
        push_calls = []
        async def _mock_push_sender(sub, payload):
            push_calls.append((sub["user_id"], payload["title"], payload["url"]))
            return 201, None
        lf_mod._PUSH_SENDER_OVERRIDE = _mock_push_sender

        assert (await client.post("/api/push/subscribe", headers=H(tok["kriti"]), json={
            "endpoint": "https://push.example.test/kriti-sub",
            "keys": {"p256dh": "k1", "auth": "a1"},
        })).status_code == 200
        assert (await client.post("/api/push/subscribe", headers=H(tok["manoj"]), json={
            "endpoint": "https://push.example.test/manoj-sub",
            "keys": {"p256dh": "k2", "auth": "a2"},
        })).status_code == 200

        # Track emails via monkeypatched send_email
        sent_emails = []
        orig_send_email = lf_mod.send_email
        async def _mock_email(*, to, subject, html, reply_to=None):
            if "fail@" in to:
                raise RuntimeError("SMTP transient error")
            sent_emails.append((to, subject, html))
            return "mock-ok"
        lf_mod.send_email = _mock_email

        try:
            # AT-01: Create lead with future follow-up date (no time -> defaults to 09:00 AM IST)
            rlf = await client.post("/api/leads", headers=H(tok["kriti"]), json={
                "name": "Rohan Shah",
                "company": "ABC Automotive",
                "email": "rohan@abcauto.in",
                "phone": "9876543210",
                "source": "Inbound",
                "status": "New",
                "temperature": "Hot",
                "estimated_value_inr": 250000,
                "owner_id": "u-kriti",
                "follow_up_date": f_date,
            })
            assert rlf.status_code == 200, rlf.text
            lf_lead = rlf.json()
            assert lf_lead["follow_up_date"] == f_date and lf_lead["follow_up_time"] is None
            ev_id = lf_lead["follow_up_event_id"]
            assert ev_id
            ev_doc = await db.activities.find_one({"id": ev_id}, {"_id": 0})
            assert ev_doc and ev_doc["activity_type"] == "Follow-up" and ev_doc["source_type"] == "LEAD_FOLLOWUP"
            assert "Lead Follow-up" in ev_doc["title"] and ev_doc["lead_id"] == lf_lead["id"]
            assert ev_doc["due_time"] == "09:00"
            assert await db.lead_followup_schedules.count_documents({"lead_id": lf_lead["id"], "status": "PENDING"}) == 2

            # Calendar Read-Only guard on linked Lead Follow-up event
            assert (await client.delete(f"/api/calendar/events/{ev_id}", headers=H(tok["kiran"]))).status_code == 400

            # AT-14: Direct navigation /api/leads/{id} respects OWN visibility
            assert (await client.get(f"/api/leads/{lf_lead['id']}", headers=H(tok["kriti"]))).status_code == 200
            assert (await client.get(f"/api/leads/{lf_lead['id']}", headers=H(tok["satvinder"]))).status_code == 403
            assert (await client.get(f"/api/leads/{lf_lead['id']}", headers=H(tok["manoj"]))).status_code == 200

            # AT-02: Upcoming (1 calendar day before -> 2026-12-11)
            st_up = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 11, 9, 5, tzinfo=ist))
            assert st_up["upcoming"] == 1 and st_up["due_today"] == 0
            # Duplicate prevention (AT-13)
            st_up_dup = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 11, 14, 0, tzinfo=ist))
            assert st_up_dup["upcoming"] == 0
            assert any("Upcoming lead follow-up" in s for _, s, _ in sent_emails)
            assert any(uid == "u-kriti" and f"/app/leads?leadId={lf_lead['id']}" == url for uid, _, url in push_calls)

            # AT-03: Due Today on 2026-12-12 before 9 AM -> not due; at 09:05 AM -> sent
            st_due_early = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 12, 8, 55, tzinfo=ist))
            assert st_due_early["due_today"] == 0
            st_due = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 12, 9, 5, tzinfo=ist))
            assert st_due["due_today"] == 1

            # AT-04: Overdue once per day on 2026-12-13 (1 day overdue < 2 threshold -> no escalation yet)
            st_ov1 = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 13, 9, 5, tzinfo=ist))
            assert st_ov1["overdue"] == 1 and st_ov1["escalation"] == 0
            assert (await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 13, 18, 0, tzinfo=ist)))["overdue"] == 0

            # AT-09: Day 2 overdue (2026-12-14) reaches threshold=2 -> HOD (Manoj) receives Escalation ONCE + employee gets daily Overdue
            st_ov2 = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 14, 9, 5, tzinfo=ist))
            assert st_ov2["overdue"] == 1 and st_ov2["escalation"] == 1
            st_ov2_dup = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 14, 17, 0, tzinfo=ist))
            assert st_ov2_dup["escalation"] == 0 and st_ov2_dup["overdue"] == 0
            manoj_esc = [n for n in db.notifications.docs if n["user_id"] == "u-manoj" and n.get("notification_type") == "Escalation"]
            assert len(manoj_esc) == 1 and manoj_esc[0]["link"] == f"/app/leads?leadId={lf_lead['id']}"

            # AT-05: Reschedule follow-up date & time -> updates SAME Calendar event, cancels old pending, creates new schedule
            r_resched = await client.patch(f"/api/leads/{lf_lead['id']}/follow-up", headers=H(tok["kriti"]), json={
                "follow_up_date": "2026-12-20",
                "follow_up_time": "15:30",
            })
            assert r_resched.status_code == 200
            assert await db.activities.count_documents({"lead_id": lf_lead["id"], "source_type": "LEAD_FOLLOWUP"}) == 1
            ev_after = await db.activities.find_one({"id": ev_id}, {"_id": 0})
            assert ev_after["calendar_date"] == "2026-12-20" and ev_after["due_time"] == "15:30"

            # AT-08: Reassign lead to Satvinder (who has no push subscription -> push=NOT_APPLICABLE, in-app & email still succeed)
            r_reas = await client.patch(f"/api/leads/{lf_lead['id']}", headers=H(tok["manoj"]), json={"owner_id": "u-satvinder"})
            assert r_reas.status_code == 200
            assert (await db.activities.find_one({"id": ev_id}, {"_id": 0}))["assigned_to"] == "u-satvinder"
            st_re_due = await lf_mod.process_lead_followup_notifications(now_override=datetime(2026, 12, 20, 15, 35, tzinfo=ist))
            assert st_re_due["due_today"] == 1
            re_notif = [n for n in db.notifications.docs if n["user_id"] == "u-satvinder" and n.get("lead_id") == lf_lead["id"]]
            assert len(re_notif) == 1 and re_notif[0]["push_status"] == "NOT_APPLICABLE" and re_notif[0]["email_status"] == "SENT"

            # AT-11: Email failure does NOT block In-App or Push, and records email_status=FAILED
            await db.users.update_one({"id": "u-kriti"}, {"$set": {"email": "fail@focusengineering.in"}})
            rlf2 = await client.post("/api/leads", headers=H(tok["kriti"]), json={
                "name": "Meera Nair",
                "company": "PQR Enterprises",
                "email": "meera@pqr.in",
                "owner_id": "u-kriti",
                "follow_up_date": "2026-12-05",
                "follow_up_time": "08:00",
            })
            assert rlf2.status_code == 200
            fail_notifs = [n for n in db.notifications.docs if n.get("lead_id") == rlf2.json()["id"]]
            assert len(fail_notifs) >= 1 and fail_notifs[0]["in_app_status"] == "SENT"
            assert fail_notifs[0]["email_status"] == "FAILED" and fail_notifs[0]["push_status"] == "SENT"

            # AT-06: Complete follow-up -> marks Calendar Completed and stops future reminders
            r_done = await client.patch(f"/api/leads/{lf_lead['id']}/follow-up", headers=H(tok["satvinder"]), json={
                "follow_up_status": "Completed",
            })
            assert r_done.status_code == 200 and r_done.json()["follow_up_status"] == "Completed"
            assert (await db.activities.find_one({"id": ev_id}, {"_id": 0}))["status"] == "Completed"
            assert await db.lead_followup_schedules.count_documents({"lead_id": lf_lead["id"], "status": "PENDING"}) == 0

            # AT-07: Clear / cancel follow-up -> removes active orphan Calendar entry
            r_clr_lead = await client.post("/api/leads", headers=H(tok["kriti"]), json={
                "name": "Arjun Mehta",
                "company": "XYZ Motors",
                "owner_id": "u-kriti",
                "follow_up_date": "2026-12-25",
            })
            assert r_clr_lead.status_code == 200
            clr_id = r_clr_lead.json()["id"]
            assert await db.activities.count_documents({"lead_id": clr_id, "source_type": "LEAD_FOLLOWUP"}) == 1
            assert (await client.patch(f"/api/leads/{clr_id}/follow-up", headers=H(tok["kriti"]), json={
                "follow_up_date": None,
            })).status_code == 200
            assert await db.activities.count_documents({"lead_id": clr_id, "source_type": "LEAD_FOLLOWUP"}) == 0
            assert await db.lead_followup_schedules.count_documents({"lead_id": clr_id, "status": "PENDING"}) == 0
        finally:
            lf_mod._PUSH_SENDER_OVERRIDE = None
            lf_mod.send_email = orig_send_email

    print("ALL_COMMAND_CENTER_AND_MONTHLY_KPI_TESTS_PASSED")


if __name__ == "__main__":
    asyncio.run(run_tests())
