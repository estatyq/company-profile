"""Unified B2B lead collectors: Google Maps (Places API New + Overpass OSM), Rieltor.ua + ASNU.net, UA-Region KVED, Hotfrog."""

from __future__ import annotations

import html as html_lib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .normalize import (
    classify_website,
    clean_text,
    extract_ua_city_from_address,
    infer_market,
    normalize_city,
    normalize_email,
    normalize_phone,
    normalize_ua_phone,
)
from .signals import audit_website

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# ---------------- Preset Catalogs ----------------

RIELTOR_CITY_URLS: dict[str, str] = {
    "Харьков": "https://rieltor.ua/harkov/flats-sale/",
    "Киев": "https://rieltor.ua/flats-sale/",
    "Днепр": "https://rieltor.ua/dnepr/flats-sale/",
    "Одесса": "https://rieltor.ua/odessa/flats-sale/",
    "Львов": "https://rieltor.ua/lvov/flats-sale/",
}

UA_REGION_KVED_PRESETS: dict[str, str] = {
    "68.31": "Агентство нерухомості",
    "45.20": "СТО та автосервіси",
    "86.23": "Стоматології та клініки",
    "96.02": "Салони краси",
    "43.39": "Будівництво та ремонт",
    "31.09": "Меблі на замовлення",
    "69.10": "Юристи та бухгалтерія",
}

HOTFROG_TARGETS: tuple[tuple[str, str, str, str], ...] = (
    # EN — UK
    ("EN", "UK", "Auto Repair", "https://www.hotfrog.co.uk/search/gb/auto-repair"),
    ("EN", "UK", "Plumbing & Heating", "https://www.hotfrog.co.uk/search/gb/plumbers"),
    ("EN", "UK", "Construction & Roofing", "https://www.hotfrog.co.uk/search/gb/construction"),
    ("EN", "UK", "Dental & Medical", "https://www.hotfrog.co.uk/search/gb/dentist"),
    ("EN", "UK", "Cleaning Services", "https://www.hotfrog.co.uk/search/gb/cleaning"),
    ("EN", "UK", "Beauty & Spa", "https://www.hotfrog.co.uk/search/gb/beauty-salon"),
    ("EN", "UK", "Landscaping", "https://www.hotfrog.co.uk/search/gb/landscaping"),
    ("EN", "UK", "Moving & Logistics", "https://www.hotfrog.co.uk/search/gb/removals"),
    ("EN", "UK", "Accounting & Legal", "https://www.hotfrog.co.uk/search/gb/accountants"),
    ("EN", "UK", "Restaurants & Catering", "https://www.hotfrog.co.uk/search/gb/catering"),
    # EN — USA
    ("EN", "USA", "Auto Repair", "https://www.hotfrog.com/search/us/auto-repair"),
    ("EN", "USA", "Plumbing & Heating", "https://www.hotfrog.com/search/us/plumbing"),
    ("EN", "USA", "Construction & Roofing", "https://www.hotfrog.com/search/us/roofing"),
    ("EN", "USA", "Dental & Medical", "https://www.hotfrog.com/search/us/dentist"),
    ("EN", "USA", "Cleaning Services", "https://www.hotfrog.com/search/us/cleaning"),
    ("EN", "USA", "Beauty & Spa", "https://www.hotfrog.com/search/us/beauty-salon"),
    ("EN", "USA", "Landscaping", "https://www.hotfrog.com/search/us/landscaping"),
    ("EN", "USA", "Moving & Logistics", "https://www.hotfrog.com/search/us/moving"),
    ("EN", "USA", "Accounting & Legal", "https://www.hotfrog.com/search/us/accounting"),
    ("EN", "USA", "Restaurants & Catering", "https://www.hotfrog.com/search/us/catering"),
    # EN — Singapore & Australia
    ("EN", "Singapore", "Cleaning Services", "https://www.hotfrog.sg/search/sg/cleaning"),
    ("EN", "Singapore", "Construction & Renovation", "https://www.hotfrog.sg/search/sg/renovation"),
    ("EN", "Singapore", "Dental & Medical", "https://www.hotfrog.sg/search/sg/dental"),
    ("EN", "Singapore", "Moving & Logistics", "https://www.hotfrog.sg/search/sg/logistics"),
    ("EN", "Australia", "Plumbing & Heating", "https://www.hotfrog.com.au/search/au/plumber"),
    ("EN", "Australia", "Dental & Medical", "https://www.hotfrog.com.au/search/au/dentist"),
    ("EN", "Australia", "Cleaning Services", "https://www.hotfrog.com.au/search/au/cleaning"),
    # ID — Indonesia / Bali / Jakarta
    ("ID", "Indonesia", "Klinik & Dental", "https://www.hotfrog.co.id/search/id/klinik"),
    ("ID", "Indonesia", "Bengkel & Otomotif", "https://www.hotfrog.co.id/search/id/bengkel"),
    ("ID", "Indonesia", "Kontraktor & Renovasi", "https://www.hotfrog.co.id/search/id/kontraktor"),
    ("ID", "Indonesia", "Salon, Spa & Beauty", "https://www.hotfrog.co.id/search/id/salon"),
    ("ID", "Indonesia", "Tour, Travel & Rental", "https://www.hotfrog.co.id/search/id/travel"),
    ("ID", "Indonesia", "Furniture & Interior", "https://www.hotfrog.co.id/search/id/furniture"),
    ("ID", "Indonesia", "Restoran & Katering", "https://www.hotfrog.co.id/search/id/restoran"),
    ("ID", "Indonesia", "Laundry & Cleaning", "https://www.hotfrog.co.id/search/id/laundry"),
    ("ID", "Indonesia", "Logistik & Ekspedisi", "https://www.hotfrog.co.id/search/id/ekspedisi"),
    ("ID", "Indonesia", "Konsultan & Jasa", "https://www.hotfrog.co.id/search/id/jasa"),
    ("ID", "Indonesia", "Bali Businesses", "https://www.hotfrog.co.id/search/id/bali"),
    ("ID", "Indonesia", "Jakarta Businesses", "https://www.hotfrog.co.id/search/id/jakarta"),
)

