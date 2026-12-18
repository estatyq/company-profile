"""Protected admin and persistent content for the Company Profile website."""

from __future__ import annotations

import functools
import hashlib
import hmac
import html
import io
import ipaddress
import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

from content import (
    BRAND_NAME,
    CONTACTS,
    LANGUAGES as LANGUAGE_META,
    PRODUCTS,
    language_text,
    product_text,
)


ROOT = pathlib.Path(__file__).resolve().parent
SITE_DIR = ROOT / "site"
DATA_DIR = ROOT / "data"
UPLOAD_DIR = SITE_DIR / "assets" / "web" / "uploads"
PROFILE_STORE = DATA_DIR / "profile.json"
ADMIN_CREDENTIALS = DATA_DIR / "admin.json"
SESSION_SECRET_FILE = DATA_DIR / ".session_secret"
BACKUP_DIR = DATA_DIR / "backups"
LEADS_DB: pathlib.Path | None = None

TEXT_FIELDS = (
    "brand_submark",
    "cover_chip",
    "cover_eyebrow",
    "cover_title_a",
    "cover_title_b",
    "cover_sub",
    "cover_lead",
    "cover_cta_primary",
    "cover_cta_secondary",
    "cover_trust",
    "cover_products_label",
    "p2_eyebrow",
    "p2_title_a",
    "p2_title_b",
    "p2_lead",
    "p2_problems_label",
    "p2_flow_label",
    "p2_cmp_label",
    "p3_eyebrow",
    "p3_title",
    "p3_title_continued",
    "p3_lead",
    "benefit_label",
    "p4_eyebrow",
    "p4_title",
    "p4_lead",
    "example_label",
    "p5_eyebrow",
    "p5_title_a",
    "p5_title_b",
    "p5_lead",
    "p5_phases_label",
    "p6_eyebrow",
    "p6_title",
    "models_label",
    "cta_a",
    "cta_b",
    "cta_note",
    # Website conversion copy
    "web_meta_title",
    "web_meta_desc",
    "web_nav_services",
    "web_nav_products",
    "web_nav_process",
    "web_nav_partnership",
    "web_nav_cta",
    "web_hero_eyebrow",
    "web_hero_title",
    "web_hero_accent",
    "web_hero_lead",
    "web_hero_cta",
    "web_hero_secondary",
    "web_hero_note",
    "web_hero_live_label",
    "web_services_eyebrow",
    "web_services_title",
    "web_services_lead",
    "web_services_cta",
    "web_products_eyebrow",
    "web_products_title",
    "web_products_lead",
    "web_products_cta_bar_title",
    "web_products_cta_bar_btn",
    "web_process_eyebrow",
    "web_process_title",
    "web_process_lead",
    "web_partner_eyebrow",
    "web_partner_title",
    "web_partner_lead",
    "web_partner_cta",
    "web_contact_eyebrow",
    "web_contact_title",
    "web_contact_lead",
    "web_form_title",
    "web_form_submit",
    "web_footer_summary",
)
LONG_TEXT_SUFFIXES = ("_lead", "_desc", "_note", "_summary")
CONTACT_FIELDS = ("whatsapp", "telegram", "email", "website")
LANGUAGES = tuple(LANGUAGE_META.keys())
WRITE_LOCK = threading.RLock()
LEADS_LOCK = threading.RLock()
LOGIN_FAILURES: dict[str, list[float]] = {}
LOGIN_WINDOW_SECONDS = 10 * 60
LOGIN_MAX_FAILURES = 5
LEAD_SUBMISSIONS: dict[str, list[float]] = {}
LEAD_WINDOW_SECONDS = 15 * 60
LEAD_MAX_PER_WINDOW = 5
LEAD_MIN_FILL_MS = 1200
LEAD_CHANNELS = ("telegram", "whatsapp", "email")
LEAD_STATUSES = ("new", "in_progress", "done", "archived")
MAX_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PHONE_CHARS_RE = re.compile(r"^[+\d\s().-]{7,40}$")
TELEGRAM_HANDLE_RE = re.compile(r"^@?[A-Za-z0-9_]{3,64}$")
TELEGRAM_URL_RE = re.compile(
    r"^(?:https?://)?(?:t\.me|telegram\.me)/[A-Za-z0-9_+]{3,64}/?$", re.I
)


