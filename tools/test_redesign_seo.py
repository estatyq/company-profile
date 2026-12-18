"""Comprehensive Playwright + SEO + Floating Quick-Contact Widget E2E test suite."""

from __future__ import annotations

import asyncio
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import threading

from playwright.async_api import async_playwright
from werkzeug.serving import make_server


ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as application  # noqa: E402
from content import T  # noqa: E402


TEST_LOCALES = (
    ("en", ""),
    ("uk", "uk.html"),
    ("id", "id.html"),
)

VIEWPORTS = (
    ("desktop", {"width": 1440, "height": 900}),
    ("mobile", {"width": 390, "height": 844}),
)


def _rects_overlap(a: dict, b: dict) -> bool:
    return not (
        a["right"] <= b["left"]
        or b["right"] <= a["left"]
        or a["bottom"] <= b["top"]
        or b["bottom"] <= a["top"]
    )


async def _verify_locale_viewport(
    browser,
    base_url: str,
    lang: str,
    html_file: str,
    vp_name: str,
    viewport: dict[str, int],
    errors: list[str],
) -> None:
    context = await browser.new_context(viewport=viewport, locale="en-US")
    page = await context.new_page()
    page.on(
        "console",
        lambda msg: errors.append(f"{lang}/{vp_name}:console:{msg.type}:{msg.text}")
        if msg.type == "error"
        else None,
    )
    page.on(
        "pageerror",
        lambda err: errors.append(f"{lang}/{vp_name}:pageerror:{err}"),
    )
    await page.add_init_script(
        f"localStorage.setItem('company-profile-language-selection', '{lang}');"
    )
    await page.goto(f"{base_url}/{html_file}", wait_until="networkidle")
    await page.evaluate("document.fonts.ready")

    # 1. Zero horizontal overflow
    dims = await page.evaluate(
        "() => ({ scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth })"
    )
    assert dims["scrollW"] <= dims["innerW"], (
        f"{lang}/{vp_name}: horizontal overflow {dims['scrollW']} > {dims['innerW']}"
    )

    # 2. All visible images (including lazy product shots) load with naturalWidth > 0
    img_count = await page.locator("img:not([hidden])").count()
    assert img_count >= 5, f"{lang}/{vp_name}: expected >=5 images, got {img_count}"
    for idx in range(img_count):
        img = page.locator("img:not([hidden])").nth(idx)
        await img.evaluate(
            "el => el.scrollIntoView({ behavior: 'instant', block: 'center' })"
        )
        await page.wait_for_function(
            """(el) => el.complete && el.naturalWidth > 0""",
            arg=await img.element_handle(),
            timeout=8000,
        )

    # Return instantly to top
    await page.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")

    # 3. Visible Engineering FAQ accordions expand & collapse cleanly
    faq_items = page.locator("#faq details.faq-item")
    faq_count = await faq_items.count()
    assert faq_count == len(T[lang]["web_faq_items"]), (
        f"{lang}/{vp_name}: expected {len(T[lang]['web_faq_items'])} FAQ items, got {faq_count}"
    )
    first_faq = faq_items.first
    await first_faq.evaluate(
        "el => el.scrollIntoView({ behavior: 'instant', block: 'center' })"
    )
    assert not await first_faq.evaluate("el => el.open")
    await first_faq.locator("summary").click()
    assert await first_faq.evaluate("el => el.open"), f"{lang}/{vp_name}: FAQ did not open"
    answer_box = await first_faq.locator(".faq-answer p").bounding_box()
    assert answer_box and answer_box["height"] > 15, (
        f"{lang}/{vp_name}: FAQ answer not visible after expand"
    )
    await first_faq.locator("summary").click()
    assert not await first_faq.evaluate("el => el.open"), (
        f"{lang}/{vp_name}: FAQ did not collapse"
    )

    await page.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")

    # 4. Floating Quick-Contact Widget visibility, placement & non-overlap
    trigger = page.locator("#quick-contact-trigger")
    panel = page.locator("#quick-contact-panel")
    assert await trigger.is_visible(), f"{lang}/{vp_name}: widget trigger not visible"
    assert await trigger.get_attribute("aria-expanded") == "false"
    assert await panel.is_hidden()

    layout = await page.evaluate(
        """() => {
            const box = (sel) => {
                const r = document.querySelector(sel)?.getBoundingClientRect();
                return r ? {left: r.left, right: r.right, top: r.top, bottom: r.bottom} : null;
            };
            return {
                innerW: window.innerWidth,
                innerH: window.innerHeight,
                trigger: box('#quick-contact-trigger'),
                heroPrimary: box('.hero-actions .btn-primary'),
                navCta: box('.nav-contact'),
            };
        }"""
    )
    trig = layout["trigger"]
    assert trig is not None
    assert trig["left"] > layout["innerW"] * 0.5, f"{lang}/{vp_name}: trigger not right-aligned"
    assert trig["top"] > layout["innerH"] * 0.5, f"{lang}/{vp_name}: trigger not bottom-aligned"
    assert trig["right"] <= layout["innerW"] + 1
    assert trig["bottom"] <= layout["innerH"] + 1
    assert not _rects_overlap(trig, layout["heroPrimary"]), (
        f"{lang}/{vp_name}: widget trigger overlaps hero CTA"
    )
    assert not _rects_overlap(trig, layout["navCta"]), (
        f"{lang}/{vp_name}: widget trigger overlaps header CTA"
    )

    # 5. Open widget -> verify localized copy & live hydrated /profile-{lang}.json links
    await trigger.click()
    await panel.wait_for(state="visible")
    assert await trigger.get_attribute("aria-expanded") == "true"

    title_text = (await page.locator("#quick-contact-title").text_content() or "").strip()
    assert title_text == T[lang]["web_widget_title"], (
        f"{lang}/{vp_name}: expected widget title {T[lang]['web_widget_title']!r}, got {title_text!r}"
    )

    hrefs = await page.locator("#quick-contact-channels a.qc-channel-row").evaluate_all(
        "nodes => nodes.map(n => n.getAttribute('href'))"
    )
    assert "https://t.me/xcombine_qa" in hrefs, f"{lang}/{vp_name}: missing Telegram link: {hrefs}"
    assert "https://wa.me/4915123456789" in hrefs, f"{lang}/{vp_name}: missing WhatsApp link: {hrefs}"
    assert "mailto:qa@xcombine.xyz" in hrefs, f"{lang}/{vp_name}: missing Email link: {hrefs}"

    # Panel stays within viewport
    panel_box = await panel.bounding_box()
    assert panel_box is not None
    assert panel_box["x"] >= 0 and panel_box["y"] >= 0
    assert panel_box["x"] + panel_box["width"] <= viewport["width"] + 1

    # 6. Close on Escape -> focus returns to trigger
    await page.keyboard.press("Escape")
    await panel.wait_for(state="hidden")
    assert await trigger.get_attribute("aria-expanded") == "false"
    focused_id = await page.evaluate("document.activeElement?.id || ''")
    assert focused_id == "quick-contact-trigger", (
        f"{lang}/{vp_name}: Escape should return focus to trigger, got {focused_id!r}"
    )

    # 7. Re-open & close on outside click
    await trigger.click()
    await panel.wait_for(state="visible")
    await page.mouse.click(8, 8)
    await panel.wait_for(state="hidden")
    assert await trigger.get_attribute("aria-expanded") == "false"

    # 8. Desktop EN: verify full-brief jump link closes panel & focuses #lead-message
    if lang == "en" and vp_name == "desktop":
        await trigger.click()
        await panel.wait_for(state="visible")
        await page.locator("#quick-contact-full-brief").click()
        await panel.wait_for(state="hidden")
        await page.wait_for_function(
            "() => document.activeElement?.id === 'lead-message'",
            timeout=3000,
        )

    # 9. Motion engine, WebGL hero shader, Flip toggle, Architecture configurator & Hotspots
    if vp_name == "desktop":
        await page.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")
        motion_globals = await page.evaluate(
            "() => Boolean(window.gsap && window.ScrollTrigger && window.Flip && window.Lenis)"
        )
        assert motion_globals, f"{lang}/{vp_name}: missing GSAP/ScrollTrigger/Flip/Lenis globals"

        shader_box = await page.locator("#hero-shader").bounding_box()
        assert shader_box and shader_box["width"] > 200 and shader_box["height"] > 200, (
            f"{lang}/{vp_name}: invalid #hero-shader bounding box {shader_box}"
        )

        flip_stage = page.locator("#chaos-flip-stage")
        await page.locator('[data-flip-target="chaos"]').click()
        assert await flip_stage.get_attribute("data-flip-mode") == "chaos"
        await page.locator('[data-flip-target="system"]').click()
        assert await flip_stage.get_attribute("data-flip-mode") == "system"

        eta_before = int((await page.locator("#arch-eta-weeks").text_content() or "0").strip())
        unselected_mod = page.locator('#arch-builder [data-arch-module][aria-pressed="false"]').first
        await unselected_mod.scroll_into_view_if_needed()
        await unselected_mod.click()
        eta_after = int((await page.locator("#arch-eta-weeks").text_content() or "0").strip())
        assert eta_after > eta_before, (
            f"{lang}/{vp_name}: #arch-eta-weeks did not increment ({eta_before} -> {eta_after})"
        )

        await page.locator("#arch-send-cta").click()
        await panel.wait_for(state="visible")
        prefilled = (await page.locator("#quick-lead-message").input_value()).strip()
        assert len(prefilled) > 10, f"{lang}/{vp_name}: quick-lead-message was not prefilled"
        await page.keyboard.press("Escape")
        await panel.wait_for(state="hidden")

        first_pin = page.locator(".shot-hotspot .hotspot-dot").first
        await first_pin.scroll_into_view_if_needed()
        await first_pin.click()
        first_popover = page.locator(".shot-hotspot.is-open .hotspot-popover").first
        await first_popover.wait_for(state="visible")
        has_overflow = await page.evaluate(
            "() => document.documentElement.scrollWidth > window.innerWidth + 1"
        )
        assert not has_overflow, f"{lang}/{vp_name}: horizontal overflow with open hotspot popover"
        await page.keyboard.press("Escape")
        await first_popover.wait_for(state="hidden")

    await context.close()


