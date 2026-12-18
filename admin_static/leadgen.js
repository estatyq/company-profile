(() => {
  "use strict";

  const hub = document.getElementById("leadgen-hub");
  if (!hub) return;

  const API_BASE = "/api/admin/leadgen";

  function readCsrf() {
    const meta = document.querySelector('meta[name="csrf-token"]')?.content?.trim();
    if (meta) return meta;
    if (window.xcombineAdmin?.csrf) return window.xcombineAdmin.csrf;
    try {
      const boot = JSON.parse(
        document.getElementById("admin-bootstrap")?.textContent || "{}",
      );
      return boot.csrf || "";
    } catch {
      return "";
    }
  }

  function escapeHtml(value = "") {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function safeHref(raw) {
    const str = String(raw || "").trim();
    if (!str) return "";
    try {
      const parsed = new URL(str, window.location.origin);
      if (["http:", "https:", "mailto:", "tel:"].includes(parsed.protocol)) {
        return parsed.href;
      }
    } catch {
      return "";
    }
    return "";
  }

  function showToast(message, isError = false) {
    if (typeof window.xcombineAdmin?.showToast === "function") {
      window.xcombineAdmin.showToast(message, isError);
      return;
    }
    const toast = document.getElementById("admin-toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.toggle("error", Boolean(isError));
    toast.classList.add("visible");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => toast.classList.remove("visible"), 3400);
  }

  async function apiFetch(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = { ...(options.headers || {}) };
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      headers["X-CSRF-Token"] = readCsrf();
    }
    let body = options.body;
    if (body && !(body instanceof FormData) && typeof body === "object") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    const response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body,
      cache: "no-store",
      credentials: "same-origin",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const err = new Error(data.error || `Ошибка запроса (${response.status})`);
      err.status = response.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) return String(iso);
    return parsed.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function displayDomain(url) {
    const clean = String(url || "").trim();
    if (!clean) return "";
    try {
      const u = new URL(clean.includes("://") ? clean : `https://${clean}`);
      return u.hostname.replace(/^www\./, "");
    } catch {
      return clean.slice(0, 36);
    }
  }

  const SOURCE_LABELS = {
    google_maps: "Google Maps",
    overpass: "OSM / Maps",
    rieltor_ua: "Rieltor.ua",
    asnu_net: "ASNU.net",
    ua_region_kved: "UA-Region",
    ua_region: "UA-Region",
    hotfrog: "Hotfrog",
    crm_mailing: "crm-mailing",
    xcombine_leads: "xcombine-leads",
    ai_caller: "AI Caller",
    import: "Импорт",
    manual: "Вручную",
  };

  const TRACK_LABELS = {
    real_estate_crm: "CRM для АН",
    smb_site_auto: "Сайт + авто",
    ai_bot_missed_calls: "AI-бот звонки",
    gbp_rescue: "Спасение GBP",
    ALL: "Все треки",
  };

  const STATUS_OPTIONS = [
    ["new", "Новый"],
    ["audited", "Проверен"],
    ["queued", "В очереди"],
    ["contacted", "Контакт был"],
    ["replied", "Ответил"],
    ["qualified", "Квалифицирован"],
    ["won", "Сделка"],
    ["archived", "Архив"],
    ["dnc", "DNC"],
  ];

  const SIGNAL_LABELS = {
    no_site: ["Нет сайта", "hot"],
    broken_site: ["Битый сайт / SSL", "hot"],
    social_only: ["Только соцсети", "warn"],
    no_https: ["Нет HTTPS", "warn"],
    no_capture: ["Нет формы захвата", "warn"],
    slow_site: ["Медленный сайт", "warn"],
    review_complaints: ["Жалобы в отзывах", "hot"],
    missed_calls: ["Не берут трубку", "hot"],
    slow_response: ["Долго отвечают", "hot"],
    booking_friction: ["Нет онлайн-записи", "warn"],
    low_rating: ["Низкий рейтинг", "warn"],
    high_demand_no_site: ["Спрос без сайта", "hot"],
    few_reviews: ["Мало отзывов", "warn"],
    real_estate_vertical: ["Недвижимость", "warn"],
  };

  const SITE_STATUS_META = {
    no_site: ["Нет сайта", "lg-site-bad"],
    broken: ["Битый сайт", "lg-site-bad"],
    social_only: ["Соцсети", "lg-site-warn"],
    no_https: ["Без HTTPS", "lg-site-warn"],
    no_capture: ["Нет формы", "lg-site-warn"],
    slow: ["Медленный", "lg-site-warn"],
    ok: ["Сайт ОК", "lg-site-ok"],
    has_site: ["Есть сайт", "lg-mx-unk"],
    unknown: ["Не проверен", "lg-mx-unk"],
  };

  const JOB_STATUS_LABELS = {
    queued: "В очереди",
    running: "Выполняется",
    done: "Завершена",
    completed: "Завершена",
    failed: "Ошибка",
    cancelled: "Отменена",
  };

  const CHANNEL_LABELS = {
    whatsapp: "WhatsApp",
    telegram: "Telegram",
    email: "Email",
    call: "Звонок",
  };

  const state = {
    activeTab: "prospects",
    filters: {
      q: "",
      source: "",
      market: "",
      status: "",
      offer_track: "",
      site_status: "",
      min_pain: 0,
      sort: "pain_desc",
      limit: 25,
      offset: 0,
    },
    summary: null,
    prospects: [],
    totalProspects: 0,
    templates: [],
    tplFilterChannel: "",
    jobs: [],
    activeJobLogId: null,
    dnc: [],
    settings: null,
    pollTimer: null,
    hadActiveJobs: false,
    // Dialog state
    currentProspect: null,
    currentLogs: [],
    composerChannel: "whatsapp",
    lastPreview: null,
  };

  // ---------- Modern Web Guidance: <dialog> light-dismiss fallback ----------
  function initDialogBehavior() {
    const dialogs = document.querySelectorAll("dialog.lg-dialog");
    dialogs.forEach((dialog) => {
      dialog.addEventListener("close", () => {
        dialog.returnValue = "";
      });
    });

    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const isOutside = (event, dialog) => {
        const rect = dialog.getBoundingClientRect();
        return (
          event.clientX < rect.left ||
          event.clientX > rect.right ||
          event.clientY < rect.top ||
          event.clientY > rect.bottom
        );
      };
      document.querySelectorAll('dialog.lg-dialog[closedby="any"]').forEach((dialog) => {
        let pressedOutside = false;
        dialog.addEventListener("pointerdown", (e) => {
          pressedOutside = isOutside(e, dialog);
        });
        dialog.addEventListener("pointerup", (e) => {
          if (pressedOutside && isOutside(e, dialog)) {
            dialog.close();
          }
          pressedOutside = false;
        });
      });
    }
  }

  // ---------- Accessible Tablist (selection by activation + arrow keys) ----------
  function switchTab(tabName) {
    const tabs = Array.from(hub.querySelectorAll('[role="tab"][data-lg-tab]'));
    const panels = Array.from(hub.querySelectorAll('[role="tabpanel"]'));
    state.activeTab = tabName;

    tabs.forEach((tab) => {
      const selected = tab.dataset.lgTab === tabName;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected && typeof tab.scrollIntoView === "function") {
        tab.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    });

    panels.forEach((panel) => {
      panel.hidden = panel.id !== `lg-panel-${tabName}`;
    });

    if (tabName === "prospects") {
      loadProspects();
    } else if (tabName === "outreach") {
      loadTemplates();
      loadSettings();
    } else if (tabName === "jobs") {
      loadJobs();
    } else if (tabName === "settings") {
      loadDnc();
      loadSettings();
    }
  }

  function bindTabs() {
    const tablist = hub.querySelector(".lg-tablist");
    if (!tablist) return;
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"][data-lg-tab]'));

    tablist.addEventListener("click", (event) => {
      const tab = event.target.closest('[role="tab"][data-lg-tab]');
      if (!tab) return;
      switchTab(tab.dataset.lgTab);
    });

    tablist.addEventListener("keydown", (event) => {
      const current = document.activeElement?.closest('[role="tab"][data-lg-tab]');
      if (!current) return;
      const idx = tabs.indexOf(current);
      if (idx === -1) return;
      let nextIdx = idx;
      if (event.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
      else if (event.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") nextIdx = 0;
      else if (event.key === "End") nextIdx = tabs.length - 1;
      else return;
      event.preventDefault();
      tabs[nextIdx].focus();
    });
  }

  // ---------- Summary & KPIs ----------
  async function loadSummary() {
    try {
      const data = await apiFetch("/summary");
      state.summary = data;
      renderSummary(data);
    } catch {
      /* fail silently on initial boot to keep console clean */
    }
  }

  function renderSummary(data) {
    const counts = data?.counts || {};
    const total = Number(counts.total || 0);
    const highPain = Number(counts.high_pain || 0);
    const noSite = Number(counts.no_site_or_broken || 0);
    const validEmail = Number(counts.valid_email || 0);
    const today = Number(counts.contacted_today || 0);
    const replied = Number(counts.replied || 0);
    const qualified = Number(counts.qualified || 0);
    const dnc = Number(counts.dnc || 0);

    const setText = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(val);
    };

    setText("lg-kpi-total", total);
    setText("lg-kpi-high-pain", highPain);
    setText("lg-kpi-no-site", noSite);
    setText("lg-kpi-valid-email", validEmail);
    setText("lg-kpi-today", today);
    setText("lg-kpi-replied-sub", `Ответов: ${replied} · Квал.: ${qualified}`);
    setText("lg-kpi-dnc", dnc);
    setText("lg-tab-badge-prospects", total);

    const navBadge = document.getElementById("leadgen-nav-badge");
    if (navBadge) {
      navBadge.textContent = String(total);
      navBadge.hidden = total <= 0;
    }

    const activeJobs = Array.isArray(data?.active_jobs) ? data.active_jobs : [];
    const activeCount = activeJobs.length;
    const jobsPill = document.getElementById("lg-active-jobs-pill");
    const jobsText = document.getElementById("lg-active-jobs-text");
    if (jobsPill && jobsText) {
      jobsPill.hidden = activeCount <= 0;
      jobsText.textContent = `Активных задач: ${activeCount}`;
    }
    const jobsTabBadge = document.getElementById("lg-tab-badge-jobs");
    if (jobsTabBadge) {
      jobsTabBadge.textContent = String(activeCount);
      jobsTabBadge.hidden = activeCount <= 0;
    }

    updateDailyCapPill();
    syncPolling(activeCount > 0);
  }

  function updateDailyCapPill() {
    const pill = document.getElementById("lg-daily-cap-pill");
    if (!pill) return;
    const today = Number(state.summary?.counts?.contacted_today || 0);
    const cap = Number(state.settings?.daily_email_limit || 30);
    pill.textContent = `Лимит: ${today} / ${cap}`;
  }

  function syncPolling(hasActive) {
    const indicator = document.getElementById("lg-jobs-poll-indicator");
    if (hasActive) {
      state.hadActiveJobs = true;
      if (indicator) indicator.textContent = "Автообновление: активно (3с)";
      if (!state.pollTimer) {
        state.pollTimer = window.setInterval(async () => {
          await loadSummary();
          if (state.activeTab === "jobs") {
            await loadJobs();
            if (state.activeJobLogId) {
              await loadJobLog(state.activeJobLogId, true);
            }
          }
        }, 3000);
      }
    } else {
      if (indicator) indicator.textContent = "Автообновление: пауза";
      if (state.pollTimer) {
        window.clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
      if (state.hadActiveJobs) {
        state.hadActiveJobs = false;
        if (state.activeTab === "prospects") {
          loadProspects();
        } else if (state.activeTab === "jobs") {
          loadJobs();
        }
      }
    }
  }

  // ---------- Tab 1: Prospects List ----------
  function buildProspectQueryParams(extra = {}) {
    const params = new URLSearchParams();
    const f = { ...state.filters, ...extra };
    if (f.q) params.set("q", f.q);
    if (f.source) params.set("source", f.source);
    if (f.market) params.set("market", f.market);
    if (f.status) params.set("status", f.status);
    if (f.offer_track) params.set("offer_track", f.offer_track);
    if (f.site_status) params.set("site_status", f.site_status);
    if (Number(f.min_pain) > 0) params.set("min_pain", String(f.min_pain));
    if (f.sort) params.set("sort", f.sort);
    if (f.limit != null) params.set("limit", String(f.limit));
    if (f.offset != null) params.set("offset", String(f.offset));
    return params;
  }

  function hasActiveFilters() {
    const f = state.filters;
    return Boolean(
      f.q || f.source || f.market || f.status || f.offer_track || f.site_status || Number(f.min_pain) > 0,
    );
  }

  async function loadProspects() {
    const errBox = document.getElementById("lg-prospects-error");
    const resetBtn = document.getElementById("lg-reset-filters");
    if (resetBtn) resetBtn.hidden = !hasActiveFilters();
    if (errBox) errBox.hidden = true;

    try {
      const qs = buildProspectQueryParams().toString();
      const data = await apiFetch(`/prospects?${qs}`);
      state.prospects = Array.isArray(data.items) ? data.items : [];
      state.totalProspects = Number(data.total ?? state.prospects.length);
      renderProspectsTable();
    } catch (error) {
      if (errBox) {
        errBox.textContent = error.message || "Не удалось загрузить базу контактов.";
        errBox.hidden = false;
      }
      const tbody = document.getElementById("lg-prospects-tbody");
      if (tbody) {
        tbody.innerHTML =
          '<tr><td colspan="6" class="lg-table-empty">Не удалось загрузить список контактов.</td></tr>';
      }
    }
  }

  function scoreClass(score) {
    const num = Number(score || 0);
    if (num >= 60) return "lg-score-high";
    if (num >= 35) return "lg-score-mid";
    return "lg-score-low";
  }

  function renderSignalPills(signals, maxCount = 3) {
    const list = Array.isArray(signals) ? signals : [];
    if (!list.length) return "";
    return list
      .slice(0, maxCount)
      .map((code) => {
        const meta = SIGNAL_LABELS[code] || [code, "warn"];
        const cls = meta[1] === "hot" ? "lg-signal-pill" : "lg-signal-pill lg-signal-pill-warn";
        return `<span class="${cls}">${escapeHtml(meta[0])}</span>`;
      })
      .join("");
  }

  function renderProspectsTable() {
    const tbody = document.getElementById("lg-prospects-tbody");
    const summaryEl = document.getElementById("lg-results-summary");
    const pageInfo = document.getElementById("lg-page-info");
    const prevBtn = document.getElementById("lg-page-prev");
    const nextBtn = document.getElementById("lg-page-next");
    if (!tbody) return;

    const total = state.totalProspects;
    const limit = state.filters.limit;
    const offset = state.filters.offset;
    const page = Math.floor(offset / limit) + 1;
    const pages = Math.max(1, Math.ceil(total / limit));

    if (summaryEl) {
      if (!total) {
        summaryEl.textContent = hasActiveFilters()
          ? "По выбранным фильтрам контактов не найдено"
          : "База пуста — запустите парсер или импортируйте контакты";
      } else {
        const from = offset + 1;
        const to = Math.min(offset + state.prospects.length, total);
        summaryEl.textContent = `Показано ${from}–${to} из ${total}`;
      }
    }
    if (pageInfo) pageInfo.textContent = `Стр. ${page} из ${pages}`;
    if (prevBtn) prevBtn.disabled = offset <= 0;
    if (nextBtn) nextBtn.disabled = offset + limit >= total;

    if (!state.prospects.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="lg-table-empty">${
        hasActiveFilters()
          ? "Нет контактов по текущим фильтрам. Попробуйте ослабить условия."
          : "В базе пока нет лидов. Откройте вкладку «Парсеры и импорт» или добавьте контакт вручную."
      }</td></tr>`;
      return;
    }

    tbody.innerHTML = state.prospects
      .map((p) => {
        const pid = Number(p.id);
        const company = p.company_name || p.company || "Без названия";
        const phoneDisplay = p.phone_formatted || p.phone || "";
        const sourceLabel = SOURCE_LABELS[p.source] || p.source || "—";
        const trackLabel = TRACK_LABELS[p.offer_track] || p.offer_track || "—";
        const siteMeta = SITE_STATUS_META[p.site_status] || ["Не проверен", "lg-mx-unk"];
        const webHref = safeHref(
          p.website && !/^https?:\/\//i.test(p.website) ? `https://${p.website}` : p.website,
        );
        const mxStatus = String(p.email_mx_status || "unknown").toLowerCase();
        const mxBadge =
          mxStatus === "valid"
            ? '<span class="lg-chip lg-mx-ok" title="MX-запись подтверждена">MX ✓</span>'
            : mxStatus === "invalid"
              ? '<span class="lg-chip lg-mx-bad" title="MX не найден">MX ✗</span>'
              : "";

        const statusOpts = STATUS_OPTIONS.map(
          ([val, label]) =>
            `<option value="${val}"${p.status === val ? " selected" : ""}>${label}</option>`,
        ).join("");

        const ratingChip =
          p.rating != null && Number(p.rating) > 0
            ? `<span class="lg-chip lg-chip-rating">★ ${Number(p.rating).toFixed(1)}${
                Number(p.reviews_count || 0) > 0 ? ` (${Number(p.reviews_count)})` : ""
              }</span>`
            : "";

        return `
          <tr data-lg-pid="${pid}">
            <th scope="row">
              <button type="button" class="lg-company-btn" data-lg-action="detail">${escapeHtml(company)}</button>
              <div class="lg-company-sub">
                ${p.contact_name ? `${escapeHtml(p.contact_name)} · ` : ""}${escapeHtml(
                  [p.city, p.niche].filter(Boolean).join(" · ") || "Город/ниша не указаны",
                )}
              </div>
              ${ratingChip ? `<div class="lg-meta-row">${ratingChip}</div>` : ""}
            </th>
            <td>
              <div class="lg-meta-row">
                <span class="lg-chip">${escapeHtml(sourceLabel)}</span>
                <span class="lg-chip lg-chip-mono lg-chip-market">${escapeHtml(p.market || "UA")}</span>
              </div>
              <div class="lg-meta-row">
                <span class="lg-chip lg-chip-track">${escapeHtml(trackLabel)}</span>
              </div>
            </td>
            <td>
              <div class="lg-pain-cell">
                <div class="lg-score-row">
                  <span class="lg-score-badge ${scoreClass(p.pain_score)}">${Number(p.pain_score || 0)}</span>
                  <span class="lg-chip ${siteMeta[1]}">${escapeHtml(siteMeta[0])}</span>
                </div>
                <div class="lg-signal-pills">${renderSignalPills(p.pain_signals, 3)}</div>
                ${
                  p.detected_problem
                    ? `<div class="lg-problem-snippet" title="${escapeHtml(p.detected_problem)}">${escapeHtml(p.detected_problem)}</div>`
                    : ""
                }
              </div>
            </td>
            <td>
              <div class="lg-contacts-cell">
                ${
                  phoneDisplay
                    ? `<div class="lg-contact-line">
                        <span class="lg-contact-mono">${escapeHtml(phoneDisplay)}</span>
                        ${p.operator ? `<span class="lg-chip">${escapeHtml(p.operator)}</span>` : ""}
                      </div>`
                    : ""
                }
                ${
                  p.email
                    ? `<div class="lg-contact-line">
                        <span class="lg-contact-mono">${escapeHtml(p.email)}</span>
                        ${mxBadge}
                      </div>`
                    : ""
                }
                ${
                  p.telegram
                    ? `<div class="lg-contact-line"><span class="lg-chip">TG ${escapeHtml(p.telegram)}</span></div>`
                    : ""
                }
                ${
                  webHref
                    ? `<div class="lg-contact-line"><a class="lg-contact-link" href="${escapeHtml(webHref)}" target="_blank" rel="noopener noreferrer">${escapeHtml(displayDomain(p.website))} ↗</a></div>`
                    : ""
                }
                ${
                  !phoneDisplay && !p.email && !p.telegram && !webHref
                    ? '<span class="lg-muted-meta">Нет контактов</span>'
                    : ""
                }
              </div>
            </td>
            <td>
              <select class="lg-status-select" data-lg-row-status aria-label="Статус контакта">${statusOpts}</select>
            </td>
            <td>
              <div class="lg-row-actions">
                <button type="button" class="lg-act-btn lg-act-primary" data-lg-action="detail">Детали / Скрипт</button>
                <button type="button" class="lg-act-btn lg-act-wa" data-lg-action="whatsapp" title="Открыть аутрич в WhatsApp">WA</button>
                <button type="button" class="lg-act-btn lg-act-tg" data-lg-action="telegram" title="Открыть аутрич в Telegram">TG</button>
                <button type="button" class="lg-act-btn" data-lg-action="email" title="Открыть Email композер">Email</button>
                <button type="button" class="lg-act-btn" data-lg-action="audit" title="Проверить сайт и пересчитать Pain Score">Аудит</button>
                <button type="button" class="lg-act-btn lg-act-danger" data-lg-action="dnc" title="Добавить в DNC стоп-лист">DNC</button>
              </div>
            </td>
          </tr>`;
      })
      .join("");
  }

  async function updateProspectStatus(pid, nextStatus) {
    try {
      const data = await apiFetch(`/prospects/${pid}`, {
        method: "PATCH",
        body: { status: nextStatus },
      });
      if (data.item) {
        state.prospects = state.prospects.map((row) =>
          Number(row.id) === pid ? data.item : row,
        );
      }
      showToast("Статус контакта обновлён");
      loadSummary();
    } catch (error) {
      showToast(error.message || "Не удалось обновить статус", true);
      renderProspectsTable();
    }
  }

  async function runProspectAudit(pid, triggerBtn = null) {
    if (triggerBtn) {
      triggerBtn.disabled = true;
    }
    try {
      const data = await apiFetch(`/prospects/${pid}/audit`, { method: "POST" });
      if (data.item) {
        state.prospects = state.prospects.map((row) =>
          Number(row.id) === pid ? data.item : row,
        );
        renderProspectsTable();
        if (state.currentProspect && Number(state.currentProspect.id) === pid) {
          state.currentProspect = data.item;
          renderProspectDialog();
        }
      }
      showToast("Аудит сайта выполнен, Pain Score обновлён");
      loadSummary();
    } catch (error) {
      showToast(error.message || "Ошибка аудита сайта", true);
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  async function markProspectDnc(pid) {
    if (!window.confirm("Добавить контакты этого лида в стоп-лист DNC и закрыть аутрич?")) {
      return;
    }
    try {
      const data = await apiFetch(`/prospects/${pid}/dnc`, {
        method: "POST",
        body: { reason: "Добавлен оператором из базы" },
      });
      if (data.item) {
        state.prospects = state.prospects.map((row) =>
          Number(row.id) === pid ? data.item : row,
        );
        renderProspectsTable();
        if (state.currentProspect && Number(state.currentProspect.id) === pid) {
          state.currentProspect = data.item;
          renderProspectDialog();
        }
      }
      showToast("Контакт добавлен в DNC");
      loadSummary();
    } catch (error) {
      showToast(error.message || "Не удалось добавить в DNC", true);
    }
  }

  // ---------- Prospect Detail & Outreach <dialog> ----------
  async function openProspectDialog(pid, preferredChannel = null) {
    const dialog = document.getElementById("lg-prospect-dialog");
    if (!dialog) return;

    if (!state.templates.length) {
      await loadTemplates();
    }
    try {
      const data = await apiFetch(`/prospects/${pid}`);
      state.currentProspect = data.item;
      state.currentLogs = Array.isArray(data.logs) ? data.logs : [];
      if (preferredChannel) {
        state.composerChannel = preferredChannel;
      } else if (data.item?.phone || data.item?.whatsapp) {
        state.composerChannel = "whatsapp";
      } else if (data.item?.telegram) {
        state.composerChannel = "telegram";
      } else if (data.item?.email) {
        state.composerChannel = "email";
      } else {
        state.composerChannel = "call";
      }
      renderProspectDialog();
      if (!dialog.open) {
        dialog.showModal();
      }
      await refreshOutreachPreview();
    } catch (error) {
      showToast(error.message || "Не удалось открыть карточку контакта", true);
    }
  }

  function renderProspectDialog() {
    const p = state.currentProspect;
    if (!p) return;

    const company = p.company_name || p.company || "Без названия";
    document.getElementById("lg-dialog-title").textContent = company;
    document.getElementById("lg-dialog-subtitle").textContent =
      [p.contact_name, p.city, p.niche, p.address].filter(Boolean).join(" · ") ||
      "Дополнительные сведения не указаны";

    const badgesEl = document.getElementById("lg-dialog-badges");
    const siteMeta = SITE_STATUS_META[p.site_status] || ["Не проверен", "lg-mx-unk"];
    badgesEl.innerHTML = `
      <span class="lg-score-badge ${scoreClass(p.pain_score)}">Боль ${Number(p.pain_score || 0)}</span>
      <span class="lg-chip">${escapeHtml(SOURCE_LABELS[p.source] || p.source || "—")}</span>
      <span class="lg-chip lg-chip-mono lg-chip-market">${escapeHtml(p.market || "UA")}</span>
      <span class="lg-chip ${siteMeta[1]}">${escapeHtml(siteMeta[0])}</span>
      ${p.status === "dnc" ? '<span class="lg-chip lg-site-bad">DNC</span>' : ""}
    `;

    const webHref = safeHref(
      p.website && !/^https?:\/\//i.test(p.website) ? `https://${p.website}` : p.website,
    );
    const mapsHref = safeHref(p.maps_url);

    document.getElementById("lg-dialog-facts").innerHTML = `
      <div class="lg-fact-item">
        <span>Телефон</span>
        <strong class="lg-contact-mono">${escapeHtml(p.phone_formatted || p.phone || "—")}${
          p.operator ? ` (${escapeHtml(p.operator)})` : ""
        }</strong>
      </div>
      <div class="lg-fact-item">
        <span>Email</span>
        <strong class="lg-contact-mono">${escapeHtml(p.email || "—")}${
          p.email ? ` · MX: ${escapeHtml(p.email_mx_status || "unknown")}` : ""
        }</strong>
      </div>
      <div class="lg-fact-item">
        <span>Telegram / WhatsApp</span>
        <strong>${escapeHtml([p.telegram, p.whatsapp].filter(Boolean).join(" / ") || "—")}</strong>
      </div>
      <div class="lg-fact-item">
        <span>Сайт / Карты</span>
        <strong>
          ${
            webHref
              ? `<a class="lg-contact-link" href="${escapeHtml(webHref)}" target="_blank" rel="noopener noreferrer">${escapeHtml(displayDomain(p.website))} ↗</a>`
              : "Нет сайта"
          }
          ${
            mapsHref
              ? ` · <a class="lg-contact-link" href="${escapeHtml(mapsHref)}" target="_blank" rel="noopener noreferrer">Карта ↗</a>`
              : ""
          }
        </strong>
      </div>
      <div class="lg-fact-item">
        <span>Рейтинг и отзывы</span>
        <strong>${
          p.rating != null && Number(p.rating) > 0
            ? `★ ${Number(p.rating).toFixed(1)} (${Number(p.reviews_count || 0)} отз.)`
            : "—"
        }</strong>
      </div>
      <div class="lg-fact-item">
        <span>Последний контакт</span>
        <strong>${p.last_contacted_at ? escapeHtml(formatDate(p.last_contacted_at)) : "Ещё не связывались"}</strong>
      </div>
    `;

    document.getElementById("lg-dialog-signals").innerHTML =
      renderSignalPills(p.pain_signals, 10) ||
      '<span class="lg-muted-meta">Явных болевых сигналов не обнаружено</span>';

    document.getElementById("lg-dialog-problem").textContent =
      p.detected_problem || "Запустите аудит сайта, чтобы определить конкретные точки роста.";

    document.getElementById("lg-edit-status").value = p.status || "new";
    document.getElementById("lg-edit-track").value = p.offer_track || "smb_site_auto";
    document.getElementById("lg-edit-pitch").value = p.pitch_script || "";
    document.getElementById("lg-edit-notes").value = p.notes || "";

    renderComposerControls();
    renderDialogTimeline();
  }

  function renderComposerControls() {
    const channel = state.composerChannel;
    document
      .querySelectorAll("#lg-composer-channels [data-lg-channel]")
      .forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.lgChannel === channel);
      });

    const subjectWrap = document.getElementById("lg-composer-subject-wrap");
    if (subjectWrap) subjectWrap.hidden = channel !== "email";

    const primaryBtn = document.getElementById("lg-send-primary-btn");
    const dryRunBtn = document.getElementById("lg-send-dryrun-btn");
    if (primaryBtn && dryRunBtn) {
      if (channel === "whatsapp") {
        primaryBtn.textContent = "Открыть WhatsApp и записать ↗";
        dryRunBtn.hidden = true;
      } else if (channel === "telegram") {
        primaryBtn.textContent = "Открыть Telegram и записать ↗";
        dryRunBtn.hidden = true;
      } else if (channel === "email") {
        primaryBtn.textContent = "Отправить Email";
        dryRunBtn.hidden = false;
      } else {
        primaryBtn.textContent = "Зафиксировать звонок";
        dryRunBtn.hidden = true;
      }
    }

    const select = document.getElementById("lg-composer-template");
    if (!select) return;
    const p = state.currentProspect;
    const matching = state.templates.filter((t) => t.channel === channel);
    const preferred =
      matching.find(
        (t) =>
          (t.market === p?.market || t.market === "ALL") &&
          (t.offer_track === p?.offer_track || t.offer_track === "ALL"),
      ) ||
      matching.find((t) => t.market === p?.market || t.market === "ALL") ||
      matching[0];

    select.innerHTML = [
      '<option value="">Авто-скрипт контакта (pitch_script)</option>',
      ...matching.map(
        (t) =>
          `<option value="${Number(t.id)}"${
            preferred && Number(preferred.id) === Number(t.id) ? " selected" : ""
          }>${escapeHtml(t.name)} [${escapeHtml(t.market)}]</option>`,
      ),
    ].join("");
  }

  async function refreshOutreachPreview(useCustomText = false) {
    const p = state.currentProspect;
    if (!p) return;
    const templateVal = document.getElementById("lg-composer-template")?.value || "";
    const subjectInput = document.getElementById("lg-composer-subject");
    const bodyInput = document.getElementById("lg-composer-body");
    const preflightBox = document.getElementById("lg-preflight-box");

    const payload = { channel: state.composerChannel };
    if (useCustomText) {
      payload.subject = subjectInput?.value || "";
      payload.body = bodyInput?.value || "";
    } else if (templateVal) {
      payload.template_id = Number(templateVal);
    } else {
      payload.body = p.pitch_script || "";
      if (state.composerChannel === "email") {
        payload.subject = `Идея для ${p.company_name || "компании"}`;
      }
    }

    try {
      const data = await apiFetch(`/prospects/${Number(p.id)}/outreach/preview`, {
        method: "POST",
        body: payload,
      });
      state.lastPreview = data;
      if (!useCustomText) {
        if (subjectInput) subjectInput.value = data.subject || "";
        if (bodyInput) bodyInput.value = data.body || "";
      }
      renderPreflight(data.preflight);
    } catch (error) {
      if (preflightBox) {
        preflightBox.className = "lg-preflight-box lg-preflight-err";
        preflightBox.textContent = error.message || "Не удалось подготовить превью.";
        preflightBox.hidden = false;
      }
    }
  }

  function renderPreflight(preflight) {
    const box = document.getElementById("lg-preflight-box");
    if (!box) return;
    if (!preflight) {
      box.hidden = true;
      return;
    }
    const errors = Array.isArray(preflight.errors) ? preflight.errors : [];
    const warnings = Array.isArray(preflight.warnings) ? preflight.warnings : [];
    box.hidden = false;
    if (errors.length) {
      box.className = "lg-preflight-box lg-preflight-err";
      box.innerHTML = `<strong>Блокировка отправки:</strong>${errors
        .map((e) => `<div>• ${escapeHtml(e)}</div>`)
        .join("")}${warnings.map((w) => `<div>⚠ ${escapeHtml(w)}</div>`).join("")}`;
    } else if (warnings.length) {
      box.className = "lg-preflight-box lg-preflight-warn";
      box.innerHTML = `<strong>Preflight предупреждения:</strong>${warnings
        .map((w) => `<div>⚠ ${escapeHtml(w)}</div>`)
        .join("")}`;
    } else {
      box.className = "lg-preflight-box lg-preflight-ok";
      box.textContent = "Preflight пройден: DNC чист, антиспам-проверка пройдена.";
    }
  }

  async function sendOutreach(dryRun = false) {
    const p = state.currentProspect;
    if (!p) return;
    const channel = state.composerChannel;
    const templateVal = document.getElementById("lg-composer-template")?.value || "";
    const subject = document.getElementById("lg-composer-subject")?.value || "";
    const body = document.getElementById("lg-composer-body")?.value || "";

    if (!body.trim()) {
      showToast("Введите текст сообщения", true);
      return;
    }

    const btn = dryRun
      ? document.getElementById("lg-send-dryrun-btn")
      : document.getElementById("lg-send-primary-btn");
    if (btn) btn.disabled = true;

    try {
      const payload = {
        channel,
        subject,
        body,
        dry_run: Boolean(dryRun),
      };
      if (templateVal) payload.template_id = Number(templateVal);

      const data = await apiFetch(`/prospects/${Number(p.id)}/outreach/send`, {
        method: "POST",
        body: payload,
      });

      if (data.item) {
        state.currentProspect = data.item;
        state.prospects = state.prospects.map((row) =>
          Number(row.id) === Number(data.item.id) ? data.item : row,
        );
        renderProspectsTable();
      }
      if (data.log) {
        state.currentLogs = [data.log, ...state.currentLogs];
      }
      renderProspectDialog();
      loadSummary();

      if (channel === "whatsapp" && data.wa_url) {
        const href = safeHref(data.wa_url);
        if (href) window.open(href, "_blank", "noopener,noreferrer");
        showToast("WhatsApp открыт, касание записано в историю");
      } else if (channel === "telegram" && data.tg_url) {
        const href = safeHref(data.tg_url);
        if (href) window.open(href, "_blank", "noopener,noreferrer");
        showToast("Telegram открыт, касание записано в историю");
      } else if (channel === "email") {
        showToast(dryRun ? "Dry-Run выполнен (письмо не отправлялось)" : "Письмо отправлено");
      } else {
        showToast("Звонок зафиксирован в истории");
      }
    } catch (error) {
      showToast(error.message || "Ошибка отправки аутрича", true);
      if (error.payload?.preflight) {
        renderPreflight(error.payload.preflight);
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderDialogTimeline() {
    const host = document.getElementById("lg-dialog-timeline");
    if (!host) return;
    if (!state.currentLogs.length) {
      host.innerHTML = '<div class="lg-muted-meta">Касаний пока не было.</div>';
      return;
    }
    host.innerHTML = state.currentLogs
      .map(
        (log) => `
          <div class="lg-timeline-item">
            <div class="lg-timeline-item-head">
              <div>
                <span class="lg-chip">${escapeHtml(CHANNEL_LABELS[log.channel] || log.channel)}</span>
                <span class="lg-chip lg-chip-mono">${escapeHtml(log.status)}</span>
                ${log.recipient ? `<span class="lg-muted-meta">${escapeHtml(log.recipient)}</span>` : ""}
              </div>
              <span class="lg-muted-meta">${escapeHtml(formatDate(log.created_at))}</span>
            </div>
            ${log.subject ? `<strong>${escapeHtml(log.subject)}</strong>` : ""}
            <p class="lg-timeline-body">${escapeHtml(log.body || log.error || "")}</p>
          </div>`,
      )
      .join("");
  }

  // ---------- Tab 2: Scrapers, Import & Batch ----------
  async function launchScraper(form) {
    const source = form.dataset.lgScraper;
    const fd = new FormData(form);
    const params = {};

    for (const [key, val] of fd.entries()) {
      params[key] = typeof val === "string" ? val.trim() : val;
    }
    // Checkboxes (FormData omits unchecked)
    form.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
      params[cb.name] = cb.checked;
    });
    // Numeric conversions
    for (const numKey of ["limit", "pages_per_city", "max_pages"]) {
      if (params[numKey] !== undefined && params[numKey] !== "") {
        params[numKey] = Number(params[numKey]);
      }
    }
    if (source === "realtors_ua" && typeof params.cities === "string") {
      params.cities = params.cities
        .split(/[,;\n]+/)
        .map((c) => c.trim())
        .filter(Boolean);
    }

    const submitBtn = form.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    try {
      const data = await apiFetch("/jobs/scrape", {
        method: "POST",
        body: { source, params },
      });
      const jid = data.job?.id;
      showToast(`Задача #${jid || ""} запущена в фоне`);
      await loadSummary();
      switchTab("jobs");
      if (jid) {
        state.activeJobLogId = Number(jid);
        await loadJobLog(Number(jid));
      }
    } catch (error) {
      showToast(error.message || "Не удалось запустить парсер", true);
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  function formatImportStats(stats) {
    if (!stats || typeof stats !== "object") return "Импорт завершён.";
    const parts = [];
    if (stats.scanned != null) parts.push(`Обработано: ${stats.scanned}`);
    if (stats.created != null) parts.push(`Добавлено: ${stats.created}`);
    if (stats.updated != null) parts.push(`Обновлено: ${stats.updated}`);
    if (stats.duplicates != null) parts.push(`Дубли: ${stats.duplicates}`);
    if (stats.dnc_skipped != null) parts.push(`DNC: ${stats.dnc_skipped}`);
    if (stats.errors != null && Number(stats.errors) > 0) parts.push(`Ошибки: ${stats.errors}`);
    return parts.join(" · ") || "Импорт завершён.";
  }

  async function submitImport(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fileInput = document.getElementById("lg-import-file");
    const textVal = document.getElementById("lg-import-text")?.value?.trim() || "";
    const resultBox = document.getElementById("lg-import-result");
    const file = fileInput?.files?.[0];

    if (!file && !textVal) {
      showToast("Выберите файл или вставьте данные текстом", true);
      return;
    }

    const btn = form.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    if (resultBox) resultBox.hidden = true;

    try {
      let data;
      const market = form.querySelector('[name="market"]')?.value || "UA";
      const niche = form.querySelector('[name="niche"]')?.value?.trim() || "";
      const auditSites = Boolean(form.querySelector('[name="audit_sites"]')?.checked);

      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("market", market);
        fd.append("niche", niche);
        fd.append("audit_sites", auditSites ? "1" : "0");
        data = await apiFetch("/import", { method: "POST", body: fd });
      } else {
        data = await apiFetch("/import", {
          method: "POST",
          body: {
            text: textVal,
            market,
            niche,
            audit_sites: auditSites,
          },
        });
      }
      const msg = formatImportStats(data.stats);
      if (resultBox) {
        resultBox.className = "lg-inline-alert lg-alert-ok";
        resultBox.textContent = msg;
        resultBox.hidden = false;
      }
      if (fileInput) fileInput.value = "";
      showToast("База импортирована");
      loadSummary();
    } catch (error) {
      if (resultBox) {
        resultBox.className = "lg-inline-alert lg-alert-error";
        resultBox.textContent = error.message || "Ошибка импорта.";
        resultBox.hidden = false;
      }
      showToast(error.message || "Ошибка импорта", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function importWorkspacePreset(preset, btn) {
    const resultBox = document.getElementById("lg-ws-result");
    if (btn) btn.disabled = true;
    if (resultBox) resultBox.hidden = true;
    try {
      const data = await apiFetch("/import/workspace", {
        method: "POST",
        body: { preset },
      });
      const msg = `${preset}: ${formatImportStats(data.stats)}`;
      if (resultBox) {
        resultBox.className = "lg-inline-alert lg-alert-ok";
        resultBox.textContent = msg;
        resultBox.hidden = false;
      }
      showToast("Данные workspace импортированы");
      loadSummary();
    } catch (error) {
      if (resultBox) {
        resultBox.className = "lg-inline-alert lg-alert-warn";
        resultBox.textContent =
          error.status === 404
            ? `Файл для пресета «${preset}» не найден в workspace.`
            : error.message || "Не удалось импортировать пресет.";
        resultBox.hidden = false;
      }
      showToast(error.message || "Ошибка импорта из workspace", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function launchBatch(action, extraParams = {}, btn = null) {
    if (btn) btn.disabled = true;
    try {
      const limit = Number(document.getElementById("lg-batch-limit")?.value || 100);
      const market = document.getElementById("lg-batch-market")?.value || "";
      const params = { limit, ...extraParams };
      if (market && !params.market) params.market = market;

      const data = await apiFetch("/jobs/batch", {
        method: "POST",
        body: { action, params },
      });
      const jid = data.job?.id;
      showToast(`Массовая задача #${jid || ""} поставлена в очередь`);
      await loadSummary();
      switchTab("jobs");
      if (jid) {
        state.activeJobLogId = Number(jid);
        await loadJobLog(Number(jid));
      }
    } catch (error) {
      showToast(error.message || "Не удалось запустить задачу", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // ---------- Tab 3: Templates & Email Campaign ----------
  async function loadTemplates() {
    try {
      const data = await apiFetch("/templates");
      state.templates = Array.isArray(data.items)
        ? data.items
        : Array.isArray(data.templates)
          ? data.templates
          : [];
      renderTemplatesList();
      renderCampaignTemplates();
    } catch {
      /* handled softly */
    }
  }

  function renderTemplatesList() {
    const host = document.getElementById("lg-templates-list");
    if (!host) return;
    const filtered = state.tplFilterChannel
      ? state.templates.filter((t) => t.channel === state.tplFilterChannel)
      : state.templates;

    if (!filtered.length) {
      host.innerHTML = '<div class="lg-table-empty">Шаблонов пока нет. Создайте первый ниже.</div>';
      return;
    }

    host.innerHTML = filtered
      .map(
        (t) => `
          <article class="lg-tpl-item" data-lg-tpl-id="${Number(t.id)}">
            <div class="lg-tpl-item-head">
              <div>
                <strong>${escapeHtml(t.name)}</strong>
                <div class="lg-meta-row">
                  <span class="lg-chip">${escapeHtml(CHANNEL_LABELS[t.channel] || t.channel)}</span>
                  <span class="lg-chip lg-chip-mono lg-chip-market">${escapeHtml(t.market)}</span>
                  <span class="lg-chip lg-chip-track">${escapeHtml(TRACK_LABELS[t.offer_track] || t.offer_track || "Все")}</span>
                </div>
              </div>
              <div class="lg-row-actions" style="min-width:0">
                <button type="button" class="lg-act-btn" data-lg-tpl-action="edit">Изменить</button>
                <button type="button" class="lg-act-btn lg-act-danger" data-lg-tpl-action="delete">Удалить</button>
              </div>
            </div>
            ${t.subject ? `<div class="lg-muted-meta">Тема: ${escapeHtml(t.subject)}</div>` : ""}
            <p class="lg-tpl-item-body">${escapeHtml(t.body)}</p>
          </article>`,
      )
      .join("");
  }

  function renderCampaignTemplates() {
    const select = document.getElementById("lg-campaign-template");
    if (!select) return;
    const emailTpls = state.templates.filter((t) => t.channel === "email");
    const prev = select.value;
    select.innerHTML = [
      '<option value="">Выберите Email-шаблон…</option>',
      ...emailTpls.map(
        (t) =>
          `<option value="${Number(t.id)}">${escapeHtml(t.name)} [${escapeHtml(t.market)}]</option>`,
      ),
    ].join("");
    if (prev && emailTpls.some((t) => String(t.id) === prev)) {
      select.value = prev;
    } else if (emailTpls[0]) {
      select.value = String(emailTpls[0].id);
    }
  }

  function resetTemplateForm() {
    const form = document.getElementById("lg-template-form");
    if (!form) return;
    form.reset();
    document.getElementById("lg-tpl-id").value = "";
    document.getElementById("lg-tpl-form-title").textContent = "Новый шаблон";
    toggleTemplateSubjectVisibility();
  }

  function toggleTemplateSubjectVisibility() {
    const ch = document.getElementById("lg-tpl-channel")?.value || "whatsapp";
    const wrap = document.getElementById("lg-tpl-subject-wrap");
    if (wrap) wrap.hidden = ch !== "email" && ch !== "call";
  }

  async function saveTemplate(event) {
    event.preventDefault();
    const tid = document.getElementById("lg-tpl-id").value.trim();
    const payload = {
      name: document.getElementById("lg-tpl-name").value.trim(),
      channel: document.getElementById("lg-tpl-channel").value,
      market: document.getElementById("lg-tpl-market").value,
      offer_track: document.getElementById("lg-tpl-track").value || "ALL",
      subject: document.getElementById("lg-tpl-subject").value.trim(),
      body: document.getElementById("lg-tpl-body").value.trim(),
    };
    const btn = document.getElementById("lg-tpl-save-btn");
    if (btn) btn.disabled = true;
    try {
      if (tid) {
        await apiFetch(`/templates/${Number(tid)}`, { method: "PUT", body: payload });
        showToast("Шаблон обновлён");
      } else {
        await apiFetch("/templates", { method: "POST", body: payload });
        showToast("Шаблон создан");
      }
      resetTemplateForm();
      await loadTemplates();
    } catch (error) {
      showToast(error.message || "Ошибка сохранения шаблона", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function deleteTemplate(tid) {
    if (!window.confirm("Удалить этот шаблон?")) return;
    try {
      await apiFetch(`/templates/${Number(tid)}`, { method: "DELETE" });
      showToast("Шаблон удалён");
      await loadTemplates();
    } catch (error) {
      showToast(error.message || "Не удалось удалить шаблон", true);
    }
  }

  // ---------- Tab 4: Jobs & Logs ----------
  async function loadJobs() {
    try {
      const data = await apiFetch("/jobs");
      state.jobs = Array.isArray(data.items)
        ? data.items
        : Array.isArray(data.jobs)
          ? data.jobs
          : [];
      renderJobsTable();
    } catch {
      /* keep table stable */
    }
  }

  function renderJobsTable() {
    const tbody = document.getElementById("lg-jobs-tbody");
    if (!tbody) return;
    if (!state.jobs.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="lg-table-empty">Фоновых задач пока нет.</td></tr>';
      return;
    }

    tbody.innerHTML = state.jobs
      .map((job) => {
        const jid = Number(job.id);
        const st = String(job.status || "queued").toLowerCase();
        const active = st === "queued" || st === "running";
        const paramsSummary = Object.entries(job.params || {})
          .filter(([, v]) => v !== "" && v !== null && v !== undefined)
          .slice(0, 4)
          .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : v}`)
          .join(" · ");

        return `
          <tr data-lg-jid="${jid}">
            <th scope="row">
              <strong class="lg-contact-mono">#${jid}</strong>
              <div class="lg-company-sub">${escapeHtml(formatDate(job.created_at))}</div>
            </th>
            <td>
              <strong>${escapeHtml(SOURCE_LABELS[job.source] || job.source || job.job_type)}</strong>
              <div class="lg-company-sub">${escapeHtml(job.progress_message || paramsSummary || "—")}</div>
              ${job.error ? `<div class="lg-company-sub" style="color:#991b1b">${escapeHtml(job.error)}</div>` : ""}
            </td>
            <td>
              <span class="lg-job-status lg-job-${escapeHtml(st)}">${escapeHtml(JOB_STATUS_LABELS[st] || st)}</span>
            </td>
            <td>
              <div class="lg-job-metrics">
                <span class="lg-chip">Скан: ${Number(job.scanned || 0)}</span>
                <span class="lg-chip lg-mx-ok">Новых: ${Number(job.created || 0)}</span>
                <span class="lg-chip">Дубли: ${Number(job.duplicates || 0)}</span>
                ${Number(job.dnc_skipped || 0) > 0 ? `<span class="lg-chip lg-site-warn">DNC: ${Number(job.dnc_skipped)}</span>` : ""}
                ${Number(job.errors || 0) > 0 ? `<span class="lg-chip lg-site-bad">Ош.: ${Number(job.errors)}</span>` : ""}
              </div>
            </td>
            <td>
              <div class="lg-row-actions" style="min-width:0">
                <button type="button" class="lg-act-btn" data-lg-job-action="logs">Логи</button>
                ${
                  active
                    ? '<button type="button" class="lg-act-btn lg-act-danger" data-lg-job-action="cancel">Отменить</button>'
                    : ""
                }
              </div>
            </td>
          </tr>`;
      })
      .join("");
  }

  async function loadJobLog(jid, silent = false) {
    const panel = document.getElementById("lg-job-log-panel");
    const title = document.getElementById("lg-job-log-title");
    const body = document.getElementById("lg-job-log-body");
    if (!panel || !title || !body) return;

    try {
      const data = await apiFetch(`/jobs/${Number(jid)}`);
      const job = data.job || data;
      state.activeJobLogId = Number(jid);
      title.textContent = `Лог задачи #${jid} (${job.source || job.job_type} — ${JOB_STATUS_LABELS[job.status] || job.status})`;
      const lines = Array.isArray(job.logs) ? job.logs : [];
      const extra = job.error ? `\n[ERROR] ${job.error}` : "";
      body.textContent = (lines.length ? lines.join("\n") : "Лог пока пуст…") + extra;
      panel.hidden = false;
    } catch (error) {
      if (!silent) showToast(error.message || "Не удалось загрузить лог задачи", true);
    }
  }

  async function cancelJob(jid) {
    try {
      await apiFetch(`/jobs/${Number(jid)}/cancel`, { method: "POST" });
      showToast(`Запрос отмены задачи #${jid} отправлен`);
      await loadJobs();
      await loadSummary();
    } catch (error) {
      showToast(error.message || "Не удалось отменить задачу", true);
    }
  }

  // ---------- Tab 5: DNC & Settings ----------
  async function loadDnc() {
    try {
      const data = await apiFetch("/dnc");
      state.dnc = Array.isArray(data.items) ? data.items : Array.isArray(data.dnc) ? data.dnc : [];
      renderDncList();
    } catch {
      /* quiet */
    }
  }

  function renderDncList() {
    const host = document.getElementById("lg-dnc-list");
    const chip = document.getElementById("lg-dnc-count-chip");
    if (chip) chip.textContent = `${state.dnc.length} записей`;
    if (!host) return;

    if (!state.dnc.length) {
      host.innerHTML = '<div class="lg-table-empty">Стоп-лист пуст.</div>';
      return;
    }

    host.innerHTML = state.dnc
      .map(
        (item) => `
          <div class="lg-dnc-row" data-lg-dnc-id="${Number(item.id)}">
            <div class="lg-dnc-row-info">
              <div>
                <span class="lg-chip lg-chip-mono">${escapeHtml(item.kind)}</span>
                <span class="lg-dnc-val">${escapeHtml(item.value)}</span>
              </div>
              <small class="lg-muted-meta">${escapeHtml(item.reason || "Без причины")} · ${escapeHtml(formatDate(item.created_at))}</small>
            </div>
            <button type="button" class="lg-act-btn lg-act-danger" data-lg-dnc-delete>Удалить</button>
          </div>`,
      )
      .join("");
  }

  async function addDncEntry(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fd = new FormData(form);
    const value = String(fd.get("value") || "").trim();
    const kind = String(fd.get("kind") || "").trim();
    const reason = String(fd.get("reason") || "").trim();
    if (!value) return;

    const btn = form.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      await apiFetch("/dnc", { method: "POST", body: { value, kind, reason } });
      form.reset();
      showToast("Запись добавлена в DNC");
      await loadDnc();
      loadSummary();
    } catch (error) {
      showToast(error.message || "Не удалось добавить в DNC", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function deleteDncEntry(did) {
    try {
      await apiFetch(`/dnc/${Number(did)}`, { method: "DELETE" });
      showToast("Запись удалена из DNC");
      await loadDnc();
      loadSummary();
    } catch (error) {
      showToast(error.message || "Ошибка удаления из DNC", true);
    }
  }

  async function loadSettings() {
    try {
      const data = await apiFetch("/settings");
      const settings = data.settings || data;
      state.settings = settings;
      fillSettingsForm(settings);
      updateDailyCapPill();
    } catch {
      /* quiet */
    }
  }

  function fillSettingsForm(s) {
    const form = document.getElementById("lg-settings-form");
    if (!form || !s) return;
    const fields = [
      "brand_name",
      "brand_url",
      "email_provider",
      "sender_name",
      "sender_email",
      "reply_to_email",
      "daily_email_limit",
      "min_delay_sec",
      "max_delay_sec",
      "smtp_host",
      "smtp_port",
      "smtp_user",
    ];
    fields.forEach((name) => {
      const input = form.querySelector(`[name="${name}"]`);
      if (input && s[name] !== undefined && s[name] !== null) {
        input.value = String(s[name]);
      }
    });

    const setSecretPill = (id, isSet) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = isSet ? "Ключ задан" : "Не задан";
      el.classList.toggle("is-set", Boolean(isSet));
    };
    setSecretPill("lg-status-google-key", s.has_google_places_key);
    setSecretPill("lg-status-resend-key", s.has_resend_key);
    setSecretPill("lg-status-smtp-pass", s.has_smtp_password);
  }

  async function saveSettings(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fd = new FormData(form);
    const payload = {};
    for (const [key, raw] of fd.entries()) {
      const val = String(raw || "").trim();
      if (["google_places_api_key", "resend_api_key", "smtp_password"].includes(key)) {
        if (val) payload[key] = val;
        continue;
      }
      if (["daily_email_limit", "min_delay_sec", "max_delay_sec", "smtp_port"].includes(key)) {
        if (val) payload[key] = Number(val);
        continue;
      }
      payload[key] = val;
    }

    const btn = document.getElementById("lg-save-settings-btn");
    if (btn) btn.disabled = true;
    try {
      const data = await apiFetch("/settings", { method: "PUT", body: payload });
      const settings = data.settings || data;
      state.settings = settings;
      fillSettingsForm(settings);
      // Clear secret password fields after save
      ["google_places_api_key", "resend_api_key", "smtp_password"].forEach((name) => {
        const input = form.querySelector(`[name="${name}"]`);
        if (input) input.value = "";
      });
      updateDailyCapPill();
      showToast("Настройки сохранены");
    } catch (error) {
      showToast(error.message || "Ошибка сохранения настроек", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // ---------- Bind All Events ----------
  function bindEvents() {
    bindTabs();

    // Header actions
    document.getElementById("lg-focus-toggle")?.addEventListener("click", () => {
      const current = window.xcombineAdmin?.getWorkspaceMode?.() || "all";
      window.xcombineAdmin?.setWorkspaceMode?.(current === "leadgen" ? "all" : "leadgen");
    });

    document.getElementById("lg-active-jobs-pill")?.addEventListener("click", () => {
      switchTab("jobs");
    });

    document.getElementById("lg-refresh-all")?.addEventListener("click", async () => {
      await Promise.all([loadSummary(), loadProspects()]);
      showToast("Комбайн обновлён");
    });

    // Open Manual Add Dialog
    const openAddDialog = () => {
      const dialog = document.getElementById("lg-add-dialog");
      document.getElementById("lg-add-prospect-form")?.reset();
      if (dialog && !dialog.open) dialog.showModal();
    };
    document.getElementById("lg-open-add-prospect")?.addEventListener("click", openAddDialog);
    document.getElementById("lg-btn-add-prospect")?.addEventListener("click", openAddDialog);
    document.getElementById("lg-add-cancel-btn")?.addEventListener("click", () => {
      document.getElementById("lg-add-dialog")?.close("cancel");
    });

    // Submit Manual Add Prospect
    document.getElementById("lg-add-prospect-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fd = new FormData(form);
      const payload = {};
      for (const [key, val] of fd.entries()) {
        if (key === "audit_site") continue;
        const trimmed = String(val || "").trim();
        if (trimmed) payload[key] = trimmed;
      }
      const wantAudit = Boolean(form.querySelector('[name="audit_site"]')?.checked);
      payload.source = "manual";

      const btn = form.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      try {
        const data = await apiFetch("/prospects", { method: "POST", body: payload });
        const createdId = data.item?.id;
        if (wantAudit && createdId && payload.website) {
          await apiFetch(`/prospects/${Number(createdId)}/audit`, { method: "POST" }).catch(() => {});
        }
        document.getElementById("lg-add-dialog")?.close("created");
        showToast("Контакт добавлен в базу");
        state.filters.offset = 0;
        await Promise.all([loadSummary(), loadProspects()]);
      } catch (error) {
        showToast(error.message || "Не удалось добавить контакт", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    // KPI quick filter clicks
    hub.querySelectorAll("[data-lg-kpi-filter]").forEach((card) => {
      card.addEventListener("click", () => {
        const kind = card.dataset.lgKpiFilter;
        if (kind === "dnc") {
          switchTab("settings");
          return;
        }
        resetFilters(false);
        if (kind === "high_pain") {
          state.filters.min_pain = 60;
          const slider = document.getElementById("lg-filter-min-pain");
          const out = document.getElementById("lg-filter-min-pain-out");
          if (slider) slider.value = "60";
          if (out) out.textContent = "60";
        } else if (kind === "no_site") {
          state.filters.site_status = "no_site_or_broken";
          const sel = document.getElementById("lg-filter-site-status");
          if (sel) sel.value = "no_site_or_broken";
        } else if (kind === "contacted") {
          state.filters.status = "contacted";
          const sel = document.getElementById("lg-filter-status");
          if (sel) sel.value = "contacted";
        }
        switchTab("prospects");
      });
    });

    // Filters
    let searchTimer = null;
    document.getElementById("lg-filter-q")?.addEventListener("input", (event) => {
      state.filters.q = event.target.value.trim();
      state.filters.offset = 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadProspects, 280);
    });

    const bindSelectFilter = (id, key) => {
      document.getElementById(id)?.addEventListener("change", (event) => {
        state.filters[key] = event.target.value;
        state.filters.offset = 0;
        loadProspects();
      });
    };
    bindSelectFilter("lg-filter-source", "source");
    bindSelectFilter("lg-filter-market", "market");
    bindSelectFilter("lg-filter-status", "status");
    bindSelectFilter("lg-filter-track", "offer_track");
    bindSelectFilter("lg-filter-site-status", "site_status");
    bindSelectFilter("lg-filter-sort", "sort");

    document.getElementById("lg-filter-min-pain")?.addEventListener("input", (event) => {
      const val = Number(event.target.value || 0);
      const out = document.getElementById("lg-filter-min-pain-out");
      if (out) out.textContent = String(val);
    });
    document.getElementById("lg-filter-min-pain")?.addEventListener("change", (event) => {
      state.filters.min_pain = Number(event.target.value || 0);
      state.filters.offset = 0;
      loadProspects();
    });

    document.getElementById("lg-reset-filters")?.addEventListener("click", () => {
      resetFilters(true);
    });

    // Export CSV / TXT
    document.getElementById("lg-btn-export")?.addEventListener("click", () => {
      const format = document.getElementById("lg-export-format")?.value || "standard";
      const params = buildProspectQueryParams({ limit: null, offset: null });
      params.set("format", format);
      const url = `${API_BASE}/export.csv?${params.toString()}`;
      window.location.assign(url);
    });

    // Pagination
    document.getElementById("lg-page-prev")?.addEventListener("click", () => {
      state.filters.offset = Math.max(0, state.filters.offset - state.filters.limit);
      loadProspects();
    });
    document.getElementById("lg-page-next")?.addEventListener("click", () => {
      if (state.filters.offset + state.filters.limit < state.totalProspects) {
        state.filters.offset += state.filters.limit;
        loadProspects();
      }
    });
    document.getElementById("lg-page-limit")?.addEventListener("change", (event) => {
      state.filters.limit = Number(event.target.value || 25);
      state.filters.offset = 0;
      loadProspects();
    });

    // Table delegated events
    const tbody = document.getElementById("lg-prospects-tbody");
    tbody?.addEventListener("change", (event) => {
      if (!event.target.matches("[data-lg-row-status]")) return;
      const row = event.target.closest("tr[data-lg-pid]");
      if (row) updateProspectStatus(Number(row.dataset.lgPid), event.target.value);
    });
    tbody?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-action]");
      if (!btn) return;
      const row = btn.closest("tr[data-lg-pid]");
      if (!row) return;
      const pid = Number(row.dataset.lgPid);
      const action = btn.dataset.lgAction;
      if (action === "detail") openProspectDialog(pid);
      else if (action === "whatsapp" || action === "telegram" || action === "email") {
        openProspectDialog(pid, action);
      } else if (action === "audit") {
        runProspectAudit(pid, btn);
      } else if (action === "dnc") {
        markProspectDnc(pid);
      }
    });

    // Prospect Detail Dialog actions
    document.getElementById("lg-dialog-audit-btn")?.addEventListener("click", (event) => {
      if (state.currentProspect) {
        runProspectAudit(Number(state.currentProspect.id), event.currentTarget);
      }
    });
    document.getElementById("lg-dialog-dnc-btn")?.addEventListener("click", () => {
      if (state.currentProspect) {
        markProspectDnc(Number(state.currentProspect.id));
      }
    });
    document.getElementById("lg-dialog-delete-btn")?.addEventListener("click", async () => {
      const p = state.currentProspect;
      if (!p) return;
      if (!window.confirm(`Удалить контакт «${p.company_name || p.id}» безвозвратно?`)) return;
      try {
        await apiFetch(`/prospects/${Number(p.id)}`, { method: "DELETE" });
        document.getElementById("lg-prospect-dialog")?.close("deleted");
        showToast("Контакт удалён");
        await Promise.all([loadSummary(), loadProspects()]);
      } catch (error) {
        showToast(error.message || "Ошибка удаления контакта", true);
      }
    });

    document.getElementById("lg-dialog-edit-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const p = state.currentProspect;
      if (!p) return;
      const payload = {
        status: document.getElementById("lg-edit-status").value,
        offer_track: document.getElementById("lg-edit-track").value,
        pitch_script: document.getElementById("lg-edit-pitch").value.trim(),
        notes: document.getElementById("lg-edit-notes").value.trim(),
      };
      try {
        const data = await apiFetch(`/prospects/${Number(p.id)}`, {
          method: "PATCH",
          body: payload,
        });
        if (data.item) {
          state.currentProspect = data.item;
          state.prospects = state.prospects.map((row) =>
            Number(row.id) === Number(data.item.id) ? data.item : row,
          );
          renderProspectDialog();
          renderProspectsTable();
        }
        showToast("Карточка контакта сохранена");
        loadSummary();
      } catch (error) {
        showToast(error.message || "Не удалось сохранить карточку", true);
      }
    });

    // Outreach Composer inside Dialog
    document.getElementById("lg-composer-channels")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-channel]");
      if (!btn) return;
      state.composerChannel = btn.dataset.lgChannel;
      renderComposerControls();
      refreshOutreachPreview(false);
    });
    document.getElementById("lg-composer-template")?.addEventListener("change", () => {
      refreshOutreachPreview(false);
    });
    document.getElementById("lg-composer-refresh-preview")?.addEventListener("click", () => {
      refreshOutreachPreview(false);
    });
    let preflightTimer = null;
    const schedulePreflightCheck = () => {
      clearTimeout(preflightTimer);
      preflightTimer = setTimeout(() => refreshOutreachPreview(true), 400);
    };
    document.getElementById("lg-composer-subject")?.addEventListener("input", schedulePreflightCheck);
    document.getElementById("lg-composer-body")?.addEventListener("input", schedulePreflightCheck);
    document.getElementById("lg-send-primary-btn")?.addEventListener("click", () => {
      sendOutreach(false);
    });
    document.getElementById("lg-send-dryrun-btn")?.addEventListener("click", () => {
      sendOutreach(true);
    });
    document.getElementById("lg-copy-msg-btn")?.addEventListener("click", async () => {
      const text = document.getElementById("lg-composer-body")?.value || "";
      if (!text.trim()) return;
      try {
        await navigator.clipboard.writeText(text);
        showToast("Текст скопирован в буфер");
      } catch {
        const ta = document.getElementById("lg-composer-body");
        ta?.select();
        showToast("Выделите и скопируйте текст (Ctrl+C)");
      }
    });

    // Tab 2: Scraper Forms & KVED presets
    hub.querySelectorAll("form[data-lg-scraper]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        launchScraper(form);
      });
    });

    document.getElementById("lg-kved-presets")?.addEventListener("click", (event) => {
      const chip = event.target.closest("[data-kved]");
      if (!chip) return;
      const input = document.getElementById("lg-kved-input");
      if (input) input.value = chip.dataset.kved;
      document
        .querySelectorAll("#lg-kved-presets [data-kved]")
        .forEach((c) => c.classList.toggle("active", c === chip));
    });

    document.getElementById("lg-import-form")?.addEventListener("submit", submitImport);

    hub.querySelectorAll("[data-lg-ws-preset]").forEach((btn) => {
      btn.addEventListener("click", () => importWorkspacePreset(btn.dataset.lgWsPreset, btn));
    });

    hub.querySelectorAll("[data-lg-batch]").forEach((btn) => {
      btn.addEventListener("click", () => launchBatch(btn.dataset.lgBatch, {}, btn));
    });

    // Tab 3: Templates & Email Campaign
    document.getElementById("lg-tpl-channel-filter")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-tpl-ch]");
      if (!btn) return;
      state.tplFilterChannel = btn.dataset.lgTplCh || "";
      document
        .querySelectorAll("#lg-tpl-channel-filter [data-lg-tpl-ch]")
        .forEach((b) => b.classList.toggle("active", b === btn));
      renderTemplatesList();
    });

    document.getElementById("lg-templates-list")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-tpl-action]");
      if (!btn) return;
      const item = btn.closest("[data-lg-tpl-id]");
      if (!item) return;
      const tid = Number(item.dataset.lgTplId);
      const action = btn.dataset.lgTplAction;
      if (action === "delete") {
        deleteTemplate(tid);
      } else if (action === "edit") {
        const tpl = state.templates.find((t) => Number(t.id) === tid);
        if (!tpl) return;
        document.getElementById("lg-tpl-id").value = String(tpl.id);
        document.getElementById("lg-tpl-name").value = tpl.name || "";
        document.getElementById("lg-tpl-channel").value = tpl.channel || "whatsapp";
        document.getElementById("lg-tpl-market").value = tpl.market || "UA";
        document.getElementById("lg-tpl-track").value =
          tpl.offer_track && tpl.offer_track !== "ALL" ? tpl.offer_track : "";
        document.getElementById("lg-tpl-subject").value = tpl.subject || "";
        document.getElementById("lg-tpl-body").value = tpl.body || "";
        document.getElementById("lg-tpl-form-title").textContent = `Редактирование шаблона #${tpl.id}`;
        toggleTemplateSubjectVisibility();
        document.getElementById("lg-tpl-name").focus();
      }
    });

    document.getElementById("lg-tpl-channel")?.addEventListener("change", toggleTemplateSubjectVisibility);
    document.getElementById("lg-template-form")?.addEventListener("submit", saveTemplate);
    document.getElementById("lg-tpl-reset-btn")?.addEventListener("click", resetTemplateForm);

    hub.querySelectorAll("[data-lg-insert]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const ta = document.getElementById("lg-tpl-body");
        if (!ta) return;
        const snippet = chip.dataset.lgInsert || "";
        const start = ta.selectionStart ?? ta.value.length;
        const end = ta.selectionEnd ?? ta.value.length;
        ta.value = ta.value.slice(0, start) + snippet + ta.value.slice(end);
        ta.focus();
        ta.setSelectionRange(start + snippet.length, start + snippet.length);
      });
    });

    document.getElementById("lg-campaign-dry-run")?.addEventListener("change", (event) => {
      const warn = document.getElementById("lg-campaign-live-warning");
      if (warn) warn.hidden = event.target.checked;
    });

    document.getElementById("lg-email-campaign-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fd = new FormData(form);
      const templateId = Number(fd.get("template_id") || 0);
      if (!templateId) {
        showToast("Выберите Email-шаблон для кампании", true);
        return;
      }
      const dryRun = Boolean(document.getElementById("lg-campaign-dry-run")?.checked);
      if (!dryRun) {
        const ok = window.confirm(
          "Запустить РЕАЛЬНУЮ Email-рассылку по выбранным фильтрам? Все контакты пройдут проверку DNC и MX.",
        );
        if (!ok) return;
      }
      const params = {
        template_id: templateId,
        market: String(fd.get("market") || "").trim(),
        offer_track: String(fd.get("offer_track") || "").trim(),
        min_pain: Number(fd.get("min_pain") || 0),
        limit: Number(fd.get("limit") || 15),
        dry_run: dryRun,
      };
      await launchBatch("email_campaign", params, form.querySelector('button[type="submit"]'));
    });

    // Tab 4: Jobs
    document.getElementById("lg-refresh-jobs")?.addEventListener("click", loadJobs);
    document.getElementById("lg-jobs-tbody")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-job-action]");
      if (!btn) return;
      const row = btn.closest("tr[data-lg-jid]");
      if (!row) return;
      const jid = Number(row.dataset.lgJid);
      if (btn.dataset.lgJobAction === "logs") loadJobLog(jid);
      else if (btn.dataset.lgJobAction === "cancel") cancelJob(jid);
    });
    document.getElementById("lg-job-log-close")?.addEventListener("click", () => {
      const panel = document.getElementById("lg-job-log-panel");
      if (panel) panel.hidden = true;
      state.activeJobLogId = null;
    });

    // Tab 5: DNC & Settings
    document.getElementById("lg-dnc-form")?.addEventListener("submit", addDncEntry);
    document.getElementById("lg-dnc-list")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-lg-dnc-delete]");
      if (!btn) return;
      const row = btn.closest("[data-lg-dnc-id]");
      if (row) deleteDncEntry(Number(row.dataset.lgDncId));
    });
    document.getElementById("lg-settings-form")?.addEventListener("submit", saveSettings);
  }

  function resetFilters(reload = true) {
    state.filters = {
      ...state.filters,
      q: "",
      source: "",
      market: "",
      status: "",
      offer_track: "",
      site_status: "",
      min_pain: 0,
      offset: 0,
    };
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.value = val;
    };
    setVal("lg-filter-q", "");
    setVal("lg-filter-source", "");
    setVal("lg-filter-market", "");
    setVal("lg-filter-status", "");
    setVal("lg-filter-track", "");
    setVal("lg-filter-site-status", "");
    setVal("lg-filter-min-pain", "0");
    const out = document.getElementById("lg-filter-min-pain-out");
    if (out) out.textContent = "0";
    if (reload) loadProspects();
  }

  async function init() {
    initDialogBehavior();
    toggleTemplateSubjectVisibility();
    bindEvents();
    await Promise.all([loadSummary(), loadProspects(), loadTemplates()]);
  }

  init();
})();