def _load_dotenv() -> None:
    """Load a simple KEY=VALUE .env file without evaluating shell syntax."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            os.environ.setdefault(key, value)


_load_dotenv()


def _ensure_directories() -> None:
    for path in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR):
        path.mkdir(parents=True, exist_ok=True)


def _load_session_secret() -> str:
    configured = os.getenv("SECRET_KEY", "").strip()
    if configured:
        return configured
    if SESSION_SECRET_FILE.exists():
        return SESSION_SECRET_FILE.read_text(encoding="utf-8").strip()
    secret = secrets.token_urlsafe(48)
    SESSION_SECRET_FILE.write_text(secret, encoding="utf-8")
    return secret


_ensure_directories()
app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=_load_session_secret(),
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)
if os.getenv("TRUST_PROXY", "0") == "1":
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1,
        x_port=1,
    )


def _default_products(lang: str) -> list[dict]:
    result = []
    for product in PRODUCTS:
        result.append(
            {
                "id": product["id"],
                "name": product["name"],
                "url": product["url"],
                "shot": product.get("shot", ""),
                "coverSub": product_text(product, "cover_sub", lang),
                "status": product_text(product, "status", lang) or "Live",
                "tag": product_text(product, "tag", lang),
                "problem": product_text(product, "problem", lang),
                "features": list(product_text(product, "features", lang)),
                "integrations": list(product_text(product, "integrations", lang)),
                "benefit": product_text(product, "benefit", lang),
                "actionLabel": "",
                "badgeColor": product.get("badge_color", "r"),
            }
        )
    return result


def _default_store() -> dict:
    english = language_text("en")
    return {
        "version": 2,
        "brand": BRAND_NAME or english["descriptor"],
        "logo": "",
        "contacts": {key: CONTACTS.get(key, "") for key in CONTACT_FIELDS},
        "languages": {
            lang: {
                "products": _default_products(lang),
                "text": {
                    key: language_text(lang).get(key, "")
                    for key in TEXT_FIELDS
                },
            }
            for lang in LANGUAGES
        },
    }


def _merge_language_file(store: dict, lang: str) -> None:
    path = SITE_DIR / f"profile-{lang}.json"
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    if isinstance(data.get("brand"), str):
        store["brand"] = data["brand"]
    if isinstance(data.get("logo"), str) and data["logo"]:
        store["logo"] = data["logo"]
    if isinstance(data.get("contacts"), dict):
        for key in CONTACT_FIELDS:
            value = data["contacts"].get(key)
            if isinstance(value, str):
                store["contacts"][key] = value
    if isinstance(data.get("products"), list):
        store["languages"][lang]["products"] = data["products"]
    if isinstance(data.get("text"), dict):
        store["languages"][lang]["text"].update(
            {
                key: value
                for key, value in data["text"].items()
                if key in TEXT_FIELDS and isinstance(value, str)
            }
        )


def load_store() -> dict:
    with WRITE_LOCK:
        if PROFILE_STORE.exists():
            try:
                raw = json.loads(PROFILE_STORE.read_text(encoding="utf-8"))
                return normalize_store(raw)
            except (OSError, ValueError, json.JSONDecodeError):
                backup = BACKUP_DIR / f"profile-invalid-{int(time.time())}.json"
                shutil.copy2(PROFILE_STORE, backup)
        store = _default_store()
        for lang in LANGUAGES:
            _merge_language_file(store, lang)
        return normalize_store(store)


def _text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Expected text")
    value = value.replace("\x00", "").strip()
    if len(value) > limit:
        raise ValueError(f"Text exceeds {limit} characters")
    return value


def _url(value) -> str:
    value = _text(value, 500)
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Links must start with http:// or https://")
    return value


def _shot(value) -> str:
    value = _text(value, 300).replace("\\", "/")
    if not value:
        return ""
    if value.startswith("/") or ".." in value.split("/"):
        raise ValueError("Invalid image path")
    return value


def _normalize_product(raw: dict, index: int, lang: str) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Each project must be an object")
    product_id = _text(raw.get("id"), 80)
    if not MAX_ID.fullmatch(product_id):
        product_id = f"{lang}-project-{uuid.uuid4().hex[:12]}"
    source = next(
        (item for item in PRODUCTS if item.get("id") == product_id),
        None,
    )
    features = raw.get("features", [])
    if isinstance(features, str):
        features = features.splitlines()
    if not isinstance(features, list):
        raise ValueError("Project features must be a list")
    clean_features = [
        _text(feature, 240) for feature in features[:12] if _text(feature, 240)
    ]

    if "problem" in raw and raw.get("problem") is not None:
        problem_val = _text(raw.get("problem"), 500)
    elif source is not None:
        problem_val = _text(product_text(source, "problem", lang), 500)
    else:
        problem_val = ""

    if "integrations" in raw and raw.get("integrations") is not None:
        raw_integrations = raw.get("integrations", [])
        if isinstance(raw_integrations, str):
            raw_integrations = re.split(r"[\n,]+", raw_integrations)
        if not isinstance(raw_integrations, list):
            raise ValueError("Project integrations must be a list")
        clean_integrations = [
            _text(item, 120) for item in raw_integrations[:12] if _text(item, 120)
        ]
    elif source is not None:
        clean_integrations = [
            _text(item, 120)
            for item in product_text(source, "integrations", lang)
            if _text(item, 120)
        ]
    else:
        clean_integrations = []

    badge_color = raw.get("badgeColor", "r")
    if badge_color not in ("r", "m", "f"):
        badge_color = "r"
    return {
        "id": product_id,
        "name": _text(raw.get("name"), 80) or f"Project {index + 1}",
        "url": _url(raw.get("url")),
        "shot": _shot(raw.get("shot")),
        "coverSub": _text(raw.get("coverSub"), 100),
        "status": _text(raw.get("status"), 40) or "Live",
        "tag": _text(raw.get("tag"), 180),
        "problem": problem_val,
        "features": clean_features,
        "integrations": clean_integrations,
        "benefit": _text(raw.get("benefit"), 500),
        "actionLabel": _text(raw.get("actionLabel"), 50),
        "badgeColor": badge_color,
    }


def _repair_product_locale(product: dict, lang: str) -> None:
    """Repair known template translations accidentally copied across locales."""
    source = next(
        (item for item in PRODUCTS if item.get("id") == product.get("id")),
        None,
    )
    if source is None:
        return

    for field, source_key in (
        ("coverSub", "cover_sub"),
        ("status", "status"),
        ("tag", "tag"),
        ("problem", "problem"),
        ("benefit", "benefit"),
    ):
        value = product.get(field, "")
        expected = product_text(source, source_key, lang)
        if not value or value == expected:
            continue
        if any(
            other != lang
            and value == product_text(source, source_key, other)
            for other in LANGUAGES
        ):
            product[field] = expected

    for list_field, source_key in (
        ("features", "features"),
        ("integrations", "integrations"),
    ):
        expected_items = list(product_text(source, source_key, lang))
        items = product.get(list_field, [])
        if items == expected_items:
            continue
        if any(
            other != lang
            and items == list(product_text(source, source_key, other))
            for other in LANGUAGES
        ):
            product[list_field] = expected_items


def normalize_store(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Invalid profile data")
    defaults = _default_store()
    contacts = raw.get("contacts") if isinstance(raw.get("contacts"), dict) else {}
    languages = raw.get("languages") if isinstance(raw.get("languages"), dict) else {}
    result = {
        "version": 2,
        "brand": _text(raw.get("brand"), 90) or defaults["brand"],
        "logo": _shot(raw.get("logo")),
        "contacts": {
            key: _text(contacts.get(key), 250) for key in CONTACT_FIELDS
        },
        "languages": {},
    }
    for lang in LANGUAGES:
        raw_language = (
            languages.get(lang) if isinstance(languages.get(lang), dict) else {}
        )
        products = raw_language.get("products")
        if not isinstance(products, list):
            products = defaults["languages"][lang]["products"]
        if len(products) > 100:
            raise ValueError("A maximum of 100 projects is allowed")
        seen_ids = set()
        normalized_products = []
        for index, product in enumerate(products):
            clean_product = _normalize_product(product, index, lang)
            _repair_product_locale(clean_product, lang)
            if clean_product["id"] in seen_ids:
                clean_product["id"] = f"{lang}-project-{uuid.uuid4().hex[:12]}"
            seen_ids.add(clean_product["id"])
            normalized_products.append(clean_product)
        raw_text = (
            raw_language.get("text")
            if isinstance(raw_language.get("text"), dict)
            else {}
        )
        text = {}
        for key in TEXT_FIELDS:
            fallback = defaults["languages"][lang]["text"].get(key, "")
            value = raw_text.get(key, fallback)
            limit = 1200 if key.endswith(LONG_TEXT_SUFFIXES) else 300
            text[key] = _text(value, limit)
        result["languages"][lang] = {
            "products": normalized_products,
            "text": text,
        }
    return result


def _atomic_json(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _backup_current_store() -> None:
    if not PROFILE_STORE.exists():
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    shutil.copy2(PROFILE_STORE, BACKUP_DIR / f"profile-{stamp}.json")
    backups = sorted(BACKUP_DIR.glob("profile-*.json"), reverse=True)
    for old_backup in backups[20:]:
        old_backup.unlink(missing_ok=True)


def save_store(store: dict) -> None:
    normalized = normalize_store(store)
    with WRITE_LOCK:
        _backup_current_store()
        _atomic_json(PROFILE_STORE, normalized)
        for lang in LANGUAGES:
            language = normalized["languages"][lang]
            public = {
                "version": 2,
                "lang": lang,
                "brand": normalized["brand"],
                "logo": normalized["logo"],
                "contacts": normalized["contacts"],
                "products": language["products"],
                "text": language["text"],
            }
            _atomic_json(SITE_DIR / f"profile-{lang}.json", public)


def _leads_db_path() -> pathlib.Path:
    return LEADS_DB if LEADS_DB is not None else (DATA_DIR / "leads.db")


def _open_leads_db(db_path: pathlib.Path | None = None) -> sqlite3.Connection:
    target = db_path if db_path is not None else _leads_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new',
            name TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL,
            contact TEXT NOT NULL,
            message TEXT NOT NULL,
            lang TEXT NOT NULL DEFAULT 'en',
            page_url TEXT NOT NULL DEFAULT '',
            ip_hash TEXT NOT NULL DEFAULT '',
            user_agent TEXT NOT NULL DEFAULT '',
            telegram_sent INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_leads_created_at ON leads(created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_leads_dedup ON leads(ip_hash, created_at DESC)"
    )
    return conn


def _serialize_lead(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "createdAt": str(row["created_at"]),
        "status": str(row["status"]),
        "name": str(row["name"]),
        "channel": str(row["channel"]),
        "contact": str(row["contact"]),
        "message": str(row["message"]),
        "lang": str(row["lang"]),
        "pageUrl": str(row["page_url"]),
        "telegramSent": bool(row["telegram_sent"]),
        "notes": str(row["notes"]),
    }


def find_recent_duplicate_lead(
    ip_hash: str,
    channel: str,
    contact: str,
    message: str,
    window_seconds: int = 300,
) -> dict | None:
    cutoff = (
        datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            row = conn.execute(
                """
                SELECT * FROM leads
                WHERE ip_hash = ?
                  AND channel = ?
                  AND contact = ?
                  AND message = ?
                  AND created_at >= ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (ip_hash, channel, contact, message, cutoff),
            ).fetchone()
            return _serialize_lead(row) if row is not None else None
        finally:
            conn.close()


