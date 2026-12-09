"""Lead Follow-up Calendar Synchronisation, Scheduled Reminders, Escalation & Web Push."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import struct
import uuid
from datetime import date, datetime, time, timedelta
from html import escape
from typing import Any, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import can_edit_archive_records, get_current_user, require_permission
from core import audit, db, now_iso
from email_service import _wrap, send_email
from phase2_routes import approver_settings, hod_user

router = APIRouter(prefix="/api")
log = logging.getLogger("lead-followup")

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_FOLLOWUP_TIME = "09:00"
DEFAULT_ESCALATION_DAYS = 3
FOLLOWUP_STATUSES = ("Pending", "Completed", "Cancelled")
RESOLVED_LEAD_STATUSES = ("Converted", "Disqualified")
APP_PUBLIC_URL = os.environ.get("APP_PUBLIC_URL", "").rstrip("/")

# Optional test hook for mocking Web Push transport without real network calls
_PUSH_SENDER_OVERRIDE = None


def _b64u_enc(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_dec(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _now_ist() -> datetime:
    return datetime.now(IST)


def normalize_follow_up_fields(
    follow_up_date: Optional[str],
    follow_up_time: Optional[str] = None,
    follow_up_status: Optional[str] = None,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Validate and normalize follow-up date (YYYY-MM-DD), time (HH:MM), and status."""
    d_str = (follow_up_date or "").strip() or None
    t_str = (follow_up_time or "").strip() or None
    st_str = (follow_up_status or "").strip() or None

    if st_str and st_str not in FOLLOWUP_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid follow_up_status. Allowed: {', '.join(FOLLOWUP_STATUSES)}",
        )

    if d_str:
        try:
            d_str = date.fromisoformat(d_str[:10]).isoformat()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid follow_up_date; expected YYYY-MM-DD")

    if t_str:
        if not re.match(r"^\d{2}:\d{2}$", t_str):
            raise HTTPException(status_code=400, detail="Invalid follow_up_time; expected HH:MM (24-hour)")
        hh, mm = int(t_str[:2]), int(t_str[3:5])
        if hh > 23 or mm > 59:
            raise HTTPException(status_code=400, detail="Invalid follow_up_time hours/minutes")
    if not d_str:
        t_str = None
    return d_str, t_str, st_str


def _parse_due_dt_ist(follow_up_date: str, follow_up_time: Optional[str]) -> tuple[date, str, datetime]:
    due_d = date.fromisoformat(follow_up_date[:10])
    eff_time = (follow_up_time or DEFAULT_FOLLOWUP_TIME)[:5]
    hh, mm = int(eff_time[:2]), int(eff_time[3:5])
    return due_d, eff_time, datetime.combine(due_d, time(hh, mm, 0), IST)


def _fmt_ist_display(due_d: date, eff_time: str, has_explicit_time: bool) -> str:
    dt_obj = datetime.combine(due_d, time(int(eff_time[:2]), int(eff_time[3:5])), IST)
    date_part = dt_obj.strftime("%d %B %Y")
    if has_explicit_time:
        return f"{date_part} at {dt_obj.strftime('%I:%M %p')} IST"
    return f"{date_part} ({dt_obj.strftime('%I:%M %p')} IST default)"


def _lead_link_path(lead_id: str) -> str:
    return f"/app/leads?leadId={lead_id}"


def _lead_email_link(lead_id: str) -> str:
    path = _lead_link_path(lead_id)
    base = os.environ.get("APP_PUBLIC_URL", APP_PUBLIC_URL).strip().rstrip("/")
    if base.startswith("http://") or base.startswith("https://"):
        href = f"{base}{path}"
        return f'<p style="margin-top:16px;"><a href="{escape(href)}" style="display:inline-block;padding:10px 16px;background:#264494;color:#ffffff;text-decoration:none;border-radius:8px;font-weight:bold;">Open Lead</a></p>'
    return f'<p style="margin-top:16px;">Open Lead in PMS: <code>{escape(path)}</code></p>'


# ─────────────────────────── SETTINGS (SUPER ADMIN) ───────────────────────────
async def get_lead_followup_settings() -> dict:
    doc = await db.settings.find_one({"key": "lead_followup_settings"}, {"_id": 0}) or {}
    days = int(doc.get("overdue_escalation_days") or DEFAULT_ESCALATION_DAYS)
    return {
        "key": "lead_followup_settings",
        "overdue_escalation_days": max(1, days),
        "default_reminder_time": doc.get("default_reminder_time") or DEFAULT_FOLLOWUP_TIME,
        "timezone": "Asia/Kolkata",
        "updated_at": doc.get("updated_at"),
        "updated_by": doc.get("updated_by"),
    }


class FollowUpSettingsIn(BaseModel):
    overdue_escalation_days: int = Field(ge=1, le=365)


@router.get("/settings/lead-followup")
async def read_followup_settings(user: dict = Depends(get_current_user)):
    return await get_lead_followup_settings()


