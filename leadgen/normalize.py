"""Normalization, phone/email/URL classification, and CSV safety helpers for Leadgen Hub."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from typing import Any
from urllib.parse import urlparse

UA_MOBILE_CODES: dict[str, str] = {
    "050": "Vodafone",
    "066": "Vodafone",
    "095": "Vodafone",
    "099": "Vodafone",
    "075": "Vodafone",
    "067": "Kyivstar",
    "068": "Kyivstar",
    "096": "Kyivstar",
    "097": "Kyivstar",
    "098": "Kyivstar",
    "077": "Kyivstar",
    "063": "lifecell",
    "073": "lifecell",
    "093": "lifecell",
    "091": "3Mob",
    "092": "PEOPLEnet",
    "094": "Intertelecom",
}

SOCIAL_OR_FREE_DOMAINS: tuple[str, ...] = (
    "facebook.com",
    "fb.com",
    "instagram.com",
    "t.me",
    "telegram.me",
    "wa.me",
    "api.whatsapp.com",
    "whatsapp.com",
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "viber.com",
    "linktr.ee",
    "taplink.cc",
    "blogspot.com",
    "blogspot.co.id",
    "wordpress.com",
    "wixsite.com",
    "tilda.ws",
    "weebly.com",
    "webnode.com",
    "webnode.page",
    "business.site",
    "sites.google.com",
    "olx.ua",
    "prom.ua",
    "dom.ria.com",
    "rieltor.ua",
    "lun.ua",
    "ua-region.com.ua",
    "hotfrog.com",
    "hotfrog.co.uk",
    "hotfrog.co.id",
    "hotfrog.sg",
    "hotfrog.com.au",
    "tokopedia.com",
    "shopee.co.id",
    "shopee.sg",
    "bukalapak.com",
    "bigmir.net",
    "ukr.net",
    "meta.ua",
    "i.ua",
    "gmail.com",
)

CITY_NORMALIZE_UA: dict[str, str] = {
    "харьков": "Харьков",
    "харків": "Харьков",
    "kharkiv": "Харьков",
    "kharkov": "Харьков",
    "киев": "Киев",
    "київ": "Киев",
    "kyiv": "Киев",
    "kiev": "Киев",
    "днепр": "Днепр",
    "дніпро": "Днепр",
    "dnipro": "Днепр",
    "dnepr": "Днепр",
    "днепропетровск": "Днепр",
    "дніпропетровськ": "Днепр",
    "одесса": "Одесса",
    "одеса": "Одесса",
    "odesa": "Одесса",
    "odessa": "Одесса",
    "львов": "Львов",
    "львів": "Львов",
    "lviv": "Львов",
    "винница": "Винница",
    "вінниця": "Винница",
    "vinnytsia": "Винница",
    "полтава": "Полтава",
    "poltava": "Полтава",
    "ивано-франковск": "Ивано-Франковск",
    "івано-франківськ": "Ивано-Франковск",
    "ivano-frankivsk": "Ивано-Франковск",
    "хмельницкий": "Хмельницкий",
    "хмельницький": "Хмельницкий",
    "черкассы": "Черкассы",
    "черкаси": "Черкассы",
    "ровно": "Ровно",
    "рівне": "Ровно",
    "rivne": "Ровно",
    "тернополь": "Тернополь",
    "тернопіль": "Тернополь",
    "ternopil": "Тернополь",
    "ужгород": "Ужгород",
    "uzhhorod": "Ужгород",
    "черновцы": "Черновцы",
    "чернівці": "Черновцы",
    "chernivtsi": "Черновцы",
    "житомир": "Житомир",
    "zhytomyr": "Житомир",
    "запорожье": "Запорожье",
    "запоріжжя": "Запорожье",
    "zaporizhzhia": "Запорожье",
    "николаев": "Николаев",
    "миколаїв": "Николаев",
    "mykolaiv": "Николаев",
    "кропивницкий": "Кропивницкий",
    "кропивницький": "Кропивницкий",
    "сумы": "Сумы",
    "суми": "Сумы",
    "sumy": "Сумы",
    "чернигов": "Чернигов",
    "чернігів": "Чернигов",
    "chernihiv": "Чернигов",
    "луцк": "Луцк",
    "луцьк": "Луцк",
    "lutsk": "Луцк",
    "кривой рог": "Кривой Рог",
    "кривий ріг": "Кривой Рог",
    "бровары": "Бровары",
    "бровари": "Бровары",
    "ирпень": "Ирпень",
    "ірпінь": "Ирпень",
    "буча": "Буча",
    "белая церковь": "Белая Церковь",
    "біла церква": "Белая Церковь",
    "кременчуг": "Кременчуг",
    "кременчук": "Кременчуг",
    "каменское": "Каменское",
    "кам'янське": "Каменское",
    "кам’янське": "Каменское",
    "херсон": "Херсон",
    "kherson": "Херсон",
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
JUNK_EMAIL_PREFIXES: tuple[str, ...] = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "postmaster",
    "bounce",
)
JUNK_EMAIL_DOMAINS: set[str] = {
    "example.com",
    "example.org",
    "example.net",
    "test.com",
    "sentry.io",
    "wixpress.com",
    "yourdomain.com",
    "domain.com",
    "email.com",
    "schema.org",
    "w3.org",
}
ASSET_EXTENSIONS: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
)
_TAG_RE = re.compile(r"<[^>]+>")
_RF_COUNTRY_VALUES = {"russia", "rf", "ru", "россия", "рф", "росія"}
_TELEGRAM_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]{3,64})/?", re.I
)


def clean_text(raw: Any, max_len: int = 500) -> str:
    """Strip HTML tags, NUL bytes, and collapse whitespace."""
    if raw is None:
        return ""
    text = str(raw).replace("\x00", "")
    text = html_lib.unescape(_TAG_RE.sub(" ", text))
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if max_len and len(text) > max_len:
        return text[:max_len].strip()
    return text


def is_rf_origin(
    *, phone: str = "", country: str = "", market: str = ""
) -> bool:
    """Return True if phone or country/market indicates Russian Federation (+7 / RU / RF)."""
    if (country or "").strip().lower() in _RF_COUNTRY_VALUES:
        return True
    if (market or "").strip().upper() in {"RU", "RF"}:
        return True
    stripped = (phone or "").strip()
    if not stripped:
        return False
    digits = re.sub(r"\D+", "", stripped)
    if stripped.startswith("+7"):
        return True
    if len(digits) == 11 and digits.startswith("7"):
        return True
    if len(digits) == 11 and digits.startswith("89"):
        return True
    return False


def normalize_ua_phone(
    raw: str, *, mobile_only: bool = False
) -> dict[str, Any] | None:
    """Normalize Ukrainian number to E.164 +380XXXXXXXXX. Strictly rejects +7 (RF)."""
    if not raw:
        return None
    stripped = str(raw).strip()
    if is_rf_origin(phone=stripped):
        return None
    digits = re.sub(r"\D+", "", stripped)
    if not digits:
        return None
    if len(digits) == 12 and digits.startswith("380"):
        pass
    elif len(digits) == 11 and digits.startswith("80"):
        digits = "3" + digits
    elif len(digits) == 10 and digits.startswith("0"):
        digits = "38" + digits
    elif len(digits) == 9:
        digits = "380" + digits
    else:
        return None

    if len(digits) != 12 or not digits.startswith("380"):
        return None

    code = digits[2:5]
    operator = UA_MOBILE_CODES.get(code)
    is_mobile = operator is not None
    if mobile_only and not is_mobile:
        return None

    formatted = f"+38 ({code}) {digits[5:8]}-{digits[8:10]}-{digits[10:12]}"
    return {
        "phone": f"+{digits}",
        "digits": digits,
        "formatted": formatted,
        "is_mobile": is_mobile,
        "operator": operator or "Городской",
    }


def normalize_phone(
    raw: str,
    market: str = "UA",
    country: str = "",
    *,
    mobile_only_ua: bool = False,
) -> dict[str, Any] | None:
    """Normalize phone across UA, ID, EN (UK/USA/SG/AU), and general international E.164."""
    if not raw:
        return None
    stripped = str(raw).strip()
    mkt = (market or "").strip().upper()
    ctry = (country or "").strip()
    ctry_low = ctry.lower()

    # Always reject RF +7 numbers on UA track (or when RF explicitly marked)
    if mkt == "UA" or ctry_low in ("ukraine", "україна", "украина"):
        return normalize_ua_phone(stripped, mobile_only=mobile_only_ua)
    if is_rf_origin(phone=stripped, country=ctry, market=mkt):
        return None

    digits = re.sub(r"\D+", "", stripped)
    if not digits or len(digits) < 8:
        return None

    if mkt == "ID" or ctry_low == "indonesia":
        if digits.startswith("6262"):
            digits = "62" + digits[4:]
        elif digits.startswith("0"):
            digits = "62" + digits[1:]
        elif not digits.startswith("62"):
            if stripped.startswith("+"):
                pass
            else:
                return None
        if digits.startswith("62"):
            if len(digits) < 10 or len(digits) > 15:
                return None
            is_mobile = digits.startswith("628")
            formatted = (
                f"+{digits[:2]} {digits[2:5]}-{digits[5:9]}-{digits[9:]}"
                if len(digits) >= 10
                else f"+{digits}"
            )
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": formatted,
                "is_mobile": is_mobile,
                "operator": "ID Mobile" if is_mobile else "ID Landline",
            }

    if ctry_low in ("uk", "gb", "united kingdom", "great britain") or (
        digits.startswith("44") and len(digits) in (11, 12, 13)
    ):
        if digits.startswith("440"):
            digits = "44" + digits[3:]
        elif digits.startswith("0"):
            digits = "44" + digits[1:]
        if digits.startswith("44") and 11 <= len(digits) <= 13:
            is_mobile = digits.startswith("447")
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": f"+44 {digits[2:6]} {digits[6:]}",
                "is_mobile": is_mobile,
                "operator": "UK Mobile" if is_mobile else "UK Landline",
            }

    if ctry_low in ("usa", "us", "united states", "canada", "ca") or (
        mkt == "EN" and len(digits) == 10 and not digits.startswith("0")
    ):
        if len(digits) == 10:
            digits = "1" + digits
        if digits.startswith("1") and len(digits) == 11:
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": f"+1 ({digits[1:4]}) {digits[4:7]}-{digits[7:11]}",
                "is_mobile": True,
                "operator": "US/CA",
            }

    if ctry_low in ("singapore", "sg"):
        if len(digits) == 8:
            digits = "65" + digits
        if digits.startswith("65") and len(digits) == 10:
            is_mobile = digits[2] in ("8", "9")
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": f"+65 {digits[2:6]} {digits[6:10]}",
                "is_mobile": is_mobile,
                "operator": "SG Mobile" if is_mobile else "SG Landline",
            }

    if ctry_low in ("australia", "au"):
        if digits.startswith("0"):
            digits = "61" + digits[1:]
        if digits.startswith("61") and len(digits) == 11:
            is_mobile = digits.startswith("614")
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": f"+61 {digits[2:5]} {digits[5:8]} {digits[8:11]}",
                "is_mobile": is_mobile,
                "operator": "AU Mobile" if is_mobile else "AU Landline",
            }

    # Auto-detect UA numbers when market wasn't explicitly set to UA
    if digits.startswith("380") and len(digits) == 12:
        return normalize_ua_phone(f"+{digits}", mobile_only=mobile_only_ua)

    # Generic E.164 international fallback (for Google Maps worldwide)
    if 8 <= len(digits) <= 15:
        if stripped.startswith("+") or len(digits) >= 10:
            return {
                "phone": f"+{digits}",
                "digits": digits,
                "formatted": f"+{digits}",
                "is_mobile": True,
                "operator": ctry or "Intl",
            }

    return None


def normalize_email(raw: str) -> str:
    """Clean and validate basic email syntax; returns '' if invalid or junk."""
    if not raw:
        return ""
    value = clean_text(raw, 200).lower()
    if value.startswith("mailto:"):
        value = value[7:].split("?", 1)[0].strip()
    if not EMAIL_RE.match(value):
        return ""
    local, domain = value.split("@", 1)
    if any(local.startswith(p) for p in JUNK_EMAIL_PREFIXES):
        return ""
    if domain in JUNK_EMAIL_DOMAINS:
        return ""
    if any(domain.endswith(ext) for ext in ASSET_EXTENSIONS):
        return ""
    return value


def is_clean_email_syntax(email: str) -> tuple[bool, str]:
    """Validate email syntax and filter junk/asset addresses."""
    norm = (email or "").strip().lower()
    if not EMAIL_RE.match(norm):
        return False, "bad_syntax"
    local, domain = norm.split("@", 1)
    if local in JUNK_EMAIL_PREFIXES or domain in JUNK_EMAIL_DOMAINS:
        return False, "junk_address"
    if any(domain.endswith(ext) for ext in ASSET_EXTENSIONS):
        return False, "asset_filename"
    return True, "ok"


def normalize_telegram(raw: str) -> str:
    """Normalize a Telegram handle or t.me link into '@username' or ''."""
    if not raw:
        return ""
    val = clean_text(raw, 120)
    m = _TELEGRAM_RE.search(val)
    if m:
        handle = m.group(1)
        if handle.lower() not in {"share", "joinchat", "addstickers", "proxy"}:
            return f"@{handle}"
    if re.fullmatch(r"@?[A-Za-z0-9_]{3,64}", val):
        return val if val.startswith("@") else f"@{val}"
    return ""


def normalize_website_url(raw: str) -> str:
    """Return normalized http(s) URL or '' if empty/invalid scheme."""
    val = clean_text(raw, 500)
    if not val:
        return ""
    low = val.lower()
    if low.startswith(("mailto:", "tel:", "javascript:", "data:", "/")):
        return ""
    if not low.startswith(("http://", "https://")):
        val = f"https://{val}"
    parsed = urlparse(val)
    host = (parsed.hostname or "").lower().strip(".")
    if not host or "." not in host:
        return ""
    return val


def is_social_or_free_domain(url: str) -> bool:
    """Return True if URL points to social media, directory, or free page builder."""
    if not url:
        return False
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.hostname or "").lower().lstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return False
    for dom in SOCIAL_OR_FREE_DOMAINS:
        if host == dom or host.endswith(f".{dom}"):
            return True
    return False


def classify_website(urls: list[str] | str) -> tuple[str, str]:
    """Return (site_status, primary_url) among no_site / social_only / has_site."""
    if isinstance(urls, str):
        candidates = [urls]
    else:
        candidates = list(urls or [])

    real_sites: list[str] = []
    social_sites: list[str] = []
    for raw in candidates:
        url = normalize_website_url(raw)
        if not url:
            continue
        if is_social_or_free_domain(url):
            social_sites.append(url)
        else:
            real_sites.append(url)

    if real_sites:
        return "has_site", real_sites[0]
    if social_sites:
        return "social_only", social_sites[0]
    return "no_site", ""


def normalize_city(raw_city: str, market: str = "UA") -> str:
    """Clean and normalize city name."""
    c = clean_text(raw_city, 80)
    c = re.sub(r"^(?:г\.|м\.|с\.|смт)\s*", "", c, flags=re.I).strip(" ,.-")
    if len(c) <= 2 or c.lower() in {"с", "м", "смт", "село", "місто", "обл", "р-н"}:
        return ""
    if (market or "").upper() == "UA":
        low = c.lower()
        if low in CITY_NORMALIZE_UA:
            return CITY_NORMALIZE_UA[low]
        head = c.split(",")[0].strip()
        if head.lower() in CITY_NORMALIZE_UA:
            return CITY_NORMALIZE_UA[head.lower()]
        return head[:48]
    return c[:60]


def extract_ua_city_from_address(address: str) -> str:
    """Extract city after 'м.' or 'г.' from a Ukrainian postal address."""
    clean = clean_text(address, 250)
    if not clean:
        return ""
    m = re.search(r"(?:^|[,\s])(?:м|г)\.\s*([^,;\n\r]+)", clean, re.I)
    if not m:
        return ""
    city = re.sub(r"\s*\([^)]*\)\s*", " ", m.group(1)).strip(" .,-")
    return normalize_city(city, market="UA")


def infer_market(
    *, market: str = "", country: str = "", phone: str = "", city: str = ""
) -> str:
    """Infer market code ('UA', 'EN', 'ID', 'OTHER') from explicit market, country, or phone."""
    mkt = (market or "").strip().upper()
    if mkt in {"UA", "EN", "ID", "OTHER"}:
        return mkt
    ctry = (country or "").strip().lower()
    if ctry in {"ukraine", "ua", "україна", "украина"}:
        return "UA"
    if ctry in {"indonesia", "id", "bali", "jakarta"}:
        return "ID"
    if ctry in {
        "uk",
        "gb",
        "united kingdom",
        "usa",
        "us",
        "united states",
        "canada",
        "singapore",
        "sg",
        "australia",
        "au",
        "ireland",
        "new zealand",
    }:
        return "EN"
    digits = re.sub(r"\D+", "", phone or "")
    if digits.startswith("380"):
        return "UA"
    if digits.startswith("62"):
        return "ID"
    if digits.startswith(("44", "1", "65", "61")):
        return "EN"
    if city and re.search(r"[а-яіїєґ]", city, re.I):
        return "UA"
    return "EN"


def build_dedup_key(
    *,
    phone: str = "",
    email: str = "",
    place_id: str = "",
    company_name: str = "",
    city: str = "",
    source: str = "",
) -> str:
    """Build deterministic deduplication key prioritizing phone > email > place_id > company+city."""
    digits = re.sub(r"\D+", "", phone or "")
    if len(digits) >= 8:
        return f"phone:{digits}"
    clean_mail = (email or "").strip().lower()
    if clean_mail and "@" in clean_mail:
        return f"email:{clean_mail}"
    pid = (place_id or "").strip()
    if pid:
        return f"place:{pid}"
    raw_sig = f"{(source or '').strip().lower()}|{(company_name or '').strip().lower()}|{(city or '').strip().lower()}"
    digest = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:24]
    return f"hash:{digest}"


def csv_safe_cell(value: Any) -> str:
    """Neutralize CSV formula injection (Excel/Sheets) on cell values."""
    if value is None:
        return ""
    text = str(value).replace("\x00", "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text