def create_lead(
    *,
    name: str,
    channel: str,
    contact: str,
    message: str,
    lang: str,
    page_url: str,
    ip_hash: str,
    user_agent: str,
) -> dict:
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            cursor = conn.execute(
                """
                INSERT INTO leads (
                    created_at, status, name, channel, contact,
                    message, lang, page_url, ip_hash, user_agent,
                    telegram_sent, notes
                ) VALUES (?, 'new', ?, ?, ?, ?, ?, ?, ?, ?, 0, '')
                """,
                (
                    created_at,
                    name,
                    channel,
                    contact,
                    message,
                    lang,
                    page_url,
                    ip_hash,
                    user_agent,
                ),
            )
            lead_id = int(cursor.lastrowid)
            conn.commit()
            row = conn.execute(
                "SELECT * FROM leads WHERE id = ?", (lead_id,)
            ).fetchone()
            return _serialize_lead(row)
        finally:
            conn.close()


def mark_lead_telegram_sent(
    lead_id: int, db_path: pathlib.Path | None = None
) -> None:
    with LEADS_LOCK:
        conn = _open_leads_db(db_path)
        try:
            conn.execute(
                "UPDATE leads SET telegram_sent = 1 WHERE id = ?", (lead_id,)
            )
            conn.commit()
        finally:
            conn.close()


