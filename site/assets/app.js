(() => {
  "use strict";

  const STORAGE_KEY = "company-profile-builder-v1";
  const LANGUAGE_KEY = "company-profile-language-selection";
  const OWN_PRODUCT_IDS = new Set(["rieltix", "mapest", "forma"]);
  const configNode = document.getElementById("profile-config");
  if (!configNode) return;

  const baseConfig = JSON.parse(configNode.textContent);
  const serverMode = ["http:", "https:"].includes(window.location.protocol);
  let store = serverMode ? {} : readStore();
  let profile = mergeProfile(baseConfig, store);
  let draft = clone(profile);
  let draftImages = new Map();
  let editorOpen = false;
  let docxLoadPromise = null;
  let formLoadedAt = Date.now();

  const IMAGE_DIMENSIONS = {
    "rieltix_crm.jpg": [1600, 700],
    "mapest_platform.jpg": [1600, 689],
    "forma_doc.jpg": [1600, 1000],
    "rieltix_site.jpg": [1600, 1000],
    "mapest_mobile.jpg": [600, 1298],
  };

  const icons = {
    tick: '<polyline points="20 6 9 17 4 12"/>',
    out: '<path d="M7 17 17 7"/><path d="M7 7h10v10"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    message:
      '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    whatsapp:
      '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>',
    telegram: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4 20-7z"/>',
    email:
      '<rect x="2" y="4" width="20" height="16" rx="2"/><polyline points="22,6 12,13 2,6"/>',
    website:
      '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  };

  const ui = {
    title: "Редактор профиля",
    intro:
      "Измените название, контакты и портфолио. После сохранения обновится сайт и экспорт Word.",
    identity: "Название и контакты",
    brand: "Название студии или ваше имя",
    brandHint: "Показывается в шапке сайта и документах.",
    contacts: "Контакты",
    whatsapp: "WhatsApp",
    telegram: "Telegram",
    email: "Email",
    website: "Сайт",
    portfolio: "Портфолио",
    portfolioHint:
      "Скриншоты автоматически сжимаются. Карточки отображаются в разделе продуктов и портфолио.",
    addProject: "Добавить проект",
    project: "Проект",
    name: "Название",
    url: "Ссылка",
    category: "Короткая категория",
    status: "Статус",
    tag: "Подпись проекта",
    problem: "Какую задачу решает",
    features: "Что реализовано",
    featuresHint: "Каждый пункт — с новой строки.",
    integrations: "Технологии и интеграции",
    integrationsHint: "Через запятую или с новой строки.",
    benefit: "Практическая польза",
    screenshot: "Скриншот",
    upload: "Загрузить изображение",
    replaceImage: "Заменить изображение",
    delete: "Удалить",
    backup: "Резервная копия",
    exportJson: "Скачать данные",
    importJson: "Загрузить данные",
    cancel: "Отмена",
    save: "Сохранить",
    reset: "Сбросить изменения",
    saved: "Профиль сохранён в этом браузере",
    resetConfirm: "Вернуть исходные название, контакты и проекты?",
    deleteConfirm: "Удалить этот проект из портфолио?",
    empty: "Нажмите «Добавить проект», чтобы показать первую работу.",
    storageError:
      "Не удалось сохранить: браузеру не хватает места. Уменьшите размер скриншотов или скачайте резервную копию.",
    importError: "Не удалось прочитать файл. Выберите JSON, созданный этим редактором.",
    imported: "Данные загружены. Проверьте изменения и нажмите «Сохранить».",
  };

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function escapeHtml(value = "") {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function svg(name, cls = "") {
    return `<svg class="${cls}" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[name] || ""}</svg>`;
  }

  function readStore() {
    try {
      const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  }

  function mergeProfile(defaults, savedStore, published = {}) {
    const language = defaults.lang;
    const savedLanguage = savedStore.languages?.[language] || {};
    const defaultById = new Map(
      (defaults.products || []).map((item) => [item.id, item]),
    );
    const rawProducts = Array.isArray(savedLanguage.products)
      ? savedLanguage.products
      : Array.isArray(published.products)
        ? published.products
        : clone(defaults.products);
    const products = rawProducts.map((item) => {
      const baseItem = defaultById.get(item.id);
      return {
        ...(baseItem ? clone(baseItem) : {}),
        ...clone(item),
        problem:
          typeof item.problem === "string"
            ? item.problem
            : baseItem?.problem || "",
        integrations: Array.isArray(item.integrations)
          ? item.integrations
          : baseItem?.integrations
            ? [...baseItem.integrations]
            : [],
      };
    });
    return {
      ...clone(defaults),
      text: {
        ...clone(defaults.text),
        ...(published.text && typeof published.text === "object"
          ? published.text
          : {}),
        ...(savedLanguage.text && typeof savedLanguage.text === "object"
          ? savedLanguage.text
          : {}),
      },
      brand:
        typeof savedStore.brand === "string"
          ? savedStore.brand
          : typeof published.brand === "string"
            ? published.brand
            : defaults.brand,
      logo:
        typeof published.logo === "string"
          ? published.logo
          : defaults.logo || "",
      contacts: {
        ...defaults.contacts,
        ...(published.contacts && typeof published.contacts === "object"
          ? published.contacts
          : {}),
        ...(savedStore.contacts && typeof savedStore.contacts === "object"
          ? savedStore.contacts
          : {}),
      },
      products,
    };
  }

  function persistProfile(nextProfile) {
    store.brand = nextProfile.brand;
    store.contacts = nextProfile.contacts;
    store.languages ||= {};
    store.languages[nextProfile.lang] = {
      products: nextProfile.products,
      text: nextProfile.text,
    };
    store.version = 2;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
  }

  function normalizeUrl(value) {
    const clean = String(value || "").trim();
    if (!clean) return "";
    if (/^(https?:|mailto:|tel:)/i.test(clean)) return clean;
    return `https://${clean}`;
  }

  function host(value) {
    return String(value || "")
      .replace(/^https?:\/\//i, "")
      .replace(/\/+$/, "");
  }

  function contactHref(kind, value) {
    const clean = String(value || "").trim();
    if (!clean) return "";
    if (kind === "whatsapp") {
      return `https://wa.me/${clean.replace(/\D/g, "")}`;
    }
    if (kind === "telegram") {
      return `https://t.me/${clean
        .replace(/^https?:\/\/(t\.me|telegram\.me)\//i, "")
        .replace(/^@/, "")}`;
    }
    if (kind === "email") return `mailto:${clean}`;
    return normalizeUrl(clean);
  }

  function imageSource(product) {
    if (product.imageData) return product.imageData;
    if (product.shot) return `assets/web/${product.shot}`;
    return "";
  }

  function logoSource(path) {
    if (!path) return "";
    if (/^(https?:|data:|blob:)/i.test(path)) return path;
    return `assets/web/${String(path).replace(/^assets\/web\//, "")}`;
  }

  function imageDimensions(shot) {
    const clean = String(shot || "").replace(/^assets\/web\//, "");
    return IMAGE_DIMENSIONS[clean] || [1600, 1000];
  }

  function formatDocumentTitle(brand, metaTitle) {
    const safeBrand = String(brand || "").trim();
    const safeTitle = String(metaTitle || "").trim();
    if (!safeTitle) return safeBrand;
    if (!safeBrand) return safeTitle;
    if (safeTitle.toLowerCase().includes(safeBrand.toLowerCase())) {
      return safeTitle;
    }
    const stripped = safeTitle.replace(/\s*[|—–-]\s*xcombine\s*$/i, "").trim();
    return `${safeBrand} — ${stripped || safeTitle}`;
  }

  function webProductCard(product, text) {
    const pid = String(product.id || "");
    const name = String(product.name || "Project").trim();
    const url = normalizeUrl(product.url);
    const screenshot = imageSource(product);
    const status = String(product.status || "Live").trim();
    const coverSub = String(product.coverSub || "").trim();
    const tag = String(product.tag || "").trim();
    const problem = String(product.problem || "").trim();
    const features = (product.features || [])
      .map((item) => String(item || "").trim())
      .filter(Boolean);
    const integrations = (product.integrations || [])
      .map((item) => String(item || "").trim())
      .filter(Boolean);
    const benefit = String(product.benefit || "").trim();
    const actionLabel =
      String(product.actionLabel || "").trim() ||
      text.ui_open_product ||
      "Open product";
    const badgeColor = ["r", "m", "f"].includes(product.badgeColor)
      ? product.badgeColor
      : "r";
    const browserHost = url ? host(url) : name.toLowerCase();
    const [imgW, imgH] = imageDimensions(product.shot);

    const hotspots = (text.web_product_hotspots && text.web_product_hotspots[pid]) || [];
    const hotspotsHtml = hotspots
      .map(
        (pin) =>
          `<div class="shot-hotspot" style="--hx: ${Number(pin.x) || 50}%; --hy: ${Number(pin.y) || 50}%;">` +
          `<button type="button" class="hotspot-dot" aria-expanded="false" aria-label="${escapeHtml(pin.label || "")}">` +
          `<span aria-hidden="true">+</span></button>` +
          `<div class="hotspot-popover" role="region" aria-label="${escapeHtml(pin.label || "")}" hidden>` +
          `<strong>${escapeHtml(pin.label || "")}</strong><p>${escapeHtml(pin.detail || "")}</p></div></div>`,
      )
      .join("");

    const mediaInner = screenshot
      ? `<div class="product-browser"><div class="product-browser-bar"><span class="browser-dot" aria-hidden="true"></span><span class="browser-host">${escapeHtml(browserHost)}</span></div><div class="product-browser-shot"><img src="${escapeHtml(screenshot)}" alt="${escapeHtml(name)} — ${escapeHtml(tag || coverSub || name)}" width="${imgW}" height="${imgH}" loading="lazy" decoding="async">${hotspotsHtml}</div></div>`
      : `<div class="product-monogram"><span>${escapeHtml(name.slice(0, 2).toUpperCase())}</span></div>`;

    const badges = [];
    if (status) {
      badges.push(
        `<span class="badge-status"><span class="status-dot" aria-hidden="true"></span>${escapeHtml(status)}</span>`,
      );
    }
    if (OWN_PRODUCT_IDS.has(pid)) {
      badges.push(
        `<span class="badge-own">${escapeHtml(text.web_product_badge_own || "Own product")}</span>`,
      );
    }
    if (coverSub) {
      badges.push(`<span class="badge-cat">${escapeHtml(coverSub)}</span>`);
    }

    const blocks = [];
    if (problem) {
      blocks.push(
        `<div class="product-block"><span class="block-label">${escapeHtml(
          text.web_product_problem_label || "Task solved",
        )}</span><p>${escapeHtml(problem)}</p></div>`,
      );
    }
    if (features.length) {
      blocks.push(
        `<div class="product-block"><span class="block-label">${escapeHtml(
          text.web_product_built_label || "What is built",
        )}</span><ul class="product-features" role="list">${features
          .map((item) => `<li>${svg("tick")}<span>${escapeHtml(item)}</span></li>`)
          .join("")}</ul></div>`,
      );
    }
    if (integrations.length) {
      blocks.push(
        `<div class="product-block"><span class="block-label">${escapeHtml(
          text.web_product_tech_label || "Capabilities & integrations",
        )}</span><div class="product-chips">${integrations
          .map((chip) => `<span class="tech-chip">${escapeHtml(chip)}</span>`)
          .join("")}</div></div>`,
      );
    }
    if (benefit) {
      blocks.push(
        `<div class="product-benefit"><span class="block-label">${escapeHtml(
          text.web_product_value_label || text.benefit_label || "Practical value",
        )}</span><p>${escapeHtml(benefit)}</p></div>`,
      );
    }

    const footerHtml = url
      ? `<div class="product-footer"><a class="product-link" href="${escapeHtml(url)}" target="_blank" rel="noopener"><span>${escapeHtml(actionLabel)}</span><span class="product-host">${escapeHtml(host(url))}${svg("out")}</span></a></div>`
      : "";

    const titleHtml = url
      ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener">${escapeHtml(name)}</a>`
      : escapeHtml(name);
    const tagHtml = tag ? `<p class="product-tag">${escapeHtml(tag)}</p>` : "";

    return `<article class="product-card" data-product-id="${escapeHtml(pid)}" data-accent="${escapeHtml(badgeColor)}"><div class="product-media">${mediaInner}</div><div class="product-body"><div class="product-badges">${badges.join("")}</div><div class="product-head"><h3>${titleHtml}</h3>${tagHtml}</div><div class="product-details">${blocks.join("")}</div>${footerHtml}</div></article>`;
  }

  function heroProductPill(product) {
    const url = normalizeUrl(product.url);
    const tag = url ? "a" : "div";
    const attrs = url
      ? ` href="${escapeHtml(url)}" target="_blank" rel="noopener"`
      : "";
    return `<${tag} class="hero-product-pill"${attrs}><span class="pill-dot" aria-hidden="true"></span><span class="pill-copy"><strong>${escapeHtml(
      product.name || "Project",
    )}</strong><small>${escapeHtml(
      product.coverSub || host(url) || "",
    )}</small></span>${url ? svg("out") : ""}</${tag}>`;
  }

  function directContactCard(kind, value, text) {
    const clean = String(value || "").trim();
    const href = contactHref(kind, clean);
    if (!clean || !href) return "";
    const labels = text?.contact_labels || {};
    const ext = kind !== "email" ? ' target="_blank" rel="noopener"' : "";
    return `<a class="direct-contact-card" data-contact-kind="${escapeHtml(kind)}" href="${escapeHtml(href)}"${ext}><span class="direct-contact-icon">${svg(kind)}</span><span class="direct-contact-copy"><small>${escapeHtml(
      labels[kind] || kind,
    )}</small><strong>${escapeHtml(clean)}</strong></span><span class="direct-contact-arrow">${svg("out")}</span></a>`;
  }

  function quickContactChannelRow(kind, value, text) {
    const clean = String(value || "").trim();
    const href = contactHref(kind, clean);
    if (!clean || !href) return "";
    const widgetLabelKeys = {
      telegram: "web_widget_tg",
      whatsapp: "web_widget_wa",
      email: "web_widget_email",
    };
    const fallbackLabels = text?.contact_labels || {};
    const titleText =
      text?.[widgetLabelKeys[kind]] || fallbackLabels[kind] || kind;
    const ext = kind !== "email" ? ' target="_blank" rel="noopener"' : "";
    return `<a class="qc-channel-row" data-contact-kind="${escapeHtml(kind)}" href="${escapeHtml(href)}"${ext}><span class="qc-channel-icon">${svg(kind)}</span><span class="qc-channel-copy"><strong>${escapeHtml(
      titleText,
    )}</strong><small>${escapeHtml(clean)}</small></span><span class="qc-channel-arrow">${svg("out")}</span></a>`;
  }

  function renderProfile(nextProfile) {
    profile = nextProfile;
    const brand = profile.brand?.trim() || profile.descriptor;
    const metaTitle =
      profile.text?.web_meta_title ||
      profile.text?.brand_submark ||
      profile.docLabel;
    document
      .querySelectorAll(".mark .brand-name, .mark > span:not(.submark)")
      .forEach((node) => {
        node.textContent = brand;
      });
    document.title = formatDocumentTitle(brand, metaTitle);
    renderBrandHeaderAndLogo(brand, profile.logo);
    updateSeoMetadata(brand);
    renderEditableText();
    renderHeroProducts();
    renderPortfolioGrid();
    renderContacts();
  }

  function renderBrandHeaderAndLogo(brand, path) {
    const source = logoSource(path);
    const webBrand = document.querySelector(".web-brand");
    if (webBrand) {
      webBrand.setAttribute(
        "aria-label",
        `${brand} — ${profile.text?.brand_submark || "software product studio"}`,
      );
      const defaultLockup = webBrand.querySelector(".brand-lockup");
      const fallbackText = webBrand.querySelector(".web-brand-fallback");
      let customLogo = webBrand.querySelector(".brand-logo-custom");

      if (source) {
        if (!customLogo) {
          customLogo = document.createElement("img");
          customLogo.className = "brand-logo-custom";
          customLogo.width = 140;
          customLogo.height = 28;
          customLogo.alt = "";
          webBrand.prepend(customLogo);
        }
        customLogo.src = source;
        customLogo.hidden = false;
        if (defaultLockup) defaultLockup.hidden = true;
        if (fallbackText) {
          fallbackText.textContent = brand;
          fallbackText.hidden = false;
        }
      } else {
        if (customLogo) customLogo.hidden = true;
        const isDefaultBrand = brand.toLowerCase() === "xcombine";
        if (defaultLockup) defaultLockup.hidden = !isDefaultBrand;
        if (fallbackText) {
          fallbackText.textContent = brand;
          fallbackText.hidden = isDefaultBrand;
        }
      }
    }

    document.querySelectorAll(".mark").forEach((markNode) => {
      let image = markNode.querySelector(".brand-logo");
      if (!source) return;
      if (!image) {
        image = document.createElement("img");
        image.className = "brand-logo";
        image.width = 112;
        image.height = 24;
        image.alt = "";
        const svgNode = markNode.querySelector("svg");
        if (svgNode) svgNode.replaceWith(image);
        else markNode.prepend(image);
      }
      image.src = source;
    });
  }

  function updateSeoMetadata(brand) {
    const description =
      profile.text?.web_meta_desc || profile.text?.cover_lead || "";
    const metaTitle =
      profile.text?.web_meta_title ||
      profile.text?.brand_submark ||
      profile.docLabel;
    const formattedTitle = formatDocumentTitle(brand, metaTitle);
    const values = {
      "meta[name='description']": description,
      "meta[property='og:site_name']": brand,
      "meta[property='og:description']": description,
      "meta[name='twitter:description']": description,
      "meta[property='og:title']": formattedTitle,
      "meta[name='twitter:title']": formattedTitle,
    };
    Object.entries(values).forEach(([selector, value]) => {
      const node = document.querySelector(selector);
      if (node && value) node.setAttribute("content", value);
    });
    const schemaNode = document.getElementById("organization-schema");
    if (!schemaNode) return;
    try {
      const schema = JSON.parse(schemaNode.textContent);
      schema.name = brand;
      schema.description = description;
      const email = profile.contacts?.email?.trim();
      const website = profile.contacts?.website?.trim();
      if (email) schema.email = email;
      else delete schema.email;
      if (email || website) {
        const availableLanguage =
          schema.contactPoint?.availableLanguage || [];
        schema.contactPoint = {
          "@type": "ContactPoint",
          contactType: "sales",
          availableLanguage,
        };
        if (email) schema.contactPoint.email = email;
        if (website) {
          schema.contactPoint.url = /^https?:\/\//i.test(website)
            ? website
            : `https://${website}`;
        }
      }
      const productUrls = (profile.products || [])
        .map((product) => normalizeUrl(product.url))
        .filter(Boolean);
      if (productUrls.length) schema.sameAs = productUrls;
      if (profile.logo) {
        schema.logo = new URL(logoSource(profile.logo), window.location.href).href;
      }
      schemaNode.textContent = JSON.stringify(schema);
    } catch {
      // Preserve static JSON-LD if parsing fails.
    }
  }

  function renderEditableText() {
    if (window.xcombineMotion?.revertSplit) {
      window.xcombineMotion.revertSplit();
    }
    const text = profile.text || {};
    const submark = document.querySelector(".mark .submark");
    if (submark && typeof text.brand_submark === "string") {
      submark.textContent = text.brand_submark;
    }
    document.querySelectorAll("[data-web-text]").forEach((node) => {
      const key = node.dataset.webText;
      const val = text[key];
      if (typeof val === "string" && val.trim()) {
        node.textContent = val;
      }
    });
  }

  function renderHeroProducts() {
    const list = document.getElementById("hero-products-list");
    if (!list) return;
    const products = profile.products || [];
    const shown = products.slice(0, 3);
    const extra = products.length - shown.length;
    let html = shown.map(heroProductPill).join("");
    if (extra > 0) {
      html += `<a class="hero-product-pill" href="#products"><span class="pill-dot"></span><span class="pill-copy"><strong>+${extra} ${escapeHtml(
        profile.text?.ui_more_projects || "More",
      )}</strong><small>${escapeHtml(
        profile.text?.ui_view_portfolio || "Portfolio",
      )}</small></span>${svg("out")}</a>`;
    }
    list.innerHTML = html;
  }

  function renderPortfolioGrid() {
    const grid = document.getElementById("portfolio-grid");
    if (!grid) return;
    const products = profile.products || [];
    if (!products.length) {
      grid.innerHTML = `<div class="portfolio-empty"><b>${escapeHtml(
        profile.text?.web_products_title || "Portfolio",
      )}</b><span>${escapeHtml(ui.empty)}</span></div>`;
      return;
    }
    grid.innerHTML = products
      .map((product) => webProductCard(product, profile.text || {}))
      .join("");
    if (window.xcombineMotion?.refreshScroll) {
      window.xcombineMotion.refreshScroll();
    }
  }

  function renderContacts() {
    const container = document.getElementById("direct-contacts");
    if (container) {
      container.innerHTML = ["telegram", "whatsapp", "email"]
        .map((kind) =>
          directContactCard(kind, profile.contacts?.[kind] || "", profile.text),
        )
        .join("");
    }
    const quickChannels = document.getElementById("quick-contact-channels");
    if (quickChannels) {
      const html = ["telegram", "whatsapp", "email"]
        .map((kind) =>
          quickContactChannelRow(
            kind,
            profile.contacts?.[kind] || "",
            profile.text,
          ),
        )
        .join("");
      quickChannels.innerHTML = html;
      quickChannels.hidden = !html.trim();
    }
  }

  function openEditor() {
    if (editorOpen) return;
    editorOpen = true;
    draft = clone(profile);
    draftImages = new Map(
      (draft.products || [])
        .filter((product) => product.imageData)
        .map((product) => [product.id, product.imageData]),
    );
    renderProductEditors();
    fillIdentityFields();
    document.getElementById("profile-editor").hidden = false;
    document.body.classList.add("editor-is-open");
    requestAnimationFrame(() => {
      const panel = document.querySelector(".editor-panel");
      panel?.focus();
    });
  }

  function closeEditor() {
    if (!editorOpen) return;
    editorOpen = false;
    document.getElementById("profile-editor").hidden = true;
    document.body.classList.remove("editor-is-open");
    document.getElementById("edit-profile")?.focus();
  }

  function fillIdentityFields() {
    document.getElementById("editor-brand").value = draft.brand || "";
    for (const kind of ["whatsapp", "telegram", "email", "website"]) {
      document.getElementById(`editor-${kind}`).value =
        draft.contacts?.[kind] || "";
    }
  }

  function collectIdentity() {
    const contacts = {};
    for (const kind of ["whatsapp", "telegram", "email", "website"]) {
      contacts[kind] = document.getElementById(`editor-${kind}`).value.trim();
    }
    return {
      brand: document.getElementById("editor-brand").value.trim(),
      contacts,
    };
  }

  function collectProductsFromEditor() {
    return Array.from(document.querySelectorAll(".product-editor")).map(
      (node) => {
        const id = node.dataset.productId;
        const original =
          draft.products.find((product) => product.id === id) || {};
        return {
          ...original,
          id,
          name: node.querySelector('[data-field="name"]').value.trim(),
          url: node.querySelector('[data-field="url"]').value.trim(),
          coverSub: node
            .querySelector('[data-field="coverSub"]')
            .value.trim(),
          status: node
            .querySelector('[data-field="status"]')
            .value.trim(),
          tag: node.querySelector('[data-field="tag"]').value.trim(),
          problem:
            node.querySelector('[data-field="problem"]')?.value.trim() || "",
          features: node
            .querySelector('[data-field="features"]')
            .value.split("\n")
            .map((line) => line.trim())
            .filter(Boolean),
          integrations: (
            node.querySelector('[data-field="integrations"]')?.value || ""
          )
            .split(/[\n,]+/)
            .map((line) => line.trim())
            .filter(Boolean),
          benefit: node
            .querySelector('[data-field="benefit"]')
            .value.trim(),
          imageData: draftImages.get(id) || original.imageData || "",
        };
      },
    );
  }

  function refreshDraftFromForms() {
    Object.assign(draft, collectIdentity());
    draft.products = collectProductsFromEditor();
  }

  function renderProductEditors() {
    const list = document.getElementById("product-editor-list");
    list.innerHTML = "";
    if (!draft.products.length) {
      list.innerHTML = `<p class="editor-empty">${escapeHtml(ui.empty)}</p>`;
      return;
    }
    draft.products.forEach((product, index) => {
      const screenshot = imageSource(product);
      const item = document.createElement("details");
      item.className = "product-editor";
      item.dataset.productId = product.id;
      item.innerHTML = `
        <summary>
          <span class="project-index">${String(index + 1).padStart(2, "0")}</span>
          <span class="project-summary-name">${escapeHtml(product.name || ui.project)}</span>
          <span class="chevron">⌄</span>
        </summary>
        <div class="project-form">
          <div class="field-row two">
            <label>${escapeHtml(ui.name)}<input data-field="name" type="text" value="${escapeHtml(
              product.name || "",
            )}" maxlength="80"></label>
            <label>${escapeHtml(ui.status)}<input data-field="status" type="text" value="${escapeHtml(
              product.status || "",
            )}" maxlength="40"></label>
          </div>
          <label>${escapeHtml(ui.url)}<input data-field="url" type="url" value="${escapeHtml(
            product.url || "",
          )}" placeholder="https://example.com"></label>
          <div class="field-row two">
            <label>${escapeHtml(ui.category)}<input data-field="coverSub" type="text" value="${escapeHtml(
              product.coverSub || "",
            )}" maxlength="80"></label>
            <label>${escapeHtml(ui.tag)}<input data-field="tag" type="text" value="${escapeHtml(
              product.tag || "",
            )}" maxlength="120"></label>
          </div>
          <label>${escapeHtml(ui.problem)}
            <textarea data-field="problem" rows="2">${escapeHtml(
              product.problem || "",
            )}</textarea>
          </label>
          <label>${escapeHtml(ui.features)}
            <textarea data-field="features" rows="4">${escapeHtml(
              (product.features || []).join("\n"),
            )}</textarea>
            <small>${escapeHtml(ui.featuresHint)}</small>
          </label>
          <label>${escapeHtml(ui.integrations)}
            <textarea data-field="integrations" rows="2">${escapeHtml(
              (product.integrations || []).join(", "),
            )}</textarea>
            <small>${escapeHtml(ui.integrationsHint)}</small>
          </label>
          <label>${escapeHtml(ui.benefit)}
            <textarea data-field="benefit" rows="3">${escapeHtml(
              product.benefit || "",
            )}</textarea>
          </label>
          <div class="image-field">
            <div class="image-preview">${
              screenshot
                ? `<img src="${escapeHtml(screenshot)}" alt="">`
                : `<span>${escapeHtml(ui.screenshot)}</span>`
            }</div>
            <div>
              <b>${escapeHtml(ui.screenshot)}</b>
              <small>JPG, PNG. Изображение будет сжато и сохранено локально.</small>
              <label class="upload-button">${escapeHtml(
                screenshot ? ui.replaceImage : ui.upload,
              )}<input type="file" accept="image/png,image/jpeg,image/webp" data-image-upload hidden></label>
            </div>
          </div>
          <button class="delete-project" type="button" data-delete-project>${escapeHtml(
            ui.delete,
          )}</button>
        </div>`;
      list.appendChild(item);
    });
  }

  function addProduct() {
    refreshDraftFromForms();
    const id = `project-${Date.now()}-${Math.random()
      .toString(36)
      .slice(2, 7)}`;
    draft.products.push({
      id,
      name: "Новый проект",
      url: "",
      shot: "",
      coverSub: "",
      status: "Live",
      tag: "",
      problem: "",
      features: [],
      integrations: [],
      benefit: "",
      badgeColor: ["r", "m", "f"][draft.products.length % 3],
      imageData: "",
    });
    renderProductEditors();
    const added = document.querySelector(
      `.product-editor[data-product-id="${CSS.escape(id)}"]`,
    );
    if (added) {
      added.open = true;
      added.scrollIntoView({ behavior: "smooth", block: "nearest" });
      added.querySelector('[data-field="name"]')?.focus();
    }
  }

  function deleteProduct(id) {
    if (!window.confirm(ui.deleteConfirm)) return;
    refreshDraftFromForms();
    draft.products = draft.products.filter((product) => product.id !== id);
    draftImages.delete(id);
    renderProductEditors();
  }

  async function compressImage(file) {
    if (!file.type.startsWith("image/")) {
      throw new Error("Not an image");
    }
    if (file.size > 18 * 1024 * 1024) {
      throw new Error("Image is too large");
    }
    const source = await loadImageFile(file);
    const maxWidth = 1440;
    const maxHeight = 1000;
    const scale = Math.min(1, maxWidth / source.width, maxHeight / source.height);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(source.width * scale));
    canvas.height = Math.max(1, Math.round(source.height * scale));
    const context = canvas.getContext("2d");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(source, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.82);
  }

  function loadImageFile(file) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      const url = URL.createObjectURL(file);
      image.onload = () => {
        URL.revokeObjectURL(url);
        resolve(image);
      };
      image.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("Could not read image"));
      };
      image.src = url;
    });
  }

  function saveEditor() {
    refreshDraftFromForms();
    const nextProfile = clone(draft);
    try {
      persistProfile(nextProfile);
    } catch (error) {
      window.alert(ui.storageError);
      console.error(error);
      return;
    }
    renderProfile(nextProfile);
    closeEditor();
    showToast(ui.saved);
  }

  function resetProfile() {
    if (!window.confirm(ui.resetConfirm)) return;
    delete store.brand;
    delete store.contacts;
    if (store.languages) delete store.languages[profile.lang];
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
    } catch {
      localStorage.removeItem(STORAGE_KEY);
      store = {};
    }
    profile = mergeProfile(baseConfig, store);
    draft = clone(profile);
    renderProductEditors();
    fillIdentityFields();
    renderProfile(profile);
    closeEditor();
  }

  function exportJson() {
    refreshDraftFromForms();
    const data = JSON.stringify(
      {
        version: 1,
        lang: profile.lang,
        brand: draft.brand,
        contacts: draft.contacts,
        products: draft.products,
      },
      null,
      2,
    );
    downloadBlob(
      new Blob([data], { type: "application/json" }),
      `profile-${profile.lang}.json`,
    );
  }

  async function readPublishedProfile() {
    if (window.location.protocol === "file:") return {};
    try {
      const response = await fetch(`profile-${baseConfig.lang}.json`, {
        cache: "no-store",
      });
      if (!response.ok) return {};
      const data = await response.json();
      return data && typeof data === "object" ? data : {};
    } catch {
      return {};
    }
  }

  async function importJson(file) {
    try {
      const parsed = JSON.parse(await file.text());
      if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.products)) {
        throw new Error("Invalid profile JSON");
      }
      refreshDraftFromForms();
      draft.brand = String(parsed.brand || draft.brand);
      draft.contacts = {
        ...draft.contacts,
        ...(parsed.contacts || {}),
      };
      draft.products = parsed.products.map((product, index) => ({
        ...product,
        id: String(product.id || `imported-${Date.now()}-${index}`),
        name: String(product.name || "Project"),
        url: String(product.url || ""),
        shot: String(product.shot || ""),
        coverSub: String(product.coverSub || ""),
        status: String(product.status || "Live"),
        tag: String(product.tag || ""),
        problem: String(product.problem || ""),
        features: Array.isArray(product.features)
          ? product.features.map(String)
          : [],
        integrations: Array.isArray(product.integrations)
          ? product.integrations.map(String)
          : [],
        benefit: String(product.benefit || ""),
        badgeColor: ["r", "m", "f"].includes(product.badgeColor)
          ? product.badgeColor
          : "r",
        imageData: "",
      }));
      renderProductEditors();
      fillIdentityFields();
      showToast(ui.imported);
    } catch (error) {
      console.error(error);
      window.alert(ui.importError);
    }
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function showToast(message) {
    let toast = document.getElementById("profile-toast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "profile-toast";
      toast.className = "profile-toast";
      toast.setAttribute("role", "status");
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.add("visible");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => toast.classList.remove("visible"), 3200);
  }

  function ensureDocxBundle() {
    if (window.docx) return Promise.resolve(window.docx);
    if (docxLoadPromise) return docxLoadPromise;
    docxLoadPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "assets/docx.iife.js";
      script.async = true;
      script.onload = () => {
        if (window.docx) resolve(window.docx);
        else reject(new Error("Word builder failed to initialize"));
      };
      script.onerror = () => {
        docxLoadPromise = null;
        reject(new Error("Unable to load assets/docx.iife.js"));
      };
      document.head.appendChild(script);
    });
    return docxLoadPromise;
  }

  async function downloadWord() {
    const button = document.getElementById("download-word");
    const original = button ? button.innerHTML : "";
    if (button) {
      button.disabled = true;
      button.textContent = "Word…";
    }
    try {
      await ensureDocxBundle();
      if (!window.docx) throw new Error("Word builder is unavailable");
      const blob = await buildWordDocument(profile);
      downloadBlob(
        blob,
        `Company_Profile_${profile.lang.toUpperCase()}.docx`,
      );
    } catch (error) {
      console.error(error);
      window.alert("Не удалось сформировать Word. Обновите страницу и попробуйте ещё раз.");
    } finally {
      if (button) {
        button.disabled = false;
        button.innerHTML = original;
      }
    }
  }

  async function buildWordDocument(data) {
    const d = window.docx;
    const {
      Document,
      Packer,
      Paragraph,
      TextRun,
      HeadingLevel,
      AlignmentType,
      PageBreak,
      ExternalHyperlink,
      Table,
      TableRow,
      TableCell,
      WidthType,
      BorderStyle,
      ShadingType,
      VerticalAlign,
      ImageRun,
    } = d;

    const text = data.text;
    const brand = data.brand?.trim() || data.descriptor;
    const black = "000000";
    const navy = "17324D";
    const slate = "425466";
    const muted = "6B7C8F";
    const light = "EEF3F8";
    const border = "D9E2EC";
    const accent = "2F6FED";
    const pageWidth = 9360;
    const cellMargins = {
      top: 150,
      bottom: 150,
      left: 170,
      right: 170,
    };
    const emptyPortfolio =
      text.word_empty_portfolio ||
      "Add your first project through the website editor.";
    const emptyContacts =
      text.word_empty_contacts ||
      "Add your contact details through the website editor.";

    const paragraph = (value, options = {}) =>
      new Paragraph({
        spacing: { after: 120, line: 290, ...(options.spacing || {}) },
        ...options,
        children: options.runs || [
          new TextRun({
            text: String(value ?? ""),
            font: "Aptos",
            size: options.size || 21,
            color: options.color || "263746",
            bold: Boolean(options.bold),
            italics: Boolean(options.italics),
          }),
        ],
      });

    const label = (value) =>
      new Paragraph({
        spacing: { before: 80, after: 100 },
        children: [
          new TextRun({
            text: String(value).toUpperCase(),
            font: "Aptos",
            size: 17,
            bold: true,
            color: accent,
            characterSpacing: 18,
          }),
        ],
      });

    const heading = (value, level = 1) =>
      new Paragraph({
        heading: level === 1 ? HeadingLevel.HEADING_1 : HeadingLevel.HEADING_2,
        spacing:
          level === 1
            ? { before: 0, after: 220 }
            : { before: 260, after: 100 },
        keepNext: true,
        children: [
          new TextRun({
            text: String(value ?? ""),
            font: "Aptos Display",
            color: black,
            bold: true,
            size: level === 1 ? 34 : 26,
          }),
        ],
      });

    const bullet = (value) =>
      new Paragraph({
        text: String(value ?? ""),
        bullet: { level: 0 },
        spacing: { after: 70, line: 280 },
        style: "ProfileBullet",
      });

    const divider = () =>
      new Paragraph({
        spacing: { after: 1 },
        border: {
          bottom: {
            color: border,
            size: 6,
            style: BorderStyle.SINGLE,
            space: 1,
          },
        },
      });

    const pageBreak = () =>
      new Paragraph({
        spacing: { after: 0 },
        children: [new PageBreak()],
      });

    const contactLine = (labelText, value) => {
      if (!value) return null;
      return new Paragraph({
        spacing: { after: 90, line: 270 },
        children: [
          new TextRun({
            text: `${labelText}: `,
            font: "Aptos",
            size: 20,
            bold: true,
            color: navy,
          }),
          new TextRun({
            text: String(value),
            font: "Aptos",
            size: 20,
            color: slate,
          }),
        ],
      });
    };

    const hyperlinkParagraph = (value) => {
      const url = normalizeUrl(value);
      if (!url) return null;
      return new Paragraph({
        spacing: { after: 100 },
        children: [
          new ExternalHyperlink({
            link: url,
            children: [
              new TextRun({
                text: host(url),
                font: "Aptos",
                size: 19,
                color: accent,
                underline: {},
              }),
            ],
          }),
        ],
      });
    };

    const children = [
      label(`${data.docLabel} · ${data.year}`),
      new Paragraph({
        style: "ProfileTitle",
        spacing: { before: 260, after: 160 },
        children: [
          new TextRun({
            text: brand,
            font: "Aptos Display",
            size: 48,
            bold: true,
            color: black,
          }),
        ],
      }),
      ...(data.descriptor && data.descriptor !== brand
        ? [
            paragraph(data.descriptor, {
              size: 24,
              color: navy,
              bold: true,
              spacing: { after: 260 },
            }),
          ]
        : []),
      divider(),
      paragraph(text.cover_lead, {
        size: 25,
        color: slate,
        spacing: { before: 260, after: 260, line: 330 },
      }),
      paragraph(text.cover_sub, {
        size: 18,
        color: muted,
        bold: true,
        spacing: { after: 300 },
      }),
      label(text.cover_products_label),
      ...data.products.slice(0, 6).map((product) =>
        new Paragraph({
          spacing: { after: 70 },
          children: [
            new TextRun({
              text: "•  ",
              font: "Aptos",
              size: 21,
              color: accent,
              bold: true,
            }),
            new TextRun({
              text: product.name || "Project",
              font: "Aptos",
              size: 21,
              color: slate,
              bold: true,
            }),
            new TextRun({
              text: product.coverSub ? `  ${product.coverSub}` : "",
              font: "Aptos",
              size: 20,
              color: muted,
            }),
          ],
        }),
      ),
      pageBreak(),
      heading(`${text.p2_title_a} ${text.p2_title_b}`),
      paragraph(text.p2_lead, {
        size: 22,
        color: slate,
        spacing: { after: 240, line: 310 },
      }),
      label(text.p2_problems_label),
    ];

    for (const [title, body] of text.p2_problems) {
      children.push(heading(title, 2));
      children.push(
        paragraph(body, {
          size: 20,
          color: slate,
          spacing: { after: 120 },
        }),
      );
    }

    children.push(
      heading(text.p3_title),
      paragraph(text.p3_lead, {
        size: 21,
        color: slate,
        spacing: { after: 180 },
      }),
    );

    for (let i = 0; i < data.products.length; i += 1) {
      const product = data.products[i];
      children.push(heading(product.name || `Project ${i + 1}`, 2));
      if (product.tag) {
        children.push(
          paragraph(product.tag, {
            size: 21,
            color: navy,
            bold: true,
            spacing: { after: 80 },
          }),
        );
      }
      const link = hyperlinkParagraph(product.url);
      if (link) children.push(link);
      for (const feature of product.features || []) {
        if (String(feature).trim()) children.push(bullet(feature));
      }
      if (product.benefit) {
        children.push(
          paragraph(product.benefit, {
            size: 20,
            color: slate,
            spacing: { before: 120, after: 220, line: 290 },
            runs: [
              new TextRun({
                text: `${text.benefit_label || "Business value"}: `,
                font: "Aptos",
                size: 20,
                bold: true,
                color: accent,
              }),
              new TextRun({
                text: product.benefit,
                font: "Aptos",
                size: 20,
                color: slate,
              }),
            ],
          }),
        );
      }
    }

    if (!data.products.length) {
      children.push(
        paragraph(emptyPortfolio, {
          color: muted,
          italics: true,
        }),
      );
    }

    children.push(
      heading(text.p4_title),
      paragraph(text.p4_lead, {
        size: 21,
        color: slate,
        spacing: { after: 200 },
      }),
    );

    for (const [, title, body, example] of text.services) {
      children.push(heading(title, 2));
      children.push(
        paragraph(body, {
          size: 20,
          color: slate,
          spacing: { after: 80 },
        }),
      );
      children.push(
        paragraph(`${text.example_label}: ${example}`, {
          size: 18,
          color: muted,
          spacing: { after: 130 },
        }),
      );
    }

    children.push(
      pageBreak(),
      heading(`${text.p5_title_a} ${text.p5_title_b}`),
      paragraph(text.p5_lead, {
        size: 21,
        color: slate,
        spacing: { after: 180 },
      }),
      label(text.p5_phases_label),
    );
    for (const [phase, title, body] of text.p5_phases) {
      children.push(
        paragraph(`${phase} · ${title}`, {
          bold: true,
          color: navy,
          spacing: { after: 30 },
        }),
        paragraph(body, {
          color: slate,
          spacing: { after: 110 },
        }),
      );
    }
    for (const [, title, body] of text.benefits) {
      children.push(heading(title, 2));
      children.push(
        paragraph(body, {
          color: slate,
          spacing: { after: 120 },
        }),
      );
    }

    children.push(
      pageBreak(),
      heading(text.p6_title),
      label(text.models_label),
    );
    for (const [title, body] of text.models) {
      children.push(
        paragraph(title, {
          bold: true,
          color: navy,
          spacing: { after: 30 },
        }),
        paragraph(body, {
          color: slate,
          spacing: { after: 110 },
        }),
      );
    }
    children.push(
      label("Process"),
    );
    text.steps.forEach(([title, body], index) => {
      children.push(
        paragraph(`${index + 1}. ${title}`, {
          bold: true,
          color: navy,
          spacing: { before: 40, after: 20 },
          keepNext: true,
        }),
        paragraph(body, {
          color: slate,
          spacing: { after: 75 },
        }),
      );
    });
    children.push(
      paragraph(text.cta_a, {
        size: 23,
        bold: true,
        color: navy,
        spacing: { before: 180, after: 80 },
      }),
      paragraph(text.cta_b, {
        size: 23,
        bold: true,
        color: accent,
        spacing: { after: 140 },
      }),
      paragraph(text.cta_note, {
        color: slate,
        spacing: { after: 220 },
      }),
      label(
        text.word_contacts_label ||
          text.contact_labels?.website ||
          "Contacts",
      ),
    );

    const contactNodes = [
      contactLine("WhatsApp", data.contacts?.whatsapp),
      contactLine("Telegram", data.contacts?.telegram),
      contactLine("Email", data.contacts?.email),
      contactLine("Website", data.contacts?.website),
    ].filter(Boolean);
    if (contactNodes.length) {
      children.push(...contactNodes);
    } else {
      children.push(
        paragraph(emptyContacts, {
          color: muted,
          italics: true,
        }),
      );
    }

    const doc = new Document({
      creator: brand,
      title: `${data.docLabel} — ${brand}`,
      description: text.cover_lead,
      styles: {
        default: {
          document: {
            run: {
              font: "Aptos",
              size: 21,
              color: "263746",
            },
            paragraph: {
              spacing: { after: 120, line: 290 },
            },
          },
        },
        paragraphStyles: [
          {
            id: "ProfileTitle",
            name: "Profile Title",
            basedOn: "Title",
            next: "Normal",
            quickFormat: true,
            run: {
              font: "Aptos Display",
              size: 48,
              bold: true,
              color: black,
            },
            paragraph: {
              spacing: { before: 0, after: 160 },
            },
          },
          {
            id: "ProfileHeading1",
            name: "Profile Heading 1",
            basedOn: "Heading 1",
            next: "Normal",
            run: {
              font: "Aptos Display",
              size: 34,
              bold: true,
              color: black,
            },
            paragraph: {
              spacing: { before: 0, after: 220 },
              keepNext: true,
            },
          },
          {
            id: "ProfileHeading2",
            name: "Profile Heading 2",
            basedOn: "Heading 2",
            next: "Normal",
            run: {
              font: "Aptos Display",
              size: 26,
              bold: true,
              color: black,
            },
            paragraph: {
              spacing: { before: 260, after: 100 },
              keepNext: true,
            },
          },
          {
            id: "ProfileBullet",
            name: "Profile Bullet",
            basedOn: "List Bullet",
            next: "ProfileBullet",
            run: {
              font: "Aptos",
              size: 20,
              color: "263746",
            },
            paragraph: {
              spacing: { after: 70, line: 280 },
            },
          },
        ],
      },
      sections: [
        {
          properties: {
            titlePage: true,
            page: {
              size: {
                width: 11906,
                height: 16838,
              },
              margin: {
                top: 1080,
                right: 1150,
                bottom: 1080,
                left: 1150,
                header: 500,
                footer: 500,
              },
            },
          },
          children,
        },
      ],
    });

    return Packer.toBlob(doc);
  }

  function buildEditor() {
    const root = document.createElement("div");
    root.id = "profile-editor";
    root.className = "editor-shell";
    root.hidden = true;
    root.innerHTML = `
      <div class="editor-scrim" data-close-editor></div>
      <aside class="editor-panel" role="dialog" aria-modal="true" aria-labelledby="editor-title" tabindex="-1">
        <header class="editor-header">
          <div>
            <span class="editor-kicker">Company profile</span>
            <h2 id="editor-title">${escapeHtml(ui.title)}</h2>
            <p>${escapeHtml(ui.intro)}</p>
          </div>
          <button class="editor-close" type="button" data-close-editor aria-label="Закрыть">×</button>
        </header>
        <div class="editor-scroll">
          <section class="editor-section">
            <div class="section-heading">
              <span>01</span>
              <div><h3>${escapeHtml(ui.identity)}</h3><p>${escapeHtml(ui.brandHint)}</p></div>
            </div>
            <label>${escapeHtml(ui.brand)}<input id="editor-brand" type="text" maxlength="80" placeholder="Independent Software Studio"></label>
            <fieldset>
              <legend>${escapeHtml(ui.contacts)}</legend>
              <div class="field-row two">
                <label>${escapeHtml(ui.whatsapp)}<input id="editor-whatsapp" type="text" inputmode="tel" placeholder="+62 812 3456 7890"></label>
                <label>${escapeHtml(ui.telegram)}<input id="editor-telegram" type="text" placeholder="@username"></label>
              </div>
              <div class="field-row two">
                <label>${escapeHtml(ui.email)}<input id="editor-email" type="email" placeholder="name@company.com"></label>
                <label>${escapeHtml(ui.website)}<input id="editor-website" type="text" placeholder="your-domain.com"></label>
              </div>
            </fieldset>
          </section>
          <section class="editor-section">
            <div class="section-heading">
              <span>02</span>
              <div><h3>${escapeHtml(ui.portfolio)}</h3><p>${escapeHtml(ui.portfolioHint)}</p></div>
            </div>
            <div id="product-editor-list" class="product-editor-list"></div>
            <button class="add-project" id="add-project" type="button">+ ${escapeHtml(ui.addProject)}</button>
          </section>
          <section class="editor-section backup-section">
            <div class="section-heading">
              <span>03</span>
              <div><h3>${escapeHtml(ui.backup)}</h3><p>Данные хранятся в этом браузере. JSON-файл помогает перенести тексты на другое устройство.</p></div>
            </div>
            <div class="backup-actions">
              <button id="export-json" type="button">${escapeHtml(ui.exportJson)}</button>
              <button id="import-json" type="button">${escapeHtml(ui.importJson)}</button>
              <input id="import-json-file" type="file" accept="application/json,.json" hidden>
            </div>
            <button class="reset-profile" id="reset-profile" type="button">${escapeHtml(ui.reset)}</button>
          </section>
        </div>
        <footer class="editor-footer">
          <button class="editor-cancel" type="button" data-close-editor>${escapeHtml(ui.cancel)}</button>
          <button class="editor-save" id="save-profile" type="button">${escapeHtml(ui.save)}</button>
        </footer>
      </aside>`;
    document.body.appendChild(root);
  }

  function bindEvents() {
    document.getElementById("edit-profile")?.addEventListener("click", () => {
      if (serverMode) {
        window.location.href = "/admin";
      } else {
        openEditor();
      }
    });
    document
      .querySelectorAll("[data-close-editor]")
      .forEach((node) => node.addEventListener("click", closeEditor));
    document.getElementById("save-profile")?.addEventListener("click", saveEditor);
    document.getElementById("add-project")?.addEventListener("click", addProduct);
    document
      .getElementById("reset-profile")
      ?.addEventListener("click", resetProfile);
    document.getElementById("export-json")?.addEventListener("click", exportJson);
    document.getElementById("import-json")?.addEventListener("click", () => {
      document.getElementById("import-json-file").click();
    });
    document
      .getElementById("import-json-file")
      ?.addEventListener("change", async (event) => {
        const file = event.target.files?.[0];
        if (file) await importJson(file);
        event.target.value = "";
      });
    document
      .getElementById("download-word")
      ?.addEventListener("click", downloadWord);

    document
      .getElementById("product-editor-list")
      ?.addEventListener("input", (event) => {
        const editor = event.target.closest(".product-editor");
        if (!editor) return;
        if (event.target.dataset.field === "name") {
          editor.querySelector(".project-summary-name").textContent =
            event.target.value || ui.project;
        }
      });
    document
      .getElementById("product-editor-list")
      ?.addEventListener("change", async (event) => {
        if (!event.target.matches("[data-image-upload]")) return;
        const editor = event.target.closest(".product-editor");
        const file = event.target.files?.[0];
        if (!editor || !file) return;
        try {
          const imageData = await compressImage(file);
          const id = editor.dataset.productId;
          draftImages.set(id, imageData);
          editor.querySelector(".image-preview").innerHTML =
            `<img src="${escapeHtml(imageData)}" alt="">`;
          const upload = editor.querySelector(".upload-button");
          if (upload) upload.childNodes[0].textContent = ui.replaceImage;
        } catch (error) {
          console.error(error);
          window.alert("Не удалось обработать изображение. Используйте JPG или PNG.");
        }
      });
    document
      .getElementById("product-editor-list")
      ?.addEventListener("click", (event) => {
        const button = event.target.closest("[data-delete-project]");
        if (!button) return;
        const editor = button.closest(".product-editor");
        if (editor) deleteProduct(editor.dataset.productId);
      });

    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && editorOpen) closeEditor();
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && editorOpen) {
        event.preventDefault();
        saveEditor();
      }
    });
  }

  function detectPreferredLanguage(supportedCodes) {
    const ua = navigator.userAgent || "";
    if (
      /(bot|crawl|spider|slurp|lighthouse|facebookexternalhit|whatsapp|telegrambot|twitterbot|discordbot|preview|perplexity|chatgpt|claude|oai-searchbot|applebot|bingpreview|google-inspectiontool|yandex|duckduck|bytespider|xai-crawler)/i.test(
        ua,
      )
    ) {
      return null;
    }
    const candidates = Array.isArray(navigator.languages) && navigator.languages.length
      ? navigator.languages
      : [navigator.language || ""];
    for (const raw of candidates) {
      const code = String(raw || "")
        .trim()
        .toLowerCase()
        .split(/[-_]/)[0];
      if (!code) continue;
      const mapped = code === "in" ? "id" : code === "ua" ? "uk" : code;
      if (supportedCodes.has(mapped)) {
        return mapped;
      }
    }
    return null;
  }

  function initLanguageChooser() {
    const select = document.getElementById("language-select");
    if (!select) return;

    const optionByCode = new Map();
    Array.from(select.options).forEach((opt) => {
      if (opt.dataset.code) optionByCode.set(opt.dataset.code, opt);
    });
    const supportedCodes = new Set(optionByCode.keys());

    select.addEventListener("change", () => {
      const option = select.options[select.selectedIndex];
      const nextCode = option?.dataset.code || baseConfig.lang;
      try {
        localStorage.setItem(LANGUAGE_KEY, nextCode);
      } catch {
        // Ignore storage restrictions in private contexts.
      }
      window.location.href = select.value + window.location.hash;
    });

    document.querySelectorAll("[data-lang-link]").forEach((link) => {
      link.addEventListener("click", () => {
        const nextCode = link.dataset.langLink;
        if (!nextCode) return;
        try {
          localStorage.setItem(LANGUAGE_KEY, nextCode);
        } catch {
          // Ignore storage restrictions.
        }
      });
    });

    let stored = null;
    try {
      stored = localStorage.getItem(LANGUAGE_KEY);
    } catch {
      stored = null;
    }

    if (stored && supportedCodes.has(stored)) {
      if (
        baseConfig.lang === "en" &&
        stored !== "en" &&
        window.location.pathname === "/"
      ) {
        const targetOpt = optionByCode.get(stored);
        if (targetOpt && serverMode) {
          window.location.replace(targetOpt.value + window.location.hash);
          return;
        }
      }
      return;
    }

    if (baseConfig.lang !== "en") {
      try {
        localStorage.setItem(LANGUAGE_KEY, baseConfig.lang);
      } catch {
        // Ignore storage restrictions.
      }
      return;
    }

    const detected = detectPreferredLanguage(supportedCodes);
    if (detected && detected !== "en" && serverMode) {
      const targetOpt = optionByCode.get(detected);
      if (targetOpt) {
        try {
          localStorage.setItem(LANGUAGE_KEY, detected);
        } catch {
          // Ignore storage restrictions.
        }
        window.location.replace(targetOpt.value + window.location.hash);
      }
    }
  }

  function initLeadForm() {
    const form = document.getElementById("lead-form");
    if (!form) return;

    const messageInput = document.getElementById("lead-message");
    const contactInput = document.getElementById("lead-contact");
    const nameInput = document.getElementById("lead-name");
    const honeypotInput = document.getElementById("lead-company-website");
    const messageErr = document.getElementById("lead-message-error");
    const contactErr = document.getElementById("lead-contact-error");
    const alertBox = document.getElementById("lead-form-error");
    const submitBtn = document.getElementById("lead-submit");
    const submitLabel = submitBtn?.querySelector(".submit-label");
    const successBox = document.getElementById("lead-success");
    const resetBtn = document.getElementById("lead-reset");

    const getSelectedChannel = () => {
      const checked = form.querySelector('input[name="channel"]:checked');
      return checked ? checked.value : "telegram";
    };

    const setFieldError = (input, errNode, msg) => {
      if (!input || !errNode) return;
      if (msg) {
        input.setAttribute("aria-invalid", "true");
        errNode.textContent = msg;
        errNode.hidden = false;
      } else {
        input.removeAttribute("aria-invalid");
        errNode.textContent = "";
        errNode.hidden = true;
      }
    };

    const setAlert = (msg) => {
      if (!alertBox) return;
      if (msg) {
        alertBox.textContent = msg;
        alertBox.hidden = false;
      } else {
        alertBox.textContent = "";
        alertBox.hidden = true;
      }
    };

    const updateChannelHints = () => {
      if (!contactInput) return;
      const channel = getSelectedChannel();
      const placeholders = profile.text?.web_form_contact_placeholders || {};
      if (placeholders[channel]) {
        contactInput.placeholder = placeholders[channel];
      }
      if (channel === "email") {
        contactInput.inputMode = "email";
        contactInput.autocomplete = "email";
      } else if (channel === "whatsapp") {
        contactInput.inputMode = "tel";
        contactInput.autocomplete = "tel";
      } else {
        contactInput.inputMode = "text";
        contactInput.autocomplete = "tel";
      }
      setFieldError(contactInput, contactErr, "");
    };

    form.querySelectorAll('input[name="channel"]').forEach((radio) => {
      radio.addEventListener("change", updateChannelHints);
    });

    messageInput?.addEventListener("input", () => {
      if ((messageInput.value || "").trim().length >= 10) {
        setFieldError(messageInput, messageErr, "");
      }
    });
    contactInput?.addEventListener("input", () => {
      if ((contactInput.value || "").trim()) {
        setFieldError(contactInput, contactErr, "");
      }
    });

    document.querySelectorAll("[data-service-topic]").forEach((trigger) => {
      trigger.addEventListener("click", () => {
        const topic = trigger.dataset.serviceTopic || "";
        setTimeout(() => {
          if (!messageInput) return;
          if (!messageInput.value.trim() && topic) {
            messageInput.value = `${topic}: `;
          }
          messageInput.focus();
          const len = messageInput.value.length;
          messageInput.setSelectionRange(len, len);
        }, 120);
      });
    });

    const validateForm = () => {
      const t = profile.text || {};
      const message = (messageInput?.value || "").trim();
      const contact = (contactInput?.value || "").trim();
      const channel = getSelectedChannel();
      let valid = true;

      if (message.length < 10) {
        setFieldError(
          messageInput,
          messageErr,
          t.web_form_err_task ||
            "Please describe your task (at least 10 characters).",
        );
        valid = false;
      } else {
        setFieldError(messageInput, messageErr, "");
      }

      if (!contact) {
        setFieldError(
          contactInput,
          contactErr,
          t.web_form_err_contact || "Please enter your contact details.",
        );
        valid = false;
      } else if (channel === "email") {
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(contact)) {
          setFieldError(
            contactInput,
            contactErr,
            t.web_form_err_email || "Please enter a valid email address.",
          );
          valid = false;
        } else {
          setFieldError(contactInput, contactErr, "");
        }
      } else if (channel === "whatsapp") {
        const digits = contact.replace(/\D/g, "");
        if (
          !/^[+\d\s().-]{7,40}$/.test(contact) ||
          digits.length < 7 ||
          digits.length > 16
        ) {
          setFieldError(
            contactInput,
            contactErr,
            t.web_form_err_phone || "Please enter a valid phone number.",
          );
          valid = false;
        } else {
          setFieldError(contactInput, contactErr, "");
        }
      } else {
        const digits = contact.replace(/\D/g, "");
        const okTg =
          /^@?[A-Za-z0-9_]{3,64}$/.test(contact) ||
          /^(?:https?:\/\/)?(?:t\.me|telegram\.me)\/[A-Za-z0-9_+]{3,64}\/?$/i.test(
            contact,
          ) ||
          (/^[+\d\s().-]{7,40}$/.test(contact) &&
            digits.length >= 7 &&
            digits.length <= 16);
        if (!okTg) {
          setFieldError(
            contactInput,
            contactErr,
            t.web_form_err_telegram ||
              "Please enter a Telegram @username, t.me link or phone number.",
          );
          valid = false;
        } else {
          setFieldError(contactInput, contactErr, "");
        }
      }

      return valid;
    };

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      setAlert("");
      if (!validateForm()) {
        const firstInvalid = form.querySelector('[aria-invalid="true"]');
        firstInvalid?.focus();
        return;
      }

      const t = profile.text || {};
      const defaultSubmitText =
        t.web_form_submit || submitLabel?.textContent || "Discuss a project";
      if (submitBtn) submitBtn.disabled = true;
      if (submitLabel) {
        submitLabel.textContent = t.web_form_sending || "Sending…";
      }

      try {
        if (!serverMode) {
          throw new Error("Offline preview");
        }
        const response = await fetch("/api/lead", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: (messageInput?.value || "").trim(),
            channel: getSelectedChannel(),
            contact: (contactInput?.value || "").trim(),
            name: (nameInput?.value || "").trim(),
            company_website: honeypotInput?.value || "",
            lang: profile.lang || baseConfig.lang || "en",
            page_url: window.location.pathname,
            elapsed_ms: Math.max(0, Math.round(Date.now() - formLoadedAt)),
          }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok) {
          const code = data.code || "";
          if (response.status === 429 || code === "rate_limited") {
            setAlert(
              t.web_form_err_rate ||
                "Too many requests. Please wait a few minutes.",
            );
          } else if (code === "task_too_short") {
            setFieldError(
              messageInput,
              messageErr,
              t.web_form_err_task || data.error,
            );
            messageInput?.focus();
          } else if (code === "invalid_email") {
            setFieldError(
              contactInput,
              contactErr,
              t.web_form_err_email || data.error,
            );
            contactInput?.focus();
          } else if (code === "invalid_phone") {
            setFieldError(
              contactInput,
              contactErr,
              t.web_form_err_phone || data.error,
            );
            contactInput?.focus();
          } else if (code === "invalid_telegram") {
            setFieldError(
              contactInput,
              contactErr,
              t.web_form_err_telegram || data.error,
            );
            contactInput?.focus();
          } else {
            setAlert(
              t.web_form_err_generic ||
                data.error ||
                "Unable to submit right now.",
            );
          }
          return;
        }

        form.hidden = true;
        if (successBox) {
          successBox.hidden = false;
          resetBtn?.focus();
        }
      } catch {
        setAlert(
          t.web_form_err_generic ||
            "Unable to submit right now. Please contact us via Telegram, WhatsApp or Email alongside this form.",
        );
      } finally {
        if (submitBtn) submitBtn.disabled = false;
        if (submitLabel) submitLabel.textContent = defaultSubmitText;
      }
    });

    resetBtn?.addEventListener("click", () => {
      form.reset();
      formLoadedAt = Date.now();
      updateChannelHints();
      setFieldError(messageInput, messageErr, "");
      setFieldError(contactInput, contactErr, "");
      setAlert("");
      if (successBox) successBox.hidden = true;
      form.hidden = false;
      messageInput?.focus();
    });
  }

  function initQuickContactWidget() {
    const widget = document.getElementById("quick-contact-widget");
    const trigger = document.getElementById("quick-contact-trigger");
    const panel = document.getElementById("quick-contact-panel");
    const closeBtn = document.getElementById("quick-contact-close");
    const fullBriefLink = document.getElementById("quick-contact-full-brief");
    const form = document.getElementById("quick-lead-form");
    const contactInput = document.getElementById("quick-lead-contact");
    const messageInput = document.getElementById("quick-lead-message");
    const honeypotInput = document.getElementById("quick-lead-company-website");
    const errorBox = document.getElementById("quick-lead-error");
    const submitBtn = document.getElementById("quick-lead-submit");
    const submitLabel = submitBtn?.querySelector(".qc-submit-label");
    const successBox = document.getElementById("quick-lead-success");
    const resetBtn = document.getElementById("quick-lead-reset");

    if (!widget || !trigger || !panel) return;

    let isOpen = false;

    const setQuickError = (msg) => {
      if (!errorBox) return;
      if (msg) {
        errorBox.textContent = msg;
        errorBox.hidden = false;
      } else {
        errorBox.textContent = "";
        errorBox.hidden = true;
      }
    };

    const getSelectedChannel = () => {
      const checked = form?.querySelector('input[name="quick_channel"]:checked');
      return checked ? checked.value : "telegram";
    };

    const updateChannelHints = () => {
      if (!contactInput) return;
      const channel = getSelectedChannel();
      const placeholders = profile.text?.web_form_contact_placeholders || {};
      if (placeholders[channel]) {
        contactInput.placeholder = placeholders[channel];
      } else if (profile.text?.web_widget_quick_contact) {
        contactInput.placeholder = profile.text.web_widget_quick_contact;
      }
      if (channel === "email") {
        contactInput.inputMode = "email";
        contactInput.autocomplete = "email";
      } else if (channel === "whatsapp") {
        contactInput.inputMode = "tel";
        contactInput.autocomplete = "tel";
      } else {
        contactInput.inputMode = "text";
        contactInput.autocomplete = "tel";
      }
      contactInput.removeAttribute("aria-invalid");
      setQuickError("");
    };

    const openPanel = () => {
      if (isOpen) return;
      isOpen = true;
      panel.hidden = false;
      widget.classList.add("is-open");
      trigger.setAttribute("aria-expanded", "true");
      updateChannelHints();
      requestAnimationFrame(() => {
        if (form && !form.hidden && contactInput) {
          contactInput.focus({ preventScroll: true });
        } else {
          closeBtn?.focus({ preventScroll: true });
        }
      });
    };

    const closePanel = ({ returnFocus = false } = {}) => {
      if (!isOpen) return;
      isOpen = false;
      panel.hidden = true;
      widget.classList.remove("is-open");
      trigger.setAttribute("aria-expanded", "false");
      if (returnFocus) {
        trigger.focus({ preventScroll: true });
      }
    };

    trigger.addEventListener("click", () => {
      if (isOpen) closePanel({ returnFocus: true });
      else openPanel();
    });

    closeBtn?.addEventListener("click", () => {
      closePanel({ returnFocus: true });
    });

    document.addEventListener("click", (event) => {
      if (!isOpen) return;
      if (!widget.contains(event.target)) {
        closePanel({ returnFocus: false });
      }
    });

    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && isOpen && !editorOpen) {
        event.preventDefault();
        closePanel({ returnFocus: true });
      }
    });

    fullBriefLink?.addEventListener("click", (event) => {
      event.preventDefault();
      closePanel({ returnFocus: false });
      const contactSection = document.getElementById("contact");
      const mainMessage = document.getElementById("lead-message");
      contactSection?.scrollIntoView({ behavior: "smooth", block: "start" });
      setTimeout(() => {
        mainMessage?.focus();
      }, 260);
    });

    if (!form) return;

    form.querySelectorAll('input[name="quick_channel"]').forEach((radio) => {
      radio.addEventListener("change", updateChannelHints);
    });

    contactInput?.addEventListener("input", () => {
      if ((contactInput.value || "").trim()) {
        contactInput.removeAttribute("aria-invalid");
        setQuickError("");
      }
    });

    messageInput?.addEventListener("input", () => {
      if ((messageInput.value || "").trim().length >= 10) {
        messageInput.removeAttribute("aria-invalid");
        setQuickError("");
      }
    });

    const validateQuickForm = () => {
      const t = profile.text || {};
      const channel = getSelectedChannel();
      const contact = (contactInput?.value || "").trim();
      const message = (messageInput?.value || "").trim();

      contactInput?.removeAttribute("aria-invalid");
      messageInput?.removeAttribute("aria-invalid");

      if (!contact) {
        contactInput?.setAttribute("aria-invalid", "true");
        setQuickError(
          t.web_form_err_contact || "Please enter your contact details.",
        );
        contactInput?.focus();
        return false;
      }

      if (channel === "email") {
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(contact)) {
          contactInput?.setAttribute("aria-invalid", "true");
          setQuickError(
            t.web_form_err_email || "Please enter a valid email address.",
          );
          contactInput?.focus();
          return false;
        }
      } else if (channel === "whatsapp") {
        const digits = contact.replace(/\D/g, "");
        if (
          !/^[+\d\s().-]{7,40}$/.test(contact) ||
          digits.length < 7 ||
          digits.length > 16
        ) {
          contactInput?.setAttribute("aria-invalid", "true");
          setQuickError(
            t.web_form_err_phone || "Please enter a valid phone number.",
          );
          contactInput?.focus();
          return false;
        }
      } else {
        const digits = contact.replace(/\D/g, "");
        const okTg =
          /^@?[A-Za-z0-9_]{3,64}$/.test(contact) ||
          /^(?:https?:\/\/)?(?:t\.me|telegram\.me)\/[A-Za-z0-9_+]{3,64}\/?$/i.test(
            contact,
          ) ||
          (/^[+\d\s().-]{7,40}$/.test(contact) &&
            digits.length >= 7 &&
            digits.length <= 16);
        if (!okTg) {
          contactInput?.setAttribute("aria-invalid", "true");
          setQuickError(
            t.web_form_err_telegram ||
              "Please enter a Telegram @username, t.me link or phone number.",
          );
          contactInput?.focus();
          return false;
        }
      }

      if (message.length < 10) {
        messageInput?.setAttribute("aria-invalid", "true");
        setQuickError(
          t.web_form_err_task ||
            "Please describe your task (at least 10 characters).",
        );
        messageInput?.focus();
        return false;
      }

      setQuickError("");
      return true;
    };

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!validateQuickForm()) return;

      const t = profile.text || {};
      const defaultSubmitText =
        t.web_widget_quick_send || submitLabel?.textContent || "Send quick note";
      if (submitBtn) submitBtn.disabled = true;
      if (submitLabel) {
        submitLabel.textContent = t.web_form_sending || "Sending…";
      }

      try {
        if (!serverMode) {
          throw new Error("Offline preview");
        }
        const response = await fetch("/api/lead", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: (messageInput?.value || "").trim(),
            channel: getSelectedChannel(),
            contact: (contactInput?.value || "").trim(),
            name: "",
            company_website: honeypotInput?.value || "",
            lang: profile.lang || baseConfig.lang || "en",
            page_url: window.location.pathname,
            elapsed_ms: Math.max(0, Math.round(Date.now() - formLoadedAt)),
          }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok) {
          const code = data.code || "";
          if (response.status === 429 || code === "rate_limited") {
            setQuickError(
              t.web_form_err_rate ||
                "Too many requests. Please wait a few minutes.",
            );
          } else if (code === "task_too_short") {
            messageInput?.setAttribute("aria-invalid", "true");
            setQuickError(t.web_form_err_task || data.error);
            messageInput?.focus();
          } else if (code === "invalid_email") {
            contactInput?.setAttribute("aria-invalid", "true");
            setQuickError(t.web_form_err_email || data.error);
            contactInput?.focus();
          } else if (code === "invalid_phone") {
            contactInput?.setAttribute("aria-invalid", "true");
            setQuickError(t.web_form_err_phone || data.error);
            contactInput?.focus();
          } else if (code === "invalid_telegram") {
            contactInput?.setAttribute("aria-invalid", "true");
            setQuickError(t.web_form_err_telegram || data.error);
            contactInput?.focus();
          } else {
            setQuickError(
              t.web_form_err_generic ||
                data.error ||
                "Unable to submit right now.",
            );
          }
          return;
        }

        form.hidden = true;
        if (successBox) {
          successBox.hidden = false;
          resetBtn?.focus();
        }
      } catch {
        setQuickError(
          t.web_form_err_generic ||
            "Unable to submit right now. Please contact us via Telegram, WhatsApp or Email.",
        );
      } finally {
        if (submitBtn) submitBtn.disabled = false;
        if (submitLabel) submitLabel.textContent = defaultSubmitText;
      }
    });

    resetBtn?.addEventListener("click", () => {
      form.reset();
      formLoadedAt = Date.now();
      updateChannelHints();
      setQuickError("");
      if (successBox) successBox.hidden = true;
      form.hidden = false;
      contactInput?.focus();
    });
  }

  async function init() {
    initLanguageChooser();
    buildEditor();
    bindEvents();
    const published = await readPublishedProfile();
    profile = mergeProfile(baseConfig, store, published);
    renderProfile(profile);
    initLeadForm();
    initQuickContactWidget();
    window.profileEditor = {
      open: openEditor,
      save: saveEditor,
      downloadWord,
      getProfile: () => clone(profile),
    };
  }

  init();
})();