_OSM_TAG_RULES: tuple[tuple[re.Pattern[str], list[tuple[str, str]]], ...] = (
    (re.compile(r"(сто|автосерв|auto|car|garage|bengkel|mechanic|tire|шиномонтаж)", re.I), [("shop", "car_repair"), ("amenity", "car_wash")]),
    (re.compile(r"(стоматолог|dent|клиник|клінік|clinic|medical|klinik|doctor|vet|ветеринар)", re.I), [("amenity", "dentist"), ("amenity", "clinic"), ("amenity", "doctors"), ("amenity", "veterinary")]),
    (re.compile(r"(салон|красот|краси|beauty|barber|hair|spa|nail|маникюр|манікюр)", re.I), [("shop", "beauty"), ("shop", "hairdresser"), ("leisure", "spa")]),
    (re.compile(r"(нерухом|недвиж|рієлт|риелт|real\s*estate|property|realtor|estate)", re.I), [("office", "estate_agent")]),
    (re.compile(r"(ресторан|кафе|coffee|restaurant|cafe|bakery|пекарн|пицц|піц|sushi|katering|restoran)", re.I), [("amenity", "restaurant"), ("amenity", "cafe"), ("shop", "bakery")]),
    (re.compile(r"(юрист|адвокат|нотариус|нотаріус|lawyer|legal|account|бухгалтер)", re.I), [("office", "lawyer"), ("office", "accountant"), ("office", "notary")]),
    (re.compile(r"(строит|будів|ремонт|plumb|roof|electric|hvac|kontraktor|construction|сантех)", re.I), [("craft", "builder"), ("craft", "plumber"), ("craft", "electrician"), ("craft", "hvac"), ("office", "construction_company")]),
    (re.compile(r"(мебел|мебл|furniture|interior|дизайн)", re.I), [("shop", "furniture"), ("craft", "carpenter"), ("shop", "interior_decoration")]),
    (re.compile(r"(отель|готел|hotel|villa|hostel|travel|тур|rental)", re.I), [("tourism", "hotel"), ("tourism", "guest_house"), ("shop", "travel_agency")]),
    (re.compile(r"(фитнес|фітнес|gym|fitness|sport|yoga)", re.I), [("leisure", "fitness_centre"), ("leisure", "sports_centre")]),
    (re.compile(r"(клининг|клінінг|clean|laundry|химчист|хімчист)", re.I), [("shop", "laundry"), ("shop", "dry_cleaning"), ("craft", "cleaning")]),
)

_NON_AGENCY_RE = re.compile(
    r"(оціночн|оценочн|юридичн\w*\s+компан|експертне\s+бюро|адвокат|бухгалтер|аудитор)",
    re.I,
)
_UA_CARD_SPLIT_RE = re.compile(r'<div[^>]+class=["\']cart-company-lg\b[^>]*>', re.I)
_UA_TITLE_RE = re.compile(r'cart-company-lg__title[^>]*>\s*<a[^>]*>(.*?)</a>', re.S | re.I)
_UA_ADDRESS_RE = re.compile(r'#pin["\']\s*></use></svg>\s*<span[^>]*>(.*?)</span>', re.S | re.I)
_UA_GLOBE_RE = re.compile(r'#globe["\']\s*></use></svg>\s*<span[^>]*>(.*?)</span>', re.S | re.I)
_TEL_RE = re.compile(r'href=["\']tel:([^"\' >]+)["\']', re.I)
_MAIL_RE = re.compile(r'href=["\']mailto:([^"\' >?]+)["\']', re.I)
_HREF_RE = re.compile(r'href=["\']([^"\' >]+)["\']', re.I)


