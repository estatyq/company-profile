"""Signal-Based Pain Engine: SSRF-safe website auditor, complaint detector, pain scoring & pitch generator."""

from __future__ import annotations

import ipaddress
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .normalize import (
    clean_text,
    is_social_or_free_domain,
    normalize_email,
    normalize_telegram,
    normalize_website_url,
)

_RE_REAL_ESTATE = re.compile(
    r"(нерухом|недвиж|рієлт|риелт|агентств|афну|asnu|rieltor|real[\s_]?estate|realtor|property|будівел|новобуд|estate\s+agenc)",
    re.I,
)

_COMPLAINT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "missed_calls",
        re.compile(
            r"(не\s+бер[уе]т[ь]?\s+(трубк|слухавк)|не\s+дозвон|не\s+додзвон|"
            r"не\s+перезвон|не\s+передзвон|сбрасыва[юе]т|скида[ює]ть|"
            r"no\s+answer|never\s+answer|never\s+called\s+back|nobody\s+pick|"
            r"can'?t\s+reach|hard\s+to\s+reach|didn'?t\s+pick\s+up|missed\s+call|"
            r"tidak\s+diangkat|susah\s+dihubungi|telepon\s+tidak\s+diangkat)",
            re.I,
        ),
    ),
    (
        "slow_response",
        re.compile(
            r"(долго\s+отвеча|довго\s+відповіда|не\s+отвеча[юе]т|не\s+відповіда[ює]|"
            r"игнор|ігнор|slow\s+respon|no\s+reply|never\s+replied|takes\s+forever|"
            r"slow\s+respon|lama\s+balas|tidak\s+dibalas|admin\s+lama)",
            re.I,
        ),
    ),
    (
        "booking_friction",
        re.compile(
            r"(невозможно\s+записаться|неможливо\s+записатися|нет\s+онлайн[\s-]?запис|"
            r"немає\s+онлайн[\s-]?запис|hard\s+to\s+book|can'?t\s+book\s+online|"
            r"booking\s+system|website\s+down|broken\s+website|сайт\s+не\s+работает|сайт\s+не\s+працює)",
            re.I,
        ),
    ),
)

_CAPTURE_SIGNALS: tuple[str, ...] = (
    "<form",
    "t.me/",
    "telegram.me/",
    "wa.me/",
    "api.whatsapp.com",
    "web.whatsapp.com",
    "calendly.com",
    "yclients.com",
    "alteg.io",
    "booksy.com",
    "fresha.com",
    "typeform.com",
    "jotform.com",
    "tally.so",
    "hubspot",
    "bitrix24",
    "binotel",
    "ringostat",
    "jivosite",
    "intercom",
    "tidio",
    "crisp.chat",
    "chatwoot",
)

_MAILTO_RE = re.compile(r'href=["\']mailto:([^"\' >?]+)["\']', re.I)
_EMAIL_IN_HTML_RE = re.compile(
    r"\b([A-Za-z0-9._%+\-]{2,64}@[A-Za-z0-9.\-]{2,128}\.[A-Za-z]{2,12})\b"
)
_TG_HREF_RE = re.compile(
    r'https?://(?:t\.me|telegram\.me)/([A-Za-z0-9_]{3,64})', re.I
)
_WA_HREF_RE = re.compile(
    r'https?://(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\d{8,15})', re.I
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)

_BLOCKED_HOSTNAMES: set[str] = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "instance-data",
    "169.254.169.254",
    "0.0.0.0",
    "::1",
    "[::1]",
}

MAX_AUDIT_BYTES = 160_000
SLOW_THRESHOLD_MS = 3000