@router.put("/settings/lead-followup")
async def update_followup_settings(
    payload: FollowUpSettingsIn,
    user: dict = Depends(get_current_user),
):
    if not user.get("is_super_admin"):
        raise HTTPException(status_code=403, detail="Only Super Admin can configure lead follow-up escalation")
    prev = await get_lead_followup_settings()
    ts = now_iso()
    await db.settings.update_one(
        {"key": "lead_followup_settings"},
        {
            "$set": {
                "key": "lead_followup_settings",
                "overdue_escalation_days": payload.overdue_escalation_days,
                "default_reminder_time": DEFAULT_FOLLOWUP_TIME,
                "timezone": "Asia/Kolkata",
                "updated_at": ts,
                "updated_by": user["id"],
            }
        },
        upsert=True,
    )
    await audit(
        user,
        "LEAD_FOLLOWUP_SETTINGS_UPDATED",
        "settings",
        "lead_followup_settings",
        previous={"overdue_escalation_days": prev["overdue_escalation_days"]},
        new={"overdue_escalation_days": payload.overdue_escalation_days},
    )
    return await get_lead_followup_settings()


# ─────────────────────────── WEB PUSH (VAPID + RFC 8291) ───────────────────────────
async def _get_or_create_vapid_keys() -> dict[str, str]:
    env_pub = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
    env_priv = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    env_sub = os.environ.get("VAPID_SUBJECT", "mailto:support@focusengineeringapp.com").strip()
    if env_pub and env_priv:
        return {"public_key": env_pub, "private_key": env_priv, "subject": env_sub}

    saved = await db.settings.find_one({"key": "web_push_vapid"}, {"_id": 0})
    if saved and saved.get("public_key") and saved.get("private_pem"):
        return {
            "public_key": saved["public_key"],
            "private_pem": saved["private_pem"],
            "subject": saved.get("subject") or env_sub,
        }

    priv_key = ec.generate_private_key(ec.SECP256R1())
    pub_raw = priv_key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    priv_pem = priv_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    pub_b64 = _b64u_enc(pub_raw)
    await db.settings.update_one(
        {"key": "web_push_vapid"},
        {
            "$set": {
                "key": "web_push_vapid",
                "public_key": pub_b64,
                "private_pem": priv_pem,
                "subject": env_sub,
                "updated_at": now_iso(),
            }
        },
        upsert=True,
    )
    return {"public_key": pub_b64, "private_pem": priv_pem, "subject": env_sub}


def _load_vapid_private_key(cfg: dict[str, str]):
    if "private_pem" in cfg:
        return serialization.load_pem_private_key(cfg["private_pem"].encode("ascii"), password=None)
    raw = _b64u_dec(cfg["private_key"])
    if len(raw) == 32:
        return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    return serialization.load_der_private_key(raw, password=None)


def _vapid_auth_header(endpoint: str, cfg: dict[str, str]) -> dict[str, str]:
    parsed = urlparse(endpoint)
    aud = f"{parsed.scheme}://{parsed.netloc}"
    exp = int(datetime.now().timestamp()) + 12 * 3600
    header = _b64u_enc(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64u_enc(json.dumps({"aud": aud, "exp": exp, "sub": cfg["subject"]}, separators=(",", ":")).encode())
    signing_input = f"{header}.{claims}".encode("ascii")

    priv_key = _load_vapid_private_key(cfg)
    der_sig = priv_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt_token = f"{header}.{claims}.{_b64u_enc(raw_sig)}"
    return {
        "Authorization": f"vapid t={jwt_token}, k={cfg['public_key']}",
        "TTL": "86400",
        "Urgency": "high",
    }


def _encrypt_aes128gcm(p256dh_b64: str, auth_b64: str, plaintext: bytes) -> bytes:
    """RFC 8291 / RFC 8188 aes128gcm payload encryption for Web Push."""
    ua_pub_bytes = _b64u_dec(p256dh_b64)
    auth_secret = _b64u_dec(auth_b64)
    ua_pub_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

    as_priv = ec.generate_private_key(ec.SECP256R1())
    as_pub_bytes = as_priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    shared_secret = as_priv.exchange(ec.ECDH(), ua_pub_key)
    salt = os.urandom(16)

    key_info = b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret, info=key_info).derive(shared_secret)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack("!IB", 4096, len(as_pub_bytes)) + as_pub_bytes
    return header + ciphertext


