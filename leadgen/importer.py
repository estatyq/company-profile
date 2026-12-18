"""Universal CSV/JSON/TXT importer, strictly allowlisted workspace importer, and safe CSV/TXT exporter."""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .db import LeadgenDB
from .normalize import (
    clean_text,
    csv_safe_cell,
    infer_market,
    is_rf_origin,
    normalize_email,
    normalize_telegram,
)
from .signals import audit_website

WORKSPACE_PRESET_CANDIDATES: dict[str, tuple[tuple[str, ...], str, dict[str, Any]]] = {
    "crm_mailing": (
        ("crm-mailing/contacts_cleaned.csv", "crm-mailing/fresh_realtors.json"),
        "rieltor_ua",
        {"market": "UA", "niche": "Рієлтори та АН"},
    ),
    "xcombine_en": (
        ("xcombine-leads/leads_xcombine_EN.csv",),
        "hotfrog",
        {"market": "EN"},
    ),
    "xcombine_id": (
        ("xcombine-leads/leads_xcombine_ID.csv",),
        "hotfrog",
        {"market": "ID"},
    ),
    "xcombine_ua": (
        ("xcombine-leads/leads_xcombine_UA.csv",),
        "ua_region_kved",
        {"market": "UA"},
    ),
    "ai_caller_db": (
        ("ai_caller/caller.db",),
        "ai_caller",
        {"market": "UA"},
    ),
}

_EMAIL_SCAN_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_SCAN_RE = re.compile(r"\+?\d[\d\s().\-]{7,18}\d")


def _extract_reviews_text(raw_reviews: Any) -> str:
    if not raw_reviews:
        return ""
    if isinstance(raw_reviews, str):
        txt = raw_reviews.strip()
        if txt.startswith("["):
            try:
                parsed = json.loads(txt)
                return _extract_reviews_text(parsed)
            except ValueError:
                pass
        return clean_text(txt, 2000)
    if isinstance(raw_reviews, list):
        parts: list[str] = []
        for item in raw_reviews[:10]:
            if isinstance(item, str):
                parts.append(clean_text(item, 300))
            elif isinstance(item, dict):
                val = (
                    item.get("text")
                    or item.get("description")
                    or item.get("snippet")
                    or item.get("comment")
                    or ""
                )
                if isinstance(val, dict):
                    val = val.get("text", "")
                c = clean_text(val, 300)
                if c:
                    parts.append(c)
        return " | ".join(p for p in parts if p)
    return ""


