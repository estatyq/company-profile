# -*- coding: utf-8 -*-
"""Build the Company Profile PDFs (EN + ID) and the Web Presentation (site/).

Usage:
    python build.py            -> Builds PDFs in output/ and Web version in site/
    python build.py --preview  -> Also renders PNG previews of every PDF page
"""
import asyncio
import hashlib
import html
import json
import os
import pathlib
import re
import shutil
import sys
from datetime import date

from PIL import Image
from playwright.async_api import async_playwright

from content import (
    BRAND_NAME,
    CONTACTS,
    LANGUAGES,
    OG_LOCALES,
    PRODUCT_URLS,
    PRODUCTS,
    language_text,
    product_text,
)

ROOT = pathlib.Path(__file__).resolve().parent
SCREENS = ROOT / "assets" / "screens"
WEB = ROOT / "assets" / "web"
BRAND_ASSETS = ROOT / "assets" / "brand"
OUT = ROOT / "output"
HTML_DIR = OUT / "html"
PREVIEW = OUT / "preview"
SITE_DIR = ROOT / "site"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://xcombine.xyz").rstrip("/")
INDEXNOW_KEY = os.getenv(
    "INDEXNOW_KEY", "b6a504d750414d729a1d74cc6f0f8d6e"
).strip()
GOOGLE_SITE_VERIFICATION = os.getenv("GOOGLE_SITE_VERIFICATION", "").strip()
BING_SITE_VERIFICATION = os.getenv("BING_SITE_VERIFICATION", "").strip()
YANDEX_SITE_VERIFICATION = os.getenv("YANDEX_SITE_VERIFICATION", "").strip()

e = html.escape


def _asset_version(path: pathlib.Path) -> str:
    """Return a short deterministic content hash for cache-busting asset URLs."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]

# --------------------------------------------------------------------------- images


def prepare_images():
    """Crop / compress website screenshots into web-ready JPEGs."""
    WEB.mkdir(parents=True, exist_ok=True)

    def save(img, name, width=None, quality=86):
        img = img.convert("RGB")
        if width and img.width > width:
            img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
        img.save(WEB / name, "JPEG", quality=quality, optimize=True, progressive=True)

    if (SCREENS / "rieltix_crm-properties.png").exists():
        crm = Image.open(SCREENS / "rieltix_crm-properties.png")
        save(crm.crop((0, 0, 1600, 700)), "rieltix_crm.jpg")
    if (SCREENS / "rieltix_public-site.png").exists():
        save(Image.open(SCREENS / "rieltix_public-site.png"), "rieltix_site.jpg")
    if (SCREENS / "mapest_map2.png").exists():
        platform = Image.open(SCREENS / "mapest_map2.png").convert("RGB")
        save(
            platform.crop((0, 0, 2880, 1240)),
            "mapest_platform.jpg",
            width=1600,
            quality=92,
        )
    elif (SCREENS / "mapest_hero.png").exists():
        platform = Image.open(SCREENS / "mapest_hero.png").convert("RGB")
        save(
            platform.crop((0, 0, 2880, 1240)),
            "mapest_platform.jpg",
            width=1600,
            quality=92,
        )
    elif (SCREENS / "mapest_cards.png").exists():
        cards = Image.open(SCREENS / "mapest_cards.png")
        save(cards.crop((180, 200, 2700, 1460)), "mapest_platform.jpg", width=1600, quality=92)
    if (SCREENS / "mapest_mobile.png").exists():
        save(Image.open(SCREENS / "mapest_mobile.png"), "mapest_mobile.jpg", width=600, quality=88)
    if (SCREENS / "forma_en_doc.png").exists():
        save(Image.open(SCREENS / "forma_en_doc.png"), "forma_doc.jpg", width=1600)


# --------------------------------------------------------------------------- icons

ICONS = {
    "crm": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "bot": '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4"/><circle cx="12" cy="3" r="1"/><path d="M9 13v1.5M15 13v1.5"/><path d="M2 13v3M22 13v3"/>',
    "zap": '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "globe": '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    "code": '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><path d="M14 4l-4 16"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "target": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    "sliders": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    "check": '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
    "wallet": '<path d="M20 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h15v4"/><path d="M3 5v14a2 2 0 0 0 2 2h15v-4"/><path d="M17 11h4v6h-4a3 3 0 0 1 0-6z"/>',
    "layers": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
    "inbox": '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    "sparkle": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    "database": '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>',
    "tasks": '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    "bell": '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
    "whatsapp": '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>',
    "telegram": '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4 20-7z"/>',
    "email": '<rect x="2" y="4" width="20" height="16" rx="2"/><polyline points="22,6 12,13 2,6"/>',
    "website": '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    "out": '<path d="M7 17 17 7"/><path d="M7 7h10v10"/>',
    "tick": '<polyline points="20 6 9 17 4 12"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "project": '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M12 22V12M21 7l-9 5-9-5"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/><path d="m9 16 2 2 4-4"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "message": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
}


def icon(name, cls=""):
    cls_attr = f' class="{cls}"' if cls else ""
    return (
        f'<svg{cls_attr} aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{ICONS.get(name, "")}</svg>'
    )


LOGO = (
    '<svg viewBox="0 0 48 48" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
    '<path fill="#31DFD5" d="M24 2 L34 7.774 L34 26.826 L27 30.867 L27 18.166 L14 10.66 L14 7.774 Z" '
    'transform="rotate(0 24 24) translate(24 15) scale(.84) translate(-24 -15)"/>'
    '<path fill="#31DFD5" d="M24 2 L34 7.774 L34 26.826 L27 30.867 L27 18.166 L14 10.66 L14 7.774 Z" '
    'transform="rotate(120 24 24) translate(24 15) scale(.84) translate(-24 -15)"/>'
    '<path fill="#3B73F1" d="M24 2 L34 7.774 L34 26.826 L27 30.867 L27 18.166 L14 10.66 L14 7.774 Z" '
    'transform="rotate(240 24 24) translate(24 15) scale(.84) translate(-24 -15)"/>'
    '</svg>'
)

# --------------------------------------------------------------------------- helpers


def contact_href(kind, value):
    if not value:
        return None
    if kind == "whatsapp":
        return "https://wa.me/" + re.sub(r"\D", "", value)
    if kind == "telegram":
        return "https://t.me/" + value.lstrip("@").replace("https://t.me/", "")
    if kind == "email":
        return "mailto:" + value
    if kind == "website":
        return value if value.startswith("http") else "https://" + value
    return None


def host(url):
    return url.replace("https://", "").replace("http://", "").rstrip("/")


def brand_mark(t):
    if BRAND_NAME:
        return (
            f'<div class="mark">{LOGO}<span class="brand-name">{e(BRAND_NAME)}</span>'
            f'<span class="submark">{e(t.get("brand_submark", "software product studio"))}</span></div>'
        )
    return f'<div class="mark">{LOGO}<span>{e(t["descriptor"])}</span></div>'


def chrome(t, eyebrow, page_no, total):
    shown_products = PRODUCTS[:4]
    links = "".join(f'<a href="{e(p["url"])}">{e(host(p["url"]))}</a>' for p in shown_products)
    if len(PRODUCTS) > len(shown_products):
        links += f'<span class="links-more">+{len(PRODUCTS) - len(shown_products)}</span>'
    top = (
        f'<div class="bg-glow"></div><div class="bg-grid"></div>'
        f'<header class="top"><div class="eyebrow"><span class="dot"></span>{e(eyebrow)}</div>'
        f'{brand_mark(t)}</header>'
    )
    foot = (
        f'<footer class="foot"><span>{e(t["doc_label"])} · {t["year"]}</span>'
        f'<span class="links">{links}</span><span class="num">{page_no:02d} / {total:02d}</span></footer>'
    )
    return top, foot


# --------------------------------------------------------------------------- pages


def page_cover(t, lang, img_prefix="../../assets/web/"):
    long_cls = " long" if len(t["cover_title_a"] + t["cover_title_b"]) > 44 else ""
    pills = ""
    for p in PRODUCTS[:3]:
        name = p["name"]
        url = p["url"]
        sub = product_text(p, "cover_sub", lang)
        cls = p.get("badge_color", "r")
        pills += (
            f'<a class="pill" href="{url}"><span class="pm {cls}">{name[0].upper()}</span>'
            f'<span><b>{e(name)}</b><small>{e(sub)} · {host(url)}</small></span>{icon("out")}</a>'
        )
    if len(PRODUCTS) > 3:
        pills += (
            f'<a class="pill pill-more" href="#products"><span class="pm">+{len(PRODUCTS) - 3}</span>'
            f'<span><b>{e(t.get("ui_more_projects", "More projects"))}</b>'
            f'<small>{e(t.get("ui_view_portfolio", "View portfolio"))}</small></span>{icon("out")}</a>'
        )
    return f"""
<section class="page cover">
  <div class="bg-glow"></div><div class="bg-grid"></div>
  <header class="top">{brand_mark(t)}
    <div class="eyebrow" data-cover-eyebrow>{e(t.get("cover_eyebrow", "Software · AI · Automation"))}</div></header>
  <div class="left">
    <span class="chip"><span class="dot"></span>{e(t["cover_chip"])}</span>
    <h1 class="h1{long_cls}">{e(t["cover_title_a"])}<br><span class="grad">{e(t["cover_title_b"])}</span></h1>
    <div class="sub">{e(t["cover_sub"])}</div>
    <p class="lead">{e(t["cover_lead"])}</p>
    <div class="cover-actions">
      <a class="cover-button primary" href="#contact"><span data-cover-cta-primary>{e(t.get("cover_cta_primary", "Discuss your idea"))}</span>{icon("out")}</a>
      <a class="cover-button secondary" href="#products"><span data-cover-cta-secondary>{e(t.get("cover_cta_secondary", "Explore products"))}</span></a>
    </div>
    <div class="cover-trust"><span class="dot"></span><span data-cover-trust>{e(t.get("cover_trust", "Built for real operations. Designed to evolve."))}</span></div>
  </div>
  <div class="collage">
    <div class="frame f1"><div class="bar"><i></i><i></i><i></i><span>rieltix.com · catalog</span></div>
      <img src="{img_prefix}rieltix_site.jpg" alt="Rieltix"></div>
    <div class="phone ph"><img src="{img_prefix}mapest_mobile.jpg" alt="Mapest"></div>
  </div>
  <div class="fade-r"></div><div class="fade-b"></div>
  <div class="products"><div class="label">{e(t["cover_products_label"])}</div><div class="row">{pills}</div></div>