async def send_web_push_to_user(user_id: str, payload: dict) -> tuple[str, Optional[str]]:
    """Send Web Push independently to all active subscriptions of user_id."""
    subs = [
        s
        async for s in db.push_subscriptions.find({"user_id": user_id, "active": True}, {"_id": 0})
    ]
    if not subs:
        return "NOT_APPLICABLE", None

    cfg = await _get_or_create_vapid_keys()
    raw_payload = json.dumps(payload).encode("utf-8")
    sent_any = False
    errors: list[str] = []

    for sub in subs:
        try:
            if _PUSH_SENDER_OVERRIDE is not None:
                status_code, err_txt = await _PUSH_SENDER_OVERRIDE(sub, payload)
            else:
                keys = sub.get("keys") or {}
                body = _encrypt_aes128gcm(keys["p256dh"], keys["auth"], raw_payload)
                headers = {
                    **_vapid_auth_header(sub["endpoint"], cfg),
                    "Content-Type": "application/octet-stream",
                    "Content-Encoding": "aes128gcm",
                }
                async with httpx.AsyncClient(timeout=12.0) as client:
                    resp = await client.post(sub["endpoint"], content=body, headers=headers)
                    status_code = resp.status_code
                    err_txt = resp.text[:200] if status_code >= 400 else None

            if 200 <= status_code < 300:
                sent_any = True
                await db.push_subscriptions.update_one(
                    {"id": sub["id"]},
                    {"$set": {"last_sent_at": now_iso(), "last_error": None}},
                )
            elif status_code in (404, 410):
                await db.push_subscriptions.update_one(
                    {"id": sub["id"]},
                    {"$set": {"active": False, "last_error": f"Subscription expired ({status_code})"}},
                )
                errors.append(f"HTTP {status_code}")
            else:
                errors.append(f"HTTP {status_code}: {err_txt or 'push error'}")
        except Exception as exc:
            errors.append(str(exc)[:180])

    if sent_any:
        return "SENT", None
    return "FAILED", "; ".join(errors)[:300] or "Push delivery failed"


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(min_length=8)
    keys: dict[str, str]
    user_agent: str = ""


class PushUnsubscribeIn(BaseModel):
    endpoint: Optional[str] = None


@router.get("/push/vapid-public-key")
async def get_vapid_public_key(user: dict = Depends(get_current_user)):
    cfg = await _get_or_create_vapid_keys()
    active_count = await db.push_subscriptions.count_documents({"user_id": user["id"], "active": True})
    return {"public_key": cfg["public_key"], "subscribed": active_count > 0, "subscription_count": active_count}


@router.post("/push/subscribe")
async def subscribe_push(payload: PushSubscribeIn, user: dict = Depends(get_current_user)):
    if not payload.keys.get("p256dh") or not payload.keys.get("auth"):
        raise HTTPException(status_code=400, detail="Missing Web Push encryption keys")
    ts = now_iso()
    existing = await db.push_subscriptions.find_one({"endpoint": payload.endpoint}, {"_id": 0})
    if existing:
        await db.push_subscriptions.update_one(
            {"endpoint": payload.endpoint},
            {
                "$set": {
                    "user_id": user["id"],
                    "keys": payload.keys,
                    "user_agent": payload.user_agent[:240],
                    "active": True,
                    "updated_at": ts,
                    "last_error": None,
                }
            },
        )
        return {"ok": True, "id": existing["id"]}
    doc = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "endpoint": payload.endpoint,
        "keys": payload.keys,
        "user_agent": payload.user_agent[:240],
        "active": True,
        "created_at": ts,
        "updated_at": ts,
        "last_error": None,
    }
    await db.push_subscriptions.insert_one(doc)
    return {"ok": True, "id": doc["id"]}


@router.post("/push/unsubscribe")
async def unsubscribe_push(payload: PushUnsubscribeIn, user: dict = Depends(get_current_user)):
    flt: dict[str, Any] = {"user_id": user["id"]}
    if payload.endpoint:
        flt["endpoint"] = payload.endpoint
    await db.push_subscriptions.update_many(flt, {"$set": {"active": False, "updated_at": now_iso()}})
    return {"ok": True}


# ─────────────────────────── MESSAGE BUILDERS & CHANNEL DISPATCH ───────────────────────────
def _build_notification_copy(
    *,
    notif_type: str,
    lead: dict,
    owner: dict,
    due_d: date,
    eff_time: str,
    has_explicit_time: bool,
    overdue_days: int = 0,
    threshold_days: int = DEFAULT_ESCALATION_DAYS,
) -> dict[str, str]:
    company_name = (lead.get("company") or lead.get("name") or "Lead").strip()
    contact_name = (lead.get("name") or "—").strip()
    owner_name = (owner.get("name") or "Assigned Employee").strip()
    formatted_dt = _fmt_ist_display(due_d, eff_time, has_explicit_time)
    date_label = due_d.strftime("%d %B %Y")

    if notif_type == "Upcoming":
        title = f"Upcoming lead follow-up: {company_name} is scheduled for {date_label}. Open the lead to review the follow-up."
        badge = "LEAD_FOLLOWUP_UPCOMING"
    elif notif_type == "Due Today":
        title = f"Lead follow-up due today: Please contact {company_name} and update the follow-up in PMS."
        badge = "LEAD_FOLLOWUP_DUE"
    elif notif_type == "Overdue":
        title = f"Overdue lead follow-up: The scheduled follow-up for {company_name} remains unresolved. Please complete or reschedule it."
        badge = "LEAD_FOLLOWUP_OVERDUE"
    else:
        title = (
            f"Lead follow-up escalation: The follow-up for {company_name} assigned to {owner_name} "
            f"has exceeded the configured overdue threshold ({overdue_days} day(s) overdue; threshold {threshold_days} day(s))."
        )
        badge = "LEAD_FOLLOWUP_ESCALATION"

    details_html = (
        f"<p><b>{escape(title)}</b></p>"
        f"<table style='border-collapse:collapse;margin:12px 0;font-size:13px;'>"
        f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Lead / Company</td><td style='padding:4px 0;font-weight:600;'>{escape(company_name)}</td></tr>"
        f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Contact Person</td><td style='padding:4px 0;'>{escape(contact_name)}</td></tr>"
        f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Assigned Employee</td><td style='padding:4px 0;'>{escape(owner_name)}</td></tr>"
        f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Follow-up Date &amp; Time</td><td style='padding:4px 0;'>{escape(formatted_dt)}</td></tr>"
        f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Notification Type</td><td style='padding:4px 0;'>{escape(notif_type)}</td></tr>"
        + (
            f"<tr><td style='padding:4px 12px 4px 0;color:#64748b;'>Overdue Duration</td><td style='padding:4px 0;color:#be123c;font-weight:600;'>{overdue_days} day(s)</td></tr>"
            if overdue_days > 0
            else ""
        )
        + "</table>"
        + _lead_email_link(lead["id"])
    )

    return {
        "title": title,
        "badge": badge,
        "company_name": company_name,
        "contact_name": contact_name,
        "owner_name": owner_name,
        "formatted_dt": formatted_dt,
        "email_html": details_html,
    }