def _map_record(
    raw: dict[str, Any],
    *,
    source_hint: str = "import",
    default_market: str = "",
    default_niche: str = "",
) -> dict[str, Any] | None:
    """Map heterogeneous CSV/JSON record (crm-mailing, xcombine-leads, gosom, Apify, generic) into canonical dict."""
    if not isinstance(raw, dict):
        return None
    low = {str(k).strip().lower(): v for k, v in raw.items() if k is not None}

    def pick(*keys: str) -> Any:
        for k in keys:
            val = low.get(k)
            if val is not None and str(val).strip() != "":
                return val
        return ""

    country = clean_text(pick("country", "countrycode", "country_code"), 64)
    market_raw = clean_text(pick("market"), 16).upper() or default_market.upper()

    phone_raw = str(
        pick(
            "phone_normalized",
            "phoneunformatted",
            "phone_formatted",
            "internationalphonenumber",
            "nationalphonenumber",
            "phone",
            "telephone",
            "tel",
            "mobile",
        )
        or ""
    ).strip()

    if is_rf_origin(phone=phone_raw, country=country, market=market_raw):
        return None

    # Email can be a list in gosom/Apify JSON
    raw_email_val = pick("email", "emails", "mail", "contact_email")
    email = ""
    if isinstance(raw_email_val, list):
        for cand in raw_email_val:
            e = normalize_email(str(cand))
            if e:
                email = e
                break
    elif isinstance(raw_email_val, str):
        for piece in re.split(r"[,;\s]+", raw_email_val):
            e = normalize_email(piece)
            if e:
                email = e
                break

    telegram = normalize_telegram(str(pick("telegram", "tg", "telegram_handle") or ""))
    website = str(pick("website", "site_url", "siteurl", "web_site", "url", "domain") or "").strip()
    # Avoid treating google maps URL as website
    if "google.com/maps" in website.lower() or "goo.gl/maps" in website.lower():
        maps_url = website
        website = ""
    else:
        maps_url = str(pick("maps_url", "googlemapsuri", "link", "google_maps_url") or "").strip()

    company = clean_text(
        pick("company_name", "company", "title", "business_name", "name"), 180
    )
    contact_name = clean_text(pick("contact_name", "person", "owner"), 140)
    if not contact_name and low.get("name") and low.get("company_name"):
        contact_name = clean_text(low.get("name"), 140)
    if not company:
        company = contact_name or email or phone_raw or telegram
    if not company:
        return None

    city = clean_text(pick("city", "town", "municipality", "region"), 80)
    address = clean_text(pick("address", "full_address", "street", "formattedaddress"), 260)
    niche = clean_text(
        pick("niche", "category", "categoryname", "primary_category", "categories", "industry"),
        120,
    ) or clean_text(default_niche, 120)

    source_raw = clean_text(pick("source"), 64).lower()
    if source_raw in ("rieltor.ua", "rieltor_ua"):
        source = "rieltor_ua"
    elif source_raw in ("asnu.net", "asnu_net"):
        source = "asnu_net"
    elif "ua-region" in source_raw or "kved" in source_raw:
        source = "ua_region_kved"
    elif "hotfrog" in source_raw:
        source = "hotfrog"
    elif "google" in source_raw or low.get("cid") or low.get("placeid") or low.get("place_id"):
        source = "google_maps"
    elif source_raw:
        source = source_raw
    else:
        source = (source_hint or "import").strip().lower() or "import"

    # Extract extra phones if present
    extra_raw = pick("extra_phones", "extraphones")
    extra_phones: list[str] = []
    if isinstance(extra_raw, list):
        for ep in extra_raw:
            if isinstance(ep, dict):
                extra_phones.append(str(ep.get("formatted") or ep.get("phone") or ""))
            elif ep:
                extra_phones.append(str(ep))
    elif isinstance(extra_raw, str) and extra_raw.strip():
        extra_phones = [p.strip() for p in re.split(r"[;,]+", extra_raw) if p.strip()]

    rating = pick("rating", "review_rating", "totalscore", "stars")
    reviews_count = pick("reviews_count", "review_count", "reviewscount", "user_ratings_total", "userratingcount")
    reviews_sample = _extract_reviews_text(pick("reviews_sample", "user_reviews", "reviews", "reviews_text"))
    place_id = clean_text(pick("place_id", "placeid", "cid", "data_id"), 140)
    site_status = clean_text(pick("site_status", "sitestatus"), 32).lower()
    notes = clean_text(pick("notes", "note", "description", "about"), 1000)
    operator = clean_text(pick("operator"), 40)

    is_mobile_raw = pick("is_mobile", "ismobile")
    is_mobile: bool | None = None
    if isinstance(is_mobile_raw, bool):
        is_mobile = is_mobile_raw
    elif str(is_mobile_raw).strip().lower() in ("yes", "true", "1", "да"):
        is_mobile = True
    elif str(is_mobile_raw).strip().lower() in ("no", "false", "0", "нет"):
        is_mobile = False

    market = infer_market(
        market=market_raw, country=country, phone=phone_raw, city=city or address
    )

    return {
        "company_name": company,
        "contact_name": contact_name,
        "source": source,
        "market": market,
        "country": country,
        "city": city,
        "address": address,
        "niche": niche,
        "phone": phone_raw,
        "phone_formatted": clean_text(pick("phone_formatted", "formatted"), 40),
        "extra_phones": extra_phones,
        "is_mobile": is_mobile,
        "operator": operator,
        "email": email,
        "telegram": telegram,
        "website": website,
        "site_status": site_status,
        "rating": rating,
        "reviews_count": reviews_count,
        "reviews_sample": reviews_sample,
        "place_id": place_id,
        "maps_url": maps_url,
        "notes": notes,
        "offer_track": clean_text(pick("offer_track"), 40).lower(),
        "detected_problem": clean_text(pick("detected_problem"), 1000),
        "pitch_script": clean_text(pick("pitch_script", "call_script"), 2000),
    }


