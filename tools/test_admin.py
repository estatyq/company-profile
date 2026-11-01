"""End-to-end checks for /admin, persistence and authenticated uploads."""

from __future__ import annotations

import io
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as application  # noqa: E402


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


def main() -> None:
    mixed = application._default_store()
    mixed["languages"]["en"]["products"][0]["coverSub"] = (
        "CRM для нерухомості"
    )
    mixed["languages"]["en"]["products"][0]["status"] = "Активний"
    mixed["languages"]["en"]["products"][0]["tag"] = "Custom English copy"
    mixed["languages"]["en"]["products"][0]["features"] = list(
        application.product_text(
            application.PRODUCTS[0], "features", "uk"
        )
    )
    repaired = application.normalize_store(mixed)
    english_product = repaired["languages"]["en"]["products"][0]
    assert english_product["coverSub"] == "Real estate CRM"
    assert english_product["status"] == "Live"
    assert english_product["tag"] == "Custom English copy"
    assert english_product["features"] == list(
        application.product_text(
            application.PRODUCTS[0], "features", "en"
        )
    )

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
        application.app.config.update(TESTING=True, SECRET_KEY="test-secret")

        remote_client = application.app.test_client()
        remote_setup = remote_client.get(
            "/admin",
            environ_base={"REMOTE_ADDR": "203.0.113.20"},
        )
        assert remote_setup.status_code == 503
        assert "Настройте пароль на сервере" in remote_setup.get_data(as_text=True)

        client = application.app.test_client()
        response = client.get("/admin")
        assert response.status_code == 200
        assert "Создайте пароль администратора" in response.get_data(as_text=True)
        csrf = extract_csrf(response.get_data(as_text=True))

        response = client.post(
            "/admin/setup",
            data={
                "csrf_token": csrf,
                "password": "StrongTestPass!2026",
                "confirmation": "StrongTestPass!2026",
            },
        )
        assert response.status_code == 302

        response = client.get("/admin")
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "Управление профилем" in html
        bootstrap_match = re.search(
            r'<script id="admin-bootstrap" type="application/json">(.*?)</script>',
            html,
            re.S,
        )
        assert bootstrap_match
        bootstrap = json.loads(bootstrap_match.group(1))
        csrf = bootstrap["csrf"]
        content = bootstrap["content"]

        response = client.put(
            "/api/admin/content",
            json={
                "brand": "Test Studio",
                "contacts": {
                    "whatsapp": "+1 555 0100",
                    "telegram": "@test_studio",
                    "email": "hello@example.com",
                    "website": "example.com",
                },
                "languages": content["languages"],
            },
        )
        assert response.status_code == 400  # Missing CSRF must be rejected.

        content["brand"] = "Test Studio"
        content["contacts"]["email"] = "hello@example.com"
        content["languages"]["en"]["products"].append(
            {
                "id": "new-project",
                "name": "New Project",
                "url": "https://example.com",
                "shot": "",
                "coverSub": "Web product",
                "status": "Live",
                "tag": "A new portfolio project",
                "features": ["Feature one", "Feature two"],
                "benefit": "Less manual work.",
                "badgeColor": "m",
            }
        )
        content["languages"]["en"]["text"]["cover_title_a"] = (
            "Designed for growing teams"
        )
        response = client.put(
            "/api/admin/content",
            json=content,
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        content = response.get_json()["content"]

        logo = io.BytesIO(
            (ROOT / "assets" / "web" / "forma_doc.jpg").read_bytes()
        )
        response = client.post(
            "/api/admin/logo",
            data={"logo": (logo, "logo.png")},
            headers={"X-CSRF-Token": csrf},
            content_type="multipart/form-data",
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        logo_path = response.get_json()["logo"]
        assert logo_path.endswith(".png")
        assert (site / "assets" / "web" / logo_path).exists()
        content["logo"] = logo_path
        response = client.put(
            "/api/admin/content",
            json=content,
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200

        profile = json.loads((site / "profile-en.json").read_text(encoding="utf-8"))
        assert profile["brand"] == "Test Studio"
        assert profile["logo"] == logo_path
        assert profile["contacts"]["email"] == "hello@example.com"
        assert any(product["id"] == "new-project" for product in profile["products"])
        assert profile["text"]["cover_title_a"] == "Designed for growing teams"
        assert application.PROFILE_STORE.exists()

        image = io.BytesIO((ROOT / "assets" / "web" / "rieltix_site.jpg").read_bytes())
        response = client.post(
            "/api/admin/upload",
            data={"image": (image, "project.jpg")},
            headers={"X-CSRF-Token": csrf},
            content_type="multipart/form-data",
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        uploaded = response.get_json()["shot"]
        assert (site / "assets" / "web" / uploaded).exists()

        assert client.get("/").status_code == 200
        csp = client.get("/").headers.get("Content-Security-Policy", "")
        assert "https://static.cloudflareinsights.com" in csp
        assert client.get("/id.html").status_code == 200
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/profile-en.json").get_json()["brand"] == "Test Studio"
        manifest = client.get("/assets/site.webmanifest").get_json()
        assert manifest["name"] == "Test Studio"
        assert manifest["icons"][0]["src"].endswith(".png")
        robots = client.get("/robots.txt").get_data(as_text=True)
        assert "Sitemap: https://xcombine.xyz/sitemap.xml" in robots
        assert "Disallow: /api/lead" in robots
        assert client.get("/sitemap.xml").status_code == 200

        # --- Lead submission, anti-spam, SQLite persistence & Telegram ---
        cross_origin = client.post(
            "/api/lead",
            json={
                "message": "Need custom CRM and Telegram bot integration",
                "channel": "telegram",
                "contact": "@client_handle",
                "elapsed_ms": 4000,
            },
            headers={"Origin": "https://evil.example"},
        )
        assert cross_origin.status_code == 403

        honeypot = client.post(
            "/api/lead",
            json={
                "message": "Spam bot offer with honeypot filled",
                "channel": "email",
                "contact": "spam@example.com",
                "company_website": "https://spambot.biz",
                "elapsed_ms": 5000,
            },
        )
        assert honeypot.status_code == 200
        assert len(application.list_leads()) == 0

        too_fast = client.post(
            "/api/lead",
            json={
                "message": "Automated instant submission",
                "channel": "telegram",
                "contact": "@fast_bot",
                "elapsed_ms": 250,
            },
        )
        assert too_fast.status_code == 422
        assert too_fast.get_json()["code"] == "too_fast"

        short_task = client.post(
            "/api/lead",
            json={
                "message": "hello",
                "channel": "telegram",
                "contact": "@valid_user",
                "elapsed_ms": 2500,
            },
        )
        assert short_task.status_code == 422
        assert short_task.get_json()["code"] == "task_too_short"

        bad_email = client.post(
            "/api/lead",
            json={
                "message": "We need an internal CRM system for 25 managers.",
                "channel": "email",
                "contact": "not-an-email",
                "elapsed_ms": 2500,
            },
        )
        assert bad_email.status_code == 422
        assert bad_email.get_json()["code"] == "invalid_email"

        bad_phone = client.post(
            "/api/lead",
            json={
                "message": "We need WhatsApp bot qualification and sync.",
                "channel": "whatsapp",
                "contact": "123",
                "elapsed_ms": 2500,
            },
        )
        assert bad_phone.status_code == 422
        assert bad_phone.get_json()["code"] == "invalid_phone"

        telegram_calls: list[dict] = []

        class FakeTelegramResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true, "result": {"message_id": 42}}'

        def fake_urlopen(req, timeout=8):
            telegram_calls.append(
                {
                    "url": req.full_url,
                    "body": json.loads(req.data.decode("utf-8")),
                    "timeout": timeout,
                }
            )
            return FakeTelegramResponse()

        with mock.patch.dict(
            os.environ,
            {
                "LEAD_TELEGRAM_BOT_TOKEN": "123456:TESTTOKEN",
                "LEAD_TELEGRAM_CHAT_ID": "-100987654321",
            },
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            created = client.post(
                "/api/lead",
                json={
                    "message": "Нужна разработка CRM и Telegram-бота для отдела продаж.",
                    "channel": "telegram",
                    "contact": "@sales_director",
                    "name": "Олена · Logistics Co",
                    "lang": "uk",
                    "page_url": "/uk.html",
                    "elapsed_ms": 4800,
                },
            )
            assert created.status_code == 201, created.get_data(as_text=True)
            lead_id = created.get_json()["leadId"]
            assert (data / "leads.db").exists()
            assert len(telegram_calls) == 1
            assert "123456:TESTTOKEN" in telegram_calls[0]["url"]
            assert telegram_calls[0]["body"]["chat_id"] == "-100987654321"
            assert "@sales_director" in telegram_calls[0]["body"]["text"]

            # Duplicate within 5 minutes is idempotent
            dup = client.post(
                "/api/lead",
                json={
                    "message": "Нужна разработка CRM и Telegram-бота для отдела продаж.",
                    "channel": "telegram",
                    "contact": "@sales_director",
                    "name": "Олена · Logistics Co",
                    "lang": "uk",
                    "page_url": "/uk.html",
                    "elapsed_ms": 6200,
                },
            )
            assert dup.status_code == 200
            assert dup.get_json().get("duplicate") is True
            assert len(telegram_calls) == 1

        leads_resp = client.get("/api/admin/leads")
        assert leads_resp.status_code == 200
        leads_payload = leads_resp.get_json()
        assert leads_payload["meta"]["total"] == 1
        assert leads_payload["leads"][0]["id"] == lead_id
        assert leads_payload["leads"][0]["telegramSent"] is True
        assert leads_payload["leads"][0]["status"] == "new"

        # Missing CSRF rejected on PATCH
        assert (
            client.patch(
                f"/api/admin/leads/{lead_id}", json={"status": "in_progress"}
            ).status_code
            == 400
        )

        patched = client.patch(
            f"/api/admin/leads/{lead_id}",
            json={"status": "in_progress", "notes": "Связались в Telegram"},
            headers={"X-CSRF-Token": csrf},
        )
        assert patched.status_code == 200
        assert patched.get_json()["lead"]["status"] == "in_progress"
        assert patched.get_json()["lead"]["notes"] == "Связались в Telegram"

        # Rate limit check (max 5 accepted leads per IP window; 1 already sent)
        for idx in range(4):
            extra = client.post(
                "/api/lead",
                json={
                    "message": f"Additional valid project inquiry number {idx + 2} for CRM.",
                    "channel": "email",
                    "contact": f"lead{idx + 2}@company.com",
                    "elapsed_ms": 3000,
                },
            )
            assert extra.status_code == 201
        rate_limited = client.post(
            "/api/lead",
            json={
                "message": "Sixth inquiry from same IP within fifteen minutes.",
                "channel": "email",
                "contact": "sixth@company.com",
                "elapsed_ms": 3000,
            },
        )
        assert rate_limited.status_code == 429
        assert rate_limited.get_json()["code"] == "rate_limited"

        deleted = client.delete(
            f"/api/admin/leads/{lead_id}",
            headers={"X-CSRF-Token": csrf},
        )
        assert deleted.status_code == 200
        assert deleted.get_json()["meta"]["total"] == 4

        response = client.post(
            "/admin/logout",
            data={"csrf_token": csrf},
        )
        assert response.status_code == 302
        assert client.get("/api/admin/content").status_code == 401
        assert client.get("/api/admin/leads").status_code == 401

        anonymous = application.app.test_client()
        response = anonymous.get("/admin")
        assert response.status_code == 200
        assert "Вход в панель управления" in response.get_data(as_text=True)

    print("Admin OK: setup, auth, CSRF, save, upload, SQLite leads, Telegram, anti-spam, logout")


if __name__ == "__main__":
    main()
