"""Comprehensive automated test suite for the xCombine Leadgen & Outreach Hub."""

from __future__ import annotations

import csv
import io
import json
import os
import pathlib
import random
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import urllib.error
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as application  # noqa: E402
from leadgen.db import LeadgenDB  # noqa: E402
from leadgen.importer import (  # noqa: E402
    export_prospects,
    import_records_into_db,
    import_workspace_preset,
    parse_import_payload,
)
from leadgen.jobs import JobRunner  # noqa: E402
from leadgen.normalize import (  # noqa: E402
    build_dedup_key,
    classify_website,
    csv_safe_cell,
    extract_ua_city_from_address,
    infer_market,
    is_rf_origin,
    normalize_city,
    normalize_email,
    normalize_phone,
    normalize_telegram,
    normalize_ua_phone,
)
from leadgen.outreach import (  # noqa: E402
    build_telegram_url,
    build_whatsapp_url,
    check_domain_mx,
    check_message_safety,
    enforce_safe_pacing,
    preview_outreach,
    query_doh_records,
    resolve_spintax,
    run_email_campaign,
    send_outreach,
    validate_email_mx,
    validate_template_syntax,
)
from leadgen.scrapers import (  # noqa: E402
    parse_asnu_html,
    parse_google_places_response,
    parse_hotfrog_html,
    parse_overpass_response,
    parse_rieltor_html,
    parse_ua_region_html,
    scrape_google_maps,
    scrape_realtors_ua,
    scrape_ua_region_kved,
)
from leadgen.signals import (  # noqa: E402
    audit_website,
    detect_review_complaints,
    score_prospect,
    validate_public_url,
)


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class _FakeHTTPResponse:
    def __init__(self, payload: bytes, status: int = 200, url: str = "") -> None:
        self._payload = payload
        self.status = status
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size: int = -1) -> bytes:
        return self._payload if size < 0 else self._payload[:size]

    def getcode(self) -> int:
        return self.status

    def geturl(self) -> str:
        return self._url


# ---------------------------------------------------------------------------
# 1. Normalizers, Spintax, Guardrails & Mocked DoH MX
# ---------------------------------------------------------------------------


def test_normalizers_and_rf_rejection() -> None:
    # Strict UA normalization & RF +7 rejection
    ok_ua = normalize_ua_phone("067-123-45-67")
    assert ok_ua is not None
    assert ok_ua["phone"] == "+380671234567"
    assert ok_ua["operator"] == "Kyivstar"
    assert ok_ua["is_mobile"] is True

    ok_ua2 = normalize_ua_phone("8 (050) 555-11-22")
    assert ok_ua2 is not None and ok_ua2["phone"] == "+380505551122" and ok_ua2["operator"] == "Vodafone"

    ok_ua_land = normalize_ua_phone("+380442223344", mobile_only=False)
    assert ok_ua_land is not None and ok_ua_land["is_mobile"] is False
    assert normalize_ua_phone("+380442223344", mobile_only=True) is None

    for bad_rf in ("+7 999 123 45 67", "+74951234567", "79991234567", "89991234567", "8 (495) 123-45-67"):
        assert normalize_ua_phone(bad_rf) is None, f"RF phone must be rejected: {bad_rf}"
        assert normalize_phone(bad_rf, market="UA") is None, f"UA track must reject: {bad_rf}"

    assert is_rf_origin(phone="+79161112233") is True
    assert is_rf_origin(country="Russia") is True
    assert is_rf_origin(market="RU") is True
    assert is_rf_origin(phone="+380671234567", country="Ukraine", market="UA") is False

    # International phone normalization (ID, UK, US, SG, AU)
    id_p = normalize_phone("0812-3456-7890", market="ID", country="Indonesia")
    assert id_p is not None and id_p["phone"] == "+6281234567890" and id_p["is_mobile"] is True

    uk_p = normalize_phone("07700 900123", market="EN", country="UK")
    assert uk_p is not None and uk_p["phone"] == "+447700900123" and uk_p["is_mobile"] is True

    us_p = normalize_phone("(415) 555-0199", market="EN", country="USA")
    assert us_p is not None and us_p["phone"] == "+14155550199"

    sg_p = normalize_phone("9123 4567", market="EN", country="Singapore")
    assert sg_p is not None and sg_p["phone"] == "+6591234567" and sg_p["is_mobile"] is True

    au_p = normalize_phone("0412 345 678", market="EN", country="Australia")
    assert au_p is not None and au_p["phone"] == "+61412345678" and au_p["is_mobile"] is True

    # City aliases (including Latin UA cities used by UI)
    assert normalize_city("Київ", market="UA") == "Киев"
    assert normalize_city("kyiv", market="UA") == "Киев"
    assert normalize_city("lviv", market="UA") == "Львов"
    assert normalize_city("odesa", market="UA") == "Одесса"
    assert normalize_city("dnipro", market="UA") == "Днепр"
    assert normalize_city("kharkiv", market="UA") == "Харьков"
    assert extract_ua_city_from_address("01001, м. Київ, вул. Хрещатик, 1") == "Киев"

    # Email, Telegram, Website, Dedup, CSV formula neutralization
    assert normalize_email("mailto:Info@Acme.UA?subject=Hi") == "info@acme.ua"
    assert normalize_email("noreply@acme.ua") == ""
    assert normalize_email("logo@2x.png") == ""
    assert normalize_email("test@example.com") == ""

    assert normalize_telegram("https://t.me/MyAgency_UA/") == "@MyAgency_UA"
    assert normalize_telegram("my_agent") == "@my_agent"
    assert normalize_telegram("https://t.me/share") == ""

    assert classify_website("") == ("no_site", "")
    assert classify_website("https://instagram.com/bestclinic") == ("social_only", "https://instagram.com/bestclinic")
    assert classify_website("acme-dental.ua") == ("has_site", "https://acme-dental.ua")

    assert infer_market(phone="+380671234567") == "UA"
    assert infer_market(phone="+628123456789") == "ID"
    assert infer_market(country="UK") == "EN"

    assert build_dedup_key(phone="+380671234567", email="a@b.ua") == "phone:380671234567"
    assert build_dedup_key(email="Sales@Acme.UA") == "email:sales@acme.ua"
    assert build_dedup_key(place_id="ChIJ123") == "place:ChIJ123"

    # CSV formula neutralization
    assert csv_safe_cell("=CMD|' /C calc'!A0").startswith("'")
    assert csv_safe_cell("+123456").startswith("'")
    assert csv_safe_cell("-2+3").startswith("'")
    assert csv_safe_cell("@SUM(A1:A2)").startswith("'")
    assert csv_safe_cell("Normal Company") == "Normal Company"


