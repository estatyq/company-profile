"""Safe Outreach Engine: spintax, anti-spam preflight, DoH MX validation, Resend/SMTP, WA/TG deep-links."""

from __future__ import annotations

import datetime as dt
import html
import json
import random
import re
import smtplib
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any, Callable

from .db import LeadgenDB, utc_today_prefix
from .normalize import is_clean_email_syntax, normalize_telegram

RESEND_API_URL = "https://api.resend.com/emails"
SPINTAX_RE = re.compile(r"\{([^{}]*\|[^{}]*)\}")
PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")
URL_RE = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)

SHORTENER_DOMAINS: tuple[str, ...] = (
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "clck.ru",
    "goo.su",
    "cutt.ly",
    "rb.gy",
    "ow.ly",
)

SPAM_PHRASES: tuple[str, ...] = (
    "free money",
    "100% free",
    "100% guarantee",
    "act now",
    "limited time offer",
    "click here now",
    "buy now",
    "earn extra cash",
    "risk free",
    "no obligation",
    "winner",
    "congratulations you won",
    "casino",
    "crypto giveaway",
    "срочно жми",
    "бесплатные деньги",
    "гарантия 100%",
    "заработок без вложений",
    "только сегодня скидка",
    "вы выиграли",
)

KNOWN_VARIABLES: set[str] = {
    "company",
    "name",
    "contact_name",
    "email",
    "phone",
    "brand_name",
    "brand_url",
    "city",
    "niche",
    "country",
    "market",
    "site_url",
    "website",
    "problem",
    "detected_problem",
    "pain_score",
    "pitch_script",
}

COMMON_VALID_DOMAINS: set[str] = {
    "gmail.com",
    "yahoo.com",
    "yahoo.co.uk",
    "yahoo.co.id",
    "hotmail.com",
    "hotmail.co.uk",
    "outlook.com",
    "live.com",
    "icloud.com",
    "ukr.net",
    "i.ua",
    "meta.ua",
    "btinternet.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "bellsouth.net",
}
PUBLIC_EMAIL_DOMAINS: set[str] = set(COMMON_VALID_DOMAINS)

MIN_DELAY_FLOOR_SEC = 45
HARD_DAILY_LIMIT_RESEND = 50
HARD_DAILY_LIMIT_SMTP = 30
CONSECUTIVE_ERROR_STOP_LIMIT = 3


class _SafeFormatDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def resolve_spintax(text: str, rng: random.Random | None = None) -> str:
    """Expand {option1|option2} spintax placeholders."""
    chooser = rng.choice if rng is not None else random.choice
    out = str(text or "")
    guard = 0
    while SPINTAX_RE.search(out) and guard < 25:
        out = SPINTAX_RE.sub(lambda m: chooser(m.group(1).split("|")), out)
        guard += 1
    return out


def validate_template_syntax(text: str) -> list[str]:
    """Check for unbalanced braces or unknown {placeholders}."""
    errors: list[str] = []
    raw = str(text or "")
    depth = 0
    for ch in raw:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errors.append("Лишняя закрывающая скобка '}' в шаблоне.")
                return errors
    if depth != 0:
        errors.append("Незакрытая фигурная скобка '{' в шаблоне.")
        return errors

    for match in PLACEHOLDER_RE.finditer(raw):
        token = match.group(1).strip()
        if "|" in token:
            options = [opt.strip() for opt in token.split("|")]
            if any(not opt for opt in options):
                errors.append(f"Пустой вариант в спинтаксе: {{{token}}}")
            continue
        if token not in KNOWN_VARIABLES:
            errors.append(f"Неизвестная переменная '{{{token}}}' — проверьте опечатку.")
    return errors


