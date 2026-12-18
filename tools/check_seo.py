"""Validate generated SEO metadata, structured data, CWV attributes, sitemap and crawler directives."""

from __future__ import annotations

import html as html_mod
import html.parser
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET


ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from build import LANGUAGES, PUBLIC_BASE_URL  # noqa: E402
from content import OG_LOCALES, PRODUCTS  # noqa: E402


SLOP_COPY_PATTERNS = (
    "cutting-edge",
    "revolutionize",
    "unlock",
    "seamless",
    "game-changer",
    "delve",
)

SLOP_CSS_PATTERNS = (
    "#05080f",
    "#070c17",
    "#0b1323",
    "radial-gradient",
    "background-clip: text",
    "xcombine-companion",
    "#76b5ff",
    "#29dae8",
    "#8ac2ff",
)


class PageAuditParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.meta_multi: dict[str, list[str]] = {}
        self.links: list[dict[str, str]] = []
        self.schema_blocks: list[str] = []
        self.schemas_by_id: dict[str, str] = {}
        self.headings: list[int] = []
        self.imgs: list[dict[str, str]] = []
        self.landmarks: set[str] = set()
        self.ids: set[str] = set()
        self.skip_links: list[str] = []
        self.title_parts: list[str] = []
        self.local_refs: list[str] = []
        self.stylesheets: list[str] = []
        self._in_title = False
        self._in_schema_id: str | None = None
        self._is_org_schema = False
        self._schema_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        element_id = values.get("id", "")
        if element_id:
            self.ids.add(element_id)

        if tag in ("header", "nav", "main", "section", "article", "footer", "aside"):
            self.landmarks.add(tag)

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(int(tag[1]))

        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = values.get("name") or values.get("property")
            if key and values.get("content"):
                self.meta[key] = values["content"]
                self.meta_multi.setdefault(key, []).append(values["content"])
        elif tag == "link":
            self.links.append(values)
            if values.get("rel") == "stylesheet" and values.get("href"):
                self.stylesheets.append(values["href"])
        elif tag == "a":
            cls = values.get("class", "").split()
            if "skip-link" in cls and values.get("href"):
                self.skip_links.append(values["href"])
        elif tag == "img":
            self.imgs.append(values)
        elif tag == "script" and values.get("type") == "application/ld+json":
            self._in_schema_id = element_id or f"anon-{len(self.schemas_by_id)}"
            self._is_org_schema = element_id == "organization-schema"
            self._schema_parts = []

        for attr_name in ("src", "href"):
            ref = values.get(attr_name, "").strip()
            if ref and not ref.startswith(
                ("http://", "https://", "mailto:", "tel:", "#", "data:", "javascript:")
            ):
                self.local_refs.append(ref)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_schema_id is not None:
            self._schema_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_schema_id is not None:
            payload = "".join(self._schema_parts)
            self.schemas_by_id[self._in_schema_id] = payload
            if self._is_org_schema:
                self.schema_blocks.append(payload)
            self._in_schema_id = None
            self._is_org_schema = False

    @property
    def title(self) -> str:
        return html_mod.unescape("".join(self.title_parts)).strip()


def _extract_visible_faqs(raw_html: str) -> list[tuple[str, str]]:
    questions = [
        html_mod.unescape(re.sub(r"<[^>]+>", "", match)).strip()
        for match in re.findall(
            r'<span class="faq-q-text">(.*?)</span>', raw_html, flags=re.S
        )
    ]
    answers = [
        html_mod.unescape(re.sub(r"<[^>]+>", "", match)).strip()
        for match in re.findall(
            r'<div class="faq-answer"><p>(.*?)</p></div>', raw_html, flags=re.S
        )
    ]
    assert len(questions) == len(answers), (
        f"Mismatched FAQ questions ({len(questions)}) and answers ({len(answers)})"
    )
    return list(zip(questions, answers))