def _is_ip_public(ip_str: str) -> bool:
    """Return True ONLY if IP address is globally routable public unicast."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    # Unwrap IPv4-mapped IPv6 addresses (e.g. ::ffff:127.0.0.1)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return False
    # Explicitly double-check CGNAT 100.64.0.0/10
    if isinstance(ip_obj, ipaddress.IPv4Address):
        if ip_obj in ipaddress.ip_network("100.64.0.0/10"):
            return False
    return bool(ip_obj.is_global)


def validate_public_url(url: str) -> tuple[bool, str]:
    """Strict SSRF guard: allow only http/https to publicly routable hosts."""
    if not url or not isinstance(url, str):
        return False, "empty_url"
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False, f"disallowed_scheme:{parsed.scheme}"
    if parsed.username or parsed.password:
        return False, "credentials_in_url"
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "missing_host"
    if host in _BLOCKED_HOSTNAMES or host.endswith(
        (".local", ".internal", ".localhost", ".lan", ".home", ".arpa")
    ):
        return False, f"blocked_host:{host}"
    if parsed.port is not None and parsed.port not in (80, 443, 8080, 8443):
        return False, f"blocked_port:{parsed.port}"

    # Direct IP literal check before DNS
    try:
        ipaddress.ip_address(host)
        if not _is_ip_public(host):
            return False, f"non_public_ip:{host}"
        return True, "ok"
    except ValueError:
        pass

    if "." not in host:
        return False, "single_label_host"

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        return False, f"dns_error:{exc}"

    if not infos:
        return False, "dns_empty"

    for info in infos:
        sockaddr = info[4]
        ip_addr = sockaddr[0]
        if not _is_ip_public(ip_addr):
            return False, f"ssrf_private_ip:{ip_addr}"

    return True, "ok"


class _SSRFSafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect hop against SSRF rules before following."""

    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        allowed, reason = validate_public_url(abs_url)
        if not allowed:
            raise urllib.error.URLError(f"SSRF_BLOCKED_REDIRECT:{reason}")
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def _extract_contacts_from_html(html_text: str) -> dict[str, str]:
    """Extract first clean email, Telegram handle, WhatsApp digits, and page title."""
    found_email = ""
    for candidate in _MAILTO_RE.findall(html_text):
        clean = normalize_email(candidate)
        if clean:
            found_email = clean
            break
    if not found_email:
        for candidate in _EMAIL_IN_HTML_RE.findall(html_text):
            clean = normalize_email(candidate)
            if clean:
                found_email = clean
                break

    found_tg = ""
    for handle in _TG_HREF_RE.findall(html_text):
        tg = normalize_telegram(f"@{handle}")
        if tg:
            found_tg = tg
            break

    found_wa = ""
    wa_m = _WA_HREF_RE.search(html_text)
    if wa_m:
        found_wa = f"+{wa_m.group(1)}"

    title_m = _TITLE_RE.search(html_text)
    title = clean_text(title_m.group(1), 160) if title_m else ""

    return {
        "email": found_email,
        "telegram": found_tg,
        "whatsapp": found_wa,
        "title": title,
    }


def _fetch_public_page(url: str, timeout: float = 6.0) -> tuple[int, str, str, int]:
    """Fetch public URL with SSRF-safe redirects. Returns (http_status, final_url, html, elapsed_ms)."""
    allowed, reason = validate_public_url(url)
    if not allowed:
        raise PermissionError(f"SSRF blocked ({reason})")

    opener = urllib.request.build_opener(_SSRFSafeRedirectHandler)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,id;q=0.7",
        },
    )
    started = time.monotonic()
    with opener.open(req, timeout=timeout) as resp:
        status = getattr(resp, "status", None) or resp.getcode() or 200
        final_url = resp.geturl() or url
        raw = resp.read(MAX_AUDIT_BYTES)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        html_text = raw.decode("utf-8", errors="ignore")
        return int(status), str(final_url), html_text, elapsed_ms