def test_spintax_guardrails_and_doh_mx() -> None:
    rng = random.Random(42)
    expanded = resolve_spintax("{Hi|Hello} {team|folks}!", rng=rng)
    assert expanded in ("Hi team!", "Hi folks!", "Hello team!", "Hello folks!")

    assert validate_template_syntax("Hello {company}, {Hi|Hey} in {city}") == []
    assert len(validate_template_syntax("Broken {brace")) >= 1
    assert len(validate_template_syntax("Extra } brace")) >= 1
    assert len(validate_template_syntax("Unknown {bogus_var}")) >= 1
    assert len(validate_template_syntax("Empty {|opt}")) >= 1

    # Safe pacing clamping
    lim, mn, mx, notices = enforce_safe_pacing("smtp", 99, 10, 20)
    assert lim == 30 and mn == 45 and mx >= 90 and len(notices) >= 2

    lim_r, mn_r, mx_r, _ = enforce_safe_pacing("resend", 80, 60, 120)
    assert lim_r == 50 and mn_r == 60 and mx_r == 120

    # Message safety preflight
    ok_check = check_message_safety(
        "Quick idea for {company}",
        "{Hi|Hello} {company}, we noticed your site lacks booking capture. Open to a 2-min demo?",
        "Quick idea for Smile Dental",
        "Hi Smile Dental, we noticed your site lacks booking capture. Open to a 2-min demo?",
        channel="email",
    )
    assert ok_check["ok"] is True and ok_check["errors"] == []

    bad_shortener = check_message_safety(
        "Check this",
        "Visit https://bit.ly/spam123 right now for your offer",
        "Check this",
        "Visit https://bit.ly/spam123 right now for your offer",
        channel="email",
    )
    assert bad_shortener["ok"] is False
    assert any("сокращатель" in e for e in bad_shortener["errors"])

    bad_spam = check_message_safety(
        "BUY NOW 100% FREE!!!",
        "ACT NOW! FREE MONEY! 100% GUARANTEE! LIMITED TIME OFFER! CLICK HERE NOW!!!",
        "BUY NOW 100% FREE!!!",
        "ACT NOW! FREE MONEY! 100% GUARANTEE! LIMITED TIME OFFER! CLICK HERE NOW!!!",
        channel="email",
    )
    assert bad_spam["ok"] is False
    assert bad_spam["spam_score"] >= 60

    # Mocked Cloudflare DoH MX validation
    doh_valid = json.dumps({"Status": 0, "Answer": [{"type": 15, "data": "10 mail.acme-dental.ua."}]}).encode()
    doh_nx = json.dumps({"Status": 3, "Answer": []}).encode()

    def fake_doh(req, timeout=8.0):
        if "acme-dental.ua" in req.full_url:
            return _FakeHTTPResponse(doh_valid)
        return _FakeHTTPResponse(doh_nx)

    with mock.patch("urllib.request.urlopen", side_effect=fake_doh):
        status, recs = query_doh_records("acme-dental.ua", "MX")
        assert status == 0 and len(recs) == 1

        dom, ok_mx, detail = check_domain_mx("acme-dental.ua", allow_nslookup_fallback=False)
        assert dom == "acme-dental.ua" and ok_mx is True and detail == "doh_mx"

        _, bad_mx, bad_detail = check_domain_mx("nonexistent-xyz-999.invalid", allow_nslookup_fallback=False)
        assert bad_mx is False and bad_detail == "nxdomain"

        known_res = validate_email_mx("founder@gmail.com")
        assert known_res["valid"] is True and known_res["detail"] == "known_provider"

        corp_res = validate_email_mx("ceo@acme-dental.ua")
        assert corp_res["valid"] is True and corp_res["status"] == "valid"

        bad_res = validate_email_mx("nobody@nonexistent-xyz-999.invalid")
        assert bad_res["valid"] is False and bad_res["status"] == "invalid"


# ---------------------------------------------------------------------------
# 2. Website Audit, SSRF Guard & Pain Scoring
# ---------------------------------------------------------------------------