def list_leads(limit: int = 200) -> list[dict]:
    safe_limit = max(1, min(int(limit), 500))
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            rows = conn.execute(
                "SELECT * FROM leads ORDER BY id DESC LIMIT ?", (safe_limit,)
            ).fetchall()
            return [_serialize_lead(row) for row in rows]
        finally:
            conn.close()


def leads_summary() -> dict:
    counts = {status: 0 for status in LEAD_STATUSES}
    total = 0
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM leads GROUP BY status"
            ).fetchall()
            for row in rows:
                status = str(row["status"])
                cnt = int(row["cnt"])
                total += cnt
                if status in counts:
                    counts[status] = cnt
        finally:
            conn.close()
    return {
        "total": total,
        "byStatus": counts,
        "telegramConfigured": _telegram_configured(),
    }


def update_lead(
    lead_id: int,
    *,
    status: str | None = None,
    notes: str | None = None,
) -> dict | None:
    updates: list[str] = []
    params: list[object] = []
    if status is not None:
        clean_status = _text(status, 40)
        if clean_status not in LEAD_STATUSES:
            raise ValueError("Invalid lead status")
        updates.append("status = ?")
        params.append(clean_status)
    if notes is not None:
        clean_notes = _text(notes, 2000)
        updates.append("notes = ?")
        params.append(clean_notes)
    if not updates:
        raise ValueError("Nothing to update")
    params.append(int(lead_id))
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            cursor = conn.execute(
                f"UPDATE leads SET {', '.join(updates)} WHERE id = ?",
                tuple(params),
            )
            conn.commit()
            if cursor.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM leads WHERE id = ?", (int(lead_id),)
            ).fetchone()
            return _serialize_lead(row) if row is not None else None
        finally:
            conn.close()


