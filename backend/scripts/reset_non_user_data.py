"""Safely delete all database data EXCEPT user roles, permissions, users, and core system metadata.

Usage:
  python backend/scripts/reset_non_user_data.py             # Dry run (shows counts only)
  python backend/scripts/reset_non_user_data.py --confirm   # Deletes all non-user/non-role data
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

PRESERVED_COLLECTIONS = {
    "users",
    "roles",
    "permissions",
    "kpi_definitions",
    "kpi_categories",
    "financial_years",
    "settings",
    "meta",
}


async def run_cleanup(confirm: bool, wipe_kpi_catalog: bool = False) -> int:
    mongo_url = (
        os.environ.get("MONGO_URL")
        or os.environ.get("MONGODB_URI")
        or os.environ.get("DATABASE_URL")
        or "mongodb://localhost:27017"
    )
    db_name = os.environ.get("DB_NAME", "focus_pms")

    client = AsyncIOMotorClient(
        mongo_url,
        serverSelectionTimeoutMS=15000,
        connectTimeoutMS=15000,
        socketTimeoutMS=20000,
    )
    try:
        try:
            default_db = client.get_default_database()
            db = default_db if (default_db is not None and default_db.name) else client[db_name]
        except Exception:
            db = client[db_name]

        await db.command("ping")
        print(f"Connected to database: {db.name}")

        collections = sorted(await db.list_collection_names())
        preserved = set(PRESERVED_COLLECTIONS)
        if wipe_kpi_catalog:
            preserved -= {"kpi_definitions", "kpi_categories"}

        for col in collections:
            cnt = await db[col].count_documents({})
            if col in preserved:
                print(f"  [KEEP]   {col:28s} ({cnt} docs)")
            elif confirm:
                res = await db[col].delete_many({})
                print(f"  [WIPED]  {col:28s} (deleted {res.deleted_count} of {cnt} docs)")
            else:
                print(f"  [WOULD WIPE] {col:24s} ({cnt} docs)")

        if confirm:
            now_iso = datetime.now(timezone.utc).isoformat()
            await db.meta.update_one(
                {"key": "team_seeded"},
                {"$set": {"key": "team_seeded", "at": now_iso}},
                upsert=True,
            )
            await db.meta.update_one(
                {"key": "kpi_assignments_seeded"},
                {"$set": {"key": "kpi_assignments_seeded", "at": now_iso}},
                upsert=True,
            )
            print("Database cleanup completed. Users, roles, and permissions preserved.")
        else:
            print("Dry run complete. Re-run with --confirm to delete non-user/non-role data.")
        return 0
    finally:
        client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete all non-user/non-role database data.")
    parser.add_argument("--confirm", action="store_true", help="Actually delete records from MongoDB.")
    parser.add_argument("--wipe-kpi-catalog", action="store_true", help="Also clear kpi_definitions and kpi_categories.")
    args = parser.parse_args()
    return asyncio.run(run_cleanup(confirm=args.confirm, wipe_kpi_catalog=args.wipe_kpi_catalog))


if __name__ == "__main__":
    sys.exit(main())