async def _attempt_email_channel(recipient: dict, subject: str, html_body: str) -> tuple[str, Optional[str]]:
    email = (recipient.get("email") or "").strip()
    if not email:
        return "NOT_APPLICABLE", None
    try:
        await send_email(to=email, subject=subject, html=_wrap(subject, html_body))
        return "SENT", None
    except Exception as exc:
        log.warning("Lead follow-up email failed for %s: %s", email, exc)
        return "FAILED", str(exc)[:300]


async def dispatch_followup_notification(
    *,
    lead: dict,
    owner: dict,
    recipient: dict,
    notif_type: str,
    due_d: date,
    eff_time: str,
    has_explicit_time: bool,
    scheduled_at_iso: str,
    dedupe_key: str,
    linked_event_id: Optional[str],
    overdue_days: int = 0,
    threshold_days: int = DEFAULT_ESCALATION_DAYS,
) -> Optional[dict]:
    """Create at most one notification per dedupe_key and attempt In-App, Email, and Web Push independently."""
    existing = await db.notifications.find_one({"dedupe_key": dedupe_key}, {"_id": 0})
    if existing:
        return None

    copy = _build_notification_copy(
        notif_type=notif_type,
        lead=lead,
        owner=owner,
        due_d=due_d,
        eff_time=eff_time,
        has_explicit_time=has_explicit_time,
        overdue_days=overdue_days,
        threshold_days=threshold_days,
    )
    link_path = _lead_link_path(lead["id"])
    ts = now_iso()
    notif_id = str(uuid.uuid4())

    notif_doc = {
        "id": notif_id,
        "user_id": recipient["id"],
        "type": copy["badge"],
        "notification_type": notif_type,
        "title": copy["title"],
        "link": link_path,
        "lead_id": lead["id"],
        "lead_code": lead.get("lead_code"),
        "company": copy["company_name"],
        "contact_person": copy["contact_name"],
        "assigned_employee": copy["owner_name"],
        "follow_up_date": due_d.isoformat(),
        "follow_up_time": eff_time,
        "linked_event_id": linked_event_id,
        "read": False,
        "dedupe_key": dedupe_key,
        "at": ts,
        "in_app_status": "SENT",
        "email_status": "PENDING",
        "push_status": "PENDING",
    }
    await db.notifications.insert_one(notif_doc)

    # Channel 2: Email (independent)
    email_status, email_err = await _attempt_email_channel(recipient, copy["title"][:180], copy["email_html"])

    # Channel 3: Browser Push (independent)
    push_payload = {
        "title": f"{notif_type}: {copy['company_name']}",
        "body": copy["title"],
        "url": link_path,
        "tag": dedupe_key,
        "lead_id": lead["id"],
        "notification_id": notif_id,
    }
    push_status, push_err = await send_web_push_to_user(recipient["id"], push_payload)

    await db.notifications.update_one(
        {"id": notif_id},
        {
            "$set": {
                "email_status": email_status,
                "email_error": email_err,
                "push_status": push_status,
                "push_error": push_err,
                "updated_at": now_iso(),
            }
        },
    )

    delivery_doc = {
        "id": str(uuid.uuid4()),
        "lead_id": lead["id"],
        "assigned_employee_id": owner["id"],
        "recipient_id": recipient["id"],
        "follow_up_date": due_d.isoformat(),
        "follow_up_time": eff_time,
        "linked_event_id": linked_event_id,
        "notification_id": notif_id,
        "notification_type": notif_type,
        "scheduled_at": scheduled_at_iso,
        "dedupe_key": dedupe_key,
        "escalation_status": "Escalated" if notif_type == "Escalation" else "Not eligible",
        "channels": {
            "in_app": {"status": "SENT", "error": None},
            "email": {"status": email_status, "error": email_err},
            "push": {"status": push_status, "error": push_err},
        },
        "retry_count": 0,
        "created_at": ts,
        "updated_at": now_iso(),
    }
    await db.lead_followup_deliveries.insert_one(delivery_doc)
    delivery_doc.pop("_id", None)
    return delivery_doc