def delete_lead(lead_id: int) -> bool:
    with LEADS_LOCK:
        conn = _open_leads_db()
        try:
            cursor = conn.execute(
                "DELETE FROM leads WHERE id = ?", (int(lead_id),)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def _telegram_config() -> tuple[str, str, int | None]:
    token = (
        os.getenv("LEAD_TELEGRAM_BOT_TOKEN", "").strip()
        or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    )
    chat_id = (
        os.getenv("LEAD_TELEGRAM_CHAT_ID", "").strip()
        or os.getenv("TELEGRAM_CHAT_ID", "").strip()
    )
    raw_thread = os.getenv("LEAD_TELEGRAM_THREAD_ID", "").strip()
    thread_id: int | None = None
    if raw_thread.isdigit():
        thread_id = int(raw_thread)
    return token, chat_id, thread_id


def _telegram_configured() -> bool:
    token, chat_id, _ = _telegram_config()
    return bool(token and chat_id)


def _format_telegram_lead(lead: dict) -> str:
    channel_names = {
        "telegram": "Telegram",
        "whatsapp": "WhatsApp",
        "email": "Email",
    }
    channel_label = channel_names.get(lead.get("channel", ""), lead.get("channel", ""))
    lines = [
        f"<b>Новая заявка xcombine #{int(lead['id'])}</b>",
        "",
        f"<b>Способ связи:</b> {html.escape(channel_label)}",
        f"<b>Контакт:</b> <code>{html.escape(str(lead.get('contact', '')))}</code>",
    ]
    if lead.get("name"):
        lines.append(f"<b>Имя / компания:</b> {html.escape(str(lead['name']))}")
    lines.append(f"<b>Язык:</b> {html.escape(str(lead.get('lang', 'en')).upper())}")
    if lead.get("pageUrl"):
        lines.append(f"<b>Страница:</b> {html.escape(str(lead['pageUrl']))}")
    lines.extend(
        [
            "",
            "<b>Задача:</b>",
            html.escape(str(lead.get("message", ""))[:3200]),
        ]
    )
    return "\n".join(lines)


def _send_telegram_message(
    token: str, chat_id: str, text: str, thread_id: int | None = None
) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread_id is not None:
        body["message_thread_id"] = thread_id
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        return bool(isinstance(parsed, dict) and parsed.get("ok"))


def dispatch_lead_telegram(lead: dict) -> bool:
    token, chat_id, thread_id = _telegram_config()
    if not token or not chat_id:
        return False
    db_path = _leads_db_path()
    text = _format_telegram_lead(lead)
    lead_id = int(lead["id"])

    def _deliver() -> bool:
        try:
            sent = _send_telegram_message(token, chat_id, text, thread_id)
            if sent:
                mark_lead_telegram_sent(lead_id, db_path=db_path)
            return sent
        except (OSError, ValueError, urllib.error.URLError):
            return False

    if app.config.get("TESTING") or os.getenv("LEAD_TELEGRAM_SYNC", "0") == "1":
        return _deliver()

    threading.Thread(target=_deliver, daemon=True).start()
    return False


def _client_ip_hash() -> tuple[str, str]:
    client = (request.remote_addr or "unknown").strip()
    secret = str(app.config.get("SECRET_KEY", "xcombine")).encode("utf-8")
    digest = hmac.new(secret, client.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return client, digest


def _lead_rate_allowed(client_key: str) -> bool:
    now = time.monotonic()
    recent = [
        stamp
        for stamp in LEAD_SUBMISSIONS.get(client_key, [])
        if now - stamp < LEAD_WINDOW_SECONDS
    ]
    LEAD_SUBMISSIONS[client_key] = recent
    return len(recent) < LEAD_MAX_PER_WINDOW


def _record_lead_submission(client_key: str) -> None:
    LEAD_SUBMISSIONS.setdefault(client_key, []).append(time.monotonic())


def _origin_matches_request() -> bool:
    origin = request.headers.get("Origin", "").strip()
    if not origin:
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    origin_netloc = parsed.netloc.lower()
    req_netloc = (request.host or "").lower()
    if origin_netloc == req_netloc:
        return True
    origin_host = (parsed.hostname or "").lower()
    req_host = req_netloc.split(":", 1)[0]
    loopbacks = {"127.0.0.1", "localhost", "::1"}
    if origin_host in loopbacks and req_host in loopbacks:
        return True
    return False


def _credentials_configured() -> bool:
    return bool(os.getenv("ADMIN_PASSWORD", "").strip()) or ADMIN_CREDENTIALS.exists()


def _is_local_request() -> bool:
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


def _password_matches(password: str) -> bool:
    configured = os.getenv("ADMIN_PASSWORD", "").strip()
    if configured:
        return hmac.compare_digest(password, configured)
    try:
        data = json.loads(ADMIN_CREDENTIALS.read_text(encoding="utf-8"))
        password_hash = data.get("password_hash", "")
        return bool(password_hash) and check_password_hash(password_hash, password)
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def _login_allowed(client: str) -> bool:
    now = time.monotonic()
    recent = [
        stamp
        for stamp in LOGIN_FAILURES.get(client, [])
        if now - stamp < LOGIN_WINDOW_SECONDS
    ]
    LOGIN_FAILURES[client] = recent
    return len(recent) < LOGIN_MAX_FAILURES


def _record_login_failure(client: str) -> None:
    LOGIN_FAILURES.setdefault(client, []).append(time.monotonic())


def _csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def _check_csrf() -> None:
    expected = session.get("_csrf", "")
    supplied = request.headers.get("X-CSRF-Token") or request.form.get(
        "csrf_token", ""
    )
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        abort(400, description="Invalid CSRF token")


def _is_admin() -> bool:
    return bool(session.get("admin_authenticated"))


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not _is_admin():
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("admin"))
        return view(*args, **kwargs)

    return wrapped


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://cloudflareinsights.com https://*.cloudflareinsights.com; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    if request.path.startswith("/assets/") or request.path.startswith("/admin-static/"):
        if request.args.get("v"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif request.path.startswith("/admin") or request.path.startswith("/api/admin"):
        response.headers["Cache-Control"] = "no-store"
    elif request.path == "/" or request.path.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@app.before_request
def protect_write_requests():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.path.startswith("/admin") or request.path.startswith("/api/admin"):
            _check_csrf()


@app.get("/admin", strict_slashes=False)
def admin():
    if not _credentials_configured():
        if not _is_local_request():
            return render_template(
                "admin_auth.html",
                mode="unavailable",
                csrf_token=_csrf_token(),
                error=None,
            ), 503
        return render_template(
            "admin_auth.html",
            mode="setup",
            csrf_token=_csrf_token(),
            error=None,
        )
    if not _is_admin():
        return render_template(
            "admin_auth.html",
            mode="login",
            csrf_token=_csrf_token(),
            error=request.args.get("error"),
        )
    content = load_store()
    bootstrap = {
        "content": content,
        "csrf": _csrf_token(),
        "environmentPassword": bool(os.getenv("ADMIN_PASSWORD", "").strip()),
        "languages": [
            {"code": code, **meta} for code, meta in LANGUAGE_META.items()
        ],
        "leads": list_leads(200),
        "leadsMeta": leads_summary(),
    }
    serialized = json.dumps(bootstrap, ensure_ascii=False).replace("</", "<\\/")
    asset_v = {
        name: _static_version(ROOT / "admin_static", name)
        for name in ("admin.css", "leadgen.css", "admin.js", "leadgen.js")
    }
    return render_template(
        "admin.html",
        bootstrap_json=serialized,
        csrf_token=_csrf_token(),
        asset_v=asset_v,
    )


@app.post("/admin/setup")
def admin_setup():
    if _credentials_configured() or not _is_local_request():
        return redirect(url_for("admin"))
    password = request.form.get("password", "")
    confirmation = request.form.get("confirmation", "")
    if len(password) < 10:
        return render_template(
            "admin_auth.html",
            mode="setup",
            csrf_token=_csrf_token(),
            error="Пароль должен содержать минимум 10 символов.",
        ), 400
    if password != confirmation:
        return render_template(
            "admin_auth.html",
            mode="setup",
            csrf_token=_csrf_token(),
            error="Пароли не совпадают.",
        ), 400
    _atomic_json(
        ADMIN_CREDENTIALS,
        {"password_hash": generate_password_hash(password, method="scrypt")},
    )
    session.clear()
    session["admin_authenticated"] = True
    session.permanent = True
    _csrf_token()
    return redirect(url_for("admin"))


@app.post("/admin/login")
def admin_login():
    client = request.remote_addr or "unknown"
    if not _login_allowed(client):
        return render_template(
            "admin_auth.html",
            mode="login",
            csrf_token=_csrf_token(),
            error="Слишком много попыток. Повторите вход через 10 минут.",
        ), 429
    if not _password_matches(request.form.get("password", "")):
        _record_login_failure(client)
        return render_template(
            "admin_auth.html",
            mode="login",
            csrf_token=_csrf_token(),
            error="Неверный пароль.",
        ), 401
    session.clear()
    session["admin_authenticated"] = True
    session.permanent = True
    _csrf_token()
    return redirect(url_for("admin"))


@app.post("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin"))


@app.get("/api/admin/content")
@admin_required
def get_admin_content():
    return jsonify(load_store())


@app.put("/api/admin/content")
@admin_required
def update_admin_content():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON"}), 400
    try:
        normalized = normalize_store(payload)
        save_store(normalized)
    except ValueError as error:
        return jsonify({"error": str(error)}), 422
    return jsonify({"ok": True, "content": normalized})


@app.post("/api/lead")
def submit_lead():
    if not _origin_matches_request():
        return (
            jsonify(
                {
                    "error": "Cross-origin submission forbidden",
                    "code": "forbidden_origin",
                }
            ),
            403,
        )
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON", "code": "invalid_json"}), 400

    honeypot = str(payload.get("company_website") or "").strip()
    if honeypot:
        return jsonify({"ok": True})

    raw_elapsed = payload.get("elapsed_ms")
    if raw_elapsed is not None:
        try:
            elapsed_ms = float(raw_elapsed)
        except (TypeError, ValueError):
            return (
                jsonify({"error": "Invalid form timing", "code": "too_fast"}),
                422,
            )
        if elapsed_ms < LEAD_MIN_FILL_MS:
            return (
                jsonify(
                    {
                        "error": "Please take a moment to complete the form.",
                        "code": "too_fast",
                    }
                ),
                422,
            )

    client_key, ip_digest = _client_ip_hash()
    if not _lead_rate_allowed(client_key):
        return (
            jsonify(
                {
                    "error": "Too many requests. Please wait a few minutes.",
                    "code": "rate_limited",
                }
            ),
            429,
        )

    lang = str(payload.get("lang") or "en").strip().lower()
    if lang not in LANGUAGES:
        lang = "en"

    channel = str(payload.get("channel") or "telegram").strip().lower()
    if channel not in LEAD_CHANNELS:
        return (
            jsonify(
                {"error": "Unsupported contact channel", "code": "invalid_channel"}
            ),
            422,
        )

    try:
        message = _text(payload.get("message"), 4000)
        contact = _text(payload.get("contact"), 200)
        name = _text(payload.get("name"), 120)
        raw_page_url = _text(payload.get("page_url"), 500)
    except ValueError as error:
        return jsonify({"error": str(error), "code": "invalid_input"}), 422

    if len(message) < 10:
        return (
            jsonify(
                {
                    "error": "Task description must be at least 10 characters.",
                    "code": "task_too_short",
                }
            ),
            422,
        )
    if len(re.findall(r"https?://", message, re.I)) > 6:
        return (
            jsonify(
                {
                    "error": "Too many external links in task description.",
                    "code": "too_many_links",
                }
            ),
            422,
        )

    if not contact:
        return (
            jsonify(
                {"error": "Contact details are required.", "code": "contact_required"}
            ),
            422,
        )

    if channel == "email":
        if not EMAIL_RE.fullmatch(contact):
            return (
                jsonify(
                    {"error": "Enter a valid email address.", "code": "invalid_email"}
                ),
                422,
            )
    elif channel == "whatsapp":
        digits = re.sub(r"\D", "", contact)
        if not PHONE_CHARS_RE.fullmatch(contact) or not (7 <= len(digits) <= 16):
            return (
                jsonify(
                    {
                        "error": "Enter a valid phone number.",
                        "code": "invalid_phone",
                    }
                ),
                422,
            )
    elif channel == "telegram":
        digits = re.sub(r"\D", "", contact)
        valid_tg = (
            bool(TELEGRAM_HANDLE_RE.fullmatch(contact))
            or bool(TELEGRAM_URL_RE.fullmatch(contact))
            or (bool(PHONE_CHARS_RE.fullmatch(contact)) and 7 <= len(digits) <= 16)
        )
        if not valid_tg:
            return (
                jsonify(
                    {
                        "error": "Enter a valid Telegram @username, link or phone.",
                        "code": "invalid_telegram",
                    }
                ),
                422,
            )

    page_url = ""
    if raw_page_url:
        if raw_page_url.startswith("/"):
            page_url = raw_page_url
        else:
            parsed_page = urlparse(raw_page_url)
            if parsed_page.scheme in ("http", "https") and parsed_page.netloc:
                page_url = raw_page_url

    duplicate = find_recent_duplicate_lead(ip_digest, channel, contact, message)
    if duplicate is not None:
        return jsonify(
            {"ok": True, "leadId": duplicate["id"], "duplicate": True}
        )

    _record_lead_submission(client_key)
    user_agent = (request.headers.get("User-Agent") or "")[:300]
    lead = create_lead(
        name=name,
        channel=channel,
        contact=contact,
        message=message,
        lang=lang,
        page_url=page_url,
        ip_hash=ip_digest,
        user_agent=user_agent,
    )
    dispatch_lead_telegram(lead)
    return jsonify({"ok": True, "leadId": lead["id"]}), 201


@app.get("/api/admin/leads")
@admin_required
def get_admin_leads():
    limit = request.args.get("limit", "200")
    try:
        parsed_limit = int(limit)
    except ValueError:
        parsed_limit = 200
    return jsonify(
        {
            "leads": list_leads(parsed_limit),
            "meta": leads_summary(),
        }
    )


@app.patch("/api/admin/leads/<int:lead_id>")
@admin_required
def patch_admin_lead(lead_id: int):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON"}), 400
    status = payload.get("status") if "status" in payload else None
    notes = payload.get("notes") if "notes" in payload else None
    try:
        updated = update_lead(lead_id, status=status, notes=notes)
    except ValueError as error:
        return jsonify({"error": str(error)}), 422
    if updated is None:
        return jsonify({"error": "Lead not found"}), 404
    return jsonify({"ok": True, "lead": updated, "meta": leads_summary()})


@app.delete("/api/admin/leads/<int:lead_id>")
@admin_required
def remove_admin_lead(lead_id: int):
    deleted = delete_lead(lead_id)
    if not deleted:
        return jsonify({"error": "Lead not found"}), 404
    return jsonify({"ok": True, "meta": leads_summary()})


@app.post("/api/admin/upload")
@admin_required
def upload_image():
    file = request.files.get("image")
    if not file:
        return jsonify({"error": "Image is required"}), 400
    try:
        raw = file.read()
        if not raw or len(raw) > 10 * 1024 * 1024:
            raise ValueError("Image must be smaller than 10 MB")
        Image.MAX_IMAGE_PIXELS = 30_000_000
        image = Image.open(io.BytesIO(raw))
        image.verify()
        image = Image.open(io.BytesIO(raw))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1600, 1000), Image.Resampling.LANCZOS)
        filename = f"{uuid.uuid4().hex}.jpg"
        destination = UPLOAD_DIR / filename
        image.save(destination, "JPEG", quality=84, optimize=True, progressive=True)
    except (UnidentifiedImageError, OSError, ValueError):
        return jsonify({"error": "Upload a valid JPG, PNG or WebP image"}), 422
    return jsonify({"ok": True, "shot": f"uploads/{filename}"})