def enforce_safe_pacing(
    provider: str, daily_limit: int, min_delay: int, max_delay: int
) -> tuple[int, int, int, list[str]]:
    """Clamp daily send cap and delays to safe anti-spam bounds."""
    notices: list[str] = []
    prov = (provider or "resend").strip().lower()
    cap = HARD_DAILY_LIMIT_SMTP if prov == "smtp" else HARD_DAILY_LIMIT_RESEND

    safe_limit = max(1, int(daily_limit))
    if safe_limit > cap:
        notices.append(
            f"Дневной лимит снижен с {safe_limit} до безопасного потолка {cap} для {prov.upper()}."
        )
        safe_limit = cap

    safe_min = max(MIN_DELAY_FLOOR_SEC, int(min_delay))
    if int(min_delay) < MIN_DELAY_FLOOR_SEC:
        notices.append(
            f"Минимальная пауза поднята с {min_delay}с до безопасных {MIN_DELAY_FLOOR_SEC}с."
        )

    safe_max = max(safe_min, int(max_delay), 90)
    return safe_limit, safe_min, safe_max, notices


def check_message_safety(
    subject_tpl: str,
    body_tpl: str,
    rendered_subject: str,
    rendered_body: str,
    *,
    channel: str = "email",
) -> dict[str, Any]:
    """Evaluate template syntax + rendered message for spam risks and typos."""
    errors: list[str] = []
    warnings: list[str] = []
    score = 0
    ch = (channel or "email").strip().lower()

    if ch == "email":
        for err in validate_template_syntax(subject_tpl):
            errors.append(f"Теме: {err}")
    for err in validate_template_syntax(body_tpl):
        errors.append(f"Тексте: {err}")

    if ch == "email":
        if not rendered_subject.strip():
            errors.append("Тема письма пустая.")
        elif len(rendered_subject.strip()) < 5:
            errors.append("Тема письма слишком короткая (меньше 5 символов).")

    body_clean = (rendered_body or "").strip()
    if len(body_clean) < 15:
        errors.append("Текст сообщения слишком короткий (меньше 15 символов).")
    elif len(body_clean) > 3500:
        warnings.append("Сообщение слишком длинное (>3500 символов) — для первого касания лучше короче.")
        score += 15

    if "{" in rendered_subject or "}" in rendered_subject or "{" in body_clean or "}" in body_clean:
        errors.append("В итоговом сообщении остались нераскрытые скобки '{' или '}'.")

    subj_letters = [c for c in rendered_subject if c.isalpha()]
    if ch == "email" and len(subj_letters) >= 6:
        if sum(1 for c in subj_letters if c.isupper()) / len(subj_letters) > 0.5:
            score += 30
            warnings.append("Слишком много ЗАГЛАВНЫХ БУКВ в теме письма (высокий риск спама).")

    body_letters = [c for c in body_clean if c.isalpha()]
    if len(body_letters) >= 20:
        if sum(1 for c in body_letters if c.isupper()) / len(body_letters) > 0.35:
            score += 30
            warnings.append("Слишком много ЗАГЛАВНЫХ БУКВ в тексте сообщения.")

    if re.search(r"[!?]{3,}", rendered_subject + " " + body_clean):
        score += 20
        warnings.append("Уберите лишние восклицательные/вопросительные знаки подряд (!!! / ???).")

    urls = URL_RE.findall(body_clean)
    if len(urls) > 2:
        score += 25
        warnings.append(f"В сообщении {len(urls)} ссылок — для первого касания оставьте 1–2.")
    for u in urls:
        lower_u = u.lower()
        if any(short in lower_u for short in SHORTENER_DOMAINS):
            score += 40
            errors.append(f"Запрещённый сокращатель ссылок ({u}) — почтовики и фильтры блокируют такие ссылки.")

    combined_lower = (rendered_subject + "\n" + body_clean).lower()
    matched_phrases = [p for p in SPAM_PHRASES if p in combined_lower]
    if matched_phrases:
        score += 25 * len(matched_phrases)
        warnings.append("Найдены стоп-слова спам-фильтров: " + ", ".join(matched_phrases[:5]))

    for placeholder_word in ("yourdomain.com", "your_api_key", "TestCompany"):
        if placeholder_word.lower() in combined_lower:
            errors.append(f"В тексте осталась тестовая заглушка '{placeholder_word}'.")

    if any(ord(ch_c) < 32 and ch_c not in ("\n", "\r", "\t") for ch_c in body_clean):
        errors.append("В тексте обнаружены скрытые управляющие символы.")

    if score >= 60 and not errors:
        errors.append(
            f"Слишком высокий спам-рейтинг сообщения ({score}/100). Исправьте замечания перед отправкой."
        )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "spam_score": min(100, score),
    }