async def retry_failed_lead_followup_deliveries(limit: int = 50) -> int:
    """Retry transient Email/Push channel failures up to 3 attempts while lead follow-up remains open."""
    retried = 0
    cursor = db.lead_followup_deliveries.find(
        {
            "retry_count": {"$lt": 3},
            "$or": [
                {"channels.email.status": "FAILED"},
                {"channels.push.status": "FAILED"},
            ],
        },
        {"_id": 0},
    ).limit(limit)
    async for ddoc in cursor:
        lead = await db.leads.find_one({"id": ddoc["lead_id"]}, {"_id": 0})
        if not lead or not _is_lead_followup_active(lead):
            continue
        recipient = await db.users.find_one({"id": ddoc["recipient_id"], "is_active": True}, {"_id": 0, "password_hash": 0})
        owner = await db.users.find_one({"id": lead.get("owner_id")}, {"_id": 0, "password_hash": 0})
        if not recipient or not owner:
            continue

        due_d, eff_time, _ = _parse_due_dt_ist(lead["follow_up_date"], lead.get("follow_up_time"))
        copy = _build_notification_copy(
            notif_type=ddoc["notification_type"],
            lead=lead,
            owner=owner,
            due_d=due_d,
            eff_time=eff_time,
            has_explicit_time=bool(lead.get("follow_up_time")),
        )
        updates: dict[str, Any] = {
            "retry_count": int(ddoc.get("retry_count") or 0) + 1,
            "updated_at": now_iso(),
        }
        notif_upd: dict[str, Any] = {"updated_at": now_iso()}

        if (ddoc.get("channels") or {}).get("email", {}).get("status") == "FAILED":
            st, err = await _attempt_email_channel(recipient, copy["title"][:180], copy["email_html"])
            updates["channels.email"] = {"status": st, "error": err}
            notif_upd["email_status"] = st
            notif_upd["email_error"] = err

        if (ddoc.get("channels") or {}).get("push", {}).get("status") == "FAILED":
            st, err = await send_web_push_to_user(
                recipient["id"],
                {
                    "title": f"{ddoc['notification_type']}: {copy['company_name']}",
                    "body": copy["title"],
                    "url": _lead_link_path(lead["id"]),
                    "tag": ddoc["dedupe_key"],
                    "lead_id": lead["id"],
                    "notification_id": ddoc.get("notification_id"),
                },
            )
            updates["channels.push"] = {"status": st, "error": err}
            notif_upd["push_status"] = st
            notif_upd["push_error"] = err

        await db.lead_followup_deliveries.update_one({"id": ddoc["id"]}, {"$set": updates})
        if ddoc.get("notification_id"):
            await db.notifications.update_one({"id": ddoc["notification_id"]}, {"$set": notif_upd})
        retried += 1
    return retried


# ─────────────────────────── CALENDAR SYNC & SCHEDULE ENGINE ───────────────────────────
def _is_lead_followup_resolved(lead: dict) -> bool:
    if lead.get("is_archived"):
        return True
    if lead.get("status") in RESOLVED_LEAD_STATUSES:
        return True
    if lead.get("follow_up_status") == "Completed":
        return True
    return False


def _is_lead_followup_cancelled(lead: dict) -> bool:
    if not (lead.get("follow_up_date") or "").strip():
        return True
    if lead.get("follow_up_status") == "Cancelled":
        return True
    return False


def _is_lead_followup_active(lead: dict) -> bool:
    return bool((lead.get("follow_up_date") or "").strip()) and not _is_lead_followup_resolved(lead) and not _is_lead_followup_cancelled(lead)


async def _cancel_pending_schedules(lead_id: str) -> int:
    res = await db.lead_followup_schedules.update_many(
        {"lead_id": lead_id, "status": "PENDING"},
        {"$set": {"status": "CANCELLED", "updated_at": now_iso()}},
    )
    return res.modified_count