@app.post("/api/admin/logo")
@admin_required
def upload_logo():
    file = request.files.get("logo")
    if not file:
        return jsonify({"error": "Logo is required"}), 400
    try:
        raw = file.read()
        if not raw or len(raw) > 5 * 1024 * 1024:
            raise ValueError("Logo must be smaller than 5 MB")
        Image.MAX_IMAGE_PIXELS = 30_000_000
        source = Image.open(io.BytesIO(raw))
        source.verify()
        source = Image.open(io.BytesIO(raw))
        image = ImageOps.exif_transpose(source)
        if image.mode not in ("RGBA", "LA"):
            image = image.convert("RGBA")
        image.thumbnail((800, 400), Image.Resampling.LANCZOS)
        filename = f"logo-{uuid.uuid4().hex}.png"
        destination = UPLOAD_DIR / filename
        image.save(destination, "PNG", optimize=True)
    except (UnidentifiedImageError, OSError, ValueError):
        return jsonify({"error": "Upload a valid PNG, JPG or WebP logo"}), 422
    return jsonify({"ok": True, "logo": f"uploads/{filename}"})


@app.post("/api/admin/password")
@admin_required
def change_password():
    if os.getenv("ADMIN_PASSWORD", "").strip():
        return jsonify(
            {"error": "Пароль задаётся переменной окружения ADMIN_PASSWORD."}
        ), 403
    payload = request.get_json(silent=True) or {}
    current = str(payload.get("current", ""))
    new_password = str(payload.get("new", ""))
    if not _password_matches(current):
        return jsonify({"error": "Текущий пароль указан неверно."}), 401
    if len(new_password) < 10:
        return jsonify({"error": "Новый пароль должен быть не короче 10 символов."}), 422
    _atomic_json(
        ADMIN_CREDENTIALS,
        {"password_hash": generate_password_hash(new_password, method="scrypt")},
    )
    return jsonify({"ok": True})