def test_ssrf_and_website_audit_and_scoring() -> None:
    # Strict SSRF guard tests (no network calls should happen)
    ssrf_urls = [
        "http://localhost/admin",
        "http://127.0.0.1:8765/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://192.168.1.1/router",
        "http://172.16.0.5/secret",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://100.64.0.1/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://user:pass@8.8.8.8/",
        "http://8.8.8.8:6379/",
    ]
    for bad in ssrf_urls:
        allowed, _ = validate_public_url(bad)
        assert allowed is False, f"SSRF URL must be blocked: {bad}"
        audit = audit_website(bad)
        assert audit["ssrf_blocked"] is True, f"audit_website must set ssrf_blocked=True for {bad}"

    # DNS rebinding / private IP resolution guard
    fake_private_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
    with mock.patch("socket.getaddrinfo", return_value=fake_private_dns):
        allowed, reason = validate_public_url("https://rebind-evil.example")
        assert allowed is False and "ssrf_private_ip" in reason
        audit = audit_website("https://rebind-evil.example")
        assert audit["ssrf_blocked"] is True

    # Offline social_only detection must NOT fail on DNS!
    with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror("offline")):
        social_audit = audit_website("https://instagram.com/kiev_beauty_bar")
        assert social_audit["site_status"] == "social_only"
        assert social_audit["ssrf_blocked"] is False

    # Mocked public URL website audits: broken, no_capture, ok + email/TG/WA extraction
    with mock.patch("leadgen.signals.validate_public_url", return_value=(True, "ok")):
        # Broken (HTTP 503)
        err503 = urllib.error.HTTPError("https://broken-biz.ua", 503, "Unavailable", {}, None)
        with mock.patch("leadgen.signals._fetch_public_page", side_effect=err503):
            res_broken = audit_website("https://broken-biz.ua")
            assert res_broken["site_status"] == "broken"
            assert res_broken["http_status"] == 503
            assert res_broken["ssrf_blocked"] is False

        # No capture + email extraction
        html_no_cap = (
            "<html><head><title>Kiev Auto Service</title></head>"
            "<body><h1>СТО Київ</h1><a href='mailto:service@kievauto.ua'>Email</a></body></html>"
        )
        with mock.patch(
            "leadgen.signals._fetch_public_page",
            return_value=(200, "https://kievauto.ua/", html_no_cap, 420),
        ):
            res_nocap = audit_website("https://kievauto.ua")
            assert res_nocap["site_status"] == "no_capture"
            assert res_nocap["has_capture"] is False
            assert res_nocap["extracted_email"] == "service@kievauto.ua"
            assert res_nocap["page_title"] == "Kiev Auto Service"

        # Healthy site with <form>, TG and WA extraction
        html_ok = (
            "<html><head><title>ProClinic</title></head>"
            "<body><form><input name='phone'></form>"
            "<a href='https://t.me/proclinic_bot'>TG</a>"
            "<a href='https://wa.me/380671112233'>WA</a>"
            "Contact: hello@proclinic.ua</body></html>"
        )
        with mock.patch(
            "leadgen.signals._fetch_public_page",
            return_value=(200, "https://proclinic.ua/", html_ok, 310),
        ):
            res_ok = audit_website("https://proclinic.ua")
            assert res_ok["site_status"] == "ok"
            assert res_ok["has_capture"] is True
            assert res_ok["extracted_email"] == "hello@proclinic.ua"
            assert res_ok["extracted_telegram"] == "@proclinic_bot"
            assert res_ok["extracted_whatsapp"] == "+380671112233"

    # Pain scoring + review complaints + localized UA/EN/ID pitches
    assert "missed_calls" in detect_review_complaints("Звонил три раза, не берут трубку и не перезвонили")
    assert "missed_calls" in detect_review_complaints("Called twice, no answer and never called back")
    assert "slow_response" in detect_review_complaints("Admin lama balas chat WhatsApp")

    scored_ua_re = score_prospect(
        {
            "company_name": "АН Престиж",
            "city": "Киев",
            "niche": "Агентство нерухомості",
            "source": "rieltor_ua",
            "market": "UA",
            "site_status": "no_site",
            "is_mobile": True,
        }
    )
    assert scored_ua_re["offer_track"] == "real_estate_crm"
    assert scored_ua_re["pain_score"] >= 70
    assert "no_site" in scored_ua_re["pain_signals"]
    assert "Rieltix" in scored_ua_re["pitch_script"]

    scored_en_missed = score_prospect(
        {
            "company_name": "Bright Smile Dental",
            "city": "London",
            "niche": "Dental",
            "source": "google_maps",
            "market": "EN",
            "website": "https://brightsmile.co.uk",
            "site_status": "no_capture",
            "rating": 3.8,
            "reviews_count": 42,
            "reviews_sample": "Great doctor but reception never answers the phone!",
        }
    )
    assert scored_en_missed["offer_track"] == "ai_bot_missed_calls"
    assert scored_en_missed["pain_score"] >= 75
    assert "missed_calls" in scored_en_missed["pain_signals"]
    assert "24/7 AI" in scored_en_missed["pitch_script"]

    scored_id = score_prospect(
        {
            "company_name": "Bali Villa Spa",
            "city": "Canggu",
            "niche": "Spa",
            "source": "google_maps",
            "market": "ID",
            "site_status": "no_site",
            "rating": 4.7,
            "reviews_count": 60,
        }
    )
    assert scored_id["pain_score"] >= 70
    assert "high_demand_no_site" in scored_id["pain_signals"]
    assert "WhatsApp" in scored_id["pitch_script"]


# ---------------------------------------------------------------------------
# 3. Parsers (Google Maps Places + Overpass, Rieltor, ASNU, UA-Region, Hotfrog)
# ---------------------------------------------------------------------------