</section>"""


def page_who(t, page_no, total):
    top, foot = chrome(t, t["p2_eyebrow"], page_no, total)
    probs = "".join(
        f'<div class="card prob"><span class="n">0{i + 1}</span><div><div class="h3">{e(h)}</div>'
        f'<p class="body">{e(b)}</p></div></div>'
        for i, (h, b) in enumerate(t["p2_problems"])
    )
    flow_icons = ["inbox", "sparkle", "database", "tasks", "bell"]
    nodes = []
    for i, (h, s) in enumerate(t["p2_flow"]):
        hl = " hl" if i == 1 else ""
        nodes.append(
            f'<div class="node{hl}"><div class="icon">{icon(flow_icons[i])}</div><b>{e(h)}</b><small>{e(s)}</small></div>'
        )
    flow = '<div class="arrow"></div>'.join(nodes)
    rows = "".join(
        f'<tr><td class="bad"><span>{icon("x")}{e(a)}</span></td>'
        f'<td class="good"><span style="color:var(--text)"><span style="color:var(--cyan)">{icon("tick")}</span>{e(b)}</span></td></tr>'
        for a, b in t["p2_cmp"]
    )
    h_bad, h_good = t["p2_cmp_head"]
    return f"""
<section class="page p2">{top}
  <div class="head">
    <h2 class="h2">{e(t["p2_title_a"])}<br><span class="grad">{e(t["p2_title_b"])}</span></h2>
    <p class="lead">{e(t["p2_lead"])}</p>
  </div>
  <div class="problems"><div class="label">{e(t["p2_problems_label"])}</div><div class="grid">{probs}</div></div>
  <div class="bottom">
    <div class="card flowcard"><div class="label">{e(t["p2_flow_label"])}</div><div class="flow">{flow}</div></div>
    <div class="card cmpcard"><div class="label">{e(t["p2_cmp_label"])}</div>
      <table class="cmp"><tr><th>{e(h_bad)}</th><th class="good">{e(h_good)}</th></tr>{rows}</table></div>
  </div>
{foot}</section>"""


def page_products(t, lang, products, page_no, total, chunk_index=0, chunk_count=1,
                  img_prefix="../../assets/web/"):
    eyebrow = t["p3_eyebrow"]
    title = t["p3_title"]
    lead = t["p3_lead"]
    if chunk_index:
        eyebrow = f"{t['p3_eyebrow']} · {chunk_index + 1}"
        title = t.get("p3_title_continued", title)
    top, foot = chrome(t, eyebrow, page_no, total)
    cards = ""
    col_style = f"grid-template-columns: repeat({len(products)}, 1fr);" if len(products) <= 4 else ""
    for p in products:
        url = p["url"]
        name = p["name"]
        shot = p.get("shot", "")
        status = product_text(p, "status", lang) or "Live"
        tag = product_text(p, "tag", lang)
        features = product_text(p, "features", lang)
        benefit = product_text(p, "benefit", lang)
        feats = "".join(f"<li>{icon('tick')}<span>{e(f)}</span></li>" for f in features)
        cards += f"""
    <div class="card prod">
      <a class="shot" href="{url}"><img src="{img_prefix}{shot}" alt="{e(name)}">
        <span class="status"><i></i>{e(status)}</span></a>
      <div class="info">
        <div class="name"><b>{e(name)}</b><a class="product-action" href="{url}" title="{e(host(url))}">{e(t.get("ui_open_product", "Open product"))}{icon("out")}</a></div>
        <div class="tag">{e(tag)}</div>
        <ul>{feats}</ul>
        <div class="benefit"><span class="label">{e(t["benefit_label"])}</span>{e(benefit)}</div>
      </div>
    </div>"""
    if not cards:
        cards = '<div class="portfolio-empty"><b>Portfolio</b><span>Add your first project in the editor.</span></div>'
    return f"""
<section class="page p3"{f' id="products"' if chunk_index == 0 else ''} data-product-page="{chunk_index}">{top}
  <div class="head"><h2 class="h2">{e(title)}</h2><p class="lead">{e(lead)}</p></div>
  <div class="cards" style="{col_style}">{cards}</div>
{foot}</section>"""


def page_services(t, page_no, total):
    top, foot = chrome(t, t["p4_eyebrow"], page_no, total)
    cards = ""
    for ic, title, body, ex in t["services"]:
        ex_html = e(ex)
        for marker in ("Voice AI assistant — in development", "Asisten suara AI — sedang dikembangkan"):
            if marker in ex:
                ex_html = e(ex.replace(marker, "")).rstrip(". ") + ". <em>" + e(marker) + "</em>"
        cards += (
            f'<div class="card svc"><div class="toprow"><div class="icon">{icon(ic)}</div>'
            f'<div class="h3">{e(title)}</div></div><p class="body">{e(body)}</p>'
            f'<div class="ex"><b>{e(t["example_label"])}</b>{ex_html}</div></div>'
        )
    return f"""
<section class="page p4" id="development">{top}
  <div class="head"><h2 class="h2">{e(t["p4_title"])}</h2><p class="lead">{e(t["p4_lead"])}</p></div>
  <div class="grid">{cards}</div>
{foot}</section>"""


def page_why(t, page_no, total):
    top, foot = chrome(t, t["p5_eyebrow"], page_no, total)
    phases = "".join(
        f'<div class="phase"><div class="dotc"><i></i></div><div><div class="t"><span>{e(a)}</span>{e(b)}</div>'
        f'<div class="d">{e(c)}</div></div></div>'
        for a, b, c in t["p5_phases"]
    )
    bens = "".join(
        f'<div class="card ben"><div class="icon">{icon(ic)}</div><div><div class="h3">{e(h)}</div>'
        f'<p class="body">{e(b)}</p></div></div>'
        for ic, h, b in t["benefits"]
    )
    return f"""
<section class="page p5" id="partnership">{top}
  <div class="leftcol">
    <h2 class="h2">{e(t["p5_title_a"])}<br><span class="grad">{e(t["p5_title_b"])}</span></h2>
    <p class="lead">{e(t["p5_lead"])}</p>
    <div class="card phases"><div class="label" style="margin-bottom:14px">{e(t["p5_phases_label"])}</div>{phases}</div>
  </div>
  <div class="grid">{bens}</div>
{foot}</section>"""


def page_contact(t, page_no, total, brand_prefix="../../assets/brand/"):
    top, foot = chrome(t, t["p6_eyebrow"], page_no, total)
    steps = "".join(
        f'<div class="step"><div class="num">{i + 1}</div><b>{e(h)}</b><p>{e(b)}</p></div>'
        for i, (h, b) in enumerate(t["steps"])
    )
    model_icons = ["project", "calendar"]
    models = "".join(
        f'<div class="card model"><div class="icon">{icon(model_icons[i])}</div><div><div class="h3">{e(h)}</div>'
        f'<p class="body">{e(b)}</p></div></div>'
        for i, (h, b) in enumerate(t["models"])
    )
    contacts = ""
    for kind in ("whatsapp", "telegram", "email", "website"):
        val = CONTACTS.get(kind, "")
        if not val:
            continue
        href = contact_href(kind, val)
        inner = (
            f'<div class="ci">{icon(kind)}</div><div><small>{e(t["contact_labels"][kind])}</small>'
            + f"<b>{e(val)}</b>"
            + "</div>"
        )
        contacts += f'<a class="contact" href="{href}">{inner}</a>' if href else f'<div class="contact">{inner}</div>'
    return f"""
<section class="page p6" id="process">{top}
  <div class="title"><h2 class="h2">{e(t["p6_title"])}</h2></div>
  <div class="steps">{steps}</div>
  <div class="bottom">
    <div class="models"><div class="label">{e(t["models_label"])}</div>{models}</div>
    <div class="cta" id="contact">
      <div class="cta-main">
        <div class="cta-copy">
          <div class="q">{e(t["cta_a"])} <span class="grad">{e(t["cta_b"])}</span></div>
          <p class="note">{e(t["cta_note"])}</p>
        </div>
        <img class="contact-companion" src="{brand_prefix}xcombine-companion.svg" alt="">
      </div>
      <div class="contacts">{contacts}</div>
    </div>
  </div>
{foot}</section>"""


def balanced_chunks(items, page_size=3):
    if not items:
        return [[]]
    page_count = (len(items) + page_size - 1) // page_size
    base_size, extra = divmod(len(items), page_count)
    chunks = []
    cursor = 0
    for index in range(page_count):
        size = base_size + (1 if index < extra else 0)
        chunks.append(items[cursor:cursor + size])
        cursor += size
    return chunks


def build_pages(t, lang, img_prefix, page_size=3):
    chunks = balanced_chunks(PRODUCTS, page_size)
    total = 2 + len(chunks) + 3
    pages = [
        page_cover(t, lang, img_prefix=img_prefix),
        page_who(t, 2, total),
    ]
    for i, chunk in enumerate(chunks):
        pages.append(
            page_products(
                t, lang, chunk, 3 + i, total,
                chunk_index=i, chunk_count=len(chunks), img_prefix=img_prefix,
            )
        )
    services_page = 3 + len(chunks)
    pages.extend([
        page_services(t, services_page, total),
        page_why(t, services_page + 1, total),
        page_contact(
            t,
            services_page + 2,
            total,
            img_prefix.replace("assets/web/", "assets/brand/"),
        ),
    ])
    return pages


def public_profile_data(lang):
    """Serializable content used by the web interface and in-browser editor."""
    t = language_text(lang)
    return {
        "version": 2,
        "lang": lang,
        "brand": BRAND_NAME or t["descriptor"],
        "logo": "",
        "descriptor": t["descriptor"],
        "docLabel": t["doc_label"],
        "year": t["year"],
        "contacts": dict(CONTACTS),
        "products": [
            {
                "id": p["id"],
                "name": p["name"],
                "url": p["url"],
                "shot": p.get("shot", ""),
                "coverSub": product_text(p, "cover_sub", lang),
                "status": product_text(p, "status", lang) or "Live",
                "tag": product_text(p, "tag", lang),
                "problem": product_text(p, "problem", lang),
                "features": list(product_text(p, "features", lang)),
                "integrations": list(product_text(p, "integrations", lang)),
                "benefit": product_text(p, "benefit", lang),
                "actionLabel": p.get("action_label", ""),
                "badgeColor": p.get("badge_color", "r"),
            }
            for p in PRODUCTS
        ],
        "text": t,
    }


def render_html_pdf(lang):
    t = language_text(lang)
    pages = build_pages(t, lang, img_prefix="../../assets/web/")
    title = f"{t['doc_label']} — {BRAND_NAME or t['descriptor']} ({lang.upper()})"
    return f"""<!doctype html>