def _http_get(
    url: str,
    *,
    timeout: float = 12.0,
    headers: dict[str, str] | None = None,
) -> str:
    hdrs = {
        "User-Agent": DEFAULT_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,id;q=0.7",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    *,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    hdrs = {
        "User-Agent": DEFAULT_UA,
        "Content-Type": "application/json; charset=utf-8",
    }
    if headers:
        hdrs.update(headers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _maybe_audit(
    item: dict[str, Any],
    *,
    audit_sites: bool,
    extract_emails: bool = True,
) -> dict[str, Any] | None:
    if not audit_sites:
        return None
    website = (item.get("website") or "").strip()
    if not website:
        return None
    audit = audit_website(website, timeout=5.5)
    if not extract_emails:
        audit["extracted_email"] = ""
    return audit


# ---------------- 1. Google Maps (Places API New + Overpass OSM) ----------------


def parse_google_places_response(
    payload: dict[str, Any],
    *,
    query: str = "",
    city: str = "",
    country: str = "",
    market: str = "",
) -> list[dict[str, Any]]:
    """Parse Google Places API (New) searchText JSON response into normalized prospect dicts."""
    places = payload.get("places") or []
    results: list[dict[str, Any]] = []
    for place in places:
        if not isinstance(place, dict):
            continue
        display_name = place.get("displayName")
        name = (
            display_name.get("text", "")
            if isinstance(display_name, dict)
            else str(display_name or "")
        )
        name = clean_text(name, 180)
        if not name:
            continue

        address = clean_text(place.get("formattedAddress"), 260)
        raw_phone = str(
            place.get("internationalPhoneNumber")
            or place.get("nationalPhoneNumber")
            or ""
        ).strip()
        eff_market = infer_market(
            market=market, country=country, phone=raw_phone, city=city or address
        )
        website = str(place.get("websiteUri") or "").strip()
        site_status, norm_web = classify_website(website)

        primary_type = place.get("primaryTypeDisplayName")
        niche = (
            clean_text(primary_type.get("text"), 100)
            if isinstance(primary_type, dict)
            else clean_text(query, 100)
        ) or clean_text(query, 100)

        reviews = place.get("reviews") or []
        snippets: list[str] = []
        for rev in reviews[:8]:
            if not isinstance(rev, dict):
                continue
            txt_obj = rev.get("originalText") or rev.get("text") or {}
            txt = txt_obj.get("text", "") if isinstance(txt_obj, dict) else str(txt_obj)
            txt_clean = clean_text(txt, 320)
            if txt_clean:
                snippets.append(txt_clean)

        results.append(
            {
                "company_name": name,
                "source": "google_maps",
                "market": eff_market,
                "country": country,
                "city": city or extract_ua_city_from_address(address) or "",
                "address": address,
                "niche": niche,
                "phone": raw_phone,
                "website": norm_web,
                "site_status": site_status,
                "rating": place.get("rating"),
                "reviews_count": place.get("userRatingCount") or 0,
                "reviews_sample": " | ".join(snippets),
                "place_id": clean_text(place.get("id"), 140),
                "maps_url": str(place.get("googleMapsUri") or "").strip(),
            }
        )
    return results


def parse_overpass_response(
    payload: dict[str, Any],
    *,
    query: str = "",
    city: str = "",
    country: str = "",
    market: str = "",
) -> list[dict[str, Any]]:
    """Parse Overpass API JSON elements into prospect dicts."""
    elements = payload.get("elements") or []
    results: list[dict[str, Any]] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        tags = el.get("tags") or {}
        if not isinstance(tags, dict):
            continue
        name = clean_text(tags.get("name") or tags.get("name:en") or tags.get("brand"), 180)
        if not name:
            continue

        raw_phone = str(
            tags.get("phone")
            or tags.get("contact:phone")
            or tags.get("contact:mobile")
            or tags.get("mobile")
            or ""
        ).strip()
        if ";" in raw_phone:
            raw_phone = raw_phone.split(";", 1)[0].strip()

        raw_email = str(tags.get("email") or tags.get("contact:email") or "").strip()
        if ";" in raw_email:
            raw_email = raw_email.split(";", 1)[0].strip()

        raw_web = str(
            tags.get("website")
            or tags.get("contact:website")
            or tags.get("url")
            or tags.get("contact:facebook")
            or tags.get("contact:instagram")
            or ""
        ).strip()
        site_status, norm_web = classify_website(raw_web)

        addr_parts = [
            tags.get("addr:city") or city,
            tags.get("addr:street") or "",
            tags.get("addr:housenumber") or "",
        ]
        address = ", ".join(clean_text(p, 80) for p in addr_parts if clean_text(p, 80))
        el_city = clean_text(tags.get("addr:city"), 60) or city

        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        maps_url = (
            f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
            if lat is not None and lon is not None
            else ""
        )
        eff_market = infer_market(
            market=market, country=country, phone=raw_phone, city=el_city
        )
        niche = (
            clean_text(query, 100)
            or clean_text(
                tags.get("amenity") or tags.get("shop") or tags.get("office") or tags.get("craft"),
                80,
            )
        )

        results.append(
            {
                "company_name": name,
                "source": "overpass",
                "market": eff_market,
                "country": country,
                "city": el_city,
                "address": address,
                "niche": niche,
                "phone": raw_phone,
                "email": normalize_email(raw_email),
                "website": norm_web,
                "site_status": site_status,
                "place_id": f"osm:{el.get('type', 'node')}:{el.get('id', '')}",
                "maps_url": maps_url,
            }
        )
    return results


def _resolve_osm_tags(query: str) -> list[tuple[str, str]]:
    for pattern, pairs in _OSM_TAG_RULES:
        if pattern.search(query or ""):
            return pairs
    return [("shop", ""), ("amenity", ""), ("office", ""), ("craft", "")]


def _geocode_city_bbox(city: str, country: str) -> tuple[float, float, float, float]:
    q = f"{city}, {country}".strip(", ")
    if not q:
        raise ValueError("City is required for Overpass/OpenStreetMap search")
    url = (
        "https://nominatim.openstreetmap.org/search?"
        + urllib.parse.urlencode({"format": "json", "limit": "1", "q": q})
    )
    raw = _http_get(
        url,
        timeout=12.0,
        headers={"User-Agent": "xCombineLeadgenHub/1.0 (+https://xcombine.xyz)"},
    )
    rows = json.loads(raw)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Nominatim could not geocode '{q}'")
    bb = rows[0].get("boundingbox") or []
    if len(bb) != 4:
        raise RuntimeError(f"Invalid boundingbox returned for '{q}'")
    south, north, west, east = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
    # Clamp giant bounding boxes to ~0.25 deg radius around center to avoid Overpass timeouts
    if (north - south) > 0.6:
        mid_lat = (north + south) / 2.0
        south, north = mid_lat - 0.25, mid_lat + 0.25
    if (east - west) > 0.8:
        mid_lon = (east + west) / 2.0
        west, east = mid_lon - 0.35, mid_lon + 0.35
    return south, west, north, east


def scrape_google_maps(
    params: dict[str, Any],
    *,
    api_key: str = "",
    stop_event: threading.Event | None = None,
    log_cb: Callable[[str], None] = lambda _m: None,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Collect businesses via Google Places API (New) or zero-key Overpass/OSM fallback."""
    query = clean_text(params.get("query") or params.get("niche") or "", 120)
    city = clean_text(params.get("city") or "", 80)
    country = clean_text(params.get("country") or "", 64)
    market = clean_text(params.get("market") or "", 16).upper()
    if market == "AUTO":
        market = ""
    mode = clean_text(params.get("mode") or "auto", 32).lower()
    limit = max(1, min(int(params.get("limit") or 30), 200))
    audit_sites = bool(params.get("audit_sites", False))
    extract_emails = bool(params.get("extract_emails", True))

    if not query and not city:
        raise ValueError("Specify at least 'query' or 'city' for Google Maps collector")

    use_google = mode == "google_places" or (mode == "auto" and bool(api_key))
    if mode == "google_places" and not api_key:
        raise RuntimeError("GOOGLE_PLACES_API_KEY is not configured; switch mode to 'auto' or 'overpass'")

    raw_items: list[dict[str, Any]] = []

    if use_google:
        text_query = " ".join(part for part in (query, city, country) if part).strip()
        log_cb(f"Google Places API (New): searching '{text_query}' (limit={limit})")
        url = "https://places.googleapis.com/v1/places:searchText"
        field_mask = (
            "places.id,places.displayName,places.formattedAddress,"
            "places.nationalPhoneNumber,places.internationalPhoneNumber,"
            "places.websiteUri,places.rating,places.userRatingCount,"
            "places.googleMapsUri,places.primaryTypeDisplayName,places.reviews,nextPageToken"
        )
        page_token: str | None = None
        pages = 0
        while len(raw_items) < limit and pages < 5:
            if stop_event and stop_event.is_set():
                log_cb("Stopped by user")
                break
            body: dict[str, Any] = {
                "textQuery": text_query,
                "pageSize": min(20, limit - len(raw_items)),
            }
            if page_token:
                body["pageToken"] = page_token
            resp_json = _http_post_json(
                url,
                body,
                timeout=15.0,
                headers={
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": field_mask,
                },
            )
            batch = parse_google_places_response(
                resp_json, query=query, city=city, country=country, market=market
            )
            raw_items.extend(batch)
            pages += 1
            log_cb(f"Google Places page {pages}: +{len(batch)} places (total={len(raw_items)})")
            page_token = resp_json.get("nextPageToken")
            if not page_token or not batch:
                break
            time.sleep(0.5)
    else:
        log_cb(f"Overpass/OSM fallback (zero-key): geocoding '{city} {country}'...")
        south, west, north, east = _geocode_city_bbox(city or query, country)
        bbox = f"{south:.5f},{west:.5f},{north:.5f},{east:.5f}"
        tag_pairs = _resolve_osm_tags(query)
        clauses: list[str] = []
        for k, v in tag_pairs:
            if v:
                clauses.append(f'nwr["{k}"="{v}"]["name"]({bbox});')
            else:
                safe_q = re.sub(r'["\\]', "", query)[:40]
                if safe_q:
                    clauses.append(f'nwr["{k}"]["name"~"{safe_q}",i]({bbox});')
                else:
                    clauses.append(f'nwr["{k}"]["name"]({bbox});')

        overpass_ql = (
            f"[out:json][timeout:25];(" + "".join(clauses) + f");out center {min(limit * 3, 250)};"
        )
        mirrors = (
            "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
        )
        payload_data: dict[str, Any] | None = None
        last_err = ""
        for endpoint in mirrors:
            if stop_event and stop_event.is_set():
                break
            try:
                req = urllib.request.Request(
                    endpoint,
                    data=urllib.parse.urlencode({"data": overpass_ql}).encode("utf-8"),
                    headers={
                        "User-Agent": "xCombineLeadgenHub/1.0 (+https://xcombine.xyz)",
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=28) as resp:
                    payload_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    break
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                log_cb(f"Overpass mirror {endpoint} failed: {exc}")

        if payload_data is None:
            raise RuntimeError(f"Overpass query failed: {last_err}")

        raw_items = parse_overpass_response(
            payload_data, query=query, city=city, country=country, market=market
        )[:limit]
        log_cb(f"Overpass/OSM returned {len(raw_items)} businesses")

    output: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for item in raw_items[:limit]:
        if stop_event and stop_event.is_set():
            break
        audit = _maybe_audit(item, audit_sites=audit_sites, extract_emails=extract_emails)
        output.append((item, audit))
    return output


# ---------------- 2. Ukrainian Realtors (Rieltor.ua + ASNU.net) ----------------


def parse_rieltor_html(city: str, html_text: str) -> list[dict[str, Any]]:
    """Parse Rieltor.ua catalog HTML cards (cleanly ported from crm-mailing/fetch_fresh_realtors.py)."""
    results: list[dict[str, Any]] = []
    parts = re.split(r'<div\s+class=["\']catalog-card-author["\']\s*>', html_text or "")[1:]
    for block in parts:
        end_idx = block.find("catalog-card-container")
        block = block[:end_idx] if end_idx != -1 else block[:5000]

        sub_m = re.search(
            r'<div\s+class=["\']catalog-card-author-subtitle["\'][^>]*>(.*?)</div>\s*</div>',
            block,
            re.S,
        )
        subtitle_txt = clean_text(sub_m.group(1)) if sub_m else ""
        if "власник" in subtitle_txt.lower() or "хозяин" in subtitle_txt.lower():
            continue

        name_m = re.search(
            r'catalog-card-author-title[^>]*>(.*?)</button>', block, re.S
        )
        name = clean_text(name_m.group(1), 140) if name_m else ""

        ag_m = re.search(
            r'data-analytics-event=["\']card-click-agency_name["\'][^>]*>(.*?)</button>',
            block,
            re.S,
        )
        agency = clean_text(ag_m.group(1), 140) if ag_m else ""

        phones_section_m = re.search(
            r'catalog-card-author-phones["\'][^>]*>(.*?)</div>', block, re.S
        )
        search_area = phones_section_m.group(1) if phones_section_m else block
        raw_phones = re.findall(r"tel:(\+?380\d{9})", search_area)

        norm_phones: list[dict[str, Any]] = []
        seen_local: set[str] = set()
        for rp in raw_phones:
            np = normalize_ua_phone(rp, mobile_only=True)
            if np and np["phone"] not in seen_local:
                seen_local.add(np["phone"])
                norm_phones.append(np)

        if not norm_phones:
            continue

        primary = norm_phones[0]
        extras = [p["formatted"] for p in norm_phones[1:]]
        company = f"АН {agency}" if agency else (name or "Рієлтор")
        note_parts = []
        if agency:
            note_parts.append(f"АН {agency}")
        elif "рієлтор" in subtitle_txt.lower() or "риелтор" in subtitle_txt.lower():
            note_parts.append("Рієлтор")
        note_parts.append("Rieltor.ua (актуальні оголошення)")

        results.append(
            {
                "company_name": company,
                "contact_name": name or "Рієлтор",
                "source": "rieltor_ua",
                "market": "UA",
                "country": "Ukraine",
                "city": normalize_city(city, market="UA") or city,
                "niche": "Рієлтори та АН",
                "phone": primary["phone"],
                "phone_formatted": primary["formatted"],
                "extra_phones": extras,
                "is_mobile": True,
                "operator": primary["operator"],
                "site_status": "no_site",
                "offer_track": "real_estate_crm",
                "notes": " · ".join(note_parts),
            }
        )
    return results


def parse_asnu_html(html_text: str) -> list[dict[str, Any]]:
    """Parse ASNU.net certified realtors HTML table (cleanly ported from fetch_fresh_realtors.py)."""
    results: list[dict[str, Any]] = []
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html_text or "", re.S)
    for tr in trs:
        if "contact-phone" not in tr:
            continue

        name_m = re.search(r'<h2\s+class=["\']ctitle["\']>\s*<a[^>]*>(.*?)</a>', tr, re.S)
        name = clean_text(name_m.group(1), 140) if name_m else ""

        ag_m = re.search(r'/companies/\d+/"[^>]*>(.*?)</a>', tr, re.S)
        agency = clean_text(ag_m.group(1), 140) if ag_m else ""

        phone_m = re.search(r'class=["\']contact-phone["\'][^>]*>(.*?)</span>', tr, re.S)
        raw_phone = clean_text(phone_m.group(1)) if phone_m else ""
        np = normalize_ua_phone(raw_phone, mobile_only=True)
        if not np:
            continue

        city = ""
        td_m = re.search(r'<td\s+class=["\']listing-td["\'][^>]*>(.*?)</td>', tr, re.S)
        if td_m:
            ps = re.findall(r"<p[^>]*>(.*?)</p>", td_m.group(1), re.S)
            for p_raw in reversed(ps):
                txt = clean_text(p_raw)
                if not txt:
                    continue
                if any(prefix in txt.lower() for prefix in ("г.", "м.", "смт", "с.")) or (
                    len(txt) <= 30
                    and "@" not in txt
                    and ".ua" not in txt
                    and ".com" not in txt
                    and "+" not in txt
                ):
                    city = normalize_city(txt, market="UA")
                    break

        date_m = re.search(
            r'<td\s+class=["\']listing-date["\'][^>]*>\s*(\d{4}-\d{2}-\d{2})', tr
        )
        last_date = date_m.group(1) if date_m else ""

        obj_m = re.search(r"Об'єктів</a>:\s*(\d+)", tr)
        obj_cnt = int(obj_m.group(1)) if obj_m else 0

        is_recent = last_date >= "2023-01-01"
        if not is_recent and obj_cnt == 0:
            continue

        note_parts = []
        if agency:
            note_parts.append(agency)
        if obj_cnt:
            note_parts.append(f"Об'єктів: {obj_cnt}")
        if last_date:
            note_parts.append(f"Оновл: {last_date}")
        note_parts.append("АФНУ (asnu.net)")

        results.append(
            {
                "company_name": agency or name or "Член АФНУ",
                "contact_name": name or "Член АФНУ",
                "source": "asnu_net",
                "market": "UA",
                "country": "Ukraine",
                "city": city or "Україна",
                "niche": "Рієлтори АФНУ",
                "phone": np["phone"],
                "phone_formatted": np["formatted"],
                "extra_phones": [],
                "is_mobile": True,
                "operator": np["operator"],
                "site_status": "no_site",
                "offer_track": "real_estate_crm",
                "notes": " · ".join(note_parts),
            }
        )
    return results


def scrape_realtors_ua(
    params: dict[str, Any],
    *,
    stop_event: threading.Event | None = None,
    log_cb: Callable[[str], None] = lambda _m: None,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Scrape fresh Ukrainian realtors from Rieltor.ua and ASNU.net without hardcoded paths."""
    raw_cities = params.get("cities")
    if isinstance(raw_cities, str):
        selected_cities = [c.strip() for c in raw_cities.split(",") if c.strip()]
    elif isinstance(raw_cities, list):
        selected_cities = [str(c).strip() for c in raw_cities if str(c).strip()]
    else:
        selected_cities = list(RIELTOR_CITY_URLS.keys())

    # Normalize aliases (Київ -> Киев, Харків -> Харьков, etc.)
    targets: list[tuple[str, str]] = []
    for c in selected_cities:
        norm = normalize_city(c, market="UA") or c
        if norm in RIELTOR_CITY_URLS:
            targets.append((norm, RIELTOR_CITY_URLS[norm]))
    if not targets:
        targets = list(RIELTOR_CITY_URLS.items())

    pages_per_city = max(1, min(int(params.get("pages_per_city") or 2), 10))
    include_asnu = bool(params.get("include_asnu", True))
    asnu_pages = max(1, min(int(params.get("asnu_pages") or 6), 60))
    limit = max(1, min(int(params.get("limit") or 60), 500))

    collected: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    consecutive_429 = 0

    for city, base_url in targets:
        if len(collected) >= limit or consecutive_429 >= 2:
            break
        if stop_event and stop_event.is_set():
            break
        for page in range(1, pages_per_city + 1):
            if len(collected) >= limit or (stop_event and stop_event.is_set()):
                break
            url = base_url if page == 1 else f"{base_url}?page={page}"
            try:
                html_text = _http_get(url, timeout=10.0)
                items = parse_rieltor_html(city, html_text)
                for it in items:
                    collected.append((it, None))
                consecutive_429 = 0
                log_cb(f"Rieltor.ua [{city}] p.{page}: +{len(items)} contacts")
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    consecutive_429 += 1
                    log_cb(f"Rieltor.ua rate-limited (429) on {city} p.{page}")
                    break
                log_cb(f"Rieltor.ua HTTP {exc.code} on {city} p.{page}")
            except Exception as exc:  # noqa: BLE001
                log_cb(f"Rieltor.ua error on {city} p.{page}: {exc}")
            time.sleep(0.8)

    if include_asnu and len(collected) < limit:
        for page_idx in range(asnu_pages):
            if len(collected) >= limit or (stop_event and stop_event.is_set()):
                break
            ofs = page_idx * 15
            url = (
                "https://www.asnu.net/users/index/cat=1/asnu=1/"
                if ofs == 0
                else f"https://www.asnu.net/users/index/cat=1/asnu=1/ofs={ofs}"
            )
            try:
                html_text = _http_get(url, timeout=10.0)
                items = parse_asnu_html(html_text)
                for it in items:
                    collected.append((it, None))
                log_cb(f"ASNU.net ofs={ofs}: +{len(items)} contacts")
                if not items:
                    break
            except Exception as exc:  # noqa: BLE001
                log_cb(f"ASNU.net error ofs={ofs}: {exc}")
            time.sleep(0.35)

    return collected[:limit]


# ---------------- 3. UA-Region KVED Scraper ----------------


def parse_ua_region_html(
    html_text: str,
    *,
    niche: str = "Агентство нерухомості",
    kved: str = "68.31",
) -> list[dict[str, Any]]:
    """Parse cart-company-lg company cards from ua-region.com.ua/kved/{kved}."""
    results: list[dict[str, Any]] = []
    cards = _UA_CARD_SPLIT_RE.split(html_text or "")[1:]
    for card in cards:
        title_m = _UA_TITLE_RE.search(card)
        company_name = clean_text(title_m.group(1), 180) if title_m else ""
        if not company_name:
            continue

        norm_phones: list[dict[str, Any]] = []
        seen_local: set[str] = set()
        for raw_tel in _TEL_RE.findall(card):
            np = normalize_ua_phone(html_lib.unescape(raw_tel), mobile_only=False)
            if np and np["phone"] not in seen_local:
                seen_local.add(np["phone"])
                norm_phones.append(np)
        if not norm_phones:
            continue

        # Sort mobile prefixes above landlines
        norm_phones.sort(key=lambda x: 0 if x["is_mobile"] else 1)
        primary = norm_phones[0]
        extras = [p["formatted"] for p in norm_phones[1:]]

        addr_m = _UA_ADDRESS_RE.search(card)
        address = clean_text(addr_m.group(1), 260) if addr_m else ""
        city = extract_ua_city_from_address(address)

        emails = _MAIL_RE.findall(card)
        email = normalize_email(html_lib.unescape(emails[0])) if emails else ""

        web_urls: list[str] = []
        globe_m = _UA_GLOBE_RE.search(card)
        if globe_m:
            web_urls = [html_lib.unescape(h) for h in _HREF_RE.findall(globe_m.group(1))]
        site_status, site_url = classify_website(web_urls)

        results.append(
            {
                "company_name": company_name,
                "source": "ua_region_kved",
                "market": "UA",
                "country": "Ukraine",
                "city": city,
                "address": address,
                "niche": niche,
                "phone": primary["phone"],
                "phone_formatted": primary["formatted"],
                "extra_phones": extras,
                "is_mobile": primary["is_mobile"],
                "operator": primary["operator"],
                "email": email,
                "website": site_url,
                "site_status": site_status,
                "notes": f"КВЕД {kved} · ua-region.com.ua",
            }
        )
    return results


def scrape_ua_region_kved(
    params: dict[str, Any],
    *,
    stop_event: threading.Event | None = None,
    log_cb: Callable[[str], None] = lambda _m: None,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Scrape Ukrainian B2B companies by KVED code(s) from ua-region.com.ua."""
    custom_kved = clean_text(params.get("custom_kved") or "", 16)
    raw_kved = custom_kved or params.get("kved") or "68.31"
    if isinstance(raw_kved, list):
        kved_list = [clean_text(k, 16) for k in raw_kved if clean_text(k, 16)]
    else:
        kved_list = [k.strip() for k in str(raw_kved).split(",") if k.strip()]

    valid_kveds = [k for k in kved_list if re.fullmatch(r"\d{2}\.\d{1,2}", k)]
    if not valid_kveds:
        raise ValueError("Invalid KVED code (expected format like '68.31' or '45.20')")

    city_filter = clean_text(params.get("city_filter") or params.get("city") or "", 60).lower()
    max_pages = max(1, min(int(params.get("max_pages") or 4), 20))
    limit = max(1, min(int(params.get("limit") or 50), 500))
    exclude_non_agency = bool(params.get("exclude_non_agency", True))
    audit_sites = bool(params.get("audit_sites", False))
    niche_override = clean_text(params.get("niche") or "", 100)

    collected: list[tuple[dict[str, Any], dict[str, Any] | None]] = []

    for kved in valid_kveds:
        if len(collected) >= limit or (stop_event and stop_event.is_set()):
            break
        niche_label = niche_override or UA_REGION_KVED_PRESETS.get(kved, f"КВЕД {kved}")
        base_url = f"https://www.ua-region.com.ua/kved/{kved}"
        for page in range(1, max_pages + 1):
            if len(collected) >= limit or (stop_event and stop_event.is_set()):
                break
            url = base_url if page == 1 else f"{base_url}?start_page={page}"
            try:
                html_text = _http_get(url, timeout=12.0)
                parsed = parse_ua_region_html(html_text, niche=niche_label, kved=kved)
                if not parsed and page > 1:
                    # Fallback pagination style used on some KVED listings
                    html_text = _http_get(f"{base_url}/page-{page}", timeout=12.0)
                    parsed = parse_ua_region_html(html_text, niche=niche_label, kved=kved)
                if not parsed:
                    log_cb(f"UA-Region [{kved}] p.{page}: 0 cards, stopping KVED")
                    break
                added_here = 0
                for item in parsed:
                    if len(collected) >= limit or (stop_event and stop_event.is_set()):
                        break
                    if kved == "68.31" and exclude_non_agency and _NON_AGENCY_RE.search(item["company_name"]):
                        continue
                    if city_filter:
                        hay = f"{item['city']} {item['address']}".lower()
                        if city_filter not in hay:
                            continue
                    audit = _maybe_audit(item, audit_sites=audit_sites)
                    collected.append((item, audit))
                    added_here += 1
                log_cb(f"UA-Region [{kved}] p.{page}: +{added_here} matched")
            except Exception as exc:  # noqa: BLE001
                log_cb(f"UA-Region [{kved}] p.{page} error: {exc}")
                if page == 1 and not collected:
                    raise RuntimeError(f"UA-Region fetch failed for {kved}: {exc}") from exc
                break
            time.sleep(0.5)

    return collected[:limit]


# ---------------- 4. Hotfrog B2B Scraper (EN / ID) ----------------


def _extract_hotfrog_city(raw_addr: str, country: str) -> str:
    if not raw_addr:
        return country
    lines = [p.strip() for p in re.split(r"[\r\n]+", raw_addr) if p.strip()]
    tail = lines[-1] if lines else raw_addr
    tail = re.sub(r"\b\d{4,6}\b", "", tail)
    tail = re.sub(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", "", tail, flags=re.I)
    tail = re.sub(r"\s+", " ", tail).strip(" ,.-")
    if not tail:
        return country
    if country == "Indonesia":
        return tail[:40]
    return f"{country}: {tail[:35]}"


def parse_hotfrog_html(
    market: str, country: str, niche: str, html_text: str
) -> list[dict[str, Any]]:
    """Parse Hotfrog business directory HTML cards (ported from xcombine-leads/fetch_it_leads.py)."""
    results: list[dict[str, Any]] = []
    cards = re.split(r'<div\s+class=["\']surface entity lm_item["\']\s*>', html_text or "")[1:]
    for card in cards:
        title_m = re.search(
            r'<h3\s+class=["\']entity-title[^>]*>\s*<a[^>]*>(.*?)</a>', card, re.S
        )
        name = clean_text(title_m.group(1), 180) if title_m else ""
        if not name:
            continue

        addr_m = re.search(r'entity-address[^>]*>\s*<span>(.*?)</span>', card, re.S)
        raw_addr = html_lib.unescape(addr_m.group(1)) if addr_m else ""
        addr = clean_text(raw_addr, 260)
        city = _extract_hotfrog_city(raw_addr, country)

        tels = _TEL_RE.findall(card)
        parsed_phones: list[dict[str, Any]] = []
        seen_local: set[str] = set()
        for t in tels:
            np = normalize_phone(html_lib.unescape(t), market=market, country=country)
            if np and np["phone"] not in seen_local:
                seen_local.add(np["phone"])
                parsed_phones.append(np)

        if not parsed_phones:
            continue

        parsed_phones.sort(key=lambda x: 0 if x["is_mobile"] else 1)
        primary = parsed_phones[0]
        extras = [p["formatted"] for p in parsed_phones[1:]]

        emails = _MAIL_RE.findall(card)
        email = normalize_email(html_lib.unescape(emails[0])) if emails else ""

        web_urls = re.findall(
            r'<a[^>]+(?:has-icon--website|data-entity-metric=["\']website["\'])[^>]+href=["\']([^"\' >]+)["\']',
            card,
        )
        site_status, site_url = classify_website(web_urls)

        results.append(
            {
                "company_name": name,
                "source": "hotfrog",
                "market": market,
                "country": country,
                "city": city,
                "address": addr,
                "niche": niche,
                "phone": primary["phone"],
                "phone_formatted": primary["formatted"],
                "extra_phones": extras,
                "is_mobile": primary["is_mobile"],
                "operator": primary["operator"],
                "email": email,
                "website": site_url,
                "site_status": site_status,
                "notes": f"Hotfrog ({country})",
            }
        )
    return results


def scrape_hotfrog(
    params: dict[str, Any],
    *,
    stop_event: threading.Event | None = None,
    log_cb: Callable[[str], None] = lambda _m: None,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Scrape B2B leads from Hotfrog across EN (UK/USA/SG/AU) and ID (Indonesia/Bali/Jakarta)."""
    market_filter = clean_text(params.get("market") or "EN", 16).upper()
    country_filter = clean_text(params.get("country") or "", 40).lower()
    niche_filter = clean_text(params.get("niche") or "", 80).lower()
    pages_per_target = max(1, min(int(params.get("pages_per_target") or 2), 5))
    limit = max(1, min(int(params.get("limit") or 50), 500))
    audit_sites = bool(params.get("audit_sites", False))

    targets = [
        t
        for t in HOTFROG_TARGETS
        if (market_filter in ("", "ALL") or t[0] == market_filter)
        and (not country_filter or country_filter in t[1].lower())
        and (not niche_filter or niche_filter in t[2].lower())
    ]
    if not targets:
        targets = [t for t in HOTFROG_TARGETS if market_filter in ("", "ALL") or t[0] == market_filter]

    collected: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for market, country, niche, base_url in targets:
        if len(collected) >= limit or (stop_event and stop_event.is_set()):
            break
        for page in range(1, pages_per_target + 1):
            if len(collected) >= limit or (stop_event and stop_event.is_set()):
                break
            url = base_url if page == 1 else f"{base_url}/{page}"
            try:
                html_text = _http_get(url, timeout=12.0)
                parsed = parse_hotfrog_html(market, country, niche, html_text)
                for item in parsed:
                    if len(collected) >= limit or (stop_event and stop_event.is_set()):
                        break
                    audit = _maybe_audit(item, audit_sites=audit_sites)
                    collected.append((item, audit))
                log_cb(f"Hotfrog [{country}/{niche}] p.{page}: +{len(parsed)} leads")
                if not parsed:
                    break
            except Exception as exc:  # noqa: BLE001
                log_cb(f"Hotfrog [{country}/{niche}] p.{page} warn: {exc}")
                break
            time.sleep(0.35)

    return collected[:limit]