def main() -> None:
    site_dir = ROOT / "site"

    # 1. robots.txt
    robots = (site_dir / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots
    assert "Allow: /" in robots
    assert f"Sitemap: {PUBLIC_BASE_URL}/sitemap.xml" in robots
    for crawler in (
        "OAI-SearchBot",
        "Claude-SearchBot",
        "Googlebot",
        "Google-Extended",
        "xAI-Crawler",
    ):
        assert f"User-agent: {crawler}" in robots
    for private_path in ("/admin", "/api/admin/", "/api/lead", "/profile-"):
        assert f"Disallow: {private_path}" in robots

    # 2. sitemap.xml (hreflang + image extension)
    sitemap_raw = (site_dir / "sitemap.xml").read_text(encoding="utf-8")
    assert 'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"' in sitemap_raw
    sitemap = ET.fromstring(sitemap_raw)
    ns = {
        "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "xhtml": "http://www.w3.org/1999/xhtml",
        "image": "http://www.google.com/schemas/sitemap-image/1.1",
    }
    url_nodes = sitemap.findall(".//s:url", ns)
    assert len(url_nodes) == len(LANGUAGES)
    expected_hreflang = set(LANGUAGES) | {"x-default"}
    total_sitemap_images = 0
    for url_node in url_nodes:
        loc = url_node.find("s:loc", ns)
        assert loc is not None and loc.text and loc.text.startswith(PUBLIC_BASE_URL)
        xhtml_langs = {
            link.attrib.get("hreflang", "")
            for link in url_node.findall("xhtml:link", ns)
            if link.attrib.get("rel") == "alternate"
        }
        assert xhtml_langs == expected_hreflang
        img_nodes = url_node.findall("image:image", ns)
        assert len(img_nodes) >= len(PRODUCTS) + 1
        for img_node in img_nodes:
            img_loc = img_node.find("image:loc", ns)
            img_title = img_node.find("image:title", ns)
            assert img_loc is not None and img_loc.text
            assert img_title is not None and (img_title.text or "").strip()
        total_sitemap_images += len(img_nodes)
    assert total_sitemap_images >= len(LANGUAGES) * (len(PRODUCTS) + 1)

    # 3. site.webmanifest
    manifest_path = site_dir / "assets" / "site.webmanifest"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest.get("name")
    assert manifest.get("short_name")
    assert manifest.get("description")
    assert manifest.get("background_color") == "#060912"
    assert manifest.get("theme_color") == "#060912"
    assert manifest.get("icons"), "site.webmanifest must declare icons"
    for icon in manifest["icons"]:
        icon_src = icon["src"].lstrip("/")
        assert (site_dir / icon_src).exists(), f"Missing manifest icon: {icon_src}"

    # 4. Anti-slop CSS guardrail
    web_css = (site_dir / "assets" / "web.css").read_text(encoding="utf-8").lower()
    for forbidden in SLOP_CSS_PATTERNS:
        assert forbidden not in web_css, f"Legacy AI-slop CSS pattern found: {forbidden}"

    # 5. Audit all 5 generated language pages
    all_og_locales = set(OG_LOCALES.values())
    for lang, meta in LANGUAGES.items():
        path = site_dir / meta["html"]
        raw_html = path.read_text(encoding="utf-8")
        parser = PageAuditParser()
        parser.feed(raw_html)

        # Title & description hygiene
        assert 35 <= len(parser.title) <= 65, f"{lang}: title length {len(parser.title)}"
        assert parser.title.lower().count("xcombine") == 1, (
            f"{lang}: brand should appear once in <title>, got: {parser.title}"
        )
        desc = parser.meta.get("description", "")
        assert 120 <= len(desc) <= 165, f"{lang}: meta description length {len(desc)}"
        assert parser.meta.get("theme-color") == "#060912"
        assert "index" in parser.meta.get("robots", "")

        # Open Graph + Twitter Cards + Locales
        expected_path = meta["html"] if lang != "en" else ""
        expected_canonical = f"{PUBLIC_BASE_URL}/{expected_path}"
        assert parser.meta.get("og:type") == "website"
        assert parser.meta.get("og:site_name")
        assert parser.meta.get("og:title") == parser.title
        assert parser.meta.get("og:description") == desc
        assert parser.meta.get("og:url") == expected_canonical
        assert parser.meta.get("og:image")
        assert parser.meta.get("og:image:width") == "1200"
        assert parser.meta.get("og:image:height") == "720"
        og_alt_text = parser.meta.get("og:image:alt", "")
        assert len(og_alt_text) >= 20, f"{lang}: missing descriptive og:image:alt"
        assert parser.meta.get("og:locale") == OG_LOCALES[lang]
        og_alternates = set(parser.meta_multi.get("og:locale:alternate", []))
        assert og_alternates == (all_og_locales - {OG_LOCALES[lang]}), (
            f"{lang}: unexpected og:locale:alternate {og_alternates}"
        )
        assert parser.meta.get("twitter:card") == "summary_large_image"
        assert parser.meta.get("twitter:title") == parser.title
        assert parser.meta.get("twitter:description") == desc
        assert parser.meta.get("twitter:image") == parser.meta.get("og:image")
        assert parser.meta.get("twitter:image:alt") == og_alt_text

        # Canonical & Hreflang
        canonical = next(
            (link["href"] for link in parser.links if link.get("rel") == "canonical"),
            "",
        )
        assert canonical == expected_canonical
        hreflang = {
            link["hreflang"]
            for link in parser.links
            if link.get("rel") == "alternate" and link.get("hreflang")
        }
        assert hreflang == expected_hreflang

        # Preload LCP image + stylesheet order (editor.css before web.css) & cache-busting
        preload_lcp = [
            link
            for link in parser.links
            if link.get("rel") == "preload"
            and link.get("as") == "image"
            and link.get("fetchpriority") == "high"
        ]
        assert len(preload_lcp) >= 1, f"{lang}: missing LCP image preload"
        base_sheets = [s.split("?", 1)[0] for s in parser.stylesheets]
        assert "assets/editor.css" in base_sheets
        assert "assets/web.css" in base_sheets
        assert base_sheets.index("assets/editor.css") < base_sheets.index(
            "assets/web.css"
        ), f"{lang}: editor.css must load before web.css"
        assert any(
            s.startswith("assets/web.css?v=") for s in parser.stylesheets
        ), f"{lang}: missing ?v= cache-buster on assets/web.css"
        required_scripts = (
            "assets/vendor/lenis.min.js",
            "assets/vendor/gsap.min.js",
            "assets/vendor/ScrollTrigger.min.js",
            "assets/vendor/Flip.min.js",
            "assets/vendor/SplitText.min.js",
            "assets/motion.js",
            "assets/app.js",
        )
        for script_rel in required_scripts:
            assert (site_dir / script_rel).exists(), f"Missing script asset: {script_rel}"
            assert f"{script_rel}?v=" in raw_html, (
                f"{lang}: missing cache-busted script ref for {script_rel}"
            )

        # Semantic landmarks, skip link, widget & headings
        assert {"header", "nav", "main", "section", "article", "footer", "aside"} <= parser.landmarks
        assert "#main-content" in parser.skip_links, f"{lang}: missing skip-link"
        assert "main-content" in parser.ids
        assert "quick-contact-widget" in parser.ids
        assert "faq" in parser.ids
        assert parser.headings.count(1) == 1, f"{lang}: must have exactly one <h1>"
        assert parser.headings[0] == 1, f"{lang}: first heading must be <h1>"
        for prev, curr in zip(parser.headings, parser.headings[1:]):
            assert curr <= prev + 1, (
                f"{lang}: skipped heading level h{prev} -> h{curr}"
            )

        # Images: explicit width & height (no CLS), LCP fetchpriority="high", lazy below fold
        assert len(parser.imgs) >= len(PRODUCTS) + 2
        lcp_imgs = [
            img for img in parser.imgs if img.get("fetchpriority") == "high"
        ]
        assert len(lcp_imgs) == 1, f"{lang}: expected 1 LCP fetchpriority='high' image"
        assert lcp_imgs[0].get("loading") != "lazy"
        lazy_imgs = [img for img in parser.imgs if img.get("loading") == "lazy"]
        assert len(lazy_imgs) >= len(PRODUCTS), (
            f"{lang}: below-fold product images must use loading='lazy'"
        )
        for img in parser.imgs:
            w = img.get("width", "")
            h = img.get("height", "")
            assert w.isdigit() and int(w) > 0, f"{lang}: invalid img width on {img}"
            assert h.isdigit() and int(h) > 0, f"{lang}: invalid img height on {img}"

        # Zero broken local asset paths
        for ref in parser.local_refs:
            clean_ref = ref.split("?", 1)[0].split("#", 1)[0].lstrip("/")
            if not clean_ref:
                continue
            target = site_dir / clean_ref
            assert target.exists(), f"{lang}: broken local reference '{ref}'"

        # Anti-slop copy check on visible body (excluding embedded scripts)
        visible_html = re.sub(r"<script\b.*?</script>", "", raw_html, flags=re.S)
        for buzzword in SLOP_COPY_PATTERNS:
            assert not re.search(rf"\b{re.escape(buzzword)}\b", visible_html, re.I), (
                f"{lang}: AI-slop buzzword '{buzzword}' found in visible copy"
            )

        # Structured Data JSON-LD (all 5 blocks)
        assert len(parser.schema_blocks) == 1
        org_schema = json.loads(parser.schema_blocks[0])
        assert org_schema["@type"] == "ProfessionalService"
        assert org_schema["url"] == f"{PUBLIC_BASE_URL}/"
        assert org_schema["logo"].endswith("/assets/brand/xcombine-logo-color.png")
        assert org_schema["sameAs"]
        assert org_schema.get("hasOfferCatalog", {}).get("itemListElement")
        assert org_schema.get("knowsAbout")
        assert org_schema.get("contactPoint", {}).get("@type") == "ContactPoint"

        website_schema = json.loads(parser.schemas_by_id["website-schema"])
        assert website_schema["@type"] == "WebSite"
        assert website_schema["inLanguage"] == lang

        webpage_schema = json.loads(parser.schemas_by_id["webpage-schema"])
        graph = webpage_schema.get("@graph", [])
        graph_by_type = {node.get("@type"): node for node in graph}
        assert "WebPage" in graph_by_type
        assert "BreadcrumbList" in graph_by_type
        assert graph_by_type["WebPage"]["url"] == expected_canonical
        assert graph_by_type["WebPage"]["inLanguage"] == lang
        crumbs = graph_by_type["BreadcrumbList"]["itemListElement"]
        expected_crumbs = 1 if lang == "en" else 2
        assert len(crumbs) == expected_crumbs

        products_schema = json.loads(parser.schemas_by_id["products-schema"])
        assert products_schema["@type"] == "ItemList"
        assert products_schema["numberOfItems"] == len(PRODUCTS)
        assert len(products_schema["itemListElement"]) == len(PRODUCTS)
        for list_item in products_schema["itemListElement"]:
            app_node = list_item["item"]
            assert app_node["@type"] == "SoftwareApplication"
            assert app_node["name"] and app_node["url"] and app_node["image"]

        faq_schema = json.loads(parser.schemas_by_id["faq-schema"])
        assert faq_schema["@type"] == "FAQPage"
        faq_entities = faq_schema.get("mainEntity", [])
        visible_faqs = _extract_visible_faqs(raw_html)
        assert len(visible_faqs) >= 5
        ld_faqs = [
            (item["name"].strip(), item["acceptedAnswer"]["text"].strip())
            for item in faq_entities
        ]
        assert ld_faqs == visible_faqs, (
            f"{lang}: FAQPage JSON-LD must match visible <details> FAQ items 1:1"
        )

    # 6. IndexNow key file
    index_marker = re.compile(r"[a-f0-9]{32}\.txt$")
    markers = [
        path
        for path in site_dir.glob("*.txt")
        if index_marker.search(path.name)
    ]
    assert len(markers) == 1
    assert markers[0].read_text(encoding="utf-8").strip() == markers[0].stem

    # 7. Favicons
    for icon in (
        "favicon.ico",
        "favicon.svg",
        "icon-48.png",
        "apple-touch-icon.png",
    ):
        icon_path = site_dir / icon
        assert icon_path.exists()
        assert icon_path.stat().st_size > 0
        assert f'href="/{icon}"' in (
            site_dir / "index.html"
        ).read_text(encoding="utf-8")

    # 8. llms.txt & llms-full.txt
    llms = (site_dir / "llms.txt").read_text(encoding="utf-8")
    llms_full = (site_dir / "llms-full.txt").read_text(encoding="utf-8")
    assert llms.startswith("# ")
    assert f"{PUBLIC_BASE_URL}/sitemap.xml" in llms
    assert "help@xcombine.xyz" in llms
    assert "## Engineering FAQ" in llms
    for meta in LANGUAGES.values():
        assert f"## {meta['native']}" in llms_full
    assert llms_full.count("### FAQ") == len(LANGUAGES)

    print(
        f"SEO OK: {len(LANGUAGES)} language pages, 5 JSON-LD blocks + FAQ 1:1 sync, "
        f"CWV img attrs, {total_sitemap_images} sitemap images, webmanifest, "
        f"anti-slop checks, AI crawlers and IndexNow key"
    )


if __name__ == "__main__":
    main()