async def sync_lead_followup(
    lead_id: str,
    actor: Optional[dict] = None,
    now_override: Optional[datetime] = None,
    trigger_immediate_eval: bool = True,
) -> Optional[dict]:
    """Synchronize Lead follow-up with the single linked Calendar entry and reminder schedule."""
    lead = await db.leads.find_one({"id": lead_id}, {"_id": 0})
    if not lead:
        return None

    now_ist = (now_override or _now_ist()).astimezone(IST)
    today_ist = now_ist.date()

    linked = [
        ev
        async for ev in db.activities.find(
            {"lead_id": lead_id, "source_type": "LEAD_FOLLOWUP"},
            {"_id": 0},
        ).sort("created_at", 1)
    ]

    # Case 1: Cancelled / follow-up date cleared -> cancel pending schedules & remove non-completed calendar entry
    if _is_lead_followup_cancelled(lead) or (lead.get("is_archived") and not _is_lead_followup_resolved_non_archived(lead)):
        await _cancel_pending_schedules(lead_id)
        await db.activities.delete_many(
            {"lead_id": lead_id, "source_type": "LEAD_FOLLOWUP", "status": {"$ne": "Completed"}}
        )
        if lead.get("follow_up_event_id"):
            remaining = await db.activities.find_one(
                {"id": lead["follow_up_event_id"]}, {"_id": 0, "id": 1}
            )
            if not remaining:
                await db.leads.update_one({"id": lead_id}, {"$set": {"follow_up_event_id": None}})
        return None

    # Case 2: Resolved / Completed / Converted / Disqualified / Archived -> mark calendar entry Completed & stop future reminders
    if _is_lead_followup_resolved(lead):
        await _cancel_pending_schedules(lead_id)
        if linked:
            primary = linked[0]
            ts = now_iso()
            await db.activities.update_one(
                {"id": primary["id"]},
                {
                    "$set": {
                        "status": "Completed",
                        "completed_at": primary.get("completed_at") or ts,
                        "updated_at": ts,
                    }
                },
            )
            extra_ids = [ev["id"] for ev in linked[1:] if ev.get("status") != "Completed"]
            if extra_ids:
                await db.activities.delete_many({"id": {"$in": extra_ids}})
        return linked[0] if linked else None

    # Case 3: Active pending follow-up -> create or update ONE linked Calendar activity
    due_d, eff_time, due_dt_ist = _parse_due_dt_ist(lead["follow_up_date"], lead.get("follow_up_time"))
    start_utc = due_dt_ist.astimezone(ZoneInfo("UTC")).isoformat()
    end_utc = (due_dt_ist + timedelta(minutes=30)).astimezone(ZoneInfo("UTC")).isoformat()
    company_name = (lead.get("company") or lead.get("name") or "Lead").strip()
    contact_name = (lead.get("name") or "").strip()
    title = f"Lead Follow-up: {company_name}" + (f" ({contact_name})" if contact_name and contact_name != company_name else "")
    owner_id = lead.get("owner_id")
    notes_bits = [f"Lead Follow-up ({lead.get('lead_code') or lead_id})"]
    if contact_name:
        notes_bits.append(f"Contact: {contact_name}")
    if lead.get("phone"):
        notes_bits.append(f"Phone: {lead['phone']}")
    if lead.get("email"):
        notes_bits.append(f"Email: {lead['email']}")
    if lead.get("notes"):
        notes_bits.append(f"Notes: {lead['notes']}")
    notes_text = " | ".join(notes_bits)

    ts = now_iso()
    event_fields = {
        "title": title,
        "activity_type": "Follow-up",
        "source_type": "LEAD_FOLLOWUP",
        "lead_id": lead_id,
        "lead_code": lead.get("lead_code"),
        "assigned_to": owner_id,
        "attendee_ids": [],
        "visibility": "PRIVATE",
        "status": "Planned",
        "priority": "High",
        "all_day": False,
        "calendar_date": due_d.isoformat(),
        "due_date": due_d.isoformat(),
        "due_time": eff_time,
        "start_at": start_utc,
        "end_at": end_utc,
        "notes": notes_text,
        "completed_at": None,
        "read_only": True,
        "updated_at": ts,
    }

    primary_ev = linked[0] if linked else None
    if primary_ev:
        await db.activities.update_one({"id": primary_ev["id"]}, {"$set": event_fields})
        if len(linked) > 1:
            await db.activities.delete_many({"id": {"$in": [ev["id"] for ev in linked[1:]]}})
        event_id = primary_ev["id"]
    else:
        event_id = str(uuid.uuid4())
        new_ev = {
            "id": event_id,
            **event_fields,
            "created_by": (actor or {}).get("id") or owner_id,
            "created_at": ts,
        }
        await db.activities.insert_one(new_ev)

    schedule_key = f"{due_d.isoformat()}@{eff_time}:{owner_id}"
    saved_after_due = now_ist > due_dt_ist

    # Check if schedule_key changed or if there are no active schedule rows for current key
    existing_for_key = await db.lead_followup_schedules.count_documents(
        {"lead_id": lead_id, "schedule_key": schedule_key, "status": {"$in": ["PENDING", "SENT"]}}
    )
    if lead.get("follow_up_schedule_key") != schedule_key or existing_for_key == 0:
        await _cancel_pending_schedules(lead_id)
        schedule_docs = []
        upcoming_d = due_d - timedelta(days=1)
        if not saved_after_due and upcoming_d >= today_ist:
            up_dt = datetime.combine(upcoming_d, time(9, 0, 0), IST)
            schedule_docs.append(
                {
                    "id": str(uuid.uuid4()),
                    "lead_id": lead_id,
                    "recipient_id": owner_id,
                    "notification_type": "Upcoming",
                    "schedule_key": schedule_key,
                    "scheduled_at": up_dt.astimezone(ZoneInfo("UTC")).isoformat(),
                    "dedupe_key": f"lf:{lead_id}:{schedule_key}:UPCOMING:{upcoming_d.isoformat()}",
                    "status": "PENDING",
                    "created_at": ts,
                    "updated_at": ts,
                }
            )
        if not saved_after_due and due_d >= today_ist:
            schedule_docs.append(
                {
                    "id": str(uuid.uuid4()),
                    "lead_id": lead_id,
                    "recipient_id": owner_id,
                    "notification_type": "Due Today",
                    "schedule_key": schedule_key,
                    "scheduled_at": due_dt_ist.astimezone(ZoneInfo("UTC")).isoformat(),
                    "dedupe_key": f"lf:{lead_id}:{schedule_key}:DUE_TODAY:{due_d.isoformat()}",
                    "status": "PENDING",
                    "created_at": ts,
                    "updated_at": ts,
                }
            )
        for sd in schedule_docs:
            await db.lead_followup_schedules.update_one(
                {"dedupe_key": sd["dedupe_key"]},
                {"$setOnInsert": sd},
                upsert=True,
            )

    await db.leads.update_one(
        {"id": lead_id},
        {
            "$set": {
                "follow_up_event_id": event_id,
                "follow_up_status": lead.get("follow_up_status") or "Pending",
                "follow_up_schedule_key": schedule_key,
                "follow_up_saved_after_due": saved_after_due,
            }
        },
    )

    if trigger_immediate_eval:
        await process_lead_followup_notifications(now_override=now_ist, lead_id=lead_id)

    return await db.activities.find_one({"id": event_id}, {"_id": 0})