async def run_suite(base_url: str, data_dir: pathlib.Path) -> None:
    errors: list[str] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome")

        # Step A: Admin setup, publish live contacts into /profile-{lang}.json,
        # and verify Leadgen Hub + Editor remain fully functional.
        admin_ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
        admin_page = await admin_ctx.new_page()
        admin_page.on(
            "console",
            lambda msg: errors.append(f"admin:console:{msg.type}:{msg.text}")
            if msg.type == "error"
            else None,
        )
        admin_page.on(
            "pageerror", lambda err: errors.append(f"admin:pageerror:{err}")
        )
        await admin_page.goto(f"{base_url}/admin", wait_until="networkidle")
        await admin_page.locator('input[name="password"]').fill("QaRedesignPass!2026")
        await admin_page.locator('input[name="confirmation"]').fill("QaRedesignPass!2026")
        await admin_page.get_by_role("button", name="Создать пароль и войти").click()
        await admin_page.wait_for_load_state("networkidle")

        # Update contacts via editor so /profile-{lang}.json carries live TG/WA/Email
        await admin_page.locator("#contact-telegram").fill("@xcombine_qa")
        await admin_page.locator("#contact-whatsapp").fill("+49 151 23456789")
        await admin_page.locator("#contact-email").fill("qa@xcombine.xyz")
        await admin_page.locator("#save-content").click()
        await admin_page.get_by_text("Изменения опубликованы").wait_for()

        # Verify Leadgen Hub focus mode & editor workspace switch untouched
        await admin_page.locator('[data-workspace-mode="leadgen"]').click()
        await admin_page.locator("#leadgen-hub").wait_for(state="visible")
        await admin_page.locator('[data-workspace-mode="all"]').click()
        await admin_page.locator("#leads").wait_for(state="visible")

        # Step B: Audit Desktop (1440x900) and Mobile (390x844) across EN, UK, ID
        for lang, html_file in TEST_LOCALES:
            for vp_name, viewport in VIEWPORTS:
                await _verify_locale_viewport(
                    browser, base_url, lang, html_file, vp_name, viewport, errors
                )

        # Step C: Submit a real lead from the Floating Quick-Contact Widget -> SQLite -> /admin
        lead_ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900}, locale="uk-UA"
        )
        lead_page = await lead_ctx.new_page()
        lead_page.on(
            "console",
            lambda msg: errors.append(f"lead:console:{msg.type}:{msg.text}")
            if msg.type == "error"
            else None,
        )
        lead_page.on(
            "pageerror", lambda err: errors.append(f"lead:pageerror:{err}")
        )
        await lead_page.add_init_script(
            "localStorage.setItem('company-profile-language-selection', 'uk');"
        )
        await lead_page.goto(f"{base_url}/uk.html", wait_until="networkidle")
        # Respect app.py LEAD_MIN_FILL_MS = 1200 anti-spam check
        await lead_page.wait_for_timeout(1350)
        await lead_page.locator("#quick-contact-trigger").click()
        await lead_page.locator("#quick-contact-panel").wait_for(state="visible")
        await lead_page.locator("#quick-lead-contact").fill("@olena_crm_qa")
        await lead_page.locator("#quick-lead-message").fill(
            "Потрібна індивідуальна CRM та ШІ-бот у Telegram для відділу продажу."
        )
        await lead_page.locator("#quick-lead-submit").click()
        await lead_page.locator("#quick-lead-success").wait_for(state="visible")
        assert await lead_page.locator("#quick-lead-form").is_hidden()

        # Verify SQLite leads.db persistence in isolated temp DATA_DIR
        leads_db = data_dir / "leads.db"
        assert leads_db.exists(), "Expected leads.db to be created in temp DATA_DIR"
        conn = sqlite3.connect(str(leads_db))
        try:
            row = conn.execute(
                "SELECT channel, contact, message, lang, status FROM leads ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        assert row is not None, "Quick-contact widget lead missing from SQLite leads.db"
        assert row[0] == "telegram"
        assert row[1] == "@olena_crm_qa"
        assert "CRM" in row[2]
        assert row[3] == "uk"
        assert row[4] == "new"

        # Verify quick-contact lead appears in /admin UI
        await admin_page.locator("#refresh-leads").click()
        first_card = admin_page.locator("#leads-list .lead-card").first
        await first_card.wait_for(state="visible")
        card_text = await first_card.text_content() or ""
        assert "@olena_crm_qa" in card_text, (
            f"Quick-contact lead not rendered in /admin: {card_text!r}"
        )

        await lead_ctx.close()
        await admin_ctx.close()
        await browser.close()

    if errors:
        raise RuntimeError("\n".join(errors))


def main() -> None:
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
            SECRET_KEY="redesign-seo-test-secret",
        )

        server = make_server("127.0.0.1", 0, application.app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            asyncio.run(run_suite(f"http://127.0.0.1:{server.server_port}", data))
        finally:
            server.shutdown()
            thread.join(timeout=3)

    print(
        "Redesign & SEO E2E OK: EN/UK/ID desktop+mobile, 0 overflow, all images loaded, "
        "FAQ accordions, floating quick-contact widget -> SQLite -> /admin + Leadgen Hub intact"
    )


if __name__ == "__main__":
    main()