def test_parsers_with_mocked_fixtures() -> None:
    # 3a. Google Places API (New) JSON
    places_json = {
        "places": [
            {
                "id": "ChIJ_test_1",
                "displayName": {"text": "Kyiv Dental Studio"},
                "formattedAddress": "вул. Саксаганського 12, м. Київ, 01033",
                "internationalPhoneNumber": "+380 67 555 44 33",
                "websiteUri": "",
                "rating": 4.1,
                "userRatingCount": 38,
                "googleMapsUri": "https://maps.google.com/?cid=111",
                "primaryTypeDisplayName": {"text": "Dental clinic"},
                "reviews": [
                    {"originalText": {"text": "Не берут трубку полдня, еле записался!"}}
                ],
            }
        ]
    }
    parsed_places = parse_google_places_response(places_json, query="стоматология", city="Киев", market="UA")
    assert len(parsed_places) == 1
    assert parsed_places[0]["company_name"] == "Kyiv Dental Studio"
    assert parsed_places[0]["site_status"] == "no_site"
    assert "Не берут трубку" in parsed_places[0]["reviews_sample"]

    # Mocked scrape_google_maps in google_places mode
    with mock.patch("leadgen.scrapers._http_post_json", return_value=places_json):
        res_gm = scrape_google_maps(
            {"query": "стоматология", "city": "Киев", "market": "UA", "mode": "google_places", "limit": 5},
            api_key="test-places-key",
        )
        assert len(res_gm) == 1 and res_gm[0][0]["source"] == "google_maps"

    # 3b. Overpass OSM JSON
    overpass_json = {
        "elements": [
            {
                "type": "node",
                "id": 98765,
                "lat": 50.4501,
                "lon": 30.5234,
                "tags": {
                    "name": "Автосервіс Турбо",
                    "shop": "car_repair",
                    "phone": "+380509998877; +380441112233",
                    "email": "info@turbo-sto.ua",
                    "addr:city": "Київ",
                    "addr:street": "Берестейська",
                    "addr:housenumber": "15",
                },
            }
        ]
    }
    parsed_osm = parse_overpass_response(overpass_json, query="СТО", city="Киев", market="UA")
    assert len(parsed_osm) == 1
    assert parsed_osm[0]["source"] == "overpass"
    assert parsed_osm[0]["phone"] == "+380509998877"
    assert parsed_osm[0]["email"] == "info@turbo-sto.ua"
    assert parsed_osm[0]["place_id"] == "osm:node:98765"

    # Mocked scrape_google_maps in overpass (zero-key) mode
    with mock.patch("leadgen.scrapers._geocode_city_bbox", return_value=(50.3, 30.3, 50.6, 30.7)), \
         mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(json.dumps(overpass_json).encode())):
        res_osm = scrape_google_maps({"query": "СТО", "city": "Киев", "market": "UA", "mode": "overpass", "limit": 5})
        assert len(res_osm) == 1 and res_osm[0][0]["company_name"] == "Автосервіс Турбо"

    # 3c. gosom Google Maps CSV import
    gosom_csv = (
        "cid,title,category,address,phone,website,review_rating,review_count,emails,user_reviews\n"
        '12345,"Bali Auto Care","Auto Repair","Jl. Sunset Rd, Kuta","+62 812-3456-0001","",4.8,45,"care@baliauto.id","Susah dihubungi lewat telepon"\n'
    )
    gosom_recs = parse_import_payload(gosom_csv, fmt="csv", source_hint="google_maps", default_market="ID")
    assert len(gosom_recs) == 1
    assert gosom_recs[0]["source"] == "google_maps"
    assert gosom_recs[0]["company_name"] == "Bali Auto Care"
    assert gosom_recs[0]["email"] == "care@baliauto.id"
    assert gosom_recs[0]["place_id"] == "12345"

    # 3d. Rieltor.ua HTML fixture (skips власник, parses agency + 2 phones)
    rieltor_html = """
    <div class="catalog-card-author">
      <div class="catalog-card-author-subtitle"><div>Рієлтор</div></div>
      <button class="catalog-card-author-title">Олена Коваленко</button>
      <button data-analytics-event="card-click-agency_name">Київ Дім</button>
      <div class="catalog-card-author-phones">
        <a href="tel:+380671112233">Call 1</a>
        <a href="tel:+380501112233">Call 2</a>
      </div>
    </div>
    <div class="catalog-card-container"></div>
    <div class="catalog-card-author">
      <div class="catalog-card-author-subtitle"><div>Власник</div></div>
      <button class="catalog-card-author-title">Петро Власник</button>
      <div class="catalog-card-author-phones"><a href="tel:+380631112233">Call</a></div>
    </div>
    """
    rieltor_items = parse_rieltor_html("Київ", rieltor_html)
    assert len(rieltor_items) == 1
    assert rieltor_items[0]["company_name"] == "АН Київ Дім"
    assert rieltor_items[0]["contact_name"] == "Олена Коваленко"
    assert rieltor_items[0]["phone"] == "+380671112233"
    assert len(rieltor_items[0]["extra_phones"]) == 1

    # Verify scrape_realtors_ua resolves Latin city names including dnipro and kharkiv
    fetched_urls: list[str] = []

    def fake_get(url: str, **_kwargs) -> str:
        fetched_urls.append(url)
        return rieltor_html

    with mock.patch("leadgen.scrapers._http_get", side_effect=fake_get), mock.patch("time.sleep"):
        scrape_realtors_ua({"cities": ["dnipro", "kharkiv"], "pages_per_city": 1, "include_asnu": False, "limit": 10})
    assert any("/dnepr/" in u for u in fetched_urls), f"Expected dnepr URL in {fetched_urls}"
    assert any("/harkov/" in u for u in fetched_urls), f"Expected harkov URL in {fetched_urls}"

    # 3e. ASNU.net HTML fixture (keeps active, skips stale with 0 objects)
    asnu_html = """
    <table>
      <tr>
        <td class="listing-td">
          <h2 class="ctitle"><a href="/u/1">Ірина Мельник</a></h2>
          <a href="/companies/55/">АН Мегаполіс</a>
          <span class="contact-phone">097 444 55 66</span>
          <p>м. Львів</p>
        </td>
        <td class="listing-date">2025-09-12</td>
        <td><a href="/obj">Об'єктів</a>: 14</td>
      </tr>
      <tr>
        <td class="listing-td">
          <h2 class="ctitle"><a href="/u/2">Старий Агент</a></h2>
          <span class="contact-phone">067 000 00 01</span>
        </td>
        <td class="listing-date">2019-01-01</td>
        <td><a href="/obj">Об'єктів</a>: 0</td>
      </tr>
    </table>
    """
    asnu_items = parse_asnu_html(asnu_html)
    assert len(asnu_items) == 1
    assert asnu_items[0]["company_name"] == "АН Мегаполіс"
    assert asnu_items[0]["city"] == "Львов"
    assert asnu_items[0]["phone"] == "+380974445566"

    # 3f. UA-Region KVED HTML fixture
    ua_region_html = """
    <div class="cart-company-lg">
      <div class="cart-company-lg__title"><a href="/1">Агентство нерухомості Столиця</a></div>
      <svg><use xlink:href="#pin"></use></svg><span>01001, м. Київ, вул. Антоновича, 10</span>
      <svg><use xlink:href="#globe"></use></svg><span><a href="https://stolytsia-realty.ua">Site</a></span>
      <a href="tel:+380442345678">Land</a>
      <a href="tel:+380672345678">Mob</a>
      <a href="mailto:office@stolytsia-realty.ua">Mail</a>
    </div>
    <div class="cart-company-lg">
      <div class="cart-company-lg__title"><a href="/2">Оціночна компанія Експерт</a></div>
      <a href="tel:+380501239988">Mob</a>
    </div>
    """
    uar_items = parse_ua_region_html(ua_region_html, niche="Агентство нерухомості", kved="68.31")
    assert len(uar_items) == 2
    assert uar_items[0]["phone"] == "+380672345678"  # mobile prioritized above landline
    assert uar_items[0]["city"] == "Киев"
    assert uar_items[0]["email"] == "office@stolytsia-realty.ua"

    with mock.patch("leadgen.scrapers._http_get", return_value=ua_region_html), mock.patch("time.sleep"):
        uar_scraped = scrape_ua_region_kved({"kved": "68.31", "max_pages": 1, "limit": 10})
        assert len(uar_scraped) == 1  # non-agency "Оціночна компанія" filtered out for 68.31
        assert uar_scraped[0][0]["company_name"] == "Агентство нерухомості Столиця"

    # 3g. Hotfrog HTML fixture (EN UK + ID Indonesia)
    hotfrog_uk_html = """
    <div class="surface entity lm_item">
      <h3 class="entity-title"><a href="/biz/1">Thames Plumbing Ltd</a></h3>
      <div class="entity-address"><span>14 High Street\nLondon SW1A 1AA</span></div>
      <a href="tel:07700900456">Call</a>
      <a href="mailto:hello@thamesplumbing.co.uk">Email</a>
      <a class="has-icon--website" href="https://thamesplumbing.co.uk">Website</a>
    </div>
    """
    hf_uk = parse_hotfrog_html("EN", "UK", "Plumbing & Heating", hotfrog_uk_html)
    assert len(hf_uk) == 1
    assert hf_uk[0]["phone"] == "+447700900456"
    assert hf_uk[0]["email"] == "hello@thamesplumbing.co.uk"
    assert hf_uk[0]["site_status"] == "has_site"

    hotfrog_id_html = """
    <div class="surface entity lm_item">
      <h3 class="entity-title"><a href="/biz/2">Klinik Gigi Bali</a></h3>
      <div class="entity-address"><span>Jl. Raya Seminyak\nDenpasar 80361</span></div>
      <a href="tel:081234567891">Call</a>
    </div>
    """
    hf_id = parse_hotfrog_html("ID", "Indonesia", "Klinik & Dental", hotfrog_id_html)
    assert len(hf_id) == 1
    assert hf_id[0]["phone"] == "+6281234567891"
    assert hf_id[0]["city"] == "Denpasar"
    assert hf_id[0]["site_status"] == "no_site"