def _is_lead_followup_resolved_non_archived(lead: dict) -> bool:
    return lead.get("status") in RESOLVED_LEAD_STATUSES or lead.get("follow_up_status") == "Completed"


async def process_lead_followup_notifications(
    now_override: Optional[datetime] = None,
    lead_id: Optional[str] = None,
) -> dict[str, int]:
    """Server-side sweep for Upcoming, Due Today, Overdue, and HOD Escalation notifications."""
    now_ist = (now_override or _now_ist()).astimezone(IST)
    today_ist = now_ist.date()

    settings = await get_lead_followup_settings()
    threshold_days = int(settings.get("overdue_escalation_days") or DEFAULT_ESCALATION_DAYS)

    hod = await hod_user()
    if not hod:
        aid = (await approver_settings()).get("hod_approver_id")
        if aid:
            hod = await db.users.find_one({"id": aid, "is_active": True}, {"_id": 0, "password_hash": 0})

    flt: dict[str, Any] = {
        "follow_up_date": {"$nin": [None, ""]},
        "is_archived": {"$ne": True},
        "status": {"$nin": list(RESOLVED_LEAD_STATUSES)},
        "follow_up_status": {"$nin": ["Completed", "Cancelled"]},
    }
    if lead_id:
        flt["id"] = lead_id

    stats = {"upcoming": 0, "due_today": 0, "overdue": 0, "escalation": 0, "retried": 0}
    leads = [l async for l in db.leads.find(flt, {"_id": 0})]

    for lead in leads:
        if not _is_lead_followup_active(lead):
            continue
        owner_id = lead.get("owner_id")
        if not owner_id:
            continue
        owner = await db.users.find_one({"id": owner_id, "is_active": True}, {"_id": 0, "password_hash": 0})
        if not owner:
            continue

        try:
            due_d, eff_time, due_dt_ist = _parse_due_dt_ist(lead["follow_up_date"], lead.get("follow_up_time"))
        except ValueError:
            continue

        has_explicit_time = bool((lead.get("follow_up_time") or "").strip())
        schedule_key = lead.get("follow_up_schedule_key") or f"{due_d.isoformat()}@{eff_time}:{owner_id}"
        saved_after_due = bool(lead.get("follow_up_saved_after_due"))
        upcoming_d = due_d - timedelta(days=1)

        # 1. UPCOMING: one calendar day before follow-up date (only if due date/time is still in future)
        if not saved_after_due and today_ist == upcoming_d and now_ist < due_dt_ist:
            dkey = f"lf:{lead['id']}:{schedule_key}:UPCOMING:{upcoming_d.isoformat()}"
            sched_iso = datetime.combine(upcoming_d, time(9, 0, 0), IST).astimezone(ZoneInfo("UTC")).isoformat()
            res = await dispatch_followup_notification(
                lead=lead,
                owner=owner,
                recipient=owner,
                notif_type="Upcoming",
                due_d=due_d,
                eff_time=eff_time,
                has_explicit_time=has_explicit_time,
                scheduled_at_iso=sched_iso,
                dedupe_key=dkey,
                linked_event_id=lead.get("follow_up_event_id"),
            )
            await db.lead_followup_schedules.update_one(
                {"dedupe_key": dkey},
                {"$set": {"status": "SENT", "updated_at": now_iso()}},
            )
            if res:
                stats["upcoming"] += 1

        # 2. DUE TODAY: follow-up date arrives, at entered time or 9:00 AM default
        if not saved_after_due and today_ist == due_d and now_ist >= due_dt_ist:
            dkey = f"lf:{lead['id']}:{schedule_key}:DUE_TODAY:{due_d.isoformat()}"
            res = await dispatch_followup_notification(
                lead=lead,
                owner=owner,
                recipient=owner,
                notif_type="Due Today",
                due_d=due_d,
                eff_time=eff_time,
                has_explicit_time=has_explicit_time,
                scheduled_at_iso=due_dt_ist.astimezone(ZoneInfo("UTC")).isoformat(),
                dedupe_key=dkey,
                linked_event_id=lead.get("follow_up_event_id"),
            )
            await db.lead_followup_schedules.update_one(
                {"dedupe_key": dkey},
                {"$set": {"status": "SENT", "updated_at": now_iso()}},
            )
            if res:
                stats["due_today"] += 1

        # 3. OVERDUE: once per day after follow-up becomes overdue (or immediately if saved in past)
        is_overdue = now_ist > due_dt_ist and (today_ist > due_d or saved_after_due)
        if is_overdue:
            overdue_days = max(1, (today_ist - due_d).days) if today_ist > due_d else 0
            dkey = f"lf:{lead['id']}:{schedule_key}:OVERDUE:{today_ist.isoformat()}"
            res = await dispatch_followup_notification(
                lead=lead,
                owner=owner,
                recipient=owner,
                notif_type="Overdue",
                due_d=due_d,
                eff_time=eff_time,
                has_explicit_time=has_explicit_time,
                scheduled_at_iso=now_ist.astimezone(ZoneInfo("UTC")).isoformat(),
                dedupe_key=dkey,
                linked_event_id=lead.get("follow_up_event_id"),
                overdue_days=overdue_days,
                threshold_days=threshold_days,
            )
            if res:
                stats["overdue"] += 1

            # 4. ESCALATION: notify HOD once when configured overdue threshold is reached
            if hod and (today_ist - due_d).days >= threshold_days:
                esc_days = (today_ist - due_d).days
                esc_key = f"lf:{lead['id']}:{schedule_key}:ESCALATION"
                esc_res = await dispatch_followup_notification(
                    lead=lead,
                    owner=owner,
                    recipient=hod,
                    notif_type="Escalation",
                    due_d=due_d,
                    eff_time=eff_time,
                    has_explicit_time=has_explicit_time,
                    scheduled_at_iso=now_ist.astimezone(ZoneInfo("UTC")).isoformat(),
                    dedupe_key=esc_key,
                    linked_event_id=lead.get("follow_up_event_id"),
                    overdue_days=esc_days,
                    threshold_days=threshold_days,
                )
                if esc_res:
                    stats["escalation"] += 1

    if not lead_id:
        stats["retried"] = await retry_failed_lead_followup_deliveries()
    return stats


