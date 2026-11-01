"""Browser-level test for /admin, multilingual editing, auto locale routing and leads."""

from __future__ import annotations

import asyncio
import pathlib
import shutil
import sys
import tempfile
import threading

from playwright.async_api import async_playwright
from werkzeug.serving import make_server


ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as application  # noqa: E402


async def run_browser(base_url: str, preview: pathlib.Path) -> None:
    errors = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome")
        context = await browser.new_context(
            viewport={"width": 1440, "height": 1000},
            accept_downloads=True,
        )
        page = await context.new_page()
        page.on(
            "console",
            lambda message: errors.append(f"console:{message.type}:{message.text}")
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: errors.append(f"pageerror:{error}"))
        await page.goto(f"{base_url}/admin", wait_until="networkidle")
        assert await page.get_by_text("Создайте пароль администратора").is_visible()
        await page.locator('input[name="password"]').fill("StrongBrowserPass!2026")
        await page.locator('input[name="confirmation"]').fill("StrongBrowserPass!2026")
        await page.get_by_role("button", name="Создать пароль и войти").click()
        await page.wait_for_load_state("networkidle")
        assert await page.get_by_text("Управление профилем").is_visible()
        assert await page.get_by_text("Входящие заявки").is_visible()
        assert await page.locator("[data-language]").count() == 5

        await page.locator("#brand-field").fill("Global Studio")
        await page.locator("#contact-email").fill("hello@global.studio")
        await page.locator("#contact-whatsapp").fill("+49 151 23456789")
        await page.locator("#brand-logo-file").set_input_files(
            ROOT / "assets" / "web" / "forma_doc.jpg"
        )
        await page.wait_for_function(
            """() => document.querySelector(
                '#brand-logo-preview img'
            )?.src.includes('/uploads/')"""
        )
        await page.locator("#add-project").click()
        project = page.locator(".admin-project").last
        await project.locator('[data-project-field="name"]').fill("Global Project")
        await project.locator('[data-project-field="url"]').fill(
            "https://example.com/global"
        )
        await project.locator('[data-project-field="coverSub"]').fill(
            "Digital platform"
        )
        await project.locator('[data-project-field="problem"]').fill(
            "Manual cross-team handoffs slowed down order fulfillment."
        )
        await project.locator('[data-project-field="features"]').fill(
            "Client portal\nAutomated workflow"
        )
        await project.locator('[data-project-field="integrations"]').fill(
            "REST API, Telegram alerts"
        )
        await project.locator('[data-upload-image]').set_input_files(
            ROOT / "assets" / "web" / "rieltix_site.jpg"
        )
        await page.wait_for_function(
            """() => document.querySelector(
                '.admin-project:last-of-type .project-thumb img'
            )?.src.includes('/uploads/')"""
        )
        await page.locator('[data-language="es"]').click()
        assert await page.get_by_text("Вы редактируете версию: Español.").is_visible()
        await page.locator('[data-text-key="web_process_title"]').fill(
            "Cómo trabajamos juntos"
        )
        await page.screenshot(path=str(preview / "admin_dashboard.png"), full_page=True)
        await page.locator("#save-content").click()
        await page.get_by_text("Изменения опубликованы").wait_for()

        # First-visit auto-routing by browser language (es-ES -> /es.html) without blocking modal
        public_context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="es-ES",
        )
        public_page = await public_context.new_page()
        public_page.on(
            "console",
            lambda message: errors.append(f"public-console:{message.type}:{message.text}")
            if message.type == "error"
            else None,
        )
        public_page.on(
            "pageerror", lambda error: errors.append(f"public-pageerror:{error}")
        )
        await public_page.goto(f"{base_url}/", wait_until="networkidle")
        await public_page.wait_for_url("**/es.html")
        await public_page.wait_for_load_state("networkidle")
        assert await public_page.locator("#language-gate").count() == 0

        assert (
            await public_page.locator(".mark .brand-name").first.text_content()
        ).strip() == "Global Studio"
        assert await public_page.locator(".mark .brand-logo").count() >= 1
        assert (
            await public_page.locator('#process h2').first.text_content()
        ).strip() == "Cómo trabajamos juntos"
        assert await public_page.get_by_text("Global Project", exact=True).count() >= 1
        assert await public_page.locator("#portfolio-grid .product-card").count() == 4
        assert await public_page.locator("#hero-products-list .hero-product-pill").count() == 4

        # Submit a real inquiry via #lead-form (respecting 1.2s minimum fill time)
        await public_page.wait_for_timeout(1350)
        await public_page.locator("#lead-message").fill(
            "Necesitamos automatizar nuestro CRM e integrar un bot de Telegram para ventas."
        )
        await public_page.locator("#lead-contact").fill("@carlos_ventas")
        await public_page.locator("#lead-name").fill("Carlos · Grupo Sur")
        await public_page.locator("#lead-submit").click()
        await public_page.locator("#lead-success").wait_for(state="visible")
        await public_page.screenshot(
            path=str(preview / "public_spanish_after_admin.png"),
            full_page=False,
        )

        # Verify manual language switcher in header persists choice
        await public_page.locator("#language-select").select_option("de.html")
        await public_page.wait_for_url("**/de.html")
        await public_page.wait_for_load_state("networkidle")
        stored_lang = await public_page.evaluate(
            "localStorage.getItem('company-profile-language-selection')"
        )
        assert stored_lang == "de"

        # Verify lead appears in /admin and status can be updated
        await page.locator("#refresh-leads").click()
        lead_card = page.locator("#leads-list .lead-card").first
        await lead_card.wait_for(state="visible")
        assert "@carlos_ventas" in (await lead_card.text_content())
        assert "Carlos · Grupo Sur" in (await lead_card.text_content())
        await lead_card.locator("[data-lead-status]").select_option("in_progress")
        await page.get_by_text("Статус заявки обновлён").wait_for()

        await public_context.close()
        await context.close()
        await browser.close()
    if errors:
        raise RuntimeError("\n".join(errors))


async def main() -> None:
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
        application.LEADS_DB = None
        application.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        application.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        application.LOGIN_FAILURES.clear()
        application.LEAD_SUBMISSIONS.clear()
        application.app.config.update(
            TESTING=True,
            SECRET_KEY="browser-test-secret",
        )

        server = make_server("127.0.0.1", 0, application.app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        preview = ROOT / "output" / "preview"
        preview.mkdir(parents=True, exist_ok=True)
        try:
            await run_browser(f"http://127.0.0.1:{server.server_port}", preview)
        finally:
            server.shutdown()
            thread.join(timeout=3)

    print("Admin browser OK: setup, 5 languages, upload, save, auto-locale routing, E2E lead -> admin")


if __name__ == "__main__":
    asyncio.run(main())