def audit_website(raw_url: str, timeout: float = 6.0) -> dict[str, Any]:
    """Run live SSRF-protected HTTP/SSL website audit and extract public contact hints."""
    result: dict[str, Any] = {
        "input_url": raw_url or "",
        "final_url": "",
        "site_status": "no_site",
        "http_status": 0,
        "ssl_ok": False,
        "response_ms": 0,
        "has_capture": False,
        "extracted_email": "",
        "extracted_telegram": "",
        "extracted_whatsapp": "",
        "page_title": "",
        "issues": [],
        "ssrf_blocked": False,
        "error": "",
    }

    if not (raw_url or "").strip():
        result["site_status"] = "no_site"
        result["issues"].append("no_site")
        return result

    # Validate raw scheme BEFORE normalizing so explicit ftp:// or file:// fails cleanly
    stripped = raw_url.strip()
    if "://" in stripped:
        raw_parsed = urllib.parse.urlparse(stripped)
        raw_scheme = raw_parsed.scheme.lower()
        if raw_scheme not in ("http", "https"):
            result["site_status"] = "broken"
            result["ssrf_blocked"] = True
            result["error"] = f"SSRF blocked (disallowed_scheme:{raw_scheme})"
            result["issues"].append("ssrf_blocked")
            return result
        if raw_parsed.username or raw_parsed.password:
            result["site_status"] = "broken"
            result["ssrf_blocked"] = True
            result["error"] = "SSRF blocked (credentials_in_url)"
            result["issues"].append("ssrf_blocked")
            return result

    url = stripped if stripped.lower().startswith(("http://", "https://")) else f"https://{stripped}"
    parsed_pre = urllib.parse.urlparse(url)
    if parsed_pre.username or parsed_pre.password:
        result["site_status"] = "broken"
        result["ssrf_blocked"] = True
        result["error"] = "SSRF blocked (credentials_in_url)"
        result["issues"].append("ssrf_blocked")
        return result
    if parsed_pre.port is not None and parsed_pre.port not in (80, 443, 8080, 8443):
        result["site_status"] = "broken"
        result["ssrf_blocked"] = True
        result["error"] = f"SSRF blocked (blocked_port:{parsed_pre.port})"
        result["issues"].append("ssrf_blocked")
        return result

    # Classify social-only / free-builder URLs BEFORE DNS resolution so offline audits work cleanly
    normalized = normalize_website_url(url)
    if normalized and is_social_or_free_domain(normalized):
        result["site_status"] = "social_only"
        result["final_url"] = normalized
        result["issues"].append("social_only")
        return result

    # Direct SSRF check on raw host (catches 127.0.0.1, localhost, 169.254.169.254, 10.x, 192.168.x, ::1)
    allowed, reason = validate_public_url(url)
    if not allowed:
        if reason.startswith(("dns_error", "dns_empty")):
            result["site_status"] = "broken"
            result["error"] = reason
            result["issues"].append("broken_site")
            return result
        result["site_status"] = "broken"
        result["ssrf_blocked"] = True
        result["error"] = f"SSRF blocked ({reason})"
        result["issues"].append("ssrf_blocked")
        return result

    if not normalized:
        result["site_status"] = "broken"
        result["error"] = "invalid_url"
        result["issues"].append("broken_site")
        return result

    http_status = 0
    final_url = normalized
    html_text = ""
    elapsed_ms = 0
    ssl_failed = False

    try:
        http_status, final_url, html_text, elapsed_ms = _fetch_public_page(normalized, timeout=timeout)
        result["ssl_ok"] = final_url.lower().startswith("https://")
    except PermissionError as exc:
        result["site_status"] = "broken"
        result["ssrf_blocked"] = True
        result["error"] = str(exc)
        result["issues"].append("ssrf_blocked")
        return result
    except urllib.error.HTTPError as exc:
        http_status = int(exc.code)
        result["http_status"] = http_status
        result["final_url"] = normalized
        result["site_status"] = "broken"
        result["error"] = f"HTTP {http_status}"
        result["issues"].append("broken_site")
        return result
    except (ssl.SSLError, urllib.error.URLError, TimeoutError, OSError) as exc:
        err_msg = str(exc)
        if "SSRF_BLOCKED" in err_msg:
            result["site_status"] = "broken"
            result["ssrf_blocked"] = True
            result["error"] = err_msg
            result["issues"].append("ssrf_blocked")
            return result
        # If HTTPS failed due to SSL, try HTTP fallback to detect no_https
        if normalized.startswith("https://") and (
            isinstance(exc, ssl.SSLError) or "ssl" in err_msg.lower() or "certificate" in err_msg.lower()
        ):
            ssl_failed = True
            http_fallback = "http://" + normalized[len("https://"):]
            try:
                http_status, final_url, html_text, elapsed_ms = _fetch_public_page(
                    http_fallback, timeout=timeout
                )
                result["ssl_ok"] = False
            except Exception as exc2:  # noqa: BLE001
                result["site_status"] = "broken"
                result["error"] = str(exc2)[:200]
                result["issues"].append("broken_site")
                return result
        else:
            result["site_status"] = "broken"
            result["error"] = err_msg[:200]
            result["issues"].append("broken_site")
            return result

    result["http_status"] = http_status
    result["final_url"] = final_url
    result["response_ms"] = elapsed_ms

    if http_status >= 400:
        result["site_status"] = "broken"
        result["error"] = f"HTTP {http_status}"
        result["issues"].append("broken_site")
        return result

    html_low = html_text.lower()
    has_capture = any(sig in html_low for sig in _CAPTURE_SIGNALS)
    result["has_capture"] = has_capture

    contacts = _extract_contacts_from_html(html_text)
    result["extracted_email"] = contacts["email"]
    result["extracted_telegram"] = contacts["telegram"]
    result["extracted_whatsapp"] = contacts["whatsapp"]
    result["page_title"] = contacts["title"]

    issues: list[str] = []
    is_https = final_url.lower().startswith("https://") and not ssl_failed
    result["ssl_ok"] = is_https
    if not is_https:
        issues.append("no_https")
    if elapsed_ms >= SLOW_THRESHOLD_MS:
        issues.append("slow_site")
    if not has_capture:
        issues.append("no_capture")

    result["issues"] = issues
    if not is_https:
        result["site_status"] = "no_https"
    elif elapsed_ms >= SLOW_THRESHOLD_MS:
        result["site_status"] = "slow"
    elif not has_capture:
        result["site_status"] = "no_capture"
    else:
        result["site_status"] = "ok"

    return result