def parse_raw_lines(
    text: str,
    *,
    source_hint: str = "import",
    default_market: str = "UA",
    default_niche: str = "",
) -> list[dict[str, Any]]:
    """Parse unstructured text lines (phones, emails, @telegram handles, or delimited lines)."""
    records: list[dict[str, Any]] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        # Delimited line: Company | Phone | City | Website | Email
        if "|" in line or "\t" in line:
            sep = "|" if "|" in line else "\t"
            parts = [p.strip() for p in line.split(sep)]
            company = parts[0] if len(parts) > 0 else ""
            phone = parts[1] if len(parts) > 1 else ""
            city = parts[2] if len(parts) > 2 else ""
            website = parts[3] if len(parts) > 3 else ""
            email = parts[4] if len(parts) > 4 else ""
            records.append(
                {
                    "company_name": company or phone or email,
                    "phone": phone,
                    "city": city,
                    "website": website,
                    "email": email,
                    "source": source_hint or "import",
                    "market": default_market or "UA",
                    "niche": default_niche,
                }
            )
            continue

        email_m = _EMAIL_SCAN_RE.search(line)
        tg = normalize_telegram(line)
        phone_m = _PHONE_SCAN_RE.search(line)

        email = normalize_email(email_m.group(0)) if email_m else ""
        phone = phone_m.group(0).strip() if phone_m else ""
        if email or tg or phone:
            label = line
            if email and label.lower() == email:
                label = email.split("@", 1)[0]
            elif tg and label == tg:
                label = tg
            elif phone and len(line) <= len(phone) + 4:
                label = f"Контакт {phone}"
            records.append(
                {
                    "company_name": clean_text(label, 140),
                    "phone": phone,
                    "email": email,
                    "telegram": tg,
                    "source": source_hint or "import",
                    "market": default_market or infer_market(phone=phone),
                    "niche": default_niche,
                }
            )
    return records


def parse_import_payload(
    raw_text: str,
    *,
    fmt: str = "auto",
    filename: str = "",
    source_hint: str = "import",
    default_market: str = "",
    default_niche: str = "",
) -> list[dict[str, Any]]:
    """Auto-detect and parse CSV, JSON, or raw TXT lines into normalized record dicts."""
    text = (raw_text or "").lstrip("\ufeff").strip()
    if not text:
        return []

    hint = (fmt or "auto").strip().lower()
    ext = Path(filename).suffix.lower() if filename else ""
    if hint == "auto":
        if ext == ".json" or text.startswith(("[", "{")):
            hint = "json"
        elif ext == ".csv":
            hint = "csv"
        elif ext == ".txt":
            hint = "lines"
        else:
            first_line = text.splitlines()[0] if text.splitlines() else ""
            if "," in first_line and any(
                kw in first_line.lower()
                for kw in ("phone", "email", "company", "name", "title", "city", "website", "market")
            ):
                hint = "csv"
            elif ";" in first_line and any(
                kw in first_line.lower()
                for kw in ("phone", "email", "company", "name", "title", "city")
            ):
                hint = "csv"
            else:
                hint = "lines"

    mapped: list[dict[str, Any]] = []
    if hint == "json":
        parsed = json.loads(text)
        rows: list[Any]
        if isinstance(parsed, list):
            rows = parsed
        elif isinstance(parsed, dict):
            rows = (
                parsed.get("places")
                or parsed.get("items")
                or parsed.get("results")
                or parsed.get("leads")
                or parsed.get("data")
                or [parsed]
            )
        else:
            rows = []
        for row in rows:
            rec = _map_record(
                row,
                source_hint=source_hint,
                default_market=default_market,
                default_niche=default_niche,
            )
            if rec:
                mapped.append(rec)
        return mapped

    if hint == "csv":
        # Detect comma vs semicolon delimiter gracefully
        first_line = text.splitlines()[0] if text.splitlines() else ""
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        for row in reader:
            rec = _map_record(
                row,
                source_hint=source_hint,
                default_market=default_market,
                default_niche=default_niche,
            )
            if rec:
                mapped.append(rec)
        return mapped

    return parse_raw_lines(
        text,
        source_hint=source_hint,
        default_market=default_market or "UA",
        default_niche=default_niche,
    )