def _static_version(directory: pathlib.Path, filename: str) -> str:
    try:
        return hashlib.sha256((directory / filename).read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


@app.get("/admin-static/<path:filename>")
def admin_static(filename: str):
    return send_from_directory(ROOT / "admin_static", filename)


from leadgen.blueprint import register_leadgen  # noqa: E402

register_leadgen(
    app,
    admin_required=admin_required,
    get_data_dir=lambda: DATA_DIR,
)


@app.get("/")
def index():
    return send_from_directory(SITE_DIR, "index.html")


@app.get("/profile-<lang>.json")
def public_profile(lang: str):
    if lang not in LANGUAGES:
        abort(404)
    store = load_store()
    language = store["languages"][lang]
    return jsonify(
        {
            "version": 2,
            "lang": lang,
            "brand": store["brand"],
            "logo": store["logo"],
            "contacts": store["contacts"],
            "products": language["products"],
            "text": language["text"],
        }
    )


@app.get("/assets/site.webmanifest")
def site_manifest():
    store = load_store()
    logo = (
        f"/assets/web/{store['logo']}"
        if store.get("logo")
        else "/assets/icon-512.png"
    )
    return jsonify(
        {
            "name": store["brand"],
            "short_name": store["brand"][:24],
            "start_url": "/",
            "display": "standalone",
            "background_color": "#09090b",
            "theme_color": "#09090b",
            "icons": [
                {
                    "src": logo,
                    "sizes": "any" if store.get("logo") else "512x512",
                    "type": "image/png",
                    "purpose": "any",
                }
            ],
        }
    )


@app.get("/<path:filename>")
def site_file(filename: str):
    candidate = (SITE_DIR / filename).resolve()
    try:
        candidate.relative_to(SITE_DIR.resolve())
    except ValueError:
        abort(404)
    if not candidate.is_file():
        abort(404)
    return send_from_directory(candidate.parent, candidate.name)


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "Файл слишком большой. Максимум 10 МБ."}), 413


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8765"))
    app.run(host=host, port=port, debug=False)