def detect_review_complaints(reviews_text: str) -> list[str]:
    """Detect missed-call, slow-response, or booking-friction complaints in reviews text."""
    text = (reviews_text or "").strip()
    if not text:
        return []
    found: list[str] = []
    for code, pattern in _COMPLAINT_PATTERNS:
        if pattern.search(text):
            found.append(code)
    return found


def score_prospect(
    prospect: dict[str, Any],
    audit_result: dict[str, Any] | None = None,
    brand_name: str = "xCombine",
) -> dict[str, Any]:
    """Compute pain_score (0-100), pain_signals, offer_track, detected_problem, and localized pitch_script."""
    company = clean_text(prospect.get("company_name") or prospect.get("name"), 140) or "компания"
    city = clean_text(prospect.get("city"), 80)
    niche = clean_text(prospect.get("niche"), 100)
    source = (prospect.get("source") or "").strip().lower()
    market = (prospect.get("market") or "UA").strip().upper()
    website = (prospect.get("website") or prospect.get("site_url") or "").strip()
    site_status = (prospect.get("site_status") or "").strip().lower()
    reviews_sample = str(prospect.get("reviews_sample") or "")

    rating_raw = prospect.get("rating")
    rating: float | None = None
    if rating_raw is not None and str(rating_raw).strip() != "":
        try:
            rating = float(rating_raw)
        except (TypeError, ValueError):
            rating = None

    try:
        reviews_count = int(prospect.get("reviews_count") or 0)
    except (TypeError, ValueError):
        reviews_count = 0

    if audit_result and audit_result.get("site_status"):
        site_status = str(audit_result["site_status"]).lower()

    if not site_status or site_status == "unknown":
        if not website:
            site_status = "no_site"
        elif is_social_or_free_domain(website):
            site_status = "social_only"
        else:
            site_status = "has_site"

    combined_text = f"{company} {niche} {source}".strip()
    is_real_estate = bool(_RE_REAL_ESTATE.search(combined_text)) or source in (
        "rieltor_ua",
        "asnu_net",
        "rieltor.ua",
        "asnu.net",
    )

    complaints = detect_review_complaints(reviews_sample)
    signals: list[str] = []
    score = 15  # baseline outreach relevance

    if site_status == "no_site":
        signals.append("no_site")
        score += 42
    elif site_status == "broken":
        signals.append("broken_site")
        score += 45
    elif site_status == "social_only":
        signals.append("social_only")
        score += 34
    elif site_status == "no_https":
        signals.append("no_https")
        score += 30
    elif site_status == "no_capture":
        signals.append("no_capture")
        score += 28
    elif site_status == "slow":
        signals.append("slow_site")
        score += 22

    # Extra audit issues when multiple problems coexist
    if audit_result:
        for iss in audit_result.get("issues") or []:
            if iss not in signals and iss != "ssrf_blocked":
                signals.append(iss)
                if iss == "no_capture":
                    score += 12
                elif iss == "slow_site":
                    score += 8
                elif iss == "no_https":
                    score += 10

    if complaints:
        signals.append("review_complaints")
        for c in complaints:
            if c not in signals:
                signals.append(c)
        score += 28

    if rating is not None and rating > 0:
        if rating < 4.2:
            signals.append("low_rating")
            score += 14
        elif rating >= 4.5 and reviews_count >= 25 and site_status in ("no_site", "social_only", "broken"):
            signals.append("high_demand_no_site")
            score += 16

    if reviews_count > 0 and reviews_count < 15 and source in ("google_maps", "overpass"):
        signals.append("few_reviews")
        score += 8

    if is_real_estate:
        signals.append("real_estate_vertical")
        score += 12

    if prospect.get("is_mobile"):
        score += 5

    pain_score = max(0, min(100, int(score)))

    # Choose offer_track
    if is_real_estate:
        offer_track = "real_estate_crm"
    elif "missed_calls" in complaints or "slow_response" in complaints:
        offer_track = "ai_bot_missed_calls"
    elif (
        (rating is not None and 0 < rating < 4.2)
        or "low_rating" in signals
        or ("few_reviews" in signals and site_status in ("ok", "has_site"))
    ):
        offer_track = "gbp_rescue"
    else:
        offer_track = "smb_site_auto"

    problem, script = _build_localized_copy(
        market=market,
        offer_track=offer_track,
        company=company,
        city=city,
        niche=niche,
        website=website,
        site_status=site_status,
        rating=rating,
        reviews_count=reviews_count,
        complaints=complaints,
        brand_name=brand_name or "xCombine",
    )

    return {
        "site_status": site_status,
        "pain_score": pain_score,
        "pain_signals": signals,
        "offer_track": offer_track,
        "detected_problem": problem,
        "pitch_script": script,
    }