def import_records_into_db(
    db: LeadgenDB,
    records: list[dict[str, Any]],
    *,
    limit: int = 2000,
    audit_sites: bool = False,
) -> dict[str, int]:
    """Insert parsed records into LeadgenDB with dedup, DNC, and optional live website audit."""
    stats = {
        "scanned": 0,
        "created": 0,
        "duplicates": 0,
        "dnc_skipped": 0,
        "rejected": 0,
    }
    brand_name = db.get_internal_settings()["brand_name"]
    cap = max(1, min(int(limit or 2000), 5000))

    for rec in records:
        if stats["created"] >= cap:
            break
        stats["scanned"] += 1
        try:
            audit_res = None
            if audit_sites and rec.get("website"):
                audit_res = audit_website(str(rec["website"]), timeout=5.5)
            _, outcome = db.add_prospect(
                rec, brand_name=brand_name, audit_result=audit_res
            )
            if outcome == "created":
                stats["created"] += 1
            elif outcome == "duplicate":
                stats["duplicates"] += 1
            elif outcome == "dnc":
                stats["dnc_skipped"] += 1
            else:
                stats["rejected"] += 1
        except ValueError:
            stats["rejected"] += 1
    return stats


def import_workspace_preset(
    db: LeadgenDB,
    preset: str,
    workspace_root: Path,
    *,
    limit: int = 1000,
    audit_sites: bool = False,
) -> dict[str, Any]:
    """Import from strictly allowlisted sibling paths inside workspace_root (ROOT.parent)."""
    clean_preset = (preset or "").strip().lower()
    if clean_preset not in WORKSPACE_PRESET_CANDIDATES:
        raise ValueError(
            f"Invalid workspace preset '{preset}'. Allowed: {', '.join(sorted(WORKSPACE_PRESET_CANDIDATES))}"
        )

    rel_candidates, source_hint, defaults = WORKSPACE_PRESET_CANDIDATES[clean_preset]
    root_resolved = workspace_root.resolve()
    chosen_path: Path | None = None
    for rel in rel_candidates:
        candidate = (root_resolved / rel).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError as exc:
            raise ValueError("Path escapes workspace root") from exc
        if candidate.is_file():
            chosen_path = candidate
            break

    if chosen_path is None:
        raise FileNotFoundError(
            f"Workspace file not found for preset '{clean_preset}' (checked {', '.join(rel_candidates)})"
        )

    if clean_preset == "ai_caller_db":
        records = _read_ai_caller_sqlite(chosen_path)
    else:
        raw_text = chosen_path.read_text(encoding="utf-8-sig", errors="replace")
        records = parse_import_payload(
            raw_text,
            fmt="auto",
            filename=chosen_path.name,
            source_hint=source_hint,
            default_market=defaults.get("market", ""),
            default_niche=defaults.get("niche", ""),
        )

    stats = import_records_into_db(db, records, limit=limit, audit_sites=audit_sites)
    return {**stats, "preset": clean_preset, "file": chosen_path.name}


def _read_ai_caller_sqlite(db_path: Path) -> list[dict[str, Any]]:
    """Read leads read-only from ai_caller/caller.db."""
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM leads ORDER BY id DESC").fetchall()
        records: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            if str(d.get("source") or "").lower() == "demo_seed":
                continue
            mapped = _map_record(d, source_hint="ai_caller", default_market="UA")
            if mapped:
                records.append(mapped)
        return records
    finally:
        conn.close()


# ---------------- Export ----------------