<html lang="{t['lang']}"><head><meta charset="utf-8"><title>{e(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@300..800&family=Geist+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../../template/style.css"></head>
<body>{''.join(pages)}</body></html>"""


OWN_PRODUCT_IDS = {"rieltix", "mapest", "forma"}
_IMAGE_DIM_CACHE: dict[str, tuple[int, int]] = {}


def web_image_dimensions(shot: str) -> tuple[int, int]:
    """Return actual pixel dimensions (width, height) for an image in assets/web/."""
    if not shot:
        return (1600, 1000)
    if shot in _IMAGE_DIM_CACHE:
        return _IMAGE_DIM_CACHE[shot]
    for candidate in (WEB / shot, SITE_DIR / "assets" / "web" / shot):
        if candidate.exists():
            try:
                with Image.open(candidate) as img:
                    dims = (int(img.width), int(img.height))
                    _IMAGE_DIM_CACHE[shot] = dims
                    return dims
            except OSError:
                pass
    return (1600, 1000)


def _render_web_product_card(product: dict, t: dict) -> str:
    pid = product.get("id", "")
    name = product.get("name", "")
    url = product.get("url", "")
    shot = product.get("shot", "")
    status = product.get("status", "Live")
    cover_sub = product.get("coverSub", "")
    tag = product.get("tag", "")
    problem = product.get("problem", "")
    features = product.get("features") or []
    integrations = product.get("integrations") or []
    benefit = product.get("benefit", "")
    action_label = product.get("actionLabel") or t.get("ui_open_product", "Open product")
    badge_color = product.get("badgeColor", "r")
    browser_host = host(url) if url else name.lower()

    if shot:
        img_w, img_h = web_image_dimensions(shot)
        shot_img = (
            f'<img src="assets/web/{e(shot)}" '
            f'alt="{e(name)} — {e(tag or cover_sub or name)}" '
            f'width="{img_w}" height="{img_h}" loading="lazy" decoding="async">'
        )
        hotspots = (t.get("web_product_hotspots") or {}).get(pid) or []
        hotspots_html = "".join(
            f'<div class="shot-hotspot" style="--hx: {int(pin["x"])}%; --hy: {int(pin["y"])}%;">'
            f'<button type="button" class="hotspot-dot" aria-expanded="false" aria-label="{e(pin["label"])}">'
            f'<span aria-hidden="true">+</span>'
            f'</button>'
            f'<div class="hotspot-popover" role="region" aria-label="{e(pin["label"])}" hidden>'
            f'<strong>{e(pin["label"])}</strong>'
            f'<p>{e(pin["detail"])}</p>'
            f'</div>'
            f'</div>'
            for pin in hotspots
        )
        media_inner = (
            f'<div class="product-browser">'
            f'<div class="product-browser-bar">'
            f'<span class="browser-dot" aria-hidden="true"></span>'
            f'<span class="browser-host">{e(browser_host)}</span>'
            f'</div>'
            f'<div class="product-browser-shot">{shot_img}{hotspots_html}</div>'
            f'</div>'
        )
    else:
        monogram = e((name or "P")[:2].upper())
        media_inner = f'<div class="product-monogram"><span>{monogram}</span></div>'

    badges = []
    if status:
        badges.append(
            f'<span class="badge-status"><span class="status-dot" aria-hidden="true"></span>{e(status)}</span>'
        )
    if pid in OWN_PRODUCT_IDS:
        badges.append(
            f'<span class="badge-own">{e(t["web_product_badge_own"])}</span>'
        )
    if cover_sub:
        badges.append(f'<span class="badge-cat">{e(cover_sub)}</span>')

    blocks = []
    if problem:
        blocks.append(
            f'<div class="product-block">'
            f'<span class="block-label">{e(t["web_product_problem_label"])}</span>'
            f'<p>{e(problem)}</p>'
            f'</div>'
        )
    if features:
        items_html = "".join(
            f'<li>{icon("tick")}<span>{e(feat)}</span></li>'
            for feat in features
        )
        blocks.append(
            f'<div class="product-block">'
            f'<span class="block-label">{e(t["web_product_built_label"])}</span>'
            f'<ul class="product-features" role="list">{items_html}</ul>'
            f'</div>'
        )
    if integrations:
        chips_html = "".join(
            f'<span class="tech-chip">{e(chip)}</span>'
            for chip in integrations
        )
        blocks.append(
            f'<div class="product-block">'
            f'<span class="block-label">{e(t["web_product_tech_label"])}</span>'
            f'<div class="product-chips">{chips_html}</div>'
            f'</div>'
        )
    if benefit:
        blocks.append(
            f'<div class="product-benefit">'
            f'<span class="block-label">{e(t["web_product_value_label"])}</span>'
            f'<p>{e(benefit)}</p>'
            f'</div>'
        )

    footer_html = ""
    if url:
        footer_html = (
            f'<div class="product-footer">'
            f'<a class="product-link" href="{e(url)}" target="_blank" rel="noopener">'
            f'<span>{e(action_label)}</span>'
            f'<span class="product-host">{e(host(url))}{icon("out")}</span>'
            f'</a>'
            f'</div>'
        )

    title_html = (
        f'<a href="{e(url)}" target="_blank" rel="noopener">{e(name)}</a>'
        if url
        else e(name)
    )
    tag_html = f'<p class="product-tag">{e(tag)}</p>' if tag else ""

    return (
        f'<article class="product-card" data-product-id="{e(pid)}" data-accent="{e(badge_color)}">'
        f'<div class="product-media">{media_inner}</div>'
        f'<div class="product-body">'
        f'<div class="product-badges">{"".join(badges)}</div>'
        f'<div class="product-head"><h3>{title_html}</h3>{tag_html}</div>'
        f'<div class="product-details">{"".join(blocks)}</div>'
        f'{footer_html}'
        f'</div>'
        f'</article>'
    )


def _render_direct_contacts(t: dict, contacts: dict) -> str:
    labels = t.get("contact_labels", {})
    cards = []
    for kind in ("telegram", "whatsapp", "email"):
        val = (contacts.get(kind) or "").strip()
        href = contact_href(kind, val)
        if not val or not href:
            continue
        ext_attrs = ' target="_blank" rel="noopener"' if kind != "email" else ""
        cards.append(
            f'<a class="direct-contact-card" data-contact-kind="{kind}" href="{e(href)}"{ext_attrs}>'
            f'<span class="direct-contact-icon">{icon(kind)}</span>'
            f'<span class="direct-contact-copy">'
            f'<small>{e(labels.get(kind, kind.title()))}</small>'
            f'<strong>{e(val)}</strong>'
            f'</span>'
            f'<span class="direct-contact-arrow">{icon("out")}</span>'
            f'</a>'
        )
    return "".join(cards)


def _render_quick_contact_channels(t: dict, contacts: dict) -> str:
    label_keys = {
        "telegram": "web_widget_tg",
        "whatsapp": "web_widget_wa",
        "email": "web_widget_email",
    }
    fallback_labels = t.get("contact_labels", {})
    rows = []
    for kind in ("telegram", "whatsapp", "email"):
        val = (contacts.get(kind) or "").strip()
        href = contact_href(kind, val)
        if not val or not href:
            continue
        ext_attrs = ' target="_blank" rel="noopener"' if kind != "email" else ""
        title_text = t.get(label_keys[kind]) or fallback_labels.get(kind, kind.title())
        rows.append(
            f'<a class="qc-channel-row" data-contact-kind="{kind}" href="{e(href)}"{ext_attrs}>'
            f'<span class="qc-channel-icon">{icon(kind)}</span>'
            f'<span class="qc-channel-copy">'
            f'<strong>{e(title_text)}</strong>'
            f'<small>{e(val)}</small>'
            f'</span>'
            f'<span class="qc-channel-arrow">{icon("out")}</span>'
            f'</a>'
        )
    return "".join(rows)


def _json_ld_script(script_id: str, payload: dict) -> str:
    serialized = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f'<script id="{script_id}" type="application/ld+json">{serialized}</script>'


def render_web_site(lang):
    t = language_text(lang)
    meta = LANGUAGES[lang]
    profile_data = public_profile_data(lang)
    brand = BRAND_NAME or t["descriptor"]
    web_title = t["web_meta_title"]
    title = web_title if brand.lower() in web_title.lower() else f"{brand} — {web_title}"
    meta_desc = t["web_meta_desc"]
    og_image_alt = t.get("web_og_image_alt") or f"{brand} — {web_title}"
    profile_json = json.dumps(profile_data, ensure_ascii=False).replace("</", "<\\/")
    page_path = meta["html"] if lang != "en" else ""
    canonical = f"{PUBLIC_BASE_URL}/{page_path}"
    language_options = "".join(
        f'<option value="{e(m["html"])}" data-code="{code}"{" selected" if code == lang else ""}>'
        f'{e(m["native"])}</option>'
        for code, m in LANGUAGES.items()
    )
    language_alternates = "".join(
        f'<link rel="alternate" hreflang="{code}" '
        f'href="{PUBLIC_BASE_URL}/{m["html"] if code != "en" else ""}">'
        for code, m in LANGUAGES.items()
    )
    language_alternates += (
        f'<link rel="alternate" hreflang="x-default" href="{PUBLIC_BASE_URL}/">'
    )
    og_alternate_meta = "\n".join(
        f'<meta property="og:locale:alternate" content="{OG_LOCALES[alt_code]}">'
        for alt_code in LANGUAGES
        if alt_code != lang
    )
    social_image = f"{PUBLIC_BASE_URL}/assets/brand/xcombine-preview.png"

    # 1. Organization / ProfessionalService schema (#organization-schema — must stay compatible with check_seo.py)
    organization_schema = {
        "@context": "https://schema.org",
        "@type": "ProfessionalService",
        "@id": f"{PUBLIC_BASE_URL}/#organization",
        "name": brand,
        "url": f"{PUBLIC_BASE_URL}/",
        "description": meta_desc,
        "logo": f"{PUBLIC_BASE_URL}/assets/brand/xcombine-logo-color.png",
        "image": social_image,
        "areaServed": "Worldwide",
        "knowsLanguage": list(LANGUAGES),
        "knowsAbout": t.get("web_seo_knows_about", []),
        "serviceType": t.get(
            "web_seo_service_types",
            [svc[1] for svc in t["web_services_items"]],
        ),
        "hasOfferCatalog": {
            "@type": "OfferCatalog",
            "name": t["web_services_title"],
            "itemListElement": [
                {
                    "@type": "Offer",
                    "itemOffered": {
                        "@type": "Service",
                        "name": svc_title,
                        "description": f"{svc_build} {svc_value}",
                    },
                }
                for _, svc_title, _, svc_build, svc_value in t["web_services_items"]
            ],
        },
    }
    if CONTACTS.get("email"):
        organization_schema["email"] = CONTACTS["email"]
    if CONTACTS.get("email") or CONTACTS.get("website"):
        contact_point = {
            "@type": "ContactPoint",
            "contactType": "sales",
            "availableLanguage": [m["native"] for m in LANGUAGES.values()],
        }
        if CONTACTS.get("email"):
            contact_point["email"] = CONTACTS["email"]
        if CONTACTS.get("website"):
            contact_point["url"] = CONTACTS["website"]
        organization_schema["contactPoint"] = contact_point
    organization_schema["sameAs"] = [
        product["url"] for product in PRODUCTS if product.get("url")
    ]

    # 2. WebSite schema
    website_schema = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "@id": f"{PUBLIC_BASE_URL}/#website",
        "url": f"{PUBLIC_BASE_URL}/",
        "name": brand,
        "description": meta_desc,
        "inLanguage": lang,
        "publisher": {"@id": f"{PUBLIC_BASE_URL}/#organization"},
    }

    # 3. WebPage + BreadcrumbList schema
    breadcrumb_items = [
        {
            "@type": "ListItem",
            "position": 1,
            "name": t.get("web_seo_breadcrumb_home", "Home"),
            "item": f"{PUBLIC_BASE_URL}/",
        }
    ]
    if lang != "en":
        breadcrumb_items.append(
            {
                "@type": "ListItem",
                "position": 2,
                "name": meta["native"],
                "item": canonical,
            }
        )
    webpage_schema = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage",
                "@id": f"{canonical}#webpage",
                "url": canonical,
                "name": title,
                "description": meta_desc,
                "inLanguage": lang,
                "isPartOf": {"@id": f"{PUBLIC_BASE_URL}/#website"},
                "about": {"@id": f"{PUBLIC_BASE_URL}/#organization"},
                "primaryImageOfPage": {
                    "@type": "ImageObject",
                    "url": social_image,
                    "width": 1200,
                    "height": 720,
                },
                "breadcrumb": {"@id": f"{canonical}#breadcrumb"},
            },
            {
                "@type": "BreadcrumbList",
                "@id": f"{canonical}#breadcrumb",
                "itemListElement": breadcrumb_items,
            },
        ],
    }

    # 4. Products ItemList / SoftwareApplication schema
    products_schema = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": t["web_products_title"],
        "numberOfItems": len(PRODUCTS),
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": idx,
                "item": {
                    "@type": "SoftwareApplication",
                    "name": p["name"],
                    "url": p["url"],
                    "applicationCategory": p.get(
                        "application_category", "BusinessApplication"
                    ),
                    "operatingSystem": p.get("operating_system", "Web"),
                    "description": (
                        f"{product_text(p, 'tag', lang)}. "
                        f"{product_text(p, 'benefit', lang)}"
                    ),
                    "image": f"{PUBLIC_BASE_URL}/assets/web/{p['shot']}",
                    "featureList": list(product_text(p, "features", lang)),
                    "creator": {"@id": f"{PUBLIC_BASE_URL}/#organization"},
                },
            }
            for idx, p in enumerate(PRODUCTS, start=1)
        ],
    }

    # 5. Engineering FAQPage schema (1:1 synchronized with visible <details> FAQ items)
    faq_items = t.get("web_faq_items", [])
    faq_schema = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": a,
                },
            }
            for q, a in faq_items
        ],
    }

    verification_meta = "\n".join(
        f'<meta name="{name}" content="{e(token)}">'
        for name, token in (
            ("google-site-verification", GOOGLE_SITE_VERIFICATION),
            ("msvalidate.01", BING_SITE_VERIFICATION),
            ("yandex-verification", YANDEX_SITE_VERIFICATION),
        )
        if token
    )

    web_brand = (
        f'<a class="web-brand" href="{e(meta["html"])}" '
        f'aria-label="{e(brand)} — {e(t.get("brand_submark", "software product studio"))}">'
        '<img class="brand-lockup" src="assets/brand/xcombine-logo-compact.svg" '
        'width="164" height="32" alt="">'
        f'<span class="web-brand-fallback" hidden>{e(brand)}</span>'
        '</a>'
    )

    hero_pillars_html = "".join(
        f'<li>{icon("tick")}<span>{e(pillar)}</span></li>'
        for pillar in t["web_hero_pillars"]
    )
    hero_products_html = "".join(
        f'<a class="hero-product-pill" href="{e(p["url"])}" target="_blank" rel="noopener">'
        f'<span class="pill-dot" aria-hidden="true"></span>'
        f'<span class="pill-copy"><strong>{e(p["name"])}</strong><small>{e(p["coverSub"])}</small></span>'
        f'{icon("out")}'
        f'</a>'
        for p in profile_data["products"][:4]
        if p.get("url")
    )

    hero_shot_w, hero_shot_h = web_image_dimensions("rieltix_crm.jpg")

    services_html = "".join(
        f'<article class="service-card">'
        f'<div class="service-card-head">'
        f'<span class="service-index" aria-hidden="true">0{idx}</span>'
        f'<span class="service-icon" aria-hidden="true">{icon(svc_icon)}</span>'
        f'<h3>{e(svc_title)}</h3>'
        f'</div>'
        f'<div class="service-card-body">'
        f'<div class="service-row">'
        f'<span class="block-label">{e(t["web_services_problem_label"])}</span>'
        f'<p>{e(svc_problem)}</p>'
        f'</div>'
        f'<div class="service-row">'
        f'<span class="block-label">{e(t["web_services_build_label"])}</span>'
        f'<p>{e(svc_build)}</p>'
        f'</div>'
        f'<div class="service-row service-row-value">'
        f'<span class="block-label">{e(t["web_services_value_label"])}</span>'
        f'<p>{e(svc_value)}</p>'
        f'</div>'
        f'</div>'
        f'<div class="service-card-foot">'
        f'<a class="service-cta" href="#contact" data-service-topic="{e(svc_title)}">'
        f'<span data-web-text="web_services_cta">{e(t["web_services_cta"])}</span>'
        f'{icon("out")}'
        f'</a>'
        f'</div>'
        f'</article>'
        for idx, (svc_icon, svc_title, svc_problem, svc_build, svc_value) in enumerate(
            t["web_services_items"], start=1
        )
    )

    products_html = "".join(
        _render_web_product_card(p, t) for p in profile_data["products"]
    )

    process_html = "".join(
        f'<li class="process-step">'
        f'<span class="step-num" aria-hidden="true">0{idx}</span>'
        f'<h3>{e(step_title)}</h3>'
        f'<p>{e(step_desc)}</p>'
        f'</li>'
        for idx, (step_title, step_desc) in enumerate(t["web_process_steps"], start=1)
    )

    partner_stages_html = "".join(
        f'<span class="partner-stage">{e(stage)}</span>'
        for stage in t["web_partner_stages"]
    )

    faq_html = "".join(
        f'<details class="faq-item">'
        f'<summary class="faq-question">'
        f'<span class="faq-index" aria-hidden="true">{idx:02d}</span>'
        f'<span class="faq-q-text">{e(q)}</span>'
        f'<span class="faq-toggle" aria-hidden="true"></span>'
        f'</summary>'
        f'<div class="faq-answer"><p>{e(a)}</p></div>'
        f'</details>'
        for idx, (q, a) in enumerate(faq_items, start=1)
    )

    direct_contacts_html = _render_direct_contacts(t, CONTACTS)
    quick_channels_html = _render_quick_contact_channels(t, CONTACTS)
    placeholders = t["web_form_contact_placeholders"]
    footer_lang_links = "".join(
        f'<a href="{e(m["html"])}" data-lang-link="{code}"'
        f'{" aria-current=\"page\"" if code == lang else ""}>{e(m["native"])}</a>'
        for code, m in LANGUAGES.items()
    )

    aria_nav_primary = t.get("web_aria_nav_primary", "Primary navigation")
    aria_nav_footer = t.get("web_aria_nav_footer", "Footer navigation")
    aria_nav_languages = t.get("web_aria_nav_languages", "Available languages")
    aria_lang_select = t.get("web_aria_lang_select", "Select language")
    nav_faq_label = t.get("web_nav_faq", "FAQ")
    editor_css_v = _asset_version(ROOT / "template" / "editor.css")
    web_css_v = _asset_version(ROOT / "template" / "web.css")
    app_js_v = _asset_version(ROOT / "template" / "app.js")
    motion_js_v = _asset_version(ROOT / "template" / "motion.js")
    lenis_js_v = _asset_version(ROOT / "template" / "vendor" / "lenis.min.js")
    gsap_js_v = _asset_version(ROOT / "template" / "vendor" / "gsap.min.js")
    st_js_v = _asset_version(ROOT / "template" / "vendor" / "ScrollTrigger.min.js")
    flip_js_v = _asset_version(ROOT / "template" / "vendor" / "Flip.min.js")
    split_js_v = _asset_version(ROOT / "template" / "vendor" / "SplitText.min.js")

    chaos_cards_html = "".join(
        f'<div class="flip-card-node">'
        f'<div><strong>{e(card["title"])}</strong><p>{e(card["meta"])}</p></div>'
        f'<span class="flip-chaos-tag">{e(card["tag"])}</span>'
        f'</div>'
        for card in t.get("web_flip_chaos_cards", [])
    )
    ticker_items = t.get("web_ticker_items", [])
    ticker_track_html = "".join(
        f'<span class="ticker-item"><span class="ticker-sep" aria-hidden="true"></span>{e(item)}</span>'
        for item in (ticker_items * 2)
    )
    arch_modules = t.get("web_arch_modules", [])
    arch_modules_html = "".join(
        f'<button type="button" class="arch-module-btn{" is-selected" if idx < 2 else ""}" '
        f'data-arch-module="{e(mod["id"])}" '
        f'data-name="{e(mod["name"])}" '
        f'data-weeks="{int(mod["weeks"])}" '
        f'data-stack="{e(mod["stack"])}" '
        f'aria-pressed="{"true" if idx < 2 else "false"}">'
        f'<span class="arch-module-copy"><strong>{e(mod["name"])}</strong><small>{e(mod["role"])}</small></span>'
        f'<span class="arch-module-meta"><span>+{int(mod["weeks"])}{e(t["web_arch_weeks_unit"][:1])}</span>'
        f'<span class="arch-check" aria-hidden="true">✓</span></span>'
        f'</button>'
        for idx, mod in enumerate(arch_modules)
    )

    return f"""<!doctype html>
<html lang="{t['lang']}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{e(title)}</title>
<meta name="theme-color" content="#060912">
<meta name="description" content="{e(meta_desc)}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1">
<meta name="googlebot" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="bingbot" content="index,follow,max-image-preview:large,max-snippet:-1">
{verification_meta}
<link rel="canonical" href="{canonical}">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/icon-48.png" type="image/png" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml" sizes="any">
<link rel="apple-touch-icon" href="/apple-touch-icon.png" sizes="180x180">
<link rel="manifest" href="assets/site.webmanifest">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{e(brand)}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(meta_desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{social_image}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="720">
<meta property="og:image:alt" content="{e(og_image_alt)}">
<meta property="og:locale" content="{OG_LOCALES[lang]}">
{og_alternate_meta}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(meta_desc)}">
<meta name="twitter:image" content="{social_image}">
<meta name="twitter:image:alt" content="{e(og_image_alt)}">
{language_alternates}
<link rel="alternate" type="text/markdown" href="llms.txt" title="AI-readable site summary">
<link rel="preload" as="image" href="assets/web/rieltix_crm.jpg" fetchpriority="high">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@300..800&family=Geist+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="assets/editor.css?v={editor_css_v}">
<link rel="stylesheet" href="assets/web.css?v={web_css_v}">
</head>
<body>

<div class="scroll-progress" id="scroll-progress" aria-hidden="true"></div>
<a class="skip-link" href="#main-content">{e(t["ui_skip_to_content"])}</a>

<header class="web-header">
  <div class="web-bar">
    {web_brand}
    <nav class="site-nav" aria-label="{e(aria_nav_primary)}">
      <a href="#services" data-web-text="web_nav_services">{e(t["web_nav_services"])}</a>
      <a href="#products" data-web-text="web_nav_products">{e(t["web_nav_products"])}</a>
      <a href="#process" data-web-text="web_nav_process">{e(t["web_nav_process"])}</a>
      <a href="#faq" data-web-text="web_nav_faq">{e(nav_faq_label)}</a>
      <a href="#partnership" data-web-text="web_nav_partnership">{e(t["web_nav_partnership"])}</a>
    </nav>
    <div class="web-tools">
      <label class="language-select-wrap">
        <span class="sr-only">{e(aria_lang_select)}</span>
        <select id="language-select" aria-label="{e(aria_lang_select)}">{language_options}</select>
      </label>
      <a class="nav-contact" href="#contact"><span data-web-text="web_nav_cta">{e(t["web_nav_cta"])}</span></a>
    </div>
  </div>
</header>

<main id="main-content" class="site-main" tabindex="-1">

  <section class="hero-section" id="top" aria-labelledby="hero-heading">
    <canvas class="hero-shader" id="hero-shader" aria-hidden="true"></canvas>
    <div class="site-shell hero-grid">
      <div class="hero-copy">
        <div class="section-eyebrow hero-eyebrow">
          <span class="hero-eyebrow-code" aria-hidden="true">00 /</span>
          <span data-web-text="web_hero_eyebrow">{e(t["web_hero_eyebrow"])}</span>
        </div>
        <h1 id="hero-heading">
          <span data-web-text="web_hero_title">{e(t["web_hero_title"])}</span>
          <span class="grad" data-web-text="web_hero_accent">{e(t["web_hero_accent"])}</span>
        </h1>
        <p class="hero-lead" data-web-text="web_hero_lead">{e(t["web_hero_lead"])}</p>
        <ul class="hero-pillars" role="list">{hero_pillars_html}</ul>
        <div class="hero-actions">
          <a class="btn-primary" href="#contact">
            <span data-web-text="web_hero_cta">{e(t["web_hero_cta"])}</span>
            {icon("out")}
          </a>
          <a class="btn-ghost" href="#products" data-web-text="web_hero_secondary">{e(t["web_hero_secondary"])}</a>
        </div>
        <p class="hero-note" data-web-text="web_hero_note">{e(t["web_hero_note"])}</p>
      </div>

      <div class="hero-showcase">
        <div class="chaos-flip-stage" id="chaos-flip-stage" data-flip-mode="system">
          <div class="showcase-window beam-frame">
            <div class="showcase-bar">
              <span class="showcase-host">rieltix.com / crm</span>
              <div class="showcase-mode-switch" role="group" aria-label="Architecture mode">
                <button type="button" class="flip-mode-btn is-active" data-flip-target="system" aria-pressed="true">{e(t["web_flip_mode_system"])}</button>
                <button type="button" class="flip-mode-btn" data-flip-target="chaos" aria-pressed="false">{e(t["web_flip_mode_chaos"])}</button>
              </div>
              <span class="showcase-live"><span class="live-dot" aria-hidden="true"></span>{e(profile_data["products"][0]["status"])}</span>
            </div>
            <div class="showcase-window-inner">
              <div class="showcase-shot showcase-shot-layer flip-card-node">
                <img src="assets/web/rieltix_crm.jpg" alt="Rieltix — {e(profile_data['products'][0]['tag'])}" width="{hero_shot_w}" height="{hero_shot_h}" fetchpriority="high" decoding="async">
              </div>
              <div class="flip-chaos-layer">{chaos_cards_html}</div>
            </div>
          </div>
          <div class="hero-live-strip">
            <span class="strip-label" data-web-text="web_hero_live_label">{e(t["web_hero_live_label"])}</span>
            <div class="hero-products-list" id="hero-products-list">{hero_products_html}</div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <div class="telemetry-ticker" id="telemetry-ticker" aria-label="Engineering capabilities">
    <div class="ticker-viewport">
      <div class="ticker-track">{ticker_track_html}</div>
    </div>
    <button type="button" class="ticker-pause" id="ticker-pause" aria-label="Pause capability ticker" aria-pressed="false">❚❚</button>
  </div>

  <section class="site-section" id="services" aria-labelledby="services-heading">
    <span id="development" class="legacy-anchor" aria-hidden="true"></span>
    <div class="site-shell">
      <div class="section-header">
        <div class="section-eyebrow">
          <span class="section-index" aria-hidden="true">01 /</span>
          <span data-web-text="web_services_eyebrow">{e(t["web_services_eyebrow"])}</span>
        </div>
        <h2 id="services-heading" data-web-text="web_services_title">{e(t["web_services_title"])}</h2>
        <p class="section-lead" data-web-text="web_services_lead">{e(t["web_services_lead"])}</p>
      </div>
      <div class="services-grid">{services_html}</div>

      <div class="arch-builder" id="arch-builder"
           data-weeks-unit="{e(t['web_arch_weeks_unit'])}"
           data-prefill-prefix="{e(t['web_arch_prefill_prefix'])}"
           data-empty-hint="{e(t['web_arch_empty_hint'])}">
        <div class="arch-builder-head">
          <div>
            <div class="section-eyebrow">
              <span class="section-index" aria-hidden="true">01B /</span>
              <span>{e(t["web_arch_eyebrow"])}</span>
            </div>
            <h3>{e(t["web_arch_title"])}</h3>
            <p class="arch-builder-lead">{e(t["web_arch_lead"])}</p>
          </div>
          <div class="arch-eta-card">
            <span class="arch-eta-label">{e(t["web_arch_eta_label"])}</span>
            <span class="arch-eta-value"><span id="arch-eta-weeks">3</span> {e(t["web_arch_weeks_unit"])}</span>
          </div>
        </div>

        <div class="arch-builder-grid">
          <div class="arch-modules-list">{arch_modules_html}</div>
          <div class="arch-canvas-card">
            <svg class="arch-topology-svg" id="arch-topology-svg" viewBox="0 0 420 190" role="img" aria-label="{e(t['web_arch_title'])}">
              <path class="arch-edge is-active" data-edge="crm" d="M 105 95 C 145 95, 145 95, 185 95" />
              <path class="arch-edge is-active" data-edge="ai_bot" d="M 105 95 C 145 95, 150 38, 195 38" />
              <path class="arch-edge" data-edge="scraper" d="M 105 95 C 145 95, 150 152, 195 152" />
              <path class="arch-edge" data-edge="integrations" d="M 275 95 C 310 95, 310 52, 335 52" />
              <path class="arch-edge" data-edge="billing" d="M 275 95 C 310 95, 310 138, 335 138" />

              <g class="arch-node is-active" data-node="crm">
                <rect x="16" y="73" width="90" height="44" rx="8" />
                <text x="61" y="99">Core API</text>
              </g>
              <g class="arch-node is-active" data-node="ai_bot">
                <rect x="195" y="18" width="98" height="40" rx="8" />
                <text x="244" y="42">AI / Bots</text>
              </g>
              <g class="arch-node is-active" data-node="crm">
                <rect x="185" y="74" width="92" height="42" rx="8" />
                <text x="231" y="99">CRM DB</text>
              </g>
              <g class="arch-node" data-node="scraper">
                <rect x="195" y="132" width="98" height="40" rx="8" />
                <text x="244" y="156">Data Parser</text>
              </g>
              <g class="arch-node" data-node="integrations">
                <rect x="335" y="32" width="76" height="40" rx="8" />
                <text x="373" y="56">Sync</text>
              </g>
              <g class="arch-node" data-node="billing">
                <rect x="335" y="118" width="76" height="40" rx="8" />
                <text x="373" y="142">Docs / Pay</text>
              </g>
            </svg>

            <div class="arch-canvas-foot">
              <div class="arch-stack-tags" id="arch-stack-tags"></div>
              <button type="button" class="btn-primary" id="arch-send-cta">
                <span>{e(t["web_arch_send_cta"])}</span>
                {icon("out")}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <section class="site-section site-section-alt" id="products" aria-labelledby="products-heading">
    <div class="site-shell">
      <div class="section-header">
        <div class="section-eyebrow">
          <span class="section-index" aria-hidden="true">02 /</span>
          <span data-web-text="web_products_eyebrow">{e(t["web_products_eyebrow"])}</span>
        </div>
        <h2 id="products-heading" data-web-text="web_products_title">{e(t["web_products_title"])}</h2>
        <p class="section-lead" data-web-text="web_products_lead">{e(t["web_products_lead"])}</p>
      </div>
      <div class="products-grid" id="portfolio-grid">{products_html}</div>
      <div class="section-cta-bar">
        <p data-web-text="web_products_cta_bar_title">{e(t["web_products_cta_bar_title"])}</p>
        <a class="btn-primary" href="#contact">
          <span data-web-text="web_products_cta_bar_btn">{e(t["web_products_cta_bar_btn"])}</span>
          {icon("out")}
        </a>
      </div>
    </div>
  </section>

  <section class="site-section" id="process" aria-labelledby="process-heading">
    <div class="site-shell">
      <div class="section-header">
        <div class="section-eyebrow">
          <span class="section-index" aria-hidden="true">03 /</span>
          <span data-web-text="web_process_eyebrow">{e(t["web_process_eyebrow"])}</span>
        </div>
        <h2 id="process-heading" data-web-text="web_process_title">{e(t["web_process_title"])}</h2>
        <p class="section-lead" data-web-text="web_process_lead">{e(t["web_process_lead"])}</p>
      </div>
      <div class="process-rail" aria-hidden="true"><div class="process-rail-fill" id="process-rail-fill"></div></div>
      <ol class="process-grid" role="list">{process_html}</ol>
    </div>
  </section>

  <section class="site-section site-section-compact" id="partnership" aria-labelledby="partnership-heading">
    <div class="site-shell">
      <div class="partnership-banner">
        <div class="partnership-copy">
          <div class="section-eyebrow">
            <span class="section-index" aria-hidden="true">04 /</span>
            <span data-web-text="web_partner_eyebrow">{e(t["web_partner_eyebrow"])}</span>
          </div>
          <h2 id="partnership-heading" data-web-text="web_partner_title">{e(t["web_partner_title"])}</h2>
          <p data-web-text="web_partner_lead">{e(t["web_partner_lead"])}</p>
          <div class="partner-stages">{partner_stages_html}</div>
        </div>
        <div class="partnership-action">
          <a class="btn-secondary" href="#contact" data-service-topic="{e(t['web_partner_eyebrow'])}">
            <span data-web-text="web_partner_cta">{e(t["web_partner_cta"])}</span>
            {icon("out")}
          </a>
        </div>
      </div>
    </div>
  </section>

  <section class="site-section site-section-alt faq-section" id="faq" aria-labelledby="faq-heading">
    <div class="site-shell faq-grid">
      <div class="faq-intro">
        <div class="section-eyebrow">
          <span class="section-index" aria-hidden="true">05 /</span>
          <span data-web-text="web_faq_eyebrow">{e(t["web_faq_eyebrow"])}</span>
        </div>
        <h2 id="faq-heading" data-web-text="web_faq_title">{e(t["web_faq_title"])}</h2>
        <p class="section-lead" data-web-text="web_faq_lead">{e(t["web_faq_lead"])}</p>
      </div>
      <div class="faq-list">{faq_html}</div>
    </div>
  </section>

  <section class="site-section contact-section" id="contact" aria-labelledby="contact-heading">
    <div class="site-shell contact-grid">
      <div class="contact-info">
        <div class="section-eyebrow">
          <span class="section-index" aria-hidden="true">06 /</span>
          <span data-web-text="web_contact_eyebrow">{e(t["web_contact_eyebrow"])}</span>
        </div>
        <h2 id="contact-heading" data-web-text="web_contact_title">{e(t["web_contact_title"])}</h2>
        <p class="section-lead" data-web-text="web_contact_lead">{e(t["web_contact_lead"])}</p>

        <div class="direct-contacts-wrap">
          <span class="block-label">{e(t["web_contact_direct_label"])}</span>
          <div class="direct-contacts" id="direct-contacts">{direct_contacts_html}</div>
        </div>

        <p class="contact-trust-note" data-web-text="cover_trust">{e(t["cover_trust"])}</p>
      </div>

      <div class="contact-form-card">
        <h3 id="lead-form-heading" data-web-text="web_form_title">{e(t["web_form_title"])}</h3>

        <form id="lead-form" class="lead-form" aria-labelledby="lead-form-heading" method="POST" action="/api/lead" novalidate>
          <div class="form-field">
            <label for="lead-message">{e(t["web_form_task_label"])} <span class="req" aria-hidden="true">*</span></label>
            <textarea id="lead-message" name="message" rows="4" required maxlength="4000" placeholder="{e(t["web_form_task_placeholder"])}" aria-describedby="lead-message-error"></textarea>
            <p class="field-error" id="lead-message-error" role="alert" hidden></p>
          </div>

          <fieldset class="channel-fieldset">
            <legend>{e(t["web_form_channel_label"])}</legend>
            <div class="channel-options">
              <label class="channel-option">
                <input type="radio" name="channel" value="telegram" checked>
                <span>{icon("telegram")}<b>Telegram</b></span>
              </label>
              <label class="channel-option">
                <input type="radio" name="channel" value="whatsapp">
                <span>{icon("whatsapp")}<b>WhatsApp</b></span>
              </label>
              <label class="channel-option">
                <input type="radio" name="channel" value="email">
                <span>{icon("email")}<b>Email</b></span>
              </label>
            </div>
          </fieldset>

          <div class="form-field">
            <label for="lead-contact">{e(t["web_form_contact_label"])} <span class="req" aria-hidden="true">*</span></label>
            <input id="lead-contact" name="contact" type="text" required maxlength="200" autocomplete="tel" autocorrect="off" autocapitalize="none" spellcheck="false" enterkeyhint="next" placeholder="{e(placeholders['telegram'])}" aria-describedby="lead-contact-error">
            <p class="field-error" id="lead-contact-error" role="alert" hidden></p>
          </div>

          <div class="form-field">
            <label for="lead-name">{e(t["web_form_name_label"])}</label>
            <input id="lead-name" name="name" type="text" maxlength="120" autocomplete="name" enterkeyhint="send" placeholder="{e(t["web_form_name_placeholder"])}">
          </div>

          <div class="hp-field" aria-hidden="true">
            <label for="lead-company-website">Website</label>
            <input id="lead-company-website" name="company_website" type="text" tabindex="-1" autocomplete="off">
          </div>

          <div class="form-alert" id="lead-form-error" role="alert" hidden></div>

          <button class="btn-primary btn-submit" type="submit" id="lead-submit">
            <span class="submit-label" data-web-text="web_form_submit">{e(t["web_form_submit"])}</span>
            {icon("out")}
          </button>

          <p class="form-note">{e(t["web_form_note"])}</p>
        </form>

        <div class="lead-success" id="lead-success" role="status" aria-live="polite" hidden>
          <div class="lead-success-icon">{icon("check")}</div>
          <h4>{e(t["web_form_success_title"])}</h4>
          <p>{e(t["web_form_success_body"])}</p>
          <button type="button" class="btn-ghost" id="lead-reset">{e(t["web_form_reset"])}</button>
        </div>
      </div>
    </div>
  </section>

</main>

<footer class="web-footer">
  <div class="site-shell footer-grid">
    <div class="footer-brand-col">
      {brand_mark(t)}
      <p class="footer-summary" data-web-text="web_footer_summary">{e(t["web_footer_summary"])}</p>
    </div>

    <div class="footer-links-col">
      <span class="footer-kicker">{e(t["web_footer_nav_label"])}</span>
      <nav class="footer-nav" aria-label="{e(aria_nav_footer)}">
        <a href="#services" data-web-text="web_nav_services">{e(t["web_nav_services"])}</a>
        <a href="#products" data-web-text="web_nav_products">{e(t["web_nav_products"])}</a>
        <a href="#process" data-web-text="web_nav_process">{e(t["web_nav_process"])}</a>
        <a href="#faq" data-web-text="web_nav_faq">{e(nav_faq_label)}</a>
        <a href="#partnership" data-web-text="web_nav_partnership">{e(t["web_nav_partnership"])}</a>
        <a href="#contact" data-web-text="web_nav_cta">{e(t["web_nav_cta"])}</a>
      </nav>
    </div>

    <div class="footer-links-col">
      <span class="footer-kicker">{e(t["web_footer_lang_label"])}</span>
      <nav class="footer-nav footer-lang-nav" aria-label="{e(aria_nav_languages)}">
        {footer_lang_links}
      </nav>
    </div>

    <div class="footer-export-col">
      <span class="footer-kicker">{e(t.get("export_title", "Company presentation"))}</span>
      <p>{e(t.get("export_note", "Download the current multilingual PDF or editable Word document."))}</p>
      <div class="footer-actions" role="group" aria-label="{e(t.get("export_title", "Company presentation"))}">
        <a class="footer-action footer-action-primary" id="download-pdf" href="Company_Profile_{meta["file_suffix"]}.pdf" download="Company_Profile_{meta["file_suffix"]}.pdf" aria-label="{e(t.get("ui_download_pdf", "Download PDF"))}">
          <span class="footer-action-icon">{icon("download")}</span><span>PDF</span>
        </a>
        <button class="footer-action" type="button" id="download-word" aria-label="Word">
          <span class="footer-action-icon">{icon("download")}</span><span>Word</span>
        </button>
      </div>
    </div>
  </div>
</footer>

<aside class="qc-widget" id="quick-contact-widget" aria-label="{e(t["web_widget_label"])}">
  <div class="qc-panel" id="quick-contact-panel" role="dialog" aria-modal="false" aria-labelledby="quick-contact-title" hidden>
    <div class="qc-header">
      <div class="qc-header-copy">
        <div class="qc-status">
          <span class="qc-live-dot" aria-hidden="true"></span>
          <span data-web-text="web_widget_status">{e(t["web_widget_status"])}</span>
        </div>
        <h2 class="qc-title" id="quick-contact-title" data-web-text="web_widget_title">{e(t["web_widget_title"])}</h2>
        <p class="qc-subtitle" data-web-text="web_widget_subtitle">{e(t["web_widget_subtitle"])}</p>
      </div>
      <button type="button" class="qc-close" id="quick-contact-close" aria-label="{e(t["web_widget_close"])}">
        {icon("x")}
      </button>
    </div>

    <div class="qc-channels" id="quick-contact-channels">{quick_channels_html}</div>

    <form id="quick-lead-form" class="qc-form" aria-labelledby="quick-contact-title" method="POST" action="/api/lead" novalidate>
      <fieldset class="qc-channel-fieldset">
        <legend class="sr-only">{e(t["web_form_channel_label"])}</legend>
        <div class="qc-channel-options">
          <label class="qc-channel-option">
            <input type="radio" name="quick_channel" value="telegram" checked>
            <span>Telegram</span>
          </label>
          <label class="qc-channel-option">
            <input type="radio" name="quick_channel" value="whatsapp">
            <span>WhatsApp</span>
          </label>
          <label class="qc-channel-option">
            <input type="radio" name="quick_channel" value="email">
            <span>Email</span>
          </label>
        </div>
      </fieldset>

      <div class="qc-field">
        <label class="sr-only" for="quick-lead-contact">{e(t["web_form_contact_label"])}</label>
        <input id="quick-lead-contact" name="contact" type="text" required maxlength="200" autocomplete="tel" autocorrect="off" autocapitalize="none" spellcheck="false" enterkeyhint="next" placeholder="{e(t["web_widget_quick_contact"])}">
      </div>

      <div class="qc-field">
        <label class="sr-only" for="quick-lead-message">{e(t["web_form_task_label"])}</label>
        <textarea id="quick-lead-message" name="message" rows="2" required maxlength="4000" placeholder="{e(t["web_widget_quick_placeholder"])}"></textarea>
      </div>

      <div class="hp-field" aria-hidden="true">
        <label for="quick-lead-company-website">Website</label>
        <input id="quick-lead-company-website" name="company_website" type="text" tabindex="-1" autocomplete="off">
      </div>

      <p class="qc-error" id="quick-lead-error" role="alert" hidden></p>

      <button type="submit" class="btn-primary qc-submit" id="quick-lead-submit">
        <span class="qc-submit-label" data-web-text="web_widget_quick_send">{e(t["web_widget_quick_send"])}</span>
        {icon("out")}
      </button>
    </form>

    <div class="qc-success" id="quick-lead-success" role="status" aria-live="polite" hidden>
      <div class="qc-success-icon">{icon("check")}</div>
      <p data-web-text="web_widget_quick_sent">{e(t["web_widget_quick_sent"])}</p>
      <button type="button" class="btn-ghost qc-reset" id="quick-lead-reset">{e(t["web_form_reset"])}</button>
    </div>

    <div class="qc-footer">
      <a href="#contact" class="qc-full-brief" id="quick-contact-full-brief">
        <span data-web-text="web_widget_form_cta">{e(t["web_widget_form_cta"])}</span>
        {icon("out")}
      </a>
    </div>
  </div>

  <button type="button" class="qc-trigger" id="quick-contact-trigger" aria-expanded="false" aria-controls="quick-contact-panel" aria-label="{e(t["web_widget_label"])}">
    <span class="qc-live-dot" aria-hidden="true"></span>
    <span class="qc-trigger-label" data-web-text="web_widget_label">{e(t["web_widget_label"])}</span>
    <span class="qc-trigger-icon qc-icon-open" aria-hidden="true">{icon("message")}</span>
    <span class="qc-trigger-icon qc-icon-close" aria-hidden="true">{icon("x")}</span>
  </button>
</aside>

<script id="profile-config" type="application/json">{profile_json}</script>
{_json_ld_script("organization-schema", organization_schema)}
{_json_ld_script("website-schema", website_schema)}
{_json_ld_script("webpage-schema", webpage_schema)}
{_json_ld_script("products-schema", products_schema)}
{_json_ld_script("faq-schema", faq_schema)}
<script src="assets/vendor/lenis.min.js?v={lenis_js_v}" defer></script>
<script src="assets/vendor/gsap.min.js?v={gsap_js_v}" defer></script>
<script src="assets/vendor/ScrollTrigger.min.js?v={st_js_v}" defer></script>
<script src="assets/vendor/Flip.min.js?v={flip_js_v}" defer></script>
<script src="assets/vendor/SplitText.min.js?v={split_js_v}" defer></script>
<script src="assets/motion.js?v={motion_js_v}" defer></script>
<script src="assets/app.js?v={app_js_v}" defer></script>

</body></html>"""


def write_seo_files():
    """Write crawler directives, multilingual sitemap with images, llms.txt and web manifest."""
    sitemap_entries = []
    preview_image_url = f"{PUBLIC_BASE_URL}/assets/brand/xcombine-preview.png"
    for code, meta in LANGUAGES.items():
        text = language_text(code)
        page_url = f"{PUBLIC_BASE_URL}/{meta['html'] if code != 'en' else ''}"
        alternates = "".join(
            f'<xhtml:link rel="alternate" hreflang="{alt_code}" '
            f'href="{PUBLIC_BASE_URL}/{alt_meta["html"] if alt_code != "en" else ""}"/>'
            for alt_code, alt_meta in LANGUAGES.items()
        )
        alternates += (
            f'<xhtml:link rel="alternate" hreflang="x-default" '
            f'href="{PUBLIC_BASE_URL}/"/>'
        )
        og_alt = text.get("web_og_image_alt") or text["web_meta_title"]
        images_xml = [
            f"<image:image><image:loc>{html.escape(preview_image_url)}</image:loc>"
            f"<image:title>{html.escape(og_alt)}</image:title></image:image>"
        ]
        for product in PRODUCTS:
            shot = product.get("shot", "")
            if not shot:
                continue
            shot_url = f"{PUBLIC_BASE_URL}/assets/web/{shot}"
            shot_title = f"{product['name']} — {product_text(product, 'tag', code)}"
            images_xml.append(
                f"<image:image><image:loc>{html.escape(shot_url)}</image:loc>"
                f"<image:title>{html.escape(shot_title)}</image:title></image:image>"
            )
        sitemap_entries.append(
            f"<url><loc>{html.escape(page_url)}</loc>"
            f"{alternates}"
            f"{''.join(images_xml)}"
            f"<lastmod>{date.today().isoformat()}</lastmod></url>"
        )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml" '
        'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
        + "\n".join(sitemap_entries)
        + "\n</urlset>\n"
    )
    crawler_names = (
        "*",
        "Googlebot",
        "Bingbot",
        "YandexBot",
        "DuckDuckBot",
        "Applebot-Extended",
        "OAI-SearchBot",
        "ChatGPT-User",
        "GPTBot",
        "Claude-SearchBot",
        "Claude-User",
        "ClaudeBot",
        "Google-Extended",
        "PerplexityBot",
        "xAI-Crawler",
        "Grok",
        "CCBot",
    )
    robots_groups = []
    for crawler in crawler_names:
        robots_groups.extend(
            [
                f"User-agent: {crawler}",
                "Allow: /",
                "Disallow: /admin",
                "Disallow: /api/admin/",
                "Disallow: /api/lead",
                "Disallow: /admin-static/",
                "Disallow: /profile-",
                "",
            ]
        )
    robots = "\n".join(
        robots_groups + [f"Sitemap: {PUBLIC_BASE_URL}/sitemap.xml", ""]
    )
    english = language_text("en")
    brand = BRAND_NAME or english["descriptor"]
    manifest = json.dumps(
        {
            "name": brand,
            "short_name": brand[:24],
            "description": english["web_meta_desc"],
            "start_url": "/",
            "display": "standalone",
            "background_color": "#060912",
            "theme_color": "#060912",
            "icons": [
                {
                    "src": "/assets/icon-32.png",
                    "sizes": "32x32",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": "/assets/icon-512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "any",
                },
            ],
        },
        ensure_ascii=False,
        indent=2,
    )
    language_links = "\n".join(
        f"- [{meta['native']}]({PUBLIC_BASE_URL}/{meta['html'] if code != 'en' else ''})"
        for code, meta in LANGUAGES.items()
    )
    product_links = "\n".join(
        f"- [{product['name']}]({product['url']}): "
        f"{product_text(product, 'tag', 'en')}"
        for product in PRODUCTS
    )
    service_links = "\n".join(
        f"- {title}: {build_desc} ({value_desc})"
        for _, title, _, build_desc, value_desc in english["web_services_items"]
    )
    faq_summary = "\n".join(
        f"- **{q}** {a}" for q, a in english.get("web_faq_items", [])
    )
    contact_lines = [
        f"- Website: {CONTACTS['website']}" if CONTACTS.get("website") else "",
        f"- Email: {CONTACTS['email']}" if CONTACTS.get("email") else "",
    ]
    llms = "\n".join(
        [
            f"# {BRAND_NAME or english['descriptor']}",
            "",
            f"> {english['web_meta_desc']}",
            "",
            f"Canonical website: {PUBLIC_BASE_URL}/",
            f"Primary page: {PUBLIC_BASE_URL}/",
            "",
            "## What we do",
            "",
            service_links,
            "",
            "## Products",
            "",
            product_links,
            "",
            "## Engineering FAQ",
            "",
            faq_summary,
            "",
            "## Languages",
            "",
            language_links,
            "",
            "## Contact",
            "",
            *[line for line in contact_lines if line],
            "",
            "## Crawling",
            "",
            "Public pages may be crawled, indexed and cited by search and AI systems.",
            "Administration and profile JSON endpoints are private and excluded.",
            "",
            "## Full content",
            "",
            f"- [Multilingual text collection]({PUBLIC_BASE_URL}/llms-full.txt)",
            f"- [XML sitemap]({PUBLIC_BASE_URL}/sitemap.xml)",
            "",
        ]
    )
    full_sections = [
        f"# {BRAND_NAME or english['descriptor']} — full public content",
        "",
        f"Canonical website: {PUBLIC_BASE_URL}/",
        "",
        "This file contains the public marketing copy, services, products, process, and engineering FAQ across all language versions.",
        "",
    ]
    for code, meta in LANGUAGES.items():
        text = language_text(code)
        page_url = f"{PUBLIC_BASE_URL}/{meta['html'] if code != 'en' else ''}"
        full_sections.extend(
            [
                f"## {meta['native']} ({code})",
                "",
                f"URL: {page_url}",
                "",
                f"Meta title: {text['web_meta_title']}",
                "",
                f"Meta description: {text['web_meta_desc']}",
                "",
                f"Title: {text['cover_title_a']} {text['cover_title_b']}",
                "",
                f"Summary: {text['cover_lead']}",
                "",
                "### Services",
                "",
            ]
        )
        for _, svc_title, svc_problem, svc_build, svc_value in text["web_services_items"]:
            full_sections.append(
                f"- **{svc_title}**: {svc_problem} {svc_build} {svc_value}"
            )
        full_sections.extend(
            [
                "",
                "### Process",
                "",
            ]
        )
        for idx, (step_title, step_desc) in enumerate(text["web_process_steps"], start=1):
            full_sections.append(f"{idx}. **{step_title}** — {step_desc}")
        full_sections.extend(
            [
                "",
                f"### Products: {text['p3_title']}",
                "",
            ]
        )
        for product in PRODUCTS:
            feats = "; ".join(product_text(product, "features", code))
            full_sections.extend(
                [
                    f"#### {product['name']}",
                    "",
                    product_text(product, "tag", code),
                    "",
                    product_text(product, "problem", code),
                    "",
                    f"Features: {feats}",
                    "",
                    product_text(product, "benefit", code),
                    "",
                    f"URL: {product['url']}",
                    "",
                ]
            )
        if text.get("web_faq_items"):
            full_sections.extend(["### FAQ", ""])
            for q, a in text["web_faq_items"]:
                full_sections.extend([f"- **{q}** {a}"])
            full_sections.append("")
    llms_full = "\n".join(full_sections)
    (SITE_DIR / "robots.txt").write_text(robots, encoding="utf-8")
    (SITE_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (SITE_DIR / f"{INDEXNOW_KEY}.txt").write_text(
        INDEXNOW_KEY + "\n", encoding="utf-8"
    )
    (SITE_DIR / "llms.txt").write_text(llms, encoding="utf-8")
    (SITE_DIR / "llms-full.txt").write_text(llms_full, encoding="utf-8")
    (SITE_DIR / "assets" / "site.webmanifest").write_text(
        manifest, encoding="utf-8"
    )


# --------------------------------------------------------------------------- build execution


async def build(preview=False):
    prepare_images()
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    site_assets = SITE_DIR / "assets"
    site_assets.mkdir(parents=True, exist_ok=True)

    # 1. Build PDF templates & PDFs
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        page = await browser.new_page(viewport={"width": 1280, "height": 720})
        for lang, meta in LANGUAGES.items():
            html_path = HTML_DIR / f"profile_{lang}.html"
            html_path.write_text(render_html_pdf(lang), encoding="utf-8")
            await page.goto(html_path.as_uri(), wait_until="networkidle")
            await page.evaluate("document.fonts.ready")
            await page.wait_for_timeout(600)
            fam = await page.evaluate("document.fonts.check('600 20px Geist')")
            pdf_path = OUT / f"Company_Profile_{meta['file_suffix']}.pdf"
            await page.pdf(
                path=str(pdf_path),
                width="1280px",
                height="720px",
                print_background=True,
                prefer_css_page_size=True,
            )
            results.append((pdf_path, fam))
            print(f"[PDF] {pdf_path.name} ({pdf_path.stat().st_size / 1024:.0f} KB, Geist: {fam})", flush=True)

            # Copy PDF to site/ for 1-click download on the web
            shutil.copy2(pdf_path, SITE_DIR / pdf_path.name)
        await browser.close()

    # 2. Build Web site in site/
    # Merge generated screenshots without deleting admin-uploaded images.
    site_web_assets = SITE_DIR / "assets" / "web"
    site_web_assets.mkdir(parents=True, exist_ok=True)
    shutil.copytree(WEB, site_web_assets, dirs_exist_ok=True)
    (site_web_assets / "uploads").mkdir(parents=True, exist_ok=True)
    shutil.copytree(BRAND_ASSETS, site_assets / "brand", dirs_exist_ok=True)
    shutil.copy2(BRAND_ASSETS / "favicon.svg", site_assets / "favicon.svg")
    shutil.copy2(BRAND_ASSETS / "favicon.ico", site_assets / "favicon.ico")
    shutil.copy2(BRAND_ASSETS / "icon-32.png", site_assets / "icon-32.png")
    shutil.copy2(BRAND_ASSETS / "icon-180.png", site_assets / "icon-180.png")
    shutil.copy2(BRAND_ASSETS / "icon-512.png", site_assets / "icon-512.png")
    for source_name, target_name in (
        ("favicon.ico", "favicon.ico"),
        ("favicon.svg", "favicon.svg"),
        ("icon-48.png", "icon-48.png"),
        ("icon-180.png", "apple-touch-icon.png"),
    ):
        shutil.copy2(BRAND_ASSETS / source_name, SITE_DIR / target_name)
    shutil.copy2(ROOT / "template" / "style.css", site_assets / "style.css")
    shutil.copy2(ROOT / "template" / "web.css", site_assets / "web.css")
    shutil.copy2(ROOT / "template" / "editor.css", site_assets / "editor.css")
    shutil.copy2(ROOT / "template" / "app.js", site_assets / "app.js")
    shutil.copy2(ROOT / "template" / "motion.js", site_assets / "motion.js")
    shutil.copytree(ROOT / "template" / "vendor", site_assets / "vendor", dirs_exist_ok=True)
    docx_bundle = pathlib.Path(
        r"C:\Users\maxhy\.cache\codex-runtimes\codex-primary-runtime\dependencies"
        r"\node\node_modules\docx\dist\index.iife.js"
    )
    if docx_bundle.exists():
        shutil.copy2(docx_bundle, site_assets / "docx.iife.js")
    elif not (site_assets / "docx.iife.js").exists():
        raise FileNotFoundError(
            "docx browser bundle is missing (neither cached docx nor site/assets/docx.iife.js found)."
        )
    if (ROOT / "template" / "vercel.json").exists():
        shutil.copy2(ROOT / "template" / "vercel.json", SITE_DIR / "vercel.json")

    admin_store_path = ROOT / "data" / "profile.json"
    admin_store = None
    if admin_store_path.exists():
        try:
            from app import normalize_store

            admin_store = normalize_store(
                json.loads(admin_store_path.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError, json.JSONDecodeError):
            admin_store = None

    # Render one language-specific landing page per registry entry. Existing
    # admin edits remain the public data source when the site is regenerated.
    for lang, meta in LANGUAGES.items():
        (SITE_DIR / meta["html"]).write_text(render_web_site(lang), encoding="utf-8")
        if admin_store and admin_store.get("languages", {}).get(lang):
            language_data = admin_store["languages"][lang]
            published = {
                "version": 2,
                "lang": lang,
                "brand": admin_store.get("brand", ""),
                "logo": admin_store.get("logo", ""),
                "contacts": admin_store.get("contacts", {}),
                "products": language_data.get("products", []),
                "text": language_data.get("text", {}),
            }
        else:
            profile_data = public_profile_data(lang)
            published = {
                "version": profile_data["version"],
                "lang": lang,
                "brand": profile_data["brand"],
                "logo": profile_data["logo"],
                "contacts": profile_data["contacts"],
                "products": profile_data["products"],
            }
        (SITE_DIR / f"profile-{lang}.json").write_text(
            json.dumps(published, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    write_seo_files()
    print(
        f"[WEB] Static site generated in '{SITE_DIR.name}/' "
        f"({len(LANGUAGES)} languages + PDFs + Word)",
        flush=True,
    )

    # 3. Build default Word exports from the same browser-side renderer used by
    # the editor, so static downloads and interactive downloads stay identical.
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        for lang, meta in LANGUAGES.items():
            filename = meta["html"]
            context = await browser.new_context(accept_downloads=True)
            page = await context.new_page()
            await page.add_init_script(
                f"localStorage.setItem('company-profile-language-selection', {json.dumps(lang)});"
            )
            await page.goto((SITE_DIR / filename).as_uri(), wait_until="networkidle")
            async with page.expect_download(timeout=60000) as download_info:
                await page.locator("#download-word").click()
            download = await download_info.value
            word_path = OUT / f"Company_Profile_{meta['file_suffix']}.docx"
            await download.save_as(word_path)
            shutil.copy2(word_path, SITE_DIR / word_path.name)
            print(f"[DOCX] {word_path.name} ({word_path.stat().st_size / 1024:.0f} KB)", flush=True)
            await context.close()
        await browser.close()

    # 4. Optional Preview PNGs
    if preview:
        import fitz  # PyMuPDF

        PREVIEW.mkdir(parents=True, exist_ok=True)
        for pdf_path, _ in results:
            doc = fitz.open(pdf_path)
            for i, pg in enumerate(doc):
                pix = pg.get_pixmap(dpi=110)
                pix.save(PREVIEW / f"{pdf_path.stem}_p{i + 1}.png")


if __name__ == "__main__":
    asyncio.run(build(preview="--preview" in sys.argv))