# ─────────────────────────── LEAD FOLLOW-UP ACTION ENDPOINT ───────────────────────────
class LeadFollowUpUpdateIn(BaseModel):
    follow_up_date: Optional[str] = None
    follow_up_time: Optional[str] = None
    follow_up_status: Optional[str] = None


@router.patch("/leads/{lead_id}/follow-up")
async def update_lead_followup_only(
    lead_id: str,
    payload: LeadFollowUpUpdateIn,
    user: dict = Depends(require_permission("SALES_LEAD_MANAGE")),
):
    """Allow assigned lead owner (or authorized editor) to schedule, reschedule, complete, or cancel follow-up."""
    lead = await db.leads.find_one({"id": lead_id}, {"_id": 0})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if lead.get("owner_id") != user["id"] and not can_edit_archive_records(user) and not user.get("is_super_admin"):
        raise HTTPException(status_code=403, detail="Only the assigned lead owner or management can update this follow-up")

    raw_updates = payload.model_dump(exclude_unset=True)
    next_date = raw_updates.get("follow_up_date", lead.get("follow_up_date"))
    next_time = raw_updates.get("follow_up_time", lead.get("follow_up_time"))
    next_status = raw_updates.get("follow_up_status", lead.get("follow_up_status"))

    d_norm, t_norm, st_norm = normalize_follow_up_fields(next_date, next_time, next_status)
    if d_norm and not st_norm:
        st_norm = "Pending"
    # Rescheduling date/time on an old Completed/Cancelled follow-up re-opens it as Pending unless explicitly set
    if (
        d_norm
        and "follow_up_status" not in raw_updates
        and (d_norm != lead.get("follow_up_date") or t_norm != lead.get("follow_up_time"))
    ):
        st_norm = "Pending"

    ts = now_iso()
    upd = {
        "follow_up_date": d_norm,
        "follow_up_time": t_norm,
        "follow_up_status": st_norm if d_norm else ("Cancelled" if lead.get("follow_up_date") else None),
        "updated_at": ts,
    }
    await db.leads.update_one({"id": lead_id}, {"$set": upd})
    await sync_lead_followup(lead_id, actor=user)
    await audit(
        user,
        "LEAD_FOLLOWUP_UPDATED",
        "lead",
        lead_id,
        previous={
            "follow_up_date": lead.get("follow_up_date"),
            "follow_up_time": lead.get("follow_up_time"),
            "follow_up_status": lead.get("follow_up_status"),
        },
        new=upd,
    )
    return await db.leads.find_one({"id": lead_id}, {"_id": 0})
