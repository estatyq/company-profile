"""SQLite WAL storage for Leadgen & Outreach Hub with dynamic DB path resolution."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .normalize import (
    build_dedup_key,
    clean_text,
    infer_market,
    is_rf_origin,
    normalize_city,
    normalize_email,
    normalize_phone,
    normalize_telegram,
    normalize_website_url,
    classify_website,
)
from .signals import score_prospect

DB_LOCK = threading.RLock()

PROSPECT_STATUSES: tuple[str, ...] = (
    "new",
    "audited",
    "queued",
    "contacted",
    "replied",
    "qualified",
    "won",
    "archived",
    "dnc",
)
OFFER_TRACKS: tuple[str, ...] = (
    "real_estate_crm",
    "smb_site_auto",
    "ai_bot_missed_calls",
    "gbp_rescue",
)
OUTREACH_CHANNELS: tuple[str, ...] = ("whatsapp", "telegram", "email", "call")
SECRET_SETTING_KEYS: frozenset[str] = frozenset(
    {"google_places_api_key", "resend_api_key", "smtp_password"}
)
PUBLIC_SETTING_KEYS: tuple[str, ...] = (
    "brand_name",
    "brand_url",
    "email_provider",
    "sender_name",
    "sender_email",
    "reply_to_email",
    "daily_email_limit",
    "min_delay_sec",
    "max_delay_sec",
    "smtp_host",
    "smtp_port",
    "smtp_user",
)

DEFAULT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "slug": "ua_realtors_wa_tg",
        "name": "UA Рієлтори / АН — WhatsApp & Telegram (Rieltix CRM)",
        "channel": "whatsapp",
        "market": "UA",
        "offer_track": "real_estate_crm",
        "subject": "",
        "body": (
            "{Добрий день|Вітаю}! Команда {brand_name} (rieltix.com).\n"
            "Побачили «{company}» ({city}) — {problem}\n\n"
            "Ми зробили AI-CRM для агентств і рієлторів: контроль дублів, авто-постинг на OLX/DOM.RIA/Rieltor.ua/ЛУН, "
            "єдиний чат Telegram/Viber/WhatsApp і готовий сайт із картою. Є безкоштовний тест.\n"
            "Надіслати 2-хвилинне демо?"
        ),
        "is_default": 1,
    },
    {
        "slug": "ua_gmaps_pain_tg",
        "name": "UA Google Maps Біль (немає сайту / скарги) — Telegram",
        "channel": "telegram",
        "market": "UA",
        "offer_track": "smb_site_auto",
        "subject": "",
        "body": (
            "{Добрий день|Вітаю}! Це {brand_name} ({brand_url}).\n"
            "Переглянули картку «{company}» ({city}) у Google Maps — {problem}\n\n"
            "Можемо за кілька днів запустити швидкий сайт + Telegram/WhatsApp AI-бот для прийому заявок 24/7, "
            "щоб жоден клієнт не губився. Показати 2 готові приклади?"
        ),
        "is_default": 1,
    },
    {
        "slug": "en_gmaps_no_site_email",
        "name": "EN Local Business Pain Hook — Cold Email",
        "channel": "email",
        "market": "EN",
        "offer_track": "smb_site_auto",
        "subject": "Quick idea for {company} ({city})",
        "body": (
            "{Hi|Hello} {company} team,\n\n"
            "Found your listing in {city} while researching {niche} businesses — {problem}\n\n"
            "At {brand_url} we build fast conversion websites, 24/7 AI WhatsApp/SMS booking bots, and lightweight CRMs "
            "so local leads convert automatically even after hours.\n\n"
            "Open to seeing 2 quick live examples tailored to {company}?\n\n"
            "Best,\n{brand_name} Team"
        ),
        "is_default": 1,
    },
    {
        "slug": "en_missed_calls_wa",
        "name": "EN Missed Calls & Slow Reply Rescue — WhatsApp",
        "channel": "whatsapp",
        "market": "EN",
        "offer_track": "ai_bot_missed_calls",
        "subject": "",
        "body": (
            "{Hi|Hello} {company} team! Saw your Google profile in {city} — {problem}\n\n"
            "At {brand_name} ({brand_url}) we set up 24/7 AI WhatsApp/SMS assistants that reply in seconds, "
            "answer pricing FAQs, and book appointments automatically.\n"
            "Mind if I send a 90-second demo?"
        ),
        "is_default": 1,
    },
    {
        "slug": "id_bali_jakarta_wa",
        "name": "ID Bisnis Lokal (Bali / Jakarta) — WhatsApp Bot & Web",
        "channel": "whatsapp",
        "market": "ID",
        "offer_track": "smb_site_auto",
        "subject": "",
        "body": (
            "{Halo|Selamat siang} tim {company}!\n"
            "Kami dari {brand_name} ({brand_url}) melihat profil bisnis Anda di {city} — {problem}\n\n"
            "Kami membantu bisnis membuat website cepat + AI Chatbot WhatsApp otomatis 24/7 untuk balas chat, "
            "kirim pricelist, dan catat booking langsung ke CRM.\n"
            "Boleh kami kirim 2 contoh demo singkatnya?"
        ),
        "is_default": 1,
    },
    {
        "slug": "ua_email_b2b_site",
        "name": "UA B2B Сайт та Автоматизація Заявок — Email",
        "channel": "email",
        "market": "UA",
        "offer_track": "ALL",
        "subject": "Автоматизація заявок та сайт для {company}",
        "body": (
            "{Доброго дня|Вітаю}!\n\n"
            "Звернули увагу на компанію «{company}» ({city}) — {problem}\n\n"
            "Команда {brand_url} створює сучасні сайти під ключ, AI-ботів у Telegram/WhatsApp для обробки клієнтів 24/7 "
            "та індивідуальні CRM-системи.\n\n"
            "Чи було б зручно переглянути 2 короткі приклади для вашої ніші?\n\n"
            "З повагою,\nКоманда {brand_name}"
        ),
        "is_default": 1,
    },
    {
        "slug": "ua_call_script_default",
        "name": "UA Холодний дзвінок — Скрипт за сигналом болю",
        "channel": "call",
        "market": "UA",
        "offer_track": "ALL",
        "subject": "Дзвінок: {company} ({city})",
        "body": "{pitch_script}",
        "is_default": 1,
    },
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _safe_json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return fallback


def _normalize_dnc_value(kind: str, raw_value: str) -> str:
    val = (raw_value or "").strip()
    if not val:
        return ""
    if kind == "phone":
        digits = re.sub(r"\D+", "", val)
        if not digits:
            return ""
        # Normalize local Ukrainian phone forms (0XXXXXXXXX / 80XXXXXXXXX) to E.164 +380XXXXXXXXX
        if len(digits) == 10 and digits.startswith("0"):
            digits = "38" + digits
        elif len(digits) == 11 and digits.startswith("80"):
            digits = "3" + digits
        return f"+{digits}" if len(digits) >= 7 else ""
    if kind == "email":
        return val.lower() if "@" in val else ""
    if kind == "domain":
        dom = val.lower().lstrip("@").strip()
        if "://" in dom:
            dom = dom.split("://", 1)[1].split("/", 1)[0]
        if dom.startswith("www."):
            dom = dom[4:]
        return dom if "." in dom else ""
    return val.lower()


class LeadgenDB:
    """SQLite WAL data access object scoped to a specific leadgen.db path."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with DB_LOCK:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            # Override SQLite's ASCII-only LOWER()/UPPER() for Cyrillic/Unicode search
            conn.create_function("lower", 1, lambda v: v.lower() if isinstance(v, str) else v)
            conn.create_function("upper", 1, lambda v: v.upper() if isinstance(v, str) else v)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS prospects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedup_key TEXT NOT NULL UNIQUE,
                    company_name TEXT NOT NULL,
                    contact_name TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'manual',
                    market TEXT NOT NULL DEFAULT 'UA',
                    country TEXT NOT NULL DEFAULT '',
                    city TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '',
                    niche TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    phone_formatted TEXT NOT NULL DEFAULT '',
                    extra_phones_json TEXT NOT NULL DEFAULT '[]',
                    is_mobile INTEGER NOT NULL DEFAULT 0,
                    operator TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    email_mx_status TEXT NOT NULL DEFAULT 'unknown',
                    email_mx_detail TEXT NOT NULL DEFAULT '',
                    telegram TEXT NOT NULL DEFAULT '',
                    whatsapp TEXT NOT NULL DEFAULT '',
                    website TEXT NOT NULL DEFAULT '',
                    site_status TEXT NOT NULL DEFAULT 'unknown',
                    site_audit_json TEXT NOT NULL DEFAULT '{}',
                    rating REAL,
                    reviews_count INTEGER NOT NULL DEFAULT 0,
                    reviews_sample TEXT NOT NULL DEFAULT '',
                    place_id TEXT NOT NULL DEFAULT '',
                    maps_url TEXT NOT NULL DEFAULT '',
                    pain_score INTEGER NOT NULL DEFAULT 0,
                    pain_signals_json TEXT NOT NULL DEFAULT '[]',
                    offer_track TEXT NOT NULL DEFAULT 'smb_site_auto',
                    detected_problem TEXT NOT NULL DEFAULT '',
                    pitch_script TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    notes TEXT NOT NULL DEFAULT '',
                    last_contacted_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_prospects_pain ON prospects(pain_score DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_prospects_status ON prospects(status, id DESC);
                CREATE INDEX IF NOT EXISTS idx_prospects_source ON prospects(source, market);
                CREATE INDEX IF NOT EXISTS idx_prospects_phone ON prospects(phone);
                CREATE INDEX IF NOT EXISTS idx_prospects_email ON prospects(email);

                CREATE TABLE IF NOT EXISTS outreach_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    prospect_id INTEGER NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
                    channel TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'outbound',
                    status TEXT NOT NULL DEFAULT 'sent',
                    recipient TEXT NOT NULL DEFAULT '',
                    recipient_domain TEXT NOT NULL DEFAULT '',
                    template_id INTEGER,
                    subject TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    provider_message_id TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_outreach_prospect ON outreach_logs(prospect_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_outreach_date ON outreach_logs(created_at DESC, channel, status);

                CREATE TABLE IF NOT EXISTS templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'whatsapp',
                    market TEXT NOT NULL DEFAULT 'ALL',
                    offer_track TEXT NOT NULL DEFAULT 'ALL',
                    subject TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL,
                    is_default INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dnc_list (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    value TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(kind, value)
                );

                CREATE TABLE IF NOT EXISTS scrape_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_type TEXT NOT NULL DEFAULT 'scrape',
                    source TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    params_json TEXT NOT NULL DEFAULT '{}',
                    scanned INTEGER NOT NULL DEFAULT 0,
                    created INTEGER NOT NULL DEFAULT 0,
                    duplicates INTEGER NOT NULL DEFAULT 0,
                    dnc_skipped INTEGER NOT NULL DEFAULT 0,
                    errors INTEGER NOT NULL DEFAULT 0,
                    total_expected INTEGER NOT NULL DEFAULT 0,
                    progress_message TEXT NOT NULL DEFAULT '',
                    logs_json TEXT NOT NULL DEFAULT '[]',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_created ON scrape_jobs(id DESC);

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                """
            )
            # Pre-seed default templates if table is empty
            cnt = conn.execute("SELECT COUNT(*) AS c FROM templates").fetchone()["c"]
            if cnt == 0:
                now = utc_now_iso()
                for tpl in DEFAULT_TEMPLATES:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO templates (
                            slug, name, channel, market, offer_track, subject, body, is_default, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tpl["slug"],
                            tpl["name"],
                            tpl["channel"],
                            tpl["market"],
                            tpl["offer_track"],
                            tpl["subject"],
                            tpl["body"],
                            tpl["is_default"],
                            now,
                            now,
                        ),
                    )

    # ---------------- Serializers ----------------

    @staticmethod
    def serialize_prospect(row: sqlite3.Row) -> dict[str, Any]:
        website = str(row["website"] or "")
        return {
            "id": int(row["id"]),
            "dedup_key": str(row["dedup_key"]),
            "company_name": str(row["company_name"]),
            "contact_name": str(row["contact_name"]),
            "source": str(row["source"]),
            "market": str(row["market"]),
            "country": str(row["country"]),
            "city": str(row["city"]),
            "address": str(row["address"]),
            "niche": str(row["niche"]),
            "phone": str(row["phone"]),
            "phone_formatted": str(row["phone_formatted"]),
            "extra_phones": _safe_json_loads(row["extra_phones_json"], []),
            "is_mobile": bool(row["is_mobile"]),
            "operator": str(row["operator"]),
            "email": str(row["email"]),
            "email_mx_status": str(row["email_mx_status"]),
            "email_mx_detail": str(row["email_mx_detail"]),
            "telegram": str(row["telegram"]),
            "whatsapp": str(row["whatsapp"]),
            "website": website,
            "site_url": website,
            "site_status": str(row["site_status"]),
            "site_audit": _safe_json_loads(row["site_audit_json"], {}),
            "rating": float(row["rating"]) if row["rating"] is not None else None,
            "reviews_count": int(row["reviews_count"] or 0),
            "reviews_sample": str(row["reviews_sample"]),
            "place_id": str(row["place_id"]),
            "maps_url": str(row["maps_url"]),
            "pain_score": int(row["pain_score"] or 0),
            "pain_signals": _safe_json_loads(row["pain_signals_json"], []),
            "offer_track": str(row["offer_track"]),
            "detected_problem": str(row["detected_problem"]),
            "pitch_script": str(row["pitch_script"]),
            "status": str(row["status"]),
            "notes": str(row["notes"]),
            "last_contacted_at": str(row["last_contacted_at"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def serialize_outreach_log(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "prospect_id": int(row["prospect_id"]),
            "channel": str(row["channel"]),
            "direction": str(row["direction"]),
            "status": str(row["status"]),
            "recipient": str(row["recipient"]),
            "recipient_domain": str(row["recipient_domain"]),
            "template_id": int(row["template_id"]) if row["template_id"] is not None else None,
            "subject": str(row["subject"]),
            "body": str(row["body"]),
            "provider": str(row["provider"]),
            "provider_message_id": str(row["provider_message_id"]),
            "error": str(row["error"]),
            "created_at": str(row["created_at"]),
        }

    @staticmethod
    def serialize_template(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "slug": str(row["slug"]),
            "name": str(row["name"]),
            "channel": str(row["channel"]),
            "market": str(row["market"]),
            "offer_track": str(row["offer_track"]),
            "subject": str(row["subject"]),
            "body": str(row["body"]),
            "is_default": bool(row["is_default"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def serialize_dnc(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "kind": str(row["kind"]),
            "value": str(row["value"]),
            "reason": str(row["reason"]),
            "created_at": str(row["created_at"]),
        }

    @staticmethod
    def serialize_job(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "job_type": str(row["job_type"]),
            "source": str(row["source"]),
            "status": str(row["status"]),
            "params": _safe_json_loads(row["params_json"], {}),
            "scanned": int(row["scanned"] or 0),
            "created": int(row["created"] or 0),
            "duplicates": int(row["duplicates"] or 0),
            "dnc_skipped": int(row["dnc_skipped"] or 0),
            "errors": int(row["errors"] or 0),
            "total_expected": int(row["total_expected"] or 0),
            "progress_message": str(row["progress_message"]),
            "logs": _safe_json_loads(row["logs_json"], []),
            "result": _safe_json_loads(row["result_json"], {}),
            "error": str(row["error"]),
            "created_at": str(row["created_at"]),
            "started_at": str(row["started_at"]),
            "finished_at": str(row["finished_at"]),
        }

    # ---------------- Settings ----------------

    def get_internal_settings(self) -> dict[str, Any]:
        """Return full effective settings (DB overrides env). FOR INTERNAL BACKEND USE ONLY."""
        stored: dict[str, str] = {}
        with self._conn() as conn:
            for row in conn.execute("SELECT key, value FROM settings").fetchall():
                stored[str(row["key"])] = str(row["value"])

        def pick(key: str, env_key: str, default: str = "") -> str:
            val = stored.get(key, "").strip()
            if val:
                return val
            return os.getenv(env_key, default).strip()

        def pick_int(key: str, env_key: str, default: int) -> int:
            raw = pick(key, env_key, str(default))
            try:
                return int(raw)
            except ValueError:
                return default

        return {
            "brand_name": pick("brand_name", "LEADGEN_BRAND_NAME", "xCombine"),
            "brand_url": pick("brand_url", "LEADGEN_BRAND_URL", "https://xcombine.xyz"),
            "email_provider": (pick("email_provider", "LEADGEN_EMAIL_PROVIDER", "resend") or "resend").lower(),
            "sender_name": pick("sender_name", "SENDER_NAME", "xCombine Team"),
            "sender_email": pick("sender_email", "SENDER_EMAIL", ""),
            "reply_to_email": pick("reply_to_email", "REPLY_TO_EMAIL", ""),
            "daily_email_limit": max(1, min(100, pick_int("daily_email_limit", "DAILY_LIMIT", 30))),
            "min_delay_sec": max(45, pick_int("min_delay_sec", "MIN_DELAY_SEC", 90)),
            "max_delay_sec": max(90, pick_int("max_delay_sec", "MAX_DELAY_SEC", 180)),
            "smtp_host": pick("smtp_host", "SMTP_HOST", ""),
            "smtp_port": pick_int("smtp_port", "SMTP_PORT", 465),
            "smtp_user": pick("smtp_user", "SMTP_USER", ""),
            "google_places_api_key": pick("google_places_api_key", "GOOGLE_PLACES_API_KEY", ""),
            "resend_api_key": pick("resend_api_key", "RESEND_API_KEY", ""),
            "smtp_password": pick("smtp_password", "SMTP_PASSWORD", ""),
        }

    def get_public_settings(self) -> dict[str, Any]:
        """Return settings safe for API responses — NEVER exposes secret keys or passwords."""
        internal = self.get_internal_settings()
        public = {key: internal[key] for key in PUBLIC_SETTING_KEYS}
        public["has_google_places_key"] = bool(internal["google_places_api_key"])
        public["has_resend_key"] = bool(internal["resend_api_key"])
        public["has_smtp_password"] = bool(internal["smtp_password"])
        return public

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Update allowed settings and optional secret keys without returning secrets."""
        now = utc_now_iso()
        updates: dict[str, str] = {}
        clears: list[str] = []

        for key in PUBLIC_SETTING_KEYS:
            if key not in payload:
                continue
            val = payload[key]
            if key in ("daily_email_limit", "min_delay_sec", "max_delay_sec", "smtp_port"):
                try:
                    num = int(val)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Invalid integer for {key}") from exc
                updates[key] = str(num)
            elif key == "email_provider":
                prov = str(val or "resend").strip().lower()
                if prov not in ("resend", "smtp"):
                    raise ValueError("email_provider must be 'resend' or 'smtp'")
                updates[key] = prov
            else:
                updates[key] = clean_text(val, 250)

        for secret_key, clear_flag in (
            ("google_places_api_key", "clear_google_places_key"),
            ("resend_api_key", "clear_resend_key"),
            ("smtp_password", "clear_smtp_password"),
        ):
            if payload.get(clear_flag):
                clears.append(secret_key)
            elif secret_key in payload and isinstance(payload[secret_key], str):
                candidate = payload[secret_key].strip()
                if candidate:
                    updates[secret_key] = candidate

        with self._conn() as conn:
            for key in clears:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            for key, value in updates.items():
                conn.execute(
                    """
                    INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (key, value, now),
                )

        return self.get_public_settings()

    # ---------------- DNC List ----------------

    def is_in_dnc(self, *, phone: str = "", email: str = "") -> bool:
        """Check whether phone, exact email, or email domain is in dnc_list."""
        checks: list[tuple[str, str]] = []
        norm_phone = _normalize_dnc_value("phone", phone)
        if norm_phone:
            checks.append(("phone", norm_phone))
        norm_email = _normalize_dnc_value("email", email)
        if norm_email:
            checks.append(("email", norm_email))
            domain = norm_email.split("@", 1)[1]
            checks.append(("domain", domain))
        if not checks:
            return False

        with self._conn() as conn:
            for kind, value in checks:
                row = conn.execute(
                    "SELECT 1 FROM dnc_list WHERE kind = ? AND value = ? LIMIT 1",
                    (kind, value),
                ).fetchone()
                if row is not None:
                    return True
        return False

    def add_dnc(self, kind: str, value: str, reason: str = "") -> dict[str, Any]:
        clean_kind = (kind or "").strip().lower()
        if clean_kind not in ("phone", "email", "domain"):
            raise ValueError("kind must be 'phone', 'email', or 'domain'")
        norm_val = _normalize_dnc_value(clean_kind, value)
        if not norm_val:
            raise ValueError(f"Invalid {clean_kind} value for DNC")
        clean_reason = clean_text(reason, 240)
        now = utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO dnc_list (kind, value, reason, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(kind, value) DO UPDATE SET reason = CASE
                    WHEN excluded.reason != '' THEN excluded.reason
                    ELSE dnc_list.reason
                END
                """,
                (clean_kind, norm_val, clean_reason, now),
            )
            # Mark any matching prospects as DNC automatically
            if clean_kind == "phone":
                conn.execute(
                    "UPDATE prospects SET status = 'dnc', updated_at = ? WHERE phone = ?",
                    (now, norm_val),
                )
            elif clean_kind == "email":
                conn.execute(
                    "UPDATE prospects SET status = 'dnc', updated_at = ? WHERE lower(email) = ?",
                    (now, norm_val),
                )
            elif clean_kind == "domain":
                conn.execute(
                    "UPDATE prospects SET status = 'dnc', updated_at = ? WHERE lower(email) LIKE ?",
                    (now, f"%@{norm_val}"),
                )
            row = conn.execute(
                "SELECT * FROM dnc_list WHERE kind = ? AND value = ?",
                (clean_kind, norm_val),
            ).fetchone()
            return self.serialize_dnc(row)

    def list_dnc(self, limit: int = 500) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 2000))
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM dnc_list ORDER BY id DESC LIMIT ?", (safe_limit,)
            ).fetchall()
            return [self.serialize_dnc(r) for r in rows]

    def delete_dnc(self, dnc_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM dnc_list WHERE id = ?", (int(dnc_id),))
            return cur.rowcount > 0

    def mark_prospect_dnc(self, pid: int, reason: str = "Added from prospect card") -> dict[str, Any] | None:
        item = self.get_prospect(pid)
        if not item:
            return None
        if item["phone"]:
            self.add_dnc("phone", item["phone"], reason=reason)
        if item["email"]:
            self.add_dnc("email", item["email"], reason=reason)
        now = utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                "UPDATE prospects SET status = 'dnc', updated_at = ? WHERE id = ?",
                (now, int(pid)),
            )
            row = conn.execute("SELECT * FROM prospects WHERE id = ?", (int(pid),)).fetchone()
            return self.serialize_prospect(row) if row else None

    # ---------------- Prospects ----------------

    def add_prospect(
        self,
        raw: dict[str, Any],
        *,
        brand_name: str | None = None,
        audit_result: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """Normalize, check DNC, score, and insert prospect. Returns (item_or_none, outcome)."""
        effective_brand = brand_name or self.get_internal_settings()["brand_name"]
        company_name = clean_text(
            raw.get("company_name") or raw.get("name") or raw.get("contact_name"), 180
        )
        if not company_name:
            raise ValueError("company_name is required")

        contact_name = clean_text(raw.get("contact_name"), 140)
        source = clean_text(raw.get("source") or "manual", 64).lower() or "manual"
        country = clean_text(raw.get("country"), 64)
        raw_phone = str(raw.get("phone") or "").strip()
        raw_city = str(raw.get("city") or "").strip()
        if is_rf_origin(phone=raw_phone, country=country, market=str(raw.get("market") or "")):
            return None, "rejected_rf_or_invalid"
        market = infer_market(
            market=str(raw.get("market") or ""),
            country=country,
            phone=raw_phone,
            city=raw_city,
        )
        city = normalize_city(raw_city, market=market) or clean_text(raw_city, 60)
        address = clean_text(raw.get("address"), 260)
        niche = clean_text(raw.get("niche"), 120)

        phone_info = normalize_phone(raw_phone, market=market, country=country) if raw_phone else None
        if raw_phone and phone_info is None and market == "UA":
            # Reject RF +7 numbers strictly on UA track
            return None, "rejected_rf_or_invalid"

        phone = phone_info["phone"] if phone_info else ""
        phone_formatted = (
            clean_text(raw.get("phone_formatted"), 40)
            or (phone_info["formatted"] if phone_info else "")
        )
        is_mobile = bool(
            raw.get("is_mobile")
            if raw.get("is_mobile") is not None
            else (phone_info["is_mobile"] if phone_info else False)
        )
        operator = clean_text(raw.get("operator"), 40) or (
            phone_info["operator"] if phone_info else ""
        )

        extra_phones_raw = raw.get("extra_phones") or []
        extra_phones = extra_phones_raw if isinstance(extra_phones_raw, list) else []

        email = normalize_email(str(raw.get("email") or ""))
        if audit_result and not email and audit_result.get("extracted_email"):
            email = normalize_email(str(audit_result["extracted_email"]))

        telegram = normalize_telegram(str(raw.get("telegram") or ""))
        if audit_result and not telegram and audit_result.get("extracted_telegram"):
            telegram = normalize_telegram(str(audit_result["extracted_telegram"]))

        whatsapp = clean_text(raw.get("whatsapp"), 60)
        if not whatsapp and phone and is_mobile:
            whatsapp = phone
        elif not whatsapp and audit_result and audit_result.get("extracted_whatsapp"):
            whatsapp = str(audit_result["extracted_whatsapp"])

        raw_website = str(raw.get("website") or raw.get("site_url") or "").strip()
        inferred_site_status, norm_website = classify_website(raw_website)
        site_status = clean_text(raw.get("site_status"), 32).lower() or inferred_site_status
        if site_status == "unknown":
            site_status = inferred_site_status

        place_id = clean_text(raw.get("place_id"), 140)
        maps_url = normalize_website_url(str(raw.get("maps_url") or ""))
        reviews_sample = clean_text(raw.get("reviews_sample"), 2500)

        rating: float | None = None
        if raw.get("rating") is not None and str(raw.get("rating")).strip() != "":
            try:
                rating = round(float(raw["rating"]), 2)
            except (TypeError, ValueError):
                rating = None
        try:
            reviews_count = max(0, int(raw.get("reviews_count") or 0))
        except (TypeError, ValueError):
            reviews_count = 0

        # Check DNC before insert
        if self.is_in_dnc(phone=phone, email=email):
            return None, "dnc"

        dedup_key = build_dedup_key(
            phone=phone,
            email=email,
            place_id=place_id,
            company_name=company_name,
            city=city,
            source=source,
        )

        # Score pain signals & generate pitch
        scoring_input = {
            "company_name": company_name,
            "city": city,
            "niche": niche,
            "source": source,
            "market": market,
            "website": norm_website,
            "site_status": site_status,
            "rating": rating,
            "reviews_count": reviews_count,
            "reviews_sample": reviews_sample,
            "is_mobile": is_mobile,
        }
        scored = score_prospect(
            scoring_input, audit_result=audit_result, brand_name=effective_brand
        )

        status = clean_text(raw.get("status") or "new", 32).lower()
        if status not in PROSPECT_STATUSES:
            status = "new"
        if audit_result and status == "new":
            status = "audited"

        notes = clean_text(raw.get("notes"), 2000)
        email_mx_status = clean_text(raw.get("email_mx_status") or "unknown", 24).lower()
        email_mx_detail = clean_text(raw.get("email_mx_detail"), 120)
        now = utc_now_iso()

        with self._conn() as conn:
            existing = conn.execute(
                "SELECT * FROM prospects WHERE dedup_key = ? LIMIT 1", (dedup_key,)
            ).fetchone()
            if existing is not None:
                return self.serialize_prospect(existing), "duplicate"

            # Secondary dedup on exact non-empty phone or email
            if phone:
                dup_phone = conn.execute(
                    "SELECT * FROM prospects WHERE phone = ? LIMIT 1", (phone,)
                ).fetchone()
                if dup_phone is not None:
                    return self.serialize_prospect(dup_phone), "duplicate"
            if email:
                dup_email = conn.execute(
                    "SELECT * FROM prospects WHERE lower(email) = ? LIMIT 1", (email,)
                ).fetchone()
                if dup_email is not None:
                    return self.serialize_prospect(dup_email), "duplicate"

            cur = conn.execute(
                """
                INSERT INTO prospects (
                    dedup_key, company_name, contact_name, source, market, country, city,
                    address, niche, phone, phone_formatted, extra_phones_json, is_mobile,
                    operator, email, email_mx_status, email_mx_detail, telegram, whatsapp,
                    website, site_status, site_audit_json, rating, reviews_count,
                    reviews_sample, place_id, maps_url, pain_score, pain_signals_json,
                    offer_track, detected_problem, pitch_script, status, notes,
                    last_contacted_at, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    '', ?, ?
                )
                """,
                (
                    dedup_key,
                    company_name,
                    contact_name,
                    source,
                    market,
                    country,
                    city,
                    address,
                    niche,
                    phone,
                    phone_formatted,
                    json.dumps(extra_phones, ensure_ascii=False),
                    1 if is_mobile else 0,
                    operator,
                    email,
                    email_mx_status,
                    email_mx_detail,
                    telegram,
                    whatsapp,
                    norm_website,
                    scored["site_status"],
                    json.dumps(audit_result or {}, ensure_ascii=False),
                    rating,
                    reviews_count,
                    reviews_sample,
                    place_id,
                    maps_url,
                    scored["pain_score"],
                    json.dumps(scored["pain_signals"], ensure_ascii=False),
                    raw.get("offer_track")
                    if raw.get("offer_track") in OFFER_TRACKS
                    else scored["offer_track"],
                    clean_text(raw.get("detected_problem"), 1000) or scored["detected_problem"],
                    clean_text(raw.get("pitch_script"), 2000) or scored["pitch_script"],
                    status,
                    notes,
                    now,
                    now,
                ),
            )
            pid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM prospects WHERE id = ?", (pid,)).fetchone()
            return self.serialize_prospect(row), "created"

    def get_prospect(self, pid: int) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM prospects WHERE id = ?", (int(pid),)).fetchone()
            return self.serialize_prospect(row) if row is not None else None

    def list_prospects(
        self,
        *,
        q: str = "",
        source: str = "",
        market: str = "",
        status: str = "",
        offer_track: str = "",
        site_status: str = "",
        min_pain: int | None = None,
        sort: str = "pain_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        where: list[str] = []
        params: list[Any] = []

        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            where.append(
                "(lower(company_name) LIKE ? OR lower(contact_name) LIKE ? OR "
                "lower(city) LIKE ? OR lower(niche) LIKE ? OR lower(phone) LIKE ? OR "
                "lower(email) LIKE ? OR lower(website) LIKE ? OR lower(notes) LIKE ?)"
            )
            params.extend([like] * 8)

        if source and source.strip().lower() not in ("", "all"):
            where.append("lower(source) = ?")
            params.append(source.strip().lower())

        if market and market.strip().upper() not in ("", "ALL"):
            where.append("upper(market) = ?")
            params.append(market.strip().upper())

        if status and status.strip().lower() not in ("", "all"):
            where.append("lower(status) = ?")
            params.append(status.strip().lower())

        if offer_track and offer_track.strip().lower() not in ("", "all"):
            where.append("lower(offer_track) = ?")
            params.append(offer_track.strip().lower())

        if site_status and site_status.strip().lower() not in ("", "all"):
            s_val = site_status.strip().lower()
            if s_val == "no_site_or_broken":
                where.append("site_status IN ('no_site', 'broken', 'social_only')")
            else:
                where.append("lower(site_status) = ?")
                params.append(s_val)

        if min_pain is not None:
            try:
                mp = max(0, min(100, int(min_pain)))
                if mp > 0:
                    where.append("pain_score >= ?")
                    params.append(mp)
            except (TypeError, ValueError):
                pass

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        order_map = {
            "pain_desc": "pain_score DESC, id DESC",
            "newest": "id DESC",
            "rating_asc": "CASE WHEN rating IS NULL THEN 99 ELSE rating END ASC, reviews_count DESC, id DESC",
            "reviews_desc": "reviews_count DESC, pain_score DESC, id DESC",
        }
        order_sql = order_map.get((sort or "pain_desc").strip().lower(), "pain_score DESC, id DESC")
        safe_limit = max(1, min(int(limit), 2000))
        safe_offset = max(0, int(offset))

        with self._conn() as conn:
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) AS c FROM prospects {where_sql}", tuple(params)
                ).fetchone()["c"]
            )
            rows = conn.execute(
                f"SELECT * FROM prospects {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                (*params, safe_limit, safe_offset),
            ).fetchall()
            return [self.serialize_prospect(r) for r in rows], total

    def update_prospect(
        self,
        pid: int,
        payload: dict[str, Any],
        *,
        audit_result: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        current = self.get_prospect(pid)
        if not current:
            return None

        updates: dict[str, Any] = {}
        text_limits = {
            "company_name": 180,
            "contact_name": 140,
            "city": 80,
            "country": 64,
            "address": 260,
            "niche": 120,
            "notes": 2000,
            "detected_problem": 1000,
            "pitch_script": 2000,
            "reviews_sample": 2500,
            "email_mx_status": 24,
            "email_mx_detail": 120,
            "last_contacted_at": 40,
        }
        for field, max_len in text_limits.items():
            if field in payload and payload[field] is not None:
                updates[field] = clean_text(payload[field], max_len)

        if "market" in payload and payload["market"]:
            mkt = str(payload["market"]).strip().upper()
            if mkt in ("UA", "EN", "ID", "OTHER"):
                updates["market"] = mkt

        if "status" in payload and payload["status"] is not None:
            st = str(payload["status"]).strip().lower()
            if st not in PROSPECT_STATUSES:
                raise ValueError(f"Invalid status: {st}")
            updates["status"] = st

        if "offer_track" in payload and payload["offer_track"] is not None:
            ot = str(payload["offer_track"]).strip().lower()
            if ot not in OFFER_TRACKS:
                raise ValueError(f"Invalid offer_track: {ot}")
            updates["offer_track"] = ot

        if "phone" in payload and payload["phone"] is not None:
            raw_p = str(payload["phone"]).strip()
            if not raw_p:
                updates["phone"] = ""
                updates["phone_formatted"] = ""
            else:
                eff_mkt = updates.get("market", current["market"])
                eff_ctry = updates.get("country", current["country"])
                norm_p = normalize_phone(raw_p, market=eff_mkt, country=eff_ctry)
                if norm_p is None:
                    raise ValueError("Invalid or rejected phone number")
                updates["phone"] = norm_p["phone"]
                updates["phone_formatted"] = norm_p["formatted"]
                updates["is_mobile"] = 1 if norm_p["is_mobile"] else 0
                updates["operator"] = norm_p["operator"]

        if "email" in payload and payload["email"] is not None:
            raw_e = str(payload["email"]).strip()
            if not raw_e:
                updates["email"] = ""
                updates["email_mx_status"] = "unknown"
            else:
                clean_e = normalize_email(raw_e)
                if not clean_e:
                    raise ValueError("Invalid email address")
                updates["email"] = clean_e

        if "telegram" in payload and payload["telegram"] is not None:
            raw_tg = str(payload["telegram"]).strip()
            updates["telegram"] = normalize_telegram(raw_tg) if raw_tg else ""

        if "whatsapp" in payload and payload["whatsapp"] is not None:
            updates["whatsapp"] = clean_text(payload["whatsapp"], 60)

        website_key = "website" if "website" in payload else ("site_url" if "site_url" in payload else None)
        if website_key is not None and payload[website_key] is not None:
            raw_web = str(payload[website_key]).strip()
            if not raw_web:
                updates["website"] = ""
                updates["site_status"] = "no_site"
            else:
                s_status, norm_web = classify_website(raw_web)
                updates["website"] = norm_web
                updates["site_status"] = s_status

        if "site_status" in payload and payload["site_status"] is not None:
            updates["site_status"] = clean_text(payload["site_status"], 32).lower()

        if "rating" in payload:
            if payload["rating"] is None or str(payload["rating"]).strip() == "":
                updates["rating"] = None
            else:
                try:
                    updates["rating"] = round(float(payload["rating"]), 2)
                except (TypeError, ValueError) as exc:
                    raise ValueError("Invalid rating") from exc

        if "reviews_count" in payload and payload["reviews_count"] is not None:
            try:
                updates["reviews_count"] = max(0, int(payload["reviews_count"]))
            except (TypeError, ValueError) as exc:
                raise ValueError("Invalid reviews_count") from exc

        if audit_result is not None:
            updates["site_audit_json"] = json.dumps(audit_result, ensure_ascii=False)
            if audit_result.get("site_status"):
                updates["site_status"] = str(audit_result["site_status"])
            if audit_result.get("extracted_email") and not updates.get("email") and not current["email"]:
                updates["email"] = audit_result["extracted_email"]
            if audit_result.get("extracted_telegram") and not updates.get("telegram") and not current["telegram"]:
                updates["telegram"] = audit_result["extracted_telegram"]
            if audit_result.get("extracted_whatsapp") and not updates.get("whatsapp") and not current["whatsapp"]:
                updates["whatsapp"] = audit_result["extracted_whatsapp"]
            if current["status"] == "new" and "status" not in updates:
                updates["status"] = "audited"

        if payload.get("recompute_signals") or audit_result is not None:
            merged = {**current, **updates}
            scored = score_prospect(
                merged,
                audit_result=audit_result,
                brand_name=self.get_internal_settings()["brand_name"],
            )
            updates["site_status"] = scored["site_status"]
            updates["pain_score"] = scored["pain_score"]
            updates["pain_signals_json"] = json.dumps(scored["pain_signals"], ensure_ascii=False)
            if "offer_track" not in payload:
                updates["offer_track"] = scored["offer_track"]
            if "detected_problem" not in payload:
                updates["detected_problem"] = scored["detected_problem"]
            if "pitch_script" not in payload:
                updates["pitch_script"] = scored["pitch_script"]

        if not updates:
            return current

        updates["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates.keys())
        vals = list(updates.values()) + [int(pid)]

        with self._conn() as conn:
            conn.execute(f"UPDATE prospects SET {cols} WHERE id = ?", tuple(vals))
            row = conn.execute("SELECT * FROM prospects WHERE id = ?", (int(pid),)).fetchone()
            return self.serialize_prospect(row) if row else None

    def delete_prospect(self, pid: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM prospects WHERE id = ?", (int(pid),))
            return cur.rowcount > 0

    # ---------------- Outreach Logs ----------------

    def add_outreach_log(
        self,
        *,
        prospect_id: int,
        channel: str,
        status: str,
        recipient: str = "",
        template_id: int | None = None,
        subject: str = "",
        body: str = "",
        provider: str = "",
        provider_message_id: str = "",
        error: str = "",
        mark_contacted: bool = False,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        recipient_clean = clean_text(recipient, 200)
        recipient_domain = (
            recipient_clean.lower().split("@", 1)[1]
            if "@" in recipient_clean
            else ""
        )
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO outreach_logs (
                    prospect_id, channel, direction, status, recipient, recipient_domain,
                    template_id, subject, body, provider, provider_message_id, error, created_at
                ) VALUES (?, ?, 'outbound', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(prospect_id),
                    channel,
                    status,
                    recipient_clean,
                    recipient_domain,
                    template_id,
                    clean_text(subject, 300),
                    str(body or "")[:8000],
                    clean_text(provider, 64),
                    clean_text(provider_message_id, 180),
                    clean_text(error, 500),
                    now,
                ),
            )
            log_id = int(cur.lastrowid)
            if mark_contacted:
                conn.execute(
                    """
                    UPDATE prospects
                    SET status = CASE WHEN status IN ('new', 'audited', 'queued') THEN 'contacted' ELSE status END,
                        last_contacted_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, int(prospect_id)),
                )
            row = conn.execute("SELECT * FROM outreach_logs WHERE id = ?", (log_id,)).fetchone()
            return self.serialize_outreach_log(row)

    def list_outreach_logs(self, prospect_id: int, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM outreach_logs WHERE prospect_id = ? ORDER BY id DESC LIMIT ?",
                (int(prospect_id), safe_limit),
            ).fetchall()
            return [self.serialize_outreach_log(r) for r in rows]

    def get_email_send_stats_today(self) -> dict[str, Any]:
        today = utc_today_prefix()
        with self._conn() as conn:
            sent_today = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS c FROM outreach_logs
                    WHERE channel = 'email' AND status = 'sent' AND created_at LIKE ?
                    """,
                    (f"{today}%",),
                ).fetchone()["c"]
            )
            dom_rows = conn.execute(
                """
                SELECT DISTINCT recipient_domain FROM outreach_logs
                WHERE channel = 'email' AND status = 'sent'
                  AND recipient_domain != '' AND created_at LIKE ?
                """,
                (f"{today}%",),
            ).fetchall()
            sent_domains = {str(r["recipient_domain"]).lower() for r in dom_rows}
            email_rows = conn.execute(
                """
                SELECT DISTINCT lower(recipient) AS r FROM outreach_logs
                WHERE channel = 'email' AND status = 'sent' AND recipient != ''
                """
            ).fetchall()
            sent_emails = {str(r["r"]) for r in email_rows}
            return {
                "sent_today": sent_today,
                "sent_domains_today": sent_domains,
                "already_sent_emails": sent_emails,
            }

    # ---------------- Templates ----------------

    def list_templates(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM templates ORDER BY is_default DESC, id ASC"
            ).fetchall()
            return [self.serialize_template(r) for r in rows]

    def get_template(self, tid: int) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM templates WHERE id = ?", (int(tid),)).fetchone()
            return self.serialize_template(row) if row else None

    def create_template(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = clean_text(payload.get("name"), 140)
        body = str(payload.get("body") or "").strip()
        if not name:
            raise ValueError("Template name is required")
        if not body:
            raise ValueError("Template body is required")
        channel = clean_text(payload.get("channel") or "whatsapp", 32).lower()
        if channel not in OUTREACH_CHANNELS:
            raise ValueError(f"Unsupported channel: {channel}")
        market = clean_text(payload.get("market") or "ALL", 16).upper()
        if market not in ("UA", "EN", "ID", "OTHER", "ALL"):
            market = "ALL"
        offer_track = clean_text(payload.get("offer_track") or "ALL", 40).lower()
        if offer_track not in (*OFFER_TRACKS, "all"):
            offer_track = "ALL"
        elif offer_track == "all":
            offer_track = "ALL"
        subject = clean_text(payload.get("subject"), 250)
        now = utc_now_iso()
        base_slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:48] or "tpl"
        explicit_slug = clean_text(payload.get("slug"), 64)
        slug = explicit_slug or f"{base_slug}_{int(datetime.now(timezone.utc).timestamp() * 1000) % 100000}_{os.urandom(2).hex()}"

        with self._conn() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO templates (
                        slug, name, channel, market, offer_track, subject, body, is_default, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        name,
                        channel,
                        market,
                        offer_track,
                        subject,
                        body[:6000],
                        1 if payload.get("is_default") else 0,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Template slug '{slug}' already exists") from exc
            tid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM templates WHERE id = ?", (tid,)).fetchone()
            return self.serialize_template(row)

    def update_template(self, tid: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_template(tid)
        if not existing:
            return None
        updates: dict[str, Any] = {}
        if "name" in payload:
            name = clean_text(payload["name"], 140)
            if not name:
                raise ValueError("Template name cannot be empty")
            updates["name"] = name
        if "channel" in payload:
            ch = clean_text(payload["channel"], 32).lower()
            if ch not in OUTREACH_CHANNELS:
                raise ValueError(f"Unsupported channel: {ch}")
            updates["channel"] = ch
        if "market" in payload:
            mkt = clean_text(payload["market"], 16).upper() or "ALL"
            updates["market"] = mkt if mkt in ("UA", "EN", "ID", "OTHER", "ALL") else "ALL"
        if "offer_track" in payload:
            ot = clean_text(payload["offer_track"], 40).lower()
            updates["offer_track"] = ot if ot in OFFER_TRACKS else "ALL"
        if "subject" in payload:
            updates["subject"] = clean_text(payload["subject"], 250)
        if "body" in payload:
            body = str(payload["body"] or "").strip()
            if not body:
                raise ValueError("Template body cannot be empty")
            updates["body"] = body[:6000]
        if "is_default" in payload:
            updates["is_default"] = 1 if payload["is_default"] else 0

        if not updates:
            return existing
        updates["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates.keys())
        vals = list(updates.values()) + [int(tid)]
        with self._conn() as conn:
            conn.execute(f"UPDATE templates SET {cols} WHERE id = ?", tuple(vals))
            row = conn.execute("SELECT * FROM templates WHERE id = ?", (int(tid),)).fetchone()
            return self.serialize_template(row) if row else None

    def delete_template(self, tid: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM templates WHERE id = ?", (int(tid),))
            return cur.rowcount > 0

    # ---------------- Scrape / Batch Jobs ----------------

    def create_job(
        self, *, job_type: str, source: str, params: dict[str, Any], total_expected: int = 0
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO scrape_jobs (
                    job_type, source, status, params_json, total_expected,
                    progress_message, logs_json, result_json, created_at
                ) VALUES (?, ?, 'queued', ?, ?, 'Queued', '[]', '{}', ?)
                """,
                (
                    job_type,
                    source,
                    json.dumps(params, ensure_ascii=False),
                    max(0, int(total_expected)),
                    now,
                ),
            )
            jid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM scrape_jobs WHERE id = ?", (jid,)).fetchone()
            return self.serialize_job(row)

    def get_job(self, jid: int) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM scrape_jobs WHERE id = ?", (int(jid),)).fetchone()
            return self.serialize_job(row) if row else None

    def list_jobs(self, limit: int = 50, status: str = "") -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._conn() as conn:
            if status and status.strip().lower() not in ("", "all"):
                rows = conn.execute(
                    "SELECT * FROM scrape_jobs WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status.strip().lower(), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM scrape_jobs ORDER BY id DESC LIMIT ?", (safe_limit,)
                ).fetchall()
            return [self.serialize_job(r) for r in rows]

    def update_job(
        self,
        jid: int,
        *,
        status: str | None = None,
        scanned: int | None = None,
        created: int | None = None,
        duplicates: int | None = None,
        dnc_skipped: int | None = None,
        errors: int | None = None,
        total_expected: int | None = None,
        progress_message: str | None = None,
        append_log: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        started: bool = False,
        finished: bool = False,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM scrape_jobs WHERE id = ?", (int(jid),)).fetchone()
            if not row:
                return None

            updates: dict[str, Any] = {}
            if status is not None:
                updates["status"] = status
            if scanned is not None:
                updates["scanned"] = int(scanned)
            if created is not None:
                updates["created"] = int(created)
            if duplicates is not None:
                updates["duplicates"] = int(duplicates)
            if dnc_skipped is not None:
                updates["dnc_skipped"] = int(dnc_skipped)
            if errors is not None:
                updates["errors"] = int(errors)
            if total_expected is not None:
                updates["total_expected"] = int(total_expected)
            if progress_message is not None:
                updates["progress_message"] = clean_text(progress_message, 300)
            if append_log is not None:
                logs = _safe_json_loads(row["logs_json"], [])
                logs.append(f"[{now[11:19]}] {str(append_log)[:400]}")
                if len(logs) > 200:
                    logs = logs[-200:]
                updates["logs_json"] = json.dumps(logs, ensure_ascii=False)
            if result is not None:
                updates["result_json"] = json.dumps(result, ensure_ascii=False)
            if error is not None:
                updates["error"] = str(error)[:1000]
            if started:
                updates["started_at"] = now
            if finished:
                updates["finished_at"] = now

            if updates:
                cols = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(
                    f"UPDATE scrape_jobs SET {cols} WHERE id = ?",
                    (*updates.values(), int(jid)),
                )
            fresh = conn.execute("SELECT * FROM scrape_jobs WHERE id = ?", (int(jid),)).fetchone()
            return self.serialize_job(fresh) if fresh else None

    # ---------------- Summary / KPIs ----------------

    def summary(self) -> dict[str, Any]:
        today = utc_today_prefix()
        with self._conn() as conn:
            total = int(conn.execute("SELECT COUNT(*) AS c FROM prospects").fetchone()["c"])
            high_pain = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE pain_score >= 60 AND status != 'dnc'"
                ).fetchone()["c"]
            )
            no_site_or_broken = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE site_status IN ('no_site', 'broken', 'social_only') AND status != 'dnc'"
                ).fetchone()["c"]
            )
            valid_email = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE email != '' AND email_mx_status != 'invalid' AND status != 'dnc'"
                ).fetchone()["c"]
            )
            contacted_today = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS c FROM outreach_logs
                    WHERE status IN ('sent', 'opened', 'logged') AND created_at LIKE ?
                    """,
                    (f"{today}%",),
                ).fetchone()["c"]
            )
            replied = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE status = 'replied'"
                ).fetchone()["c"]
            )
            qualified = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE status IN ('qualified', 'won')"
                ).fetchone()["c"]
            )
            dnc_prospects = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM prospects WHERE status = 'dnc'"
                ).fetchone()["c"]
            )
            dnc_entries = int(conn.execute("SELECT COUNT(*) AS c FROM dnc_list").fetchone()["c"])

            by_source = {
                str(r["source"]): int(r["c"])
                for r in conn.execute(
                    "SELECT source, COUNT(*) AS c FROM prospects GROUP BY source ORDER BY c DESC"
                ).fetchall()
            }
            by_status = {
                str(r["status"]): int(r["c"])
                for r in conn.execute(
                    "SELECT status, COUNT(*) AS c FROM prospects GROUP BY status ORDER BY c DESC"
                ).fetchall()
            }
            by_market = {
                str(r["market"]): int(r["c"])
                for r in conn.execute(
                    "SELECT market, COUNT(*) AS c FROM prospects GROUP BY market ORDER BY c DESC"
                ).fetchall()
            }
            by_track = {
                str(r["offer_track"]): int(r["c"])
                for r in conn.execute(
                    "SELECT offer_track, COUNT(*) AS c FROM prospects GROUP BY offer_track ORDER BY c DESC"
                ).fetchall()
            }

            active_rows = conn.execute(
                "SELECT * FROM scrape_jobs WHERE status IN ('queued', 'running') ORDER BY id DESC LIMIT 10"
            ).fetchall()
            recent_rows = conn.execute(
                "SELECT * FROM scrape_jobs ORDER BY id DESC LIMIT 10"
            ).fetchall()

        return {
            "counts": {
                "total": total,
                "high_pain": high_pain,
                "no_site_or_broken": no_site_or_broken,
                "valid_email": valid_email,
                "contacted_today": contacted_today,
                "replied": replied,
                "qualified": qualified,
                "dnc": max(dnc_prospects, dnc_entries),
            },
            "by_source": by_source,
            "by_status": by_status,
            "by_market": by_market,
            "by_track": by_track,
            "active_jobs": [self.serialize_job(r) for r in active_rows],
            "recent_jobs": [self.serialize_job(r) for r in recent_rows],
        }