def _build_localized_copy(
    *,
    market: str,
    offer_track: str,
    company: str,
    city: str,
    niche: str,
    website: str,
    site_status: str,
    rating: float | None,
    reviews_count: int,
    complaints: list[str],
    brand_name: str,
) -> tuple[str, str]:
    """Generate detected_problem + ready-to-use pitch_script in UA, EN, or ID."""
    if market == "ID":
        city_part = f" di {city}" if city else ""
        if offer_track == "ai_bot_missed_calls":
            problem = (
                f"Review pelanggan {company}{city_part} menunjukkan chat/telepon sering lambat dibalas. "
                "Solusi: AI Chatbot WhatsApp 24/7 + booking otomatis."
            )
            script = (
                f"Halo tim {company}! Kami dari {brand_name} melihat profil bisnis Anda{city_part} — "
                "ada beberapa pelanggan yang mengeluhkan respon chat/telepon agak lambat. "
                "Kami membuat AI Chatbot WhatsApp 24/7 yang otomatis membalas pertanyaan, kirim pricelist, dan catat booking pelanggan. "
                "Boleh kami kirim demo singkat 2 menit?"
            )
        elif site_status in ("no_site", "social_only", "broken"):
            issue_txt = (
                "website sedang error / tidak bisa dibuka"
                if site_status == "broken"
                else "belum memiliki website resmi sendiri"
            )
            problem = (
                f"{company}{city_part} ({niche or 'bisnis lokal'}) {issue_txt} — "
                "kehilangan calon pelanggan dari Google Maps yang ingin langsung booking."
            )
            script = (
                f"Halo tim {company}! Kami melihat profil bisnis Anda{city_part} di Google — "
                f"saat ini {issue_txt}. Kami dari {brand_name} membangun website cepat + tombol booking WhatsApp otomatis 24/7 "
                "agar calon pelanggan langsung konversi tanpa menunggu admin. Boleh kami kirim 2 contoh untuk bisnis sejenis?"
            )
        elif offer_track == "gbp_rescue":
            problem = (
                f"Profil Google {company}{city_part} (rating {rating or '-'}, {reviews_count} ulasan) "
                "perlu sistem follow-up review otomatis & halaman konversi."
            )
            script = (
                f"Halo tim {company}! Kami melihat profil bisnis Anda{city_part} punya potensi besar tapi "
                "jumlah ulasan & konversi dari Google masih bisa ditingkatkan lewat otomasi follow-up WhatsApp. "
                f"Kami dari {brand_name} bisa tunjukkan sistemnya dalam 2 menit — tertarik?"
            )
        else:
            problem = (
                f"Website {company} ({website or 'profil'}) belum punya alur tangkap lead otomatis 24/7 ke WhatsApp/CRM."
            )
            script = (
                f"Halo tim {company}! Kami dari {brand_name} melihat bisnis Anda{city_part}. "
                "Kami membantu bisnis memasang AI WhatsApp booking bot + CRM ringan agar setiap inquiry dari Google langsung tercatat. "
                "Boleh kami kirimkan demo singkatnya?"
            )
        return problem, script

    if market == "EN":
        city_part = f" in {city}" if city else ""
        if offer_track == "ai_bot_missed_calls":
            problem = (
                f"Customer reviews for {company}{city_part} mention missed calls or slow replies ({', '.join(complaints)}). "
                "Solution: 24/7 AI WhatsApp/SMS booking assistant + instant missed-call follow-up."
            )
            script = (
                f"Hi {company} team! Saw your Google profile{city_part} and noticed a few customers mentioned slow replies or missed calls. "
                f"At {brand_name} we deploy 24/7 AI booking & WhatsApp/SMS assistants that answer inquiries in seconds and log leads straight to CRM. "
                "Worth sending over a quick 2-minute demo?"
            )
        elif offer_track == "gbp_rescue":
            problem = (
                f"{company}{city_part} has a Google rating of {rating or 'N/A'} ({reviews_count} reviews) — "
                "losing high-intent local searchers to higher-rated competitors."
            )
            script = (
                f"Hi {company} team! Found your business{city_part} on Google Maps — noticed your profile could capture more local bookings "
                f"with an automated review-capture + instant quote widget. We build these at {brand_name}. Open to a quick example?"
            )
        elif site_status == "broken":
            problem = (
                f"Website ({website}) for {company}{city_part} is broken/unreachable — "
                "paying/organic Google traffic hits a dead end."
            )
            script = (
                f"Hi {company} team! Tried opening your website ({website}) from your listing{city_part} and it returned an error. "
                f"At {brand_name} we fix/launch fast conversion websites with built-in WhatsApp/Telegram & booking capture in days. "
                "Want me to send a quick audit & mockup?"
            )
        elif site_status in ("no_site", "social_only"):
            problem = (
                f"{company}{city_part} ({niche or 'local business'}) has no dedicated conversion website "
                f"({site_status}) — missing after-hours online bookings."
            )
            script = (
                f"Hi {company} team! Found you{city_part} and noticed you don't have a dedicated booking website yet. "
                f"At {brand_name} we build fast websites + 24/7 AI WhatsApp/Telegram intake bots so clients can book anytime. "
                "Can I send 2 live examples?"
            )
        elif site_status in ("no_capture", "no_https", "slow"):
            problem = (
                f"Site ({website}) has conversion friction ({site_status}): missing instant booking/messenger capture or SSL/speed issues."
            )
            script = (
                f"Hi {company} team! Checked your website ({website}) and noticed visitors can't book or message instantly "
                f"({site_status}). At {brand_name} we add 24/7 AI lead capture & CRM workflows without rebuilding from scratch. "
                "Interested in a 2-minute demo?"
            )
        else:
            problem = (
                f"{company}{city_part} can automate after-hours inquiries and CRM follow-ups to boost local lead conversion."
            )
            script = (
                f"Hi {company} team! Reached out from {brand_name} — we build custom CRM systems and 24/7 AI WhatsApp/Telegram "
                f"assistants for {niche or 'service'} businesses{city_part}. Open to seeing a quick example?"
            )
        return problem, script

    # Default: UA market
    city_part = f" у м. {city}" if city else ""
    if offer_track == "real_estate_crm":
        if site_status in ("no_site", "social_only", "broken"):
            problem = (
                f"Агентство / рієлтор «{company}»{city_part} без робочого власного сайту та єдиної AI-CRM: "
                "об'єкти дублюються, вигрузка на OLX/DOM.RIA/Rieltor.ua/ЛУН йде вручну, а чати розкидані."
            )
            script = (
                f"Добрий день! Це {brand_name} / Rieltix (rieltix.com). Побачили «{company}»{city_part} — "
                "зараз у вас немає власного сайту-каталогу. У Rieltix є CRM для рієлторів із контролем дублів, "
                "авто-постингом на OLX, DOM.RIA, Rieltor.ua та ЛУН, єдиним вікном Telegram/Viber/WhatsApp і готовим сайтом із картою. "
                "Можемо надіслати 2-хвилинне демо та безкоштовний тест?"
            )
        else:
            problem = (
                f"У «{company}»{city_part} є сайт ({website}), але ручний постинг на портали, контроль дублів "
                "і прозвон на актуалізацію об'єктів забирають час рієлторів."
            )
            script = (
                f"Добрий день! Це {brand_name} / Rieltix (rieltix.com). Знайшли «{company}»{city_part}. "
                "Ми підключаємо AI-CRM для агентств: імпорт CSV/XML, авто-постинг на OLX/DOM.RIA/Rieltor.ua/ЛУН, "
                "інтеграція Binotel/Ringostat та AI-асистент 24/7. Чи зручно надіслати коротке демо?"
            )
    elif offer_track == "ai_bot_missed_calls":
        problem = (
            f"У відгуках клієнтів «{company}»{city_part} є скарги на пропущені дзвінки або повільну відповідь ({', '.join(complaints)}). "
            "Рішення: AI-бот у Telegram/WhatsApp 24/7 + миттєвий перехват заявок."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Побачили картку «{company}»{city_part} на Google Maps — "
            "кілька клієнтів у відгуках писали, що складно додзвонитися чи довго чекати відповіді. "
            "Ми ставимо AI-бота в Telegram/WhatsApp та онлайн-запис 24/7, щоб жодна заявка не губилась. Надіслати приклад?"
        )
    elif offer_track == "gbp_rescue":
        problem = (
            f"Профіль Google Maps «{company}»{city_part} має рейтинг {rating or '—'} ({reviews_count} відгуків) — "
            "частина клієнтів обирає конкурентів із вищим рейтингом та швидким записом."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Побачили «{company}»{city_part} у Google Maps — "
            "можемо підключити автоматичний збір відгуків після візиту + швидкий онлайн-запис у Telegram, "
            "щоб підняти рейтинг і потік клієнтів. Цікаво глянути приклад?"
        )
    elif site_status == "broken":
        problem = (
            f"Сайт «{company}» ({website}) не відкривається або повертає помилку — гарячий трафік із Google іде до конкурентів."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Хотіли переглянути сайт «{company}» ({website}), але він зараз не відкривається. "
            "Ми оперативно запускаємо швидкі сайти з онлайн-записом у Telegram/CRM. Надіслати деталі та приклади робіт?"
        )
    elif site_status in ("no_site", "social_only"):
        problem = (
            f"У «{company}» ({niche or 'локальний бізнес'}{city_part}) немає власного сайту та онлайн-запису — "
            "клієнти з Google Maps не можуть залишити заявку в неробочий час."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Побачили «{company}»{city_part} на картах без власного сайту та онлайн-запису. "
            "Ми запускаємо швидкий сайт + Telegram/WhatsApp-бот для прийому заявок 24/7. "
            "Чи актуально показати готовий прототип для вашої ніші?"
        )
    elif site_status in ("no_capture", "no_https", "slow"):
        problem = (
            f"На сайті «{company}» ({website}) виявлено технічну/конверсійну проблему ({site_status}) — "
            "відвідувачі не мають швидкої форми запису чи переходу в месенджер."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Переглянули сайт «{company}» ({website}) і помітили ({site_status}): "
            "відвідувачам незручно швидко залишити заявку в Telegram чи записатись онлайн. "
            "Можемо показати, як це посилити за кілька днів без повної переробки сайту?"
        )
    else:
        problem = (
            f"Бізнесу «{company}» ({niche or 'сервіс'}{city_part}) бракує автоматизації заявок, CRM та 24/7 відповіді у месенджерах."
        )
        script = (
            f"Добрий день! Команда {brand_name}. Працюємо з компаніями у ніші «{niche or 'сервісний бізнес'}»{city_part} — "
            "впроваджуємо AI-ботів у Telegram/WhatsApp, CRM і автоматизацію заявок. Цікаво переглянути коротке демо?"
        )
    return problem, script
