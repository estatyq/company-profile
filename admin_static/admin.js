(() => {
  "use strict";

  const bootNode = document.getElementById("admin-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const csrf = boot.csrf;
  let content = boot.content;
  const languageCodes = boot.languages.map((language) => language.code);
  const languageNames = Object.fromEntries(
    boot.languages.map((language) => [language.code, language]),
  );
  const storedLanguage = localStorage.getItem(
    "company-profile-language-selection",
  );
  let activeLanguage = languageCodes.includes(storedLanguage)
    ? storedLanguage
    : "en";
  let dirty = false;
  let uploadedShots = new Map();
  let leads = Array.isArray(boot.leads) ? boot.leads : [];
  let leadsMeta = boot.leadsMeta || {
    total: 0,
    byStatus: { new: 0, in_progress: 0, done: 0, archived: 0 },
    telegramConfigured: false,
  };
  let activeLeadFilter = "all";

  const textGroups = [
    {
      title: "Веб-сайт — SEO и навигация",
      fields: [
        ["brand_submark", "Подпись рядом с логотипом"],
        ["web_meta_title", "SEO-заголовок страницы"],
        ["web_meta_desc", "SEO-описание (meta description)", true],
        ["web_nav_services", "Меню — Услуги"],
        ["web_nav_products", "Меню — Продукты и работы"],
        ["web_nav_process", "Меню — Процесс"],
        ["web_nav_partnership", "Меню — Партнёрство"],
        ["web_nav_cta", "Кнопка в шапке (CTA)"],
      ],
    },
    {
      title: "Веб-сайт — Первый экран",
      fields: [
        ["web_hero_eyebrow", "Надзаголовок первого экрана"],
        ["web_hero_live_label", "Подпись над живыми продуктами"],
        ["web_hero_title", "Главный заголовок (первая часть)"],
        ["web_hero_accent", "Главный заголовок (акцентная часть)"],
        ["web_hero_lead", "Вводный текст первого экрана", true],
        ["web_hero_cta", "Основной CTA"],
        ["web_hero_secondary", "Вторичная ссылка"],
        ["web_hero_note", "Пояснение под кнопками", true],
      ],
    },
    {
      title: "Веб-сайт — Услуги, продукты и процесс",
      fields: [
        ["web_services_eyebrow", "Услуги — надзаголовок"],
        ["web_services_title", "Услуги — заголовок"],
        ["web_services_lead", "Услуги — описание", true],
        ["web_services_cta", "Услуги — текст кнопки карточки"],
        ["web_products_eyebrow", "Продукты — надзаголовок"],
        ["web_products_title", "Продукты — заголовок"],
        ["web_products_lead", "Продукты — описание", true],
        ["web_products_cta_bar_title", "Продукты — текст плашки CTA", true],
        ["web_products_cta_bar_btn", "Продукты — кнопка плашки CTA"],
        ["web_process_eyebrow", "Процесс — надзаголовок"],
        ["web_process_title", "Процесс — заголовок"],
        ["web_process_lead", "Процесс — описание", true],
      ],
    },
    {
      title: "Веб-сайт — Партнёрство, заявка и подвал",
      fields: [
        ["web_partner_eyebrow", "Партнёрство — надзаголовок"],
        ["web_partner_title", "Партнёрство — заголовок"],
        ["web_partner_lead", "Партнёрство — описание", true],
        ["web_partner_cta", "Партнёрство — кнопка"],
        ["web_contact_eyebrow", "Заявка — надзаголовок"],
        ["web_contact_title", "Заявка — заголовок раздела"],
        ["web_contact_lead", "Заявка — описание раздела", true],
        ["web_form_title", "Форма — заголовок карточки"],
        ["web_form_submit", "Форма — текст кнопки отправки"],
        ["web_footer_summary", "Подвал — краткое описание студии", true],
      ],
    },
    {
      title: "PDF-презентация — Главный экран",
      fields: [
        ["cover_chip", "Плашка над заголовком"],
        ["cover_eyebrow", "Подпись в правом верхнем углу"],
        ["cover_products_label", "Подпись к продуктам"],
        ["cover_title_a", "Заголовок — первая строка"],
        ["cover_title_b", "Заголовок — акцентная строка"],
        ["cover_sub", "Подзаголовок", false, true],
        ["cover_lead", "Вводный текст", true],
        ["cover_cta_primary", "Главная кнопка"],
        ["cover_cta_secondary", "Вторая кнопка"],
        ["cover_trust", "Подпись под кнопками"],
      ],
    },
    {
      title: "PDF-презентация — О компании",
      fields: [
        ["p2_eyebrow", "Надзаголовок"],
        ["p2_problems_label", "Подпись к проблемам"],
        ["p2_flow_label", "Подпись к схеме"],
        ["p2_cmp_label", "Подпись к сравнению"],
        ["p2_title_a", "Заголовок — первая строка"],
        ["p2_title_b", "Заголовок — вторая строка"],
        ["p2_lead", "Описание", true],
      ],
    },
    {
      title: "PDF-презентация — Портфолио и услуги",
      fields: [
        ["p3_eyebrow", "Портфолио — надзаголовок"],
        ["p3_title", "Портфолио — заголовок"],
        ["p3_title_continued", "Портфолио — заголовок продолжения"],
        ["p3_lead", "Портфолио — описание", true],
        ["benefit_label", "Подпись к ценности проекта"],
        ["p4_eyebrow", "Услуги — надзаголовок"],
        ["p4_title", "Услуги — заголовок", false, true],
        ["p4_lead", "Услуги — описание", true],
        ["example_label", "Подпись к примерам"],
      ],
    },
    {
      title: "PDF-презентация — Партнёрство и контакты",
      fields: [
        ["p5_eyebrow", "Партнёрство — надзаголовок"],
        ["p5_title_a", "Партнёрство — первая строка"],
        ["p5_title_b", "Партнёрство — вторая строка"],
        ["p5_lead", "Партнёрство — описание", true],
        ["p5_phases_label", "Подпись к этапам"],
        ["p6_eyebrow", "Контакты — надзаголовок"],
        ["p6_title", "Контакты — заголовок"],
        ["models_label", "Подпись к форматам работы"],
        ["cta_a", "Призыв к действию — первая фраза", true],
        ["cta_b", "Призыв к действию — акцент", true],
        ["cta_note", "Пояснение", true],
      ],
    },
  ];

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

  function imageUrl(shot) {
    if (!shot) return "";
    if (/^https?:\/\//i.test(shot) || shot.startsWith("data:")) return shot;
    return `/assets/web/${String(shot).replace(/^assets\/web\//, "")}`;
  }

  function markDirty() {
    dirty = true;
    const indicator = document.getElementById("save-indicator");
    const status = document.getElementById("save-status");
    indicator?.classList.add("dirty");
    if (status) status.textContent = "Есть несохранённые изменения";
  }

  function markClean(message = "Все изменения сохранены") {
    dirty = false;
    const indicator = document.getElementById("save-indicator");
    const status = document.getElementById("save-status");
    indicator?.classList.remove("dirty");
    if (status) status.textContent = message;
  }

  function showToast(message, isError = false) {
    const toast = document.getElementById("admin-toast");
    toast.textContent = message;
    toast.classList.toggle("error", isError);
    toast.classList.add("visible");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => toast.classList.remove("visible"), 3400);
  }

  function fillIdentity() {
    document.getElementById("brand-field").value = content.brand || "";
    for (const kind of ["whatsapp", "telegram", "email", "website"]) {
      document.getElementById(`contact-${kind}`).value =
        content.contacts?.[kind] || "";
    }
    renderBrandLogoAdmin();
  }

  function renderBrandLogoAdmin() {
    const preview = document.getElementById("brand-logo-preview");
    if (!preview) return;
    const source = imageUrl(content.logo);
    preview.innerHTML = source
      ? `<img src="${escapeHtml(source)}" alt="Логотип ${escapeHtml(content.brand || "")}">`
      : "<span>Логотип не загружен</span>";
  }

  function collectIdentity() {
    content.brand = document.getElementById("brand-field").value.trim();
    content.contacts ||= {};
    for (const kind of ["whatsapp", "telegram", "email", "website"]) {
      content.contacts[kind] = document
        .getElementById(`contact-${kind}`)
        .value.trim();
    }
  }

  function renderLanguageTabs() {
    const host = document.querySelector(".language-switch");
    if (host) {
      host.innerHTML = boot.languages
        .map(
          (language) =>
            `<button type="button" data-language="${escapeHtml(language.code)}" aria-selected="false">${escapeHtml(language.native)}</button>`,
        )
        .join("");
      host.querySelectorAll("[data-language]").forEach((button) => {
        const active = button.dataset.language === activeLanguage;
        button.classList.toggle("active", active);
        button.setAttribute("aria-selected", String(active));
        button.addEventListener("click", () =>
          switchLanguage(button.dataset.language),
        );
      });
    }
    const label = document.getElementById("page-copy-language");
    if (label) {
      const native = languageNames[activeLanguage]?.native || activeLanguage;
      label.textContent = `Вы редактируете версию: ${native}.`;
    }
  }

  function renderTextFields() {
    const host = document.getElementById("text-fields");
    const current = content.languages[activeLanguage];
    host.innerHTML = textGroups
      .map(
        (group) => `
          <div class="text-group">
            <h3>${escapeHtml(group.title)}</h3>
            <div class="text-fields">
              ${group.fields
                .map(([key, label, multiline]) => {
                  const value = current.text?.[key] || "";
                  const wide = multiline ? " wide" : "";
                  return `<label class="text-field${wide}">
                    <span>${escapeHtml(label)}</span>
                    ${
                      multiline
                        ? `<textarea data-text-key="${key}" rows="3">${escapeHtml(value)}</textarea>`
                        : `<input data-text-key="${key}" type="text" maxlength="300" value="${escapeHtml(value)}">`
                    }
                  </label>`;
                })
                .join("")}
            </div>
          </div>`,
      )
      .join("");
  }

  function collectTextFields() {
    const current = content.languages[activeLanguage];
    current.text ||= {};
    document.querySelectorAll("[data-text-key]").forEach((field) => {
      current.text[field.dataset.textKey] = field.value;
    });
  }

  function renderProjects() {
    const host = document.getElementById("project-list");
    const projects = content.languages[activeLanguage].products || [];
    if (!projects.length) {
      host.innerHTML =
        '<p class="empty-projects">Пока нет проектов. Добавьте первую работу.</p>';
      return;
    }
    host.innerHTML = projects
      .map((project, index) => {
        const screenshot = imageUrl(project.shot);
        return `
          <details class="admin-project" data-project-id="${escapeHtml(project.id)}">
            <summary>
              <span class="project-number">${String(index + 1).padStart(2, "0")}</span>
              <span class="project-name">${escapeHtml(project.name || "Проект")}</span>
              <span class="project-chevron">⌄</span>
            </summary>
            <div class="project-body">
              <div class="field-grid">
                <label class="admin-field"><span>Название</span><input data-project-field="name" type="text" maxlength="80" value="${escapeHtml(project.name || "")}"></label>
                <label class="admin-field"><span>Статус</span><input data-project-field="status" type="text" maxlength="40" value="${escapeHtml(project.status || "")}"></label>
              </div>
              <label class="admin-field"><span>Ссылка на проект</span><input data-project-field="url" type="url" maxlength="500" value="${escapeHtml(project.url || "")}" placeholder="https://example.com"></label>
              <div class="field-grid">
                <label class="admin-field"><span>Короткая категория</span><input data-project-field="coverSub" type="text" maxlength="100" value="${escapeHtml(project.coverSub || "")}"></label>
                <label class="admin-field"><span>Описание проекта</span><input data-project-field="tag" type="text" maxlength="180" value="${escapeHtml(project.tag || "")}"></label>
              </div>
              <label class="admin-field"><span>Текст кнопки проекта</span><input data-project-field="actionLabel" type="text" maxlength="50" value="${escapeHtml(project.actionLabel || "")}" placeholder="Open product / View demo / Request access"></label>
              <label class="admin-field"><span>Какую задачу решает продукт</span><textarea data-project-field="problem" rows="2" maxlength="500">${escapeHtml(project.problem || "")}</textarea></label>
              <label class="admin-field"><span>Что реализовано — по одному пункту на строку</span><textarea data-project-field="features" rows="4">${escapeHtml((project.features || []).join("\n"))}</textarea></label>
              <label class="admin-field"><span>Подтверждённые возможности и интеграции — через запятую или с новой строки</span><textarea data-project-field="integrations" rows="2">${escapeHtml((project.integrations || []).join(", "))}</textarea></label>
              <label class="admin-field"><span>Практическая ценность для клиента</span><textarea data-project-field="benefit" rows="3" maxlength="500">${escapeHtml(project.benefit || "")}</textarea></label>
              <div class="project-media">
                <div class="project-thumb">${
                  screenshot
                    ? `<img src="${escapeHtml(screenshot)}" alt="">`
                    : "Нет скриншота"
                }</div>
                <div>
                  <b>Скриншот проекта</b>
                  <p>JPG, PNG или WebP до 10 МБ. Сервер уменьшит изображение автоматически.</p>
                  <label class="upload-label">
                    ${screenshot ? "Заменить изображение" : "Загрузить изображение"}
                    <input type="file" accept="image/jpeg,image/png,image/webp" data-upload-image hidden>
                  </label>
                </div>
              </div>
              <div class="project-actions">
                <button class="delete-project" type="button" data-delete-project>Удалить проект</button>
              </div>
            </div>
          </details>`;
      })
      .join("");
  }

  function collectProjects() {
    const projects = [];
    document.querySelectorAll(".admin-project").forEach((node) => {
      const id = node.dataset.projectId;
      const previous = content.languages[activeLanguage].products.find(
        (project) => project.id === id,
      ) || { id, badgeColor: "r" };
      const get = (name) =>
        node.querySelector(`[data-project-field="${name}"]`)?.value || "";
      projects.push({
        ...previous,
        id,
        name: get("name").trim(),
        url: get("url").trim(),
        shot: uploadedShots.get(id) || previous.shot || "",
        coverSub: get("coverSub").trim(),
        status: get("status").trim(),
        tag: get("tag").trim(),
        problem: get("problem").trim(),
        features: get("features")
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
        integrations: get("integrations")
          .split(/[\n,]+/)
          .map((line) => line.trim())
          .filter(Boolean),
        benefit: get("benefit").trim(),
        actionLabel: get("actionLabel").trim(),
      });
    });
    content.languages[activeLanguage].products = projects;
  }

  function syncVisibleState() {
    collectIdentity();
    collectTextFields();
    collectProjects();
  }

  function syncCommonProjectFields(sourceLanguage) {
    const source = content.languages[sourceLanguage]?.products || [];
    const common = new Map(source.map((project) => [project.id, project]));
    for (const lang of languageCodes) {
      for (const project of content.languages[lang].products || []) {
        const sourceProject = common.get(project.id);
        if (!sourceProject) continue;
        for (const key of ["name", "url", "shot", "status", "coverSub", "actionLabel"]) {
          project[key] = sourceProject[key] || "";
        }
      }
    }
  }

  function switchLanguage(language) {
    if (language === activeLanguage) return;
    const previousLanguage = activeLanguage;
    syncVisibleState();
    syncCommonProjectFields(previousLanguage);
    activeLanguage = language;
    localStorage.setItem("company-profile-language-selection", language);
    renderLanguageTabs();
    renderTextFields();
    renderProjects();
  }

  function addProject() {
    syncVisibleState();
    const id = `project-${Date.now().toString(36)}-${Math.random()
      .toString(36)
      .slice(2, 7)}`;
    for (const lang of languageCodes) {
      content.languages[lang].products.push({
        id,
        name:
          lang === "uk"
            ? "Новий проєкт"
            : lang === "de"
              ? "Neues Projekt"
              : lang === "es"
                ? "Nuevo proyecto"
                : lang === "id"
                  ? "Proyek baru"
                  : "New project",
        url: "",
        shot: "",
        coverSub: "",
        status: lang === "id" ? "Aktif" : lang === "uk" ? "Активний" : lang === "es" ? "Activo" : "Live",
        tag: "",
        problem: "",
        features: [],
        integrations: [],
        benefit: "",
        actionLabel: "",
        badgeColor: ["r", "m", "f"][
          content.languages[lang].products.length % 3
        ],
      });
    }
    markDirty();
    renderProjects();
    const project = Array.from(document.querySelectorAll(".admin-project")).at(-1);
    if (project) {
      project.open = true;
      project.scrollIntoView({ behavior: "smooth", block: "center" });
      project.querySelector('[data-project-field="name"]')?.focus();
    }
  }

  function deleteProject(id) {
    if (!window.confirm("Удалить этот проект из обеих языковых версий?")) return;
    syncVisibleState();
    for (const lang of languageCodes) {
      content.languages[lang].products = content.languages[lang].products.filter(
        (project) => project.id !== id,
      );
    }
    uploadedShots.delete(id);
    markDirty();
    renderProjects();
  }

  async function uploadImage(projectNode, file) {
    const id = projectNode.dataset.projectId;
    const form = new FormData();
    form.append("image", file);
    const upload = projectNode.querySelector("[data-upload-image]");
    upload.disabled = true;
    try {
      const response = await fetch("/api/admin/upload", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: form,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось загрузить изображение.");
      uploadedShots.set(id, data.shot);
      const preview = projectNode.querySelector(".project-thumb");
      preview.innerHTML = `<img src="${escapeHtml(imageUrl(data.shot))}" alt="">`;
      markDirty();
      showToast("Скриншот загружен");
    } catch (error) {
      showToast(error.message || "Ошибка загрузки", true);
    } finally {
      upload.disabled = false;
      upload.value = "";
    }
  }

  async function uploadBrandLogo(file) {
    const input = document.getElementById("brand-logo-file");
    const form = new FormData();
    form.append("logo", file);
    input.disabled = true;
    try {
      const response = await fetch("/api/admin/logo", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: form,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось загрузить логотип.");
      content.logo = data.logo;
      renderBrandLogoAdmin();
      markDirty();
      showToast("Логотип загружен");
    } catch (error) {
      showToast(error.message || "Ошибка загрузки логотипа", true);
    } finally {
      input.disabled = false;
      input.value = "";
    }
  }

  async function saveContent() {
    const button = document.getElementById("save-content");
    syncVisibleState();
    syncCommonProjectFields(activeLanguage);
    button.disabled = true;
    button.textContent = "Сохраняем…";
    try {
      const response = await fetch("/api/admin/content", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        body: JSON.stringify(content),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось сохранить изменения.");
      content = data.content;
      uploadedShots = new Map();
      fillIdentity();
      renderTextFields();
      renderProjects();
      markClean();
      showToast("Изменения опубликованы");
    } catch (error) {
      showToast(error.message || "Ошибка сохранения", true);
      markDirty();
    } finally {
      button.disabled = false;
      button.textContent = "Сохранить изменения";
    }
  }

  async function changePassword(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    if (formData.get("new_password") !== formData.get("confirmation")) {
      showToast("Новые пароли не совпадают.", true);
      return;
    }
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const response = await fetch("/api/admin/password", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        body: JSON.stringify({
          current: formData.get("current"),
          new: formData.get("new_password"),
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось изменить пароль.");
      form.reset();
      showToast("Пароль обновлён");
    } catch (error) {
      showToast(error.message || "Ошибка смены пароля", true);
    } finally {
      button.disabled = false;
    }
  }

  function leadReplyHref(channel, contact) {
    const clean = String(contact || "").trim();
    if (!clean) return "";
    if (channel === "email") return `mailto:${clean}`;
    if (channel === "whatsapp") {
      return `https://wa.me/${clean.replace(/\D/g, "")}`;
    }
    if (channel === "telegram") {
      if (/^https?:\/\//i.test(clean)) return clean;
      if (/^(t\.me|telegram\.me)\//i.test(clean)) return `https://${clean}`;
      const digits = clean.replace(/\D/g, "");
      if (/^[+\d\s().-]{7,40}$/.test(clean) && digits.length >= 7) {
        return `https://t.me/+${digits}`;
      }
      return `https://t.me/${clean.replace(/^@/, "")}`;
    }
    return "";
  }

  function formatLeadDate(iso) {
    if (!iso) return "";
    const parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) return iso;
    return parsed.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function renderLeads() {
    const list = document.getElementById("leads-list");
    if (!list) return;

    const byStatus = leadsMeta?.byStatus || {};
    const newCount = Number(byStatus.new || 0);
    const navBadge = document.getElementById("leads-nav-badge");
    if (navBadge) {
      navBadge.textContent = String(newCount);
      navBadge.hidden = newCount <= 0;
    }

    const tgPill = document.getElementById("telegram-status-pill");
    if (tgPill) {
      const configured = Boolean(leadsMeta?.telegramConfigured);
      tgPill.textContent = configured
        ? "Telegram подключён"
        : "Telegram не задан (только SQLite)";
      tgPill.classList.toggle("configured", configured);
    }

    document.querySelectorAll("[data-lead-count]").forEach((node) => {
      const key = node.dataset.leadCount;
      if (key === "total") {
        node.textContent = String(leadsMeta?.total ?? leads.length);
      } else {
        node.textContent = String(byStatus[key] ?? 0);
      }
    });

    document.querySelectorAll("[data-lead-filter]").forEach((btn) => {
      btn.classList.toggle(
        "active",
        btn.dataset.leadFilter === activeLeadFilter,
      );
    });

    const filtered =
      activeLeadFilter === "all"
        ? leads
        : leads.filter((item) => item.status === activeLeadFilter);

    if (!filtered.length) {
      list.innerHTML = `<div class="leads-empty">${
        leads.length
          ? "В выбранном статусе пока нет заявок."
          : "Пока нет входящих заявок с сайта."
      }</div>`;
      return;
    }

    const channelLabels = {
      telegram: "Telegram",
      whatsapp: "WhatsApp",
      email: "Email",
    };
    const statusLabels = [
      ["new", "Новая"],
      ["in_progress", "В работе"],
      ["done", "Завершена"],
      ["archived", "В архиве"],
    ];

    list.innerHTML = filtered
      .map((lead) => {
        const replyUrl = leadReplyHref(lead.channel, lead.contact);
        const contactHtml = replyUrl
          ? `<a class="lead-contact-link" href="${escapeHtml(replyUrl)}" target="_blank" rel="noopener">${escapeHtml(lead.contact)} ↗</a>`
          : `<span>${escapeHtml(lead.contact)}</span>`;
        const statusOptions = statusLabels
          .map(
            ([val, label]) =>
              `<option value="${val}"${lead.status === val ? " selected" : ""}>${label}</option>`,
          )
          .join("");
        return `
          <article class="lead-card status-${escapeHtml(lead.status)}" data-lead-id="${Number(lead.id)}">
            <div class="lead-card-top">
              <div class="lead-meta">
                <strong class="lead-id">#${Number(lead.id)}</strong>
                <span class="lead-date">${escapeHtml(formatLeadDate(lead.createdAt))}</span>
                <span class="lead-chip">${escapeHtml(channelLabels[lead.channel] || lead.channel)}</span>
                <span class="lead-chip lead-chip-lang">${escapeHtml(String(lead.lang || "en").toUpperCase())}</span>
                ${
                  lead.telegramSent
                    ? '<span class="lead-chip lead-chip-tg" title="Отправлено в Telegram">TG ✓</span>'
                    : ""
                }
              </div>
              <div class="lead-controls">
                <select class="lead-status-select" data-lead-status aria-label="Статус заявки">${statusOptions}</select>
                <button class="lead-delete-btn" type="button" data-delete-lead>Удалить</button>
              </div>
            </div>
            <div class="lead-contact-row">
              ${lead.name ? `<span class="lead-name">${escapeHtml(lead.name)}</span> · ` : ""}
              ${contactHtml}
            </div>
            <p class="lead-message">${escapeHtml(lead.message)}</p>
          </article>`;
      })
      .join("");
  }

  async function refreshLeads(silent = false) {
    const btn = document.getElementById("refresh-leads");
    if (btn) btn.disabled = true;
    try {
      const response = await fetch("/api/admin/leads", { cache: "no-store" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось загрузить заявки.");
      leads = Array.isArray(data.leads) ? data.leads : [];
      if (data.meta) leadsMeta = data.meta;
      renderLeads();
      if (!silent) showToast("Список заявок обновлён");
    } catch (error) {
      if (!silent) showToast(error.message || "Ошибка обновления заявок", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function updateLeadStatus(leadId, nextStatus) {
    try {
      const response = await fetch(`/api/admin/leads/${Number(leadId)}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        body: JSON.stringify({ status: nextStatus }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось обновить статус.");
      if (data.lead) {
        leads = leads.map((item) =>
          item.id === data.lead.id ? data.lead : item,
        );
      }
      if (data.meta) leadsMeta = data.meta;
      renderLeads();
      showToast("Статус заявки обновлён");
    } catch (error) {
      showToast(error.message || "Ошибка обновления статуса", true);
      renderLeads();
    }
  }

  async function removeLead(leadId) {
    if (!window.confirm(`Удалить заявку #${leadId}?`)) return;
    try {
      const response = await fetch(`/api/admin/leads/${Number(leadId)}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrf },
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Не удалось удалить заявку.");
      leads = leads.filter((item) => item.id !== Number(leadId));
      if (data.meta) leadsMeta = data.meta;
      renderLeads();
      showToast("Заявка удалена");
    } catch (error) {
      showToast(error.message || "Ошибка удаления заявки", true);
    }
  }

  function bindEvents() {
    document
      .getElementById("refresh-leads")
      ?.addEventListener("click", () => refreshLeads(false));
    document
      .getElementById("leads-filters")
      ?.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-lead-filter]");
        if (!btn) return;
        activeLeadFilter = btn.dataset.leadFilter || "all";
        renderLeads();
      });
    document
      .getElementById("leads-list")
      ?.addEventListener("change", (event) => {
        if (!event.target.matches("[data-lead-status]")) return;
        const card = event.target.closest("[data-lead-id]");
        if (card) updateLeadStatus(card.dataset.leadId, event.target.value);
      });
    document
      .getElementById("leads-list")
      ?.addEventListener("click", (event) => {
        const del = event.target.closest("[data-delete-lead]");
        if (!del) return;
        const card = del.closest("[data-lead-id]");
        if (card) removeLead(card.dataset.leadId);
      });
    document.getElementById("admin-form")?.addEventListener("input", markDirty);
    document.getElementById("admin-form")?.addEventListener("change", markDirty);
    document.getElementById("add-project")?.addEventListener("click", addProject);
    document
      .getElementById("save-content")
      ?.addEventListener("click", saveContent);
    document
      .getElementById("project-list")
      ?.addEventListener("click", (event) => {
        const button = event.target.closest("[data-delete-project]");
        if (!button) return;
        const project = button.closest(".admin-project");
        if (project) deleteProject(project.dataset.projectId);
      });
    document
      .getElementById("project-list")
      ?.addEventListener("change", async (event) => {
        if (!event.target.matches("[data-upload-image]")) return;
        const file = event.target.files?.[0];
        const project = event.target.closest(".admin-project");
        if (file && project) await uploadImage(project, file);
      });
    document
      .getElementById("brand-logo-file")
      ?.addEventListener("change", async (event) => {
        const file = event.target.files?.[0];
        if (file) await uploadBrandLogo(file);
      });
    document
      .getElementById("remove-brand-logo")
      ?.addEventListener("click", () => {
        content.logo = "";
        renderBrandLogoAdmin();
        markDirty();
      });
    document.getElementById("password-form")?.addEventListener("submit", changePassword);
    window.addEventListener("beforeunload", (event) => {
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = "";
    });
    document.querySelectorAll(".admin-sidebar nav a").forEach((link) => {
      link.addEventListener("click", () => {
        const href = link.getAttribute("href") || "";
        if (href === "#leadgen-hub" && document.body.classList.contains("workspace-mode-editor")) {
          setWorkspaceMode("all");
        } else if (href !== "#leadgen-hub" && document.body.classList.contains("workspace-mode-leadgen")) {
          setWorkspaceMode("all");
        }
        document
          .querySelectorAll(".admin-sidebar nav a")
          .forEach((item) => item.classList.remove("active"));
        link.classList.add("active");
      });
    });

    document.querySelectorAll("[data-workspace-mode]").forEach((button) => {
      button.addEventListener("click", () => {
        setWorkspaceMode(button.dataset.workspaceMode || "all");
      });
    });
  }

  function setWorkspaceMode(mode) {
    const allowed = new Set(["all", "editor", "leadgen"]);
    const next = allowed.has(mode) ? mode : "all";
    document.body.classList.remove(
      "workspace-mode-all",
      "workspace-mode-editor",
      "workspace-mode-leadgen",
    );
    document.body.classList.add(`workspace-mode-${next}`);
    document.querySelectorAll("[data-workspace-mode]").forEach((btn) => {
      const active = btn.dataset.workspaceMode === next;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    const focusToggle = document.getElementById("lg-focus-toggle");
    if (focusToggle) {
      focusToggle.textContent =
        next === "leadgen" ? "Показать редактор" : "Фокус: Комбайн";
      focusToggle.setAttribute("aria-pressed", String(next === "leadgen"));
    }
    try {
      sessionStorage.setItem("xcombine-admin-workspace-mode", next);
    } catch {
      /* ignore storage errors */
    }
    if (next === "leadgen") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function initWorkspaceMode() {
    let saved = "all";
    try {
      saved = sessionStorage.getItem("xcombine-admin-workspace-mode") || "all";
    } catch {
      saved = "all";
    }
    setWorkspaceMode(saved);
  }

  function initPasswordPanel() {
    if (!boot.environmentPassword) return;
    const panel = document.getElementById("password-panel");
    panel.innerHTML =
      "<summary>Пароль управляется настройками сервера</summary><p class=\"protected-password-note\">Смена через панель отключена. Пароль задаётся переменной окружения <code>ADMIN_PASSWORD</code>.</p>";
  }

  function init() {
    window.xcombineAdmin = {
      csrf,
      showToast,
      escapeHtml,
      setWorkspaceMode,
      getWorkspaceMode: () =>
        document.body.classList.contains("workspace-mode-leadgen")
          ? "leadgen"
          : document.body.classList.contains("workspace-mode-editor")
            ? "editor"
            : "all",
    };
    renderLeads();
    fillIdentity();
    renderLanguageTabs();
    renderTextFields();
    renderProjects();
    bindEvents();
    initPasswordPanel();
    initWorkspaceMode();
    markClean();
  }

  init();
})();