# ---------------- DNS-over-HTTPS MX Validation ----------------


def query_doh_records(name: str, rtype: str = "MX", timeout: float = 8.0) -> tuple[int, list[str]]:
    """Query Cloudflare DNS-over-HTTPS JSON API and return (rcode, record_values)."""
    url = (
        "https://cloudflare-dns.com/dns-query"
        f"?name={urllib.parse.quote(name)}&type={urllib.parse.quote(rtype)}"
    )
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/dns-json",
            "User-Agent": "xcombine-leadgen/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    status = int(data.get("Status") if data.get("Status") is not None else -1)
    type_map = {"TXT": 16, "MX": 15, "CNAME": 5, "A": 1}
    want_type = type_map.get(rtype.upper())
    answers = data.get("Answer") or []
    values = [
        str(a.get("data") or "").strip()
        for a in answers
        if want_type is None or a.get("type") == want_type
    ]
    return status, [v for v in values if v]


def check_domain_mx(domain: str, *, allow_nslookup_fallback: bool = True) -> tuple[str, bool, str]:
    """Validate domain MX records via Cloudflare DoH (with optional nslookup fallback)."""
    dom = (domain or "").strip().lower()
    if not dom or "." not in dom:
        return dom, False, "invalid_domain"
    if dom in COMMON_VALID_DOMAINS:
        return dom, True, "known_provider"

    try:
        status, mx_answers = query_doh_records(dom, "MX", timeout=8.0)
        if status == 0 and mx_answers:
            return dom, True, "doh_mx"
        if status == 3:
            return dom, False, "nxdomain"
        return dom, False, f"no_mx_status_{status}"
    except Exception:  # noqa: BLE001
        pass

    if not allow_nslookup_fallback:
        return dom, False, "doh_unavailable"

    try:
        proc = subprocess.run(
            ["nslookup", "-type=mx", dom, "1.1.1.1"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        out = (proc.stdout or "").lower()
        if "mail exchanger" in out or "mx preference" in out:
            return dom, True, "nslookup_mx"
        return dom, False, "nslookup_no_mx"
    except Exception as exc:  # noqa: BLE001
        return dom, False, f"lookup_error:{exc}"


def validate_email_mx(email: str) -> dict[str, Any]:
    """Run syntax + MX lookup for a single email address."""
    norm = (email or "").strip().lower()
    ok_syn, syn_reason = is_clean_email_syntax(norm)
    if not ok_syn:
        return {"email": norm, "valid": False, "status": "invalid", "detail": syn_reason}
    domain = norm.split("@", 1)[1]
    _, has_mx, detail = check_domain_mx(domain)
    return {
        "email": norm,
        "valid": has_mx,
        "status": "valid" if has_mx else "invalid",
        "detail": detail,
    }


# ---------------- Rendering & Deep-Links ----------------


def render_html_from_text(text_body: str) -> str:
    paragraphs = [p.strip() for p in text_body.split("\n\n") if p.strip()]
    html_paragraphs = [
        f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>"
        for p in paragraphs
    ]
    return (
        '<div style="font-family: Arial, sans-serif; font-size: 14px; '
        'line-height: 1.5; color: #111111;">'
        + "".join(html_paragraphs)
        + "</div>"
    )


def build_template_variables(
    prospect: dict[str, Any], settings: dict[str, Any]
) -> dict[str, str]:
    company = str(prospect.get("company_name") or "your team").strip()
    contact_name = str(prospect.get("contact_name") or company).strip()
    problem = str(prospect.get("detected_problem") or "").strip()
    website = str(prospect.get("website") or prospect.get("site_url") or "").strip()
    return {
        "company": company,
        "name": contact_name,
        "contact_name": contact_name,
        "email": str(prospect.get("email") or ""),
        "phone": str(prospect.get("phone_formatted") or prospect.get("phone") or ""),
        "city": str(prospect.get("city") or ""),
        "niche": str(prospect.get("niche") or ""),
        "country": str(prospect.get("country") or ""),
        "market": str(prospect.get("market") or "UA"),
        "site_url": website,
        "website": website,
        "problem": problem,
        "detected_problem": problem,
        "pain_score": str(prospect.get("pain_score") or 0),
        "pitch_script": str(prospect.get("pitch_script") or ""),
        "brand_name": str(settings.get("brand_name") or "xCombine"),
        "brand_url": str(settings.get("brand_url") or "https://xcombine.xyz"),
    }


def render_message(
    subject_tpl: str,
    body_tpl: str,
    variables: dict[str, str],
    rng: random.Random | None = None,
) -> tuple[str, str, str]:
    """Render spintax + template variables into (subject, text_body, html_body)."""
    mapping = _SafeFormatDict(variables)
    subject = resolve_spintax(subject_tpl, rng=rng).format_map(mapping).strip()
    text_body = resolve_spintax(body_tpl, rng=rng).format_map(mapping).strip()
    return subject, text_body, render_html_from_text(text_body)


def build_whatsapp_url(phone_or_wa: str, text: str = "") -> str:
    """Build https://wa.me/{digits}?text=... deep link."""
    digits = re.sub(r"\D+", "", phone_or_wa or "")
    if len(digits) < 8:
        return ""
    if text:
        return f"https://wa.me/{digits}?text={urllib.parse.quote(text)}"
    return f"https://wa.me/{digits}"


def build_telegram_url(telegram: str = "", phone: str = "", text: str = "") -> str:
    """Build https://t.me/{username}?text=... or https://t.me/+{digits}?text=... deep link."""
    handle = normalize_telegram(telegram)
    if handle:
        base = f"https://t.me/{handle.lstrip('@')}"
    else:
        digits = re.sub(r"\D+", "", phone or "")
        if len(digits) < 8:
            return ""
        base = f"https://t.me/+{digits}"
    if text:
        return f"{base}?text={urllib.parse.quote(text)}"
    return base


# ---------------- Email Transport (Resend & SMTP) ----------------


def send_via_resend(
    *,
    api_key: str,
    from_name: str,
    from_email: str,
    to_email: str,
    reply_to: str,
    subject: str,
    text_body: str,
    html_body: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    sender = f"{from_name} <{from_email}>" if from_name else from_email
    payload: dict[str, Any] = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }
    if reply_to:
        payload["reply_to"] = reply_to

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "xcombine-leadgen/1.0",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    req = urllib.request.Request(
        RESEND_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend API error {exc.code}: {err_body}") from exc


def send_via_smtp(
    *,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    from_name: str,
    from_email: str,
    to_email: str,
    reply_to: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> dict[str, Any]:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_email)) if from_name else from_email
    msg["To"] = to_email
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text_body, subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    context = ssl.create_default_context()
    port = int(smtp_port)
    if port == 465:
        with smtplib.SMTP_SSL(smtp_host, port, timeout=25, context=context) as server:
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, port, timeout=25) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
    return {"id": f"smtp:{smtp_host}:{int(time.time())}"}


def _pick_best_template(
    db: LeadgenDB,
    *,
    channel: str,
    market: str,
    offer_track: str,
    template_id: int | None = None,
) -> dict[str, Any] | None:
    if template_id is not None:
        return db.get_template(int(template_id))
    templates = db.list_templates()
    ch = channel.lower()
    mkt = (market or "UA").upper()
    trk = (offer_track or "").lower()

    def score_tpl(t: dict[str, Any]) -> int:
        s = 0
        if t["channel"] == ch:
            s += 100
        elif ch in ("whatsapp", "telegram") and t["channel"] in ("whatsapp", "telegram"):
            s += 40
        if t["market"] == mkt:
            s += 30
        elif t["market"] == "ALL":
            s += 10
        if t["offer_track"] == trk:
            s += 20
        elif t["offer_track"] == "ALL":
            s += 5
        if t.get("is_default"):
            s += 2
        return s

    if not templates:
        return None
    templates.sort(key=score_tpl, reverse=True)
    return templates[0]


# ---------------- High-Level Preview & Send ----------------


def preview_outreach(
    db: LeadgenDB,
    prospect: dict[str, Any],
    *,
    channel: str,
    template_id: int | None = None,
    subject: str | None = None,
    body: str | None = None,
) -> dict[str, Any]:
    """Render message preview, WA/TG deep-links, and anti-spam preflight report."""
    ch = (channel or "whatsapp").strip().lower()
    if ch not in ("whatsapp", "telegram", "email", "call"):
        raise ValueError(f"Unsupported channel: {ch}")

    settings = db.get_internal_settings()
    tpl = _pick_best_template(
        db,
        channel=ch,
        market=prospect.get("market", "UA"),
        offer_track=prospect.get("offer_track", "smb_site_auto"),
        template_id=template_id,
    )

    subject_tpl = subject if subject is not None else (tpl["subject"] if tpl else "")
    if body is not None:
        body_tpl = body
    elif tpl:
        body_tpl = tpl["body"]
    else:
        body_tpl = prospect.get("pitch_script") or ""

    variables = build_template_variables(prospect, settings)
    rendered_subject, rendered_body, html_body = render_message(
        subject_tpl, body_tpl, variables
    )
    preflight = check_message_safety(
        subject_tpl, body_tpl, rendered_subject, rendered_body, channel=ch
    )

    if prospect.get("status") == "dnc" or db.is_in_dnc(
        phone=prospect.get("phone", ""), email=prospect.get("email", "")
    ):
        preflight["ok"] = False
        preflight["errors"].append("Контакт находится в DNC (черном списке) — отправка запрещена.")

    wa_url = build_whatsapp_url(
        prospect.get("whatsapp") or prospect.get("phone", ""), rendered_body
    )
    tg_url = build_telegram_url(
        prospect.get("telegram", ""), prospect.get("phone", ""), rendered_body
    )

    recipient = (
        prospect.get("email", "")
        if ch == "email"
        else (prospect.get("telegram") or prospect.get("phone", "") if ch == "telegram" else prospect.get("phone", ""))
    )

    return {
        "channel": ch,
        "template_id": tpl["id"] if tpl else None,
        "recipient": recipient,
        "subject": rendered_subject,
        "body": rendered_body,
        "html_body": html_body,
        "wa_url": wa_url,
        "tg_url": tg_url,
        "preflight": preflight,
    }


def send_outreach(
    db: LeadgenDB,
    prospect: dict[str, Any],
    *,
    channel: str,
    template_id: int | None = None,
    subject: str | None = None,
    body: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely send email (Resend/SMTP) or log WA/TG/Call outreach with full guardrails."""
    prev = preview_outreach(
        db,
        prospect,
        channel=channel,
        template_id=template_id,
        subject=subject,
        body=body,
    )
    ch = prev["channel"]
    preflight = prev["preflight"]

    # Hard DNC gate
    if prospect.get("status") == "dnc" or db.is_in_dnc(
        phone=prospect.get("phone", ""), email=prospect.get("email", "")
    ):
        raise PermissionError("Контакт в списке DNC — отправка заблокирована.")

    if ch == "email":
        to_email = (prospect.get("email") or "").strip().lower()
        if not to_email or "@" not in to_email:
            raise ValueError("У контакта нет валидного email для отправки.")

        if dry_run:
            log = db.add_outreach_log(
                prospect_id=prospect["id"],
                channel="email",
                status="dry_run",
                recipient=to_email,
                template_id=prev["template_id"],
                subject=prev["subject"],
                body=prev["body"],
                provider="dry_run",
                mark_contacted=False,
            )
            return {
                "log": log,
                "wa_url": prev["wa_url"],
                "tg_url": prev["tg_url"],
                "item": db.get_prospect(prospect["id"]),
                "preflight": preflight,
            }

        if not preflight["ok"]:
            raise ValueError("Анти-спам проверка не пройдена: " + "; ".join(preflight["errors"]))

        settings = db.get_internal_settings()
        provider = settings["email_provider"]
        safe_limit, _, _, _ = enforce_safe_pacing(
            provider,
            settings["daily_email_limit"],
            settings["min_delay_sec"],
            settings["max_delay_sec"],
        )
        today_stats = db.get_email_send_stats_today()
        if today_stats["sent_today"] >= safe_limit:
            raise RuntimeError(
                f"Дневной лимит отправки email достигнут ({today_stats['sent_today']}/{safe_limit})."
            )

        domain = to_email.split("@", 1)[1]
        if (
            domain not in PUBLIC_EMAIL_DOMAINS
            and domain in today_stats["sent_domains_today"]
        ):
            raise RuntimeError(
                f"Защита домена: на корпоративный домен {domain} сегодня уже отправлялось письмо."
            )

        from_name = settings["sender_name"] or settings["brand_name"]
        from_email = settings["sender_email"]
        reply_to = settings["reply_to_email"] or from_email

        if provider == "smtp":
            if not (settings["smtp_host"] and settings["smtp_user"] and settings["smtp_password"]):
                raise RuntimeError("SMTP настройки не заполнены (host/user/password).")
            res = send_via_smtp(
                smtp_host=settings["smtp_host"],
                smtp_port=settings["smtp_port"],
                smtp_user=settings["smtp_user"],
                smtp_password=settings["smtp_password"],
                from_name=from_name,
                from_email=from_email or settings["smtp_user"],
                to_email=to_email,
                reply_to=reply_to,
                subject=prev["subject"],
                text_body=prev["body"],
                html_body=prev["html_body"],
            )
        else:
            if not settings["resend_api_key"]:
                raise RuntimeError("RESEND_API_KEY не настроен в Настройках или .env.")
            if not from_email:
                raise RuntimeError("SENDER_EMAIL не настроен в Настройках или .env.")
            res = send_via_resend(
                api_key=settings["resend_api_key"],
                from_name=from_name,
                from_email=from_email,
                to_email=to_email,
                reply_to=reply_to,
                subject=prev["subject"],
                text_body=prev["body"],
                html_body=prev["html_body"],
                idempotency_key=f"leadgen-{utc_today_prefix()}-{to_email}",
            )

        log = db.add_outreach_log(
            prospect_id=prospect["id"],
            channel="email",
            status="sent",
            recipient=to_email,
            template_id=prev["template_id"],
            subject=prev["subject"],
            body=prev["body"],
            provider=provider,
            provider_message_id=str(res.get("id") or ""),
            mark_contacted=True,
        )
        return {
            "log": log,
            "wa_url": prev["wa_url"],
            "tg_url": prev["tg_url"],
            "item": db.get_prospect(prospect["id"]),
            "preflight": preflight,
        }

    # WhatsApp / Telegram / Call — deep-link & manual outreach logging
    if ch == "whatsapp" and not prev["wa_url"] and not dry_run:
        raise ValueError("У контакта нет валидного номера телефона для WhatsApp.")
    if ch == "telegram" and not prev["tg_url"] and not dry_run:
        raise ValueError("У контакта нет Telegram @username или номера телефона.")
    status_val = "dry_run" if dry_run else ("opened" if ch in ("whatsapp", "telegram") else "logged")
    provider_val = (
        "dry_run"
        if dry_run
        else ("wa_link" if ch == "whatsapp" else ("tg_link" if ch == "telegram" else "call_log"))
    )
    log = db.add_outreach_log(
        prospect_id=prospect["id"],
        channel=ch,
        status=status_val,
        recipient=prev["recipient"],
        template_id=prev["template_id"],
        subject=prev["subject"],
        body=prev["body"],
        provider=provider_val,
        mark_contacted=not dry_run,
    )
    return {
        "log": log,
        "wa_url": prev["wa_url"],
        "tg_url": prev["tg_url"],
        "item": db.get_prospect(prospect["id"]),
        "preflight": preflight,
    }


def run_email_campaign(
    db: LeadgenDB,
    params: dict[str, Any],
    *,
    stop_event: threading.Event | None = None,
    log_cb: Callable[[str], None] = lambda _m: None,
    progress_cb: Callable[[dict[str, int]], None] | None = None,
) -> dict[str, Any]:
    """Run safe batch email outreach campaign with pacing, domain cooldown, DNC check & circuit breaker."""
    dry_run = bool(params.get("dry_run", True))
    market = str(params.get("market") or "").strip().upper()
    site_status = str(params.get("site_status") or "").strip().lower()
    offer_track = str(params.get("offer_track") or "").strip().lower()
    min_pain = int(params.get("min_pain") or 0)
    template_id = params.get("template_id")
    if template_id is not None and str(template_id).strip() != "":
        template_id = int(template_id)
    else:
        template_id = None

    settings = db.get_internal_settings()
    provider = settings["email_provider"]
    req_limit = int(params.get("limit") or settings["daily_email_limit"])
    safe_limit, safe_min, safe_max, notices = enforce_safe_pacing(
        provider,
        req_limit,
        int(params.get("min_delay_sec") or settings["min_delay_sec"]),
        int(params.get("max_delay_sec") or settings["max_delay_sec"]),
    )
    for note in notices:
        log_cb(f"[Guardrail] {note}")

    today_stats = db.get_email_send_stats_today()
    remaining_today = max(0, safe_limit - today_stats["sent_today"])
    if not dry_run and remaining_today == 0:
        msg = f"Дневной лимит email достигнут ({today_stats['sent_today']}/{safe_limit})."
        log_cb(msg)
        return {"sent": 0, "skipped": 0, "errors": 0, "dry_run": False, "message": msg}

    prospects, _ = db.list_prospects(
        market=market if market != "ALL" else "",
        site_status=site_status if site_status != "all" else "",
        offer_track=offer_track if offer_track != "all" else "",
        min_pain=min_pain,
        sort="pain_desc",
        limit=500,
    )

    stats = {"scanned": 0, "created": 0, "duplicates": 0, "dnc_skipped": 0, "errors": 0}
    queue: list[dict[str, Any]] = []
    seen_domains = set(today_stats["sent_domains_today"])
    already_sent = set(today_stats["already_sent_emails"])

    for p in prospects:
        stats["scanned"] += 1
        email = (p.get("email") or "").strip().lower()
        if not email or "@" not in email:
            continue
        if p.get("email_mx_status") == "invalid":
            continue
        if p.get("status") in ("dnc", "replied", "qualified", "won", "archived"):
            stats["dnc_skipped"] += 1
            continue
        if db.is_in_dnc(phone=p.get("phone", ""), email=email):
            stats["dnc_skipped"] += 1
            continue
        if email in already_sent:
            stats["duplicates"] += 1
            continue
        dom = email.split("@", 1)[1]
        if dom not in PUBLIC_EMAIL_DOMAINS and dom in seen_domains:
            stats["duplicates"] += 1
            continue
        queue.append(p)
        if dom not in PUBLIC_EMAIL_DOMAINS:
            seen_domains.add(dom)

    batch_cap = min(len(queue), int(params.get("limit") or 10) if dry_run else remaining_today)
    batch = queue[:batch_cap]
    log_cb(
        f"Email campaign ({'DRY-RUN' if dry_run else provider.upper()}): "
        f"{len(batch)} targets queued (limit={safe_limit}, today={today_stats['sent_today']})"
    )

    consecutive_errors = 0
    for idx, p in enumerate(batch, start=1):
        if stop_event and stop_event.is_set():
            log_cb("Campaign stopped by user")
            break
        try:
            res = send_outreach(
                db,
                p,
                channel="email",
                template_id=template_id,
                dry_run=dry_run,
            )
            stats["created"] += 1
            consecutive_errors = 0
            log_cb(
                f"[{idx}/{len(batch)}] {'Preview' if dry_run else 'Sent'} -> "
                f"{p['email']} ({p['company_name']}) subj='{res['log']['subject'][:60]}'"
            )
        except Exception as exc:  # noqa: BLE001
            stats["errors"] += 1
            consecutive_errors += 1
            log_cb(f"[{idx}/{len(batch)}] Error {p['email']}: {exc}")
            if consecutive_errors >= CONSECUTIVE_ERROR_STOP_LIMIT:
                log_cb(
                    f"[CIRCUIT BREAKER] {CONSECUTIVE_ERROR_STOP_LIMIT} consecutive errors — stopping campaign."
                )
                break

        if progress_cb:
            progress_cb(stats)

        if not dry_run and idx < len(batch):
            delay = random.randint(safe_min, safe_max)
            log_cb(f"Pacing delay {delay}s...")
            if stop_event:
                if stop_event.wait(delay):
                    log_cb("Stopped during pacing delay")
                    break
            else:
                time.sleep(delay)

    return {**stats, "dry_run": dry_run, "queued": len(batch)}