# ---------------------------------------------------------------------------
# 4. DB CRUD, DNC, Settings Masking, Outreach, Jobs & Import/Export
# ---------------------------------------------------------------------------


def test_db_outreach_jobs_and_import_export() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        db_path = tmp_path / "leadgen.db"
        db = LeadgenDB(db_path)

        # Pre-seeded templates
        templates = db.list_templates()
        assert len(templates) >= 6

        # Settings secret masking
        pub0 = db.get_public_settings()
        assert "google_places_api_key" not in pub0
        assert "resend_api_key" not in pub0
        assert "smtp_password" not in pub0
        assert pub0["has_resend_key"] is False

        pub1 = db.update_settings(
            {
                "brand_name": "xCombine Lab",
                "sender_email": "outreach@xcombine.xyz",
                "daily_email_limit": 2,
                "resend_api_key": "re_secret_12345",
                "google_places_api_key": "AIzaSecretKey",
                "smtp_password": "super-secret-password",
            }
        )
        assert pub1["brand_name"] == "xCombine Lab"
        assert pub1["has_resend_key"] is True
        assert pub1["has_google_places_key"] is True
        assert pub1["has_smtp_password"] is True
        assert "resend_api_key" not in pub1
        assert "google_places_api_key" not in pub1
        assert "smtp_password" not in pub1

        # Add prospects + dedup + RF rejection
        p1, out1 = db.add_prospect(
            {
                "company_name": "АН Київ Плюс",
                "contact_name": "Ольга",
                "phone": "067-900-11-22",
                "email": "olga@kyivplus.ua",
                "telegram": "@kyivplus",
                "city": "Київ",
                "niche": "Агентство нерухомості",
                "market": "UA",
                "source": "rieltor_ua",
            }
        )
        assert out1 == "created" and p1 is not None
        assert p1["phone"] == "+380679001122"
        assert p1["pain_score"] >= 60

        # Duplicate phone
        _, out_dup = db.add_prospect(
            {"company_name": "АН Київ Плюс Дубль", "phone": "+380679001122", "market": "UA"}
        )
        assert out_dup == "duplicate"

        # RF +7 rejected
        p_rf, out_rf = db.add_prospect(
            {"company_name": "RF Co", "phone": "+79991234567", "market": "UA"}
        )
        assert p_rf is None and out_rf == "rejected_rf_or_invalid"

        # Local UA phone DNC normalization & enforcement
        p_dnc_target, _ = db.add_prospect(
            {"company_name": "Local DNC Target", "phone": "+380501234567", "market": "UA"}
        )
        assert p_dnc_target is not None
        dnc_entry = db.add_dnc("phone", "050-123-45-67", reason="Opt out")
        assert dnc_entry["value"] == "+380501234567"
        assert db.is_in_dnc(phone="+380501234567") is True
        refreshed_dnc = db.get_prospect(p_dnc_target["id"])
        assert refreshed_dnc is not None and refreshed_dnc["status"] == "dnc"

        # Subsequent prospect with DNC phone is skipped
        _, out_dnc = db.add_prospect({"company_name": "Blocked Re-Add", "phone": "+380501234567", "market": "UA"})
        assert out_dnc == "dnc"

        # Outreach preview & send: WhatsApp, Telegram, Email Dry-Run, Mocked Resend, Domain Cooldown, Daily Cap, DNC Block
        prev_wa = preview_outreach(db, p1, channel="whatsapp")
        assert prev_wa["wa_url"].startswith("https://wa.me/380679001122?text=")
        assert prev_wa["tg_url"].startswith("https://t.me/kyivplus?text=")
        assert prev_wa["preflight"]["ok"] is True

        sent_wa = send_outreach(db, p1, channel="whatsapp")
        assert sent_wa["log"]["status"] == "opened"
        assert sent_wa["item"]["status"] == "contacted"

        # Email dry-run does NOT hit Resend API
        with mock.patch("leadgen.outreach.send_via_resend") as mock_resend:
            dry = send_outreach(db, p1, channel="email", dry_run=True)
            assert dry["log"]["status"] == "dry_run"
            mock_resend.assert_not_called()

        # Real email send with mocked Resend
        with mock.patch("leadgen.outreach.send_via_resend", return_value={"id": "re_msg_001"}) as mock_resend:
            real_send = send_outreach(db, p1, channel="email", dry_run=False)
            assert real_send["log"]["status"] == "sent"
            assert real_send["log"]["provider_message_id"] == "re_msg_001"
            mock_resend.assert_called_once()

        # Same-day corporate domain cooldown blocks second email to @kyivplus.ua
        p2, _ = db.add_prospect(
            {
                "company_name": "АН Київ Плюс Філія",
                "phone": "+380679001199",
                "email": "sales@kyivplus.ua",
                "market": "UA",
                "city": "Киев",
            }
        )
        assert p2 is not None
        try:
            send_outreach(db, p2, channel="email", dry_run=False)
            raise AssertionError("Expected corporate domain cooldown RuntimeError")
        except RuntimeError as exc:
            assert "kyivplus.ua" in str(exc)

        # Second email on different domain hits daily_email_limit=2, third is blocked!
        p3, _ = db.add_prospect(
            {
                "company_name": "Dental Smile",
                "phone": "+380631112299",
                "email": "boss@dentalsmile.ua",
                "market": "UA",
                "city": "Львов",
            }
        )
        p4, _ = db.add_prospect(
            {
                "company_name": "Auto Fix",
                "phone": "+380931112299",
                "email": "info@autofix.ua",
                "market": "UA",
                "city": "Одесса",
            }
        )
        assert p3 is not None and p4 is not None
        with mock.patch("leadgen.outreach.send_via_resend", return_value={"id": "re_msg_002"}):
            send_outreach(db, p3, channel="email", dry_run=False)

        try:
            send_outreach(db, p4, channel="email", dry_run=False)
            raise AssertionError("Expected daily email cap RuntimeError")
        except RuntimeError as exc:
            assert "лимит" in str(exc).lower()

        # DNC prospect blocked on send
        try:
            send_outreach(db, refreshed_dnc, channel="whatsapp")
            raise AssertionError("Expected PermissionError for DNC prospect")
        except PermissionError:
            pass

        # Export formats (standard, xcombine_mailer, ai_caller, phones_txt) + CSV injection check
        p_inj, _ = db.add_prospect(
            {
                "company_name": "=HYPERLINK(\"http://evil\",\"Click\")",
                "phone": "+380971112233",
                "email": "safe@inject.ua",
                "market": "UA",
            }
        )
        assert p_inj is not None
        all_items, _ = db.list_prospects(limit=100)

        std_bytes, std_mime, std_name = export_prospects(all_items, "standard")
        assert std_mime.startswith("text/csv") and std_name == "leadgen_prospects.csv"
        std_text = std_bytes.decode("utf-8-sig")
        assert "'=HYPERLINK" in std_text

        mailer_bytes, _, mailer_name = export_prospects(all_items, "xcombine_mailer")
        assert mailer_name == "leadgen_xcombine_mailer.csv"
        mailer_rows = list(csv.DictReader(io.StringIO(mailer_bytes.decode("utf-8-sig"))))
        assert all(r["email"] for r in mailer_rows)

        caller_bytes, _, caller_name = export_prospects(all_items, "ai_caller")
        assert caller_name == "leadgen_ai_caller.csv"
        assert "Phone_Normalized" in caller_bytes.decode("utf-8-sig")

        txt_bytes, txt_mime, txt_name = export_prospects(all_items, "phones_txt")
        assert txt_mime.startswith("text/plain") and txt_name == "leadgen_phones.txt"
        assert "+380679001122" in txt_bytes.decode("utf-8")

        # Workspace import isolation & path traversal protection
        ws_root = tmp_path / "ws"
        (ws_root / "crm-mailing").mkdir(parents=True)
        (ws_root / "crm-mailing" / "contacts_cleaned.csv").write_text(
            "name,phone_normalized,city,source\nІван Рієлтор,+380671010101,Київ,rieltor.ua\n",
            encoding="utf-8",
        )
        ws_stats = import_workspace_preset(db, "crm_mailing", ws_root)
        assert ws_stats["created"] == 1

        try:
            import_workspace_preset(db, "../.env", ws_root)
            raise AssertionError("Path traversal preset must fail with ValueError")
        except ValueError:
            pass

        try:
            import_workspace_preset(db, "xcombine_en", ws_root)
            raise AssertionError("Missing workspace file must raise FileNotFoundError")
        except FileNotFoundError:
            pass

        # Background JobRunner: scrape job + batch rescore_all + batch email_campaign (dry_run)
        runner = JobRunner()
        mock_scraped = [
            (
                {
                    "company_name": "Scraped Clinic",
                    "phone": "+380661239988",
                    "city": "Киев",
                    "market": "UA",
                    "source": "google_maps",
                    "site_status": "no_site",
                },
                None,
            )
        ]
        with mock.patch("leadgen.jobs.scrape_google_maps", return_value=mock_scraped):
            job = runner.start_scrape_job(db_path, "google_maps", {"query": "clinic", "city": "Киев", "limit": 5})
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                cur = db.get_job(job["id"])
                if cur and cur["status"] in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            final_job = db.get_job(job["id"])
            assert final_job is not None and final_job["status"] == "completed", final_job
            assert final_job["created"] == 1

        batch_job = runner.start_batch_job(db_path, "rescore_all", {"limit": 50})
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            cur = db.get_job(batch_job["id"])
            if cur and cur["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        final_batch = db.get_job(batch_job["id"])
        assert final_batch is not None and final_batch["status"] == "completed", final_batch
        assert final_batch["result"]["updated"] >= 1

        camp_res = run_email_campaign(db, {"dry_run": True, "limit": 5})
        assert camp_res["dry_run"] is True


# ---------------------------------------------------------------------------
# 5. Full Flask test_client() API Tests (Auth, CSRF, SSRF, Settings, CRUD)
# ---------------------------------------------------------------------------


def test_flask_api_security_and_end_to_end() -> None:
    real_leadgen_db = ROOT / "data" / "leadgen.db"
    existed_before = real_leadgen_db.exists()

    orig_data_dir = application.DATA_DIR
    orig_site_dir = application.SITE_DIR
    orig_upload_dir = application.UPLOAD_DIR
    orig_profile_store = application.PROFILE_STORE
    orig_admin_creds = application.ADMIN_CREDENTIALS
    orig_session_secret = application.SESSION_SECRET_FILE
    orig_backup_dir = application.BACKUP_DIR
    orig_leads_db = application.LEADS_DB

    try:
        with tempfile.TemporaryDirectory() as temporary:
            temp = pathlib.Path(temporary)
            site = temp / "site"
            shutil.copytree(ROOT / "site", site)
            data = temp / "data"
            data.mkdir()
            application.DATA_DIR = data
            application.SITE_DIR = site
            application.UPLOAD_DIR = site / "assets" / "web" / "uploads"
            application.PROFILE_STORE = data / "profile.json"
            application.ADMIN_CREDENTIALS = data / "admin.json"
            application.SESSION_SECRET_FILE = data / ".session_secret"
            application.BACKUP_DIR = data / "backups"
            application.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            application.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            application.LOGIN_FAILURES.clear()
            application.LEAD_SUBMISSIONS.clear()
            application.LEADS_DB = None
            application.app.config.update(TESTING=True, SECRET_KEY="leadgen-api-test-secret")

            # 1) Unauthenticated GET must return 401 on every GET endpoint
            anon = application.app.test_client()
            for get_route in (
                "/api/admin/leadgen/summary",
                "/api/admin/leadgen/prospects",
                "/api/admin/leadgen/prospects/1",
                "/api/admin/leadgen/jobs",
                "/api/admin/leadgen/jobs/1",
                "/api/admin/leadgen/export.csv",
                "/api/admin/leadgen/templates",
                "/api/admin/leadgen/dnc",
                "/api/admin/leadgen/settings",
            ):
                resp = anon.get(get_route)
                assert resp.status_code == 401, f"Expected 401 on anon GET {get_route}, got {resp.status_code}"

            # Unauthenticated POST without CSRF -> 400 (CSRF check); with anonymous page CSRF -> 401
            resp_anon_post_nocsrf = anon.post("/api/admin/leadgen/prospects", json={"company_name": "Hack"})
            assert resp_anon_post_nocsrf.status_code == 400
            setup_page = anon.get("/admin")
            anon_csrf = extract_csrf(setup_page.get_data(as_text=True))
            resp_anon_post_csrf = anon.post(
                "/api/admin/leadgen/prospects",
                json={"company_name": "Hack"},
                headers={"X-CSRF-Token": anon_csrf},
            )
            assert resp_anon_post_csrf.status_code == 401

            # 2) Setup admin session and fetch CSRF token
            client = application.app.test_client()
            setup_html = client.get("/admin").get_data(as_text=True)
            setup_csrf = extract_csrf(setup_html)
            res_setup = client.post(
                "/admin/setup",
                data={
                    "csrf_token": setup_csrf,
                    "password": "LeadgenStrongPass!2026",
                    "confirmation": "LeadgenStrongPass!2026",
                },
            )
            assert res_setup.status_code == 302
            admin_html = client.get("/admin").get_data(as_text=True)
            assert 'id="leadgen-hub"' in admin_html
            boot_m = re.search(
                r'<script id="admin-bootstrap" type="application/json">(.*?)</script>',
                admin_html,
                re.S,
            )
            assert boot_m
            csrf = json.loads(boot_m.group(1))["csrf"]
            csrf_hdr = {"X-CSRF-Token": csrf}

            # 3) Missing CSRF on POST/PATCH/PUT/DELETE MUST return 400
            assert client.post("/api/admin/leadgen/prospects", json={"company_name": "NoCSRF"}).status_code == 400
            assert client.patch("/api/admin/leadgen/prospects/1", json={"status": "contacted"}).status_code == 400
            assert client.delete("/api/admin/leadgen/prospects/1").status_code == 400
            assert client.put("/api/admin/leadgen/settings", json={"brand_name": "NoCSRF"}).status_code == 400
            assert client.post("/api/admin/leadgen/dnc", json={"kind": "domain", "value": "spam.io"}).status_code == 400
            assert client.post("/api/admin/leadgen/import/workspace", json={"preset": "crm_mailing"}).status_code == 400
            assert client.post("/api/admin/leadgen/jobs/scrape", json={"source": "google_maps"}).status_code == 400

            # 4) Prospect CRUD + RF rejection + SSRF rejection + mocked live audit
            bad_rf_res = client.post(
                "/api/admin/leadgen/prospects",
                json={"company_name": "Moscow Co", "phone": "+79998887766", "market": "UA"},
                headers=csrf_hdr,
            )
            assert bad_rf_res.status_code == 422

            created_res = client.post(
                "/api/admin/leadgen/prospects",
                json={
                    "company_name": "Клініка Посмішка",
                    "contact_name": "Дмитро",
                    "phone": "067 555 22 11",
                    "email": "info@posmishka.ua",
                    "website": "https://posmishka.ua",
                    "city": "Київ",
                    "niche": "Стоматологія",
                    "market": "UA",
                    "source": "google_maps",
                    "rating": 4.0,
                    "reviews_count": 29,
                    "reviews_sample": "Хороші лікарі, але не беруть трубку!",
                },
                headers=csrf_hdr,
            )
            assert created_res.status_code == 201, created_res.get_data(as_text=True)
            pid = created_res.get_json()["item"]["id"]
            assert (data / "leadgen.db").exists()

            # GET prospect & list filtering
            got = client.get(f"/api/admin/leadgen/prospects/{pid}")
            assert got.status_code == 200 and got.get_json()["item"]["phone"] == "+380675552211"

            listed = client.get("/api/admin/leadgen/prospects?market=UA&min_pain=50&q=Посмішка")
            assert listed.status_code == 200 and listed.get_json()["total"] == 1
            listed_upper = client.get("/api/admin/leadgen/prospects?q=ПОСМІШКА")
            assert listed_upper.status_code == 200 and listed_upper.get_json()["total"] == 1

            # PATCH prospect
            patched = client.patch(
                f"/api/admin/leadgen/prospects/{pid}",
                json={"notes": "Перезвонить в пятницу", "status": "queued"},
                headers=csrf_hdr,
            )
            assert patched.status_code == 200 and patched.get_json()["item"]["status"] == "queued"

            # SSRF blocked on /audit (400)
            for ssrf_target in ("http://127.0.0.1:8765/admin", "http://169.254.169.254/latest/meta-data", "http://192.168.0.1"):
                ssrf_resp = client.post(
                    f"/api/admin/leadgen/prospects/{pid}/audit",
                    json={"website": ssrf_target},
                    headers=csrf_hdr,
                )
                assert ssrf_resp.status_code == 400, f"Expected 400 for SSRF {ssrf_target}"
                assert ssrf_resp.get_json()["audit"]["ssrf_blocked"] is True

            # Mocked public website audit (200)
            with mock.patch("leadgen.signals.validate_public_url", return_value=(True, "ok")), \
                 mock.patch(
                     "leadgen.signals._fetch_public_page",
                     return_value=(200, "https://posmishka.ua", "<html><title>Posmishka</title><body>No forms here</body></html>", 350),
                 ):
                audit_ok = client.post(
                    f"/api/admin/leadgen/prospects/{pid}/audit",
                    json={},
                    headers=csrf_hdr,
                )
                assert audit_ok.status_code == 200
                assert audit_ok.get_json()["audit"]["site_status"] == "no_capture"

            # 5) Outreach preview & invalid template_id -> 422 & send WA + Email Dry-Run
            bad_tpl = client.post(
                f"/api/admin/leadgen/prospects/{pid}/outreach/preview",
                json={"channel": "whatsapp", "template_id": "not-a-number"},
                headers=csrf_hdr,
            )
            assert bad_tpl.status_code == 422

            prev_resp = client.post(
                f"/api/admin/leadgen/prospects/{pid}/outreach/preview",
                json={"channel": "whatsapp"},
                headers=csrf_hdr,
            )
            assert prev_resp.status_code == 200
            prev_json = prev_resp.get_json()
            assert prev_json["wa_url"].startswith("https://wa.me/380675552211?text=")
            assert prev_json["preflight"]["ok"] is True

            send_dry = client.post(
                f"/api/admin/leadgen/prospects/{pid}/outreach/send",
                json={"channel": "email", "dry_run": True},
                headers=csrf_hdr,
            )
            assert send_dry.status_code == 200
            assert send_dry.get_json()["log"]["status"] == "dry_run"

            # 6) Mark DNC -> subsequent send returns 403
            dnc_res = client.post(
                f"/api/admin/leadgen/prospects/{pid}/dnc",
                json={"reason": "Requested opt-out"},
                headers=csrf_hdr,
            )
            assert dnc_res.status_code == 200 and dnc_res.get_json()["item"]["status"] == "dnc"

            blocked_send = client.post(
                f"/api/admin/leadgen/prospects/{pid}/outreach/send",
                json={"channel": "whatsapp"},
                headers=csrf_hdr,
            )
            assert blocked_send.status_code == 403

            # 7) Templates CRUD + duplicate slug handling
            tpl_create = client.post(
                "/api/admin/leadgen/templates",
                json={
                    "slug": "custom_test_slug",
                    "name": "Custom WA",
                    "channel": "whatsapp",
                    "market": "UA",
                    "body": "{Добрий день|Вітаю}, {company}! {problem}",
                },
                headers=csrf_hdr,
            )
            assert tpl_create.status_code == 201
            tid = tpl_create.get_json()["item"]["id"]

            tpl_dup = client.post(
                "/api/admin/leadgen/templates",
                json={
                    "slug": "custom_test_slug",
                    "name": "Custom WA Dup",
                    "channel": "whatsapp",
                    "market": "UA",
                    "body": "Duplicate slug test body text",
                },
                headers=csrf_hdr,
            )
            assert tpl_dup.status_code in (409, 422), f"Expected 409/422 on duplicate slug, got {tpl_dup.status_code}"

            assert client.put(
                f"/api/admin/leadgen/templates/{tid}",
                json={"name": "Custom WA Updated"},
                headers=csrf_hdr,
            ).status_code == 200
            assert client.delete(f"/api/admin/leadgen/templates/{tid}", headers=csrf_hdr).status_code == 200

            # 8) Settings secret masking over HTTP
            put_set = client.put(
                "/api/admin/leadgen/settings",
                json={
                    "brand_name": "xCombine API",
                    "google_places_api_key": "SECRET_PLACES_KEY",
                    "resend_api_key": "SECRET_RESEND_KEY",
                    "smtp_password": "SECRET_SMTP_PASSWORD",
                },
                headers=csrf_hdr,
            )
            assert put_set.status_code == 200
            put_body = put_set.get_data(as_text=True)
            for secret in ("SECRET_PLACES_KEY", "SECRET_RESEND_KEY", "SECRET_SMTP_PASSWORD"):
                assert secret not in put_body

            get_set = client.get("/api/admin/leadgen/settings")
            assert get_set.status_code == 200
            get_body = get_set.get_data(as_text=True)
            for secret in ("SECRET_PLACES_KEY", "SECRET_RESEND_KEY", "SECRET_SMTP_PASSWORD"):
                assert secret not in get_body
            set_json = get_set.get_json()["settings"]
            assert set_json["has_google_places_key"] is True
            assert set_json["has_resend_key"] is True
            assert set_json["has_smtp_password"] is True

            # 9) Import (JSON text, malformed JSON -> 422, multipart CSV, workspace traversal -> 400)
            bad_json_imp = client.post(
                "/api/admin/leadgen/import",
                json={"text": "{broken json", "format": "json"},
                headers=csrf_hdr,
            )
            assert bad_json_imp.status_code == 422

            csv_bytes = io.BytesIO(
                b"company_name,phone,email,city,market\n"
                b"Test Auto,+380961112233,auto@testauto.ua,Lviv,UA\n"
            )
            file_imp = client.post(
                "/api/admin/leadgen/import",
                data={"file": (csv_bytes, "leads.csv"), "market": "UA"},
                headers=csrf_hdr,
                content_type="multipart/form-data",
            )
            assert file_imp.status_code == 200
            assert file_imp.get_json()["stats"]["created"] == 1

            ws_trav = client.post(
                "/api/admin/leadgen/import/workspace",
                json={"preset": "../../.env"},
                headers=csrf_hdr,
            )
            assert ws_trav.status_code == 400

            # 10) Export CSV & Summary & Delete
            exp = client.get("/api/admin/leadgen/export.csv?format=standard")
            assert exp.status_code == 200
            assert "Test Auto" in exp.get_data(as_text=True)

            summ = client.get("/api/admin/leadgen/summary")
            assert summ.status_code == 200
            assert summ.get_json()["counts"]["total"] == 2

            assert client.delete(f"/api/admin/leadgen/prospects/{pid}", headers=csrf_hdr).status_code == 200

            # 11) Jobs endpoints + cancellation (wait for daemon thread exit before temp dir cleanup on Windows)
            j_res = client.post(
                "/api/admin/leadgen/jobs/batch",
                json={"action": "rescore_all", "params": {"limit": 10}},
                headers=csrf_hdr,
            )
            assert j_res.status_code == 202
            jid = j_res.get_json()["job"]["id"]
            assert client.get(f"/api/admin/leadgen/jobs/{jid}").status_code == 200
            assert client.get("/api/admin/leadgen/jobs").status_code == 200
            assert client.post(f"/api/admin/leadgen/jobs/{jid}/cancel", headers=csrf_hdr).status_code == 200

            from leadgen.jobs import DEFAULT_JOB_RUNNER

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                with DEFAULT_JOB_RUNNER._lock:
                    active = list(DEFAULT_JOB_RUNNER._threads.values())
                if not active:
                    break
                for th in active:
                    th.join(timeout=0.2)

    finally:
        application.DATA_DIR = orig_data_dir
        application.SITE_DIR = orig_site_dir
        application.UPLOAD_DIR = orig_upload_dir
        application.PROFILE_STORE = orig_profile_store
        application.ADMIN_CREDENTIALS = orig_admin_creds
        application.SESSION_SECRET_FILE = orig_session_secret
        application.BACKUP_DIR = orig_backup_dir
        application.LEADS_DB = orig_leads_db

    # Ensure real data/leadgen.db was NEVER created during tests
    if not existed_before:
        assert not real_leadgen_db.exists(), "Real data/leadgen.db must NOT be created by tests!"


def main() -> None:
    test_normalizers_and_rf_rejection()
    test_spintax_guardrails_and_doh_mx()
    test_ssrf_and_website_audit_and_scoring()
    test_parsers_with_mocked_fixtures()
    test_db_outreach_jobs_and_import_export()
    test_flask_api_security_and_end_to_end()
    print(
        "Leadgen Hub OK: normalizers, RF+7 filter, SSRF guard, audit/scoring, "
        "5 parsers, DoH MX, spintax/guardrails, outreach/DNC/limits, jobs, "
        "import/export, Flask auth+CSRF+isolation"
    )


if __name__ == "__main__":
    main()