def export_prospects(
    prospects: list[dict[str, Any]], fmt: str = "standard"
) -> tuple[bytes, str, str]:
    """Serialize prospects into CSV or TXT bytes. Returns (payload_bytes, mimetype, filename)."""
    clean_fmt = (fmt or "standard").strip().lower()
    if clean_fmt == "phones_txt":
        seen: set[str] = set()
        lines: list[str] = []
        for p in prospects:
            phone = str(p.get("phone") or "").strip()
            if phone and phone not in seen:
                seen.add(phone)
                lines.append(phone)
        data = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
        return data, "text/plain; charset=utf-8", "leadgen_phones.txt"

    buf = io.StringIO()
    writer = csv.writer(buf)

    if clean_fmt == "xcombine_mailer":
        writer.writerow(
            [
                "email",
                "company",
                "market",
                "country",
                "city",
                "niche",
                "site_status",
                "site_url",
                "phone",
                "source",
            ]
        )
        for p in prospects:
            if not p.get("email") or p.get("email_mx_status") == "invalid":
                continue
            writer.writerow(
                [
                    csv_safe_cell(p.get("email")),
                    csv_safe_cell(p.get("company_name")),
                    csv_safe_cell(p.get("market")),
                    csv_safe_cell(p.get("country")),
                    csv_safe_cell(p.get("city")),
                    csv_safe_cell(p.get("niche")),
                    csv_safe_cell(p.get("site_status")),
                    csv_safe_cell(p.get("website")),
                    csv_safe_cell(p.get("phone_formatted") or p.get("phone")),
                    csv_safe_cell(p.get("source")),
                ]
            )
        return (
            buf.getvalue().encode("utf-8-sig"),
            "text/csv; charset=utf-8",
            "leadgen_xcombine_mailer.csv",
        )

    if clean_fmt == "ai_caller":
        writer.writerow(
            [
                "Company_Name",
                "Phone_Normalized",
                "City",
                "Niche",
                "Site_Status",
                "Site_URL",
                "Email",
                "Address",
                "Source",
            ]
        )
        for p in prospects:
            phone = str(p.get("phone") or "")
            if not phone.startswith("+380"):
                continue
            writer.writerow(
                [
                    csv_safe_cell(p.get("company_name")),
                    csv_safe_cell(phone),
                    csv_safe_cell(p.get("city")),
                    csv_safe_cell(p.get("niche")),
                    csv_safe_cell(p.get("site_status")),
                    csv_safe_cell(p.get("website")),
                    csv_safe_cell(p.get("email")),
                    csv_safe_cell(p.get("address")),
                    csv_safe_cell(p.get("source")),
                ]
            )
        return (
            buf.getvalue().encode("utf-8-sig"),
            "text/csv; charset=utf-8",
            "leadgen_ai_caller.csv",
        )

    # Default: standard full export
    writer.writerow(
        [
            "ID",
            "Company_Name",
            "Contact_Name",
            "Source",
            "Market",
            "Country",
            "City",
            "Niche",
            "Pain_Score",
            "Pain_Signals",
            "Offer_Track",
            "Site_Status",
            "Website",
            "Phone",
            "Operator",
            "Email",
            "Email_MX",
            "Telegram",
            "Rating",
            "Reviews",
            "Status",
            "Detected_Problem",
            "Pitch_Script",
            "Notes",
        ]
    )
    for p in prospects:
        writer.writerow(
            [
                p.get("id", ""),
                csv_safe_cell(p.get("company_name")),
                csv_safe_cell(p.get("contact_name")),
                csv_safe_cell(p.get("source")),
                csv_safe_cell(p.get("market")),
                csv_safe_cell(p.get("country")),
                csv_safe_cell(p.get("city")),
                csv_safe_cell(p.get("niche")),
                p.get("pain_score", 0),
                csv_safe_cell(", ".join(p.get("pain_signals") or [])),
                csv_safe_cell(p.get("offer_track")),
                csv_safe_cell(p.get("site_status")),
                csv_safe_cell(p.get("website")),
                csv_safe_cell(p.get("phone")),
                csv_safe_cell(p.get("operator")),
                csv_safe_cell(p.get("email")),
                csv_safe_cell(p.get("email_mx_status")),
                csv_safe_cell(p.get("telegram")),
                p.get("rating") if p.get("rating") is not None else "",
                p.get("reviews_count", 0),
                csv_safe_cell(p.get("status")),
                csv_safe_cell(p.get("detected_problem")),
                csv_safe_cell(p.get("pitch_script")),
                csv_safe_cell(p.get("notes")),
            ]
        )

    return (
        buf.getvalue().encode("utf-8-sig"),
        "text/csv; charset=utf-8",
        "leadgen_prospects.csv",
    )
