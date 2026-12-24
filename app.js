const state = {
  lang: "es",
  activeView: "connection",
  providers: [],
  agents: [],
  virtualRoutes: [],
  workflowGuide: [],
  recentRoutes: {},
  settings: { allow_paid_fallback: false },
  selectedWorkflow: "agentic",
  port: 8768,
  storageBackend: "Almacén local",
  gatewayToken: null,
  tokenRevealed: false,
  providerTierFilter: "all",
  modelSearch: "",
  providerFilter: "all",
  workflowFilter: "all",
  pricingFilter: "all",
  healthFilter: "all",
  checkingAll: false,
  checkingModels: new Set(),
  syncingProviders: new Set(),
  discoverLoaded: false,
  discoverLoading: false,
  discoverData: null,
  discoverFilter: "all",
  newsLoaded: false,
  newsLoading: false,
  newsData: null,
  newsCategory: "all",
  newsCategories: [],
  youtubeLoaded: false,
  youtubeChannels: [],
  novedadesLoaded: false,
  novedadesLoading: false,
  novedadesData: null,
  hardwareLoaded: false,
  hardwareLoading: false,
  hardwareData: null,
  hardwarePreset: "auto",
  hardwareFitFilter: "all",
  activeProviderDetail: null,
};

const FULL_BLEED_IDS = new Set([
  "groq",
  "kilo",
  "kilocode",
  "zcode",
  "nvidia",
  "fortytwo",
  "runcomputer",
  "opencode",
  "openrouter",
  "cloudflare",
  "huggingface",
  "antigravity",
  "cerebras",
  "sambanova",
  "github",
  "cohere",
  "together",
  "ollama",
]);

const DARK_TILE_IDS = new Set([
  "mistral",
  "qwen",
  "openai",
  "codex",
  "anthropic",
  "claude",
  "moonshot",
  "zhipu",
  "chatglm",
]);

const FULL_BLEED_MODEL_KEYS = ["llama", "muse", "ember", "flint", "@cf/", "nemotron", "command"];
const DARK_TILE_MODEL_KEYS = [
  "qwen",
  "mistral",
  "codestral",
  "devstral",
  "ministral",
  "mixtral",
  "gpt",
  "o1",
  "o3",
  "o4",
  "claude",
  "kimi",
  "moonshot",
  "glm",
];

const WORKFLOW_LABELS_I18N = {
  es: {
    agentic: "Agéntico",
    vibecoding: "Vibecoding",
    reasoning: "Razonamiento",
    fast: "Rápido",
    long_context: "Contexto largo",
    multimodal: "Multimodal",
    visual: "Visual",
  },
  en: {
    agentic: "Agentic",
    vibecoding: "Vibecoding",
    reasoning: "Reasoning",
    fast: "Fast",
    long_context: "Long context",
    multimodal: "Multimodal",
    visual: "Visual",
  },
};
let WORKFLOW_LABELS = WORKFLOW_LABELS_I18N.es;

const VIEW_CRUMBS_I18N = {
  es: {
    connection: "Inicio · Conexión y agentes",
    providers: "Proveedores · Claves y rotación",
    workflows: "Flujos de trabajo · Rutas y failover",
    models: "Modelos · Catálogo y salud",
    discover: "Descubrir · Proveedores y modelos",
    news: "Novedades · Lanzamientos y comunidad",
    hardware: "Equipo Local · Hardware y modelos offline",
  },
  en: {
    connection: "Home · Connection & agents",
    providers: "Providers · Keys & rotation",
    workflows: "Workflows · Routes & failover",
    models: "Models · Catalog & health",
    discover: "Discover · Providers & models",
    news: "News · Releases & community",
    hardware: "Local Machine · Hardware & offline models",
  },
};

function t(es, en) {
  return state.lang === "en" ? en : es;
}

const $ = (selector) => document.querySelector(selector);

function el(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function cleanModelName(name) {
  return String(name || "")
    .replace(/^\[(GRATIS|VERIFICAR)\]\s*/i, "")
    .split("|")[0]
    .trim();
}

function contextLabel(tokens) {
  if (!Number.isInteger(tokens) || tokens <= 0) return "—";
  if (tokens >= 1000000) {
    const tenths = Math.floor(tokens / 100000);
    return (tenths / 10).toFixed(tenths % 10 ? 1 : 0) + "M";
  }
  if (tokens >= 1000) return Math.floor(tokens / 1000) + "K";
  return String(tokens);
}

function parseContext(value) {
  const text = String(value || "").trim().toUpperCase();
  if (!text) return null;
  const match = /^([0-9]+(?:\.[0-9]+)?)([KM]?)$/.exec(text);
  if (!match) return null;
  const number = parseFloat(match[1]);
  if (match[2] === "M") return Math.round(number * 1000000);
  if (match[2] === "K") return Math.round(number * 1000);
  return Math.round(number);
}

function toast(message) {
  const node = $("#toast");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.classList.remove("show"), 2600);
}

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      /* fallback below */
    }
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.append(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  area.remove();
  return ok;
}

/* Theme & Sidebar Shell Controls */

function applyTheme(theme) {
  const next = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem("selva_theme", next);
  } catch {
    /* ignore storage disabled */
  }
  const btn = $("#theme-toggle");
  const lbl = $("#theme-toggle-label");
  if (btn && lbl) {
    const toDark = next === "light";
    lbl.textContent = toDark ? t("Modo oscuro", "Dark mode") : t("Modo claro", "Light mode");
    btn.setAttribute("aria-label", toDark ? t("Cambiar a modo oscuro", "Switch to dark mode") : t("Cambiar a modo claro", "Switch to light mode"));
    btn.setAttribute("title", t("Cambiar tema claro u oscuro", "Switch light or dark theme"));
  }
}

const STATIC_EN_TEXT = [
  [".mark-text em", "SELVA Team · Gateway"],
  ['.rail-link[data-view="connection"] .nav-label', "Home"],
  ['.rail-link[data-view="providers"] .nav-label', "Providers"],
  ['.rail-link[data-view="workflows"] .nav-label', "Workflows"],
  ['.rail-link[data-view="models"] .nav-label', "Models"],
  ['.rail-link[data-view="discover"] .nav-label', "Discover"],
  ['.rail-link[data-view="news"] .nav-label', "News"],
  ['.rail-link[data-view="hardware"] .nav-label', "Local Machine"],
  ["#view-connection .page-head h1", "A local gateway for\nthe entire SELVA team.", true],
  ["#view-connection .page-head .lede", "Connect OpenCode, Claude Code, Codex, KiloCode, ZCode, and Antigravity to a single local URL prioritizing free no-card quotas and automatic failover."],
  [".flow-step:nth-of-type(1) strong", "Providers & key pool"],
  [".flow-step:nth-of-type(1) .link-btn", "Configure"],
  [".flow-step:nth-of-type(3) strong", "Smart routes & health"],
  [".flow-step:nth-of-type(3) .link-btn", "View guide"],
  [".flow-step:nth-of-type(5) strong", "Team agents"],
  ["#flow-connect-btn", "Connect all"],
  ["#credentials-title", "Gateway credentials"],
  ["#toggle-curl", "Show curl examples"],
  ['button[data-copy="base-url"]', "Copy URL"],
  ['button[data-copy="anthropic-url"]', "Copy URL"],
  ["#copy-token", "Copy key"],
  ["#copy-curl", "Copy command"],
  [".wire-note", "Use selva/auto-agentic or selva/auto-vibecoding in your agents to automatically switch providers when a free quota hits 429."],
  ["#agents-title", "Development agents"],
  ["#view-connection .block-head .block-sub", "OpenCode is the primary agent for the SELVA team. Sync each tool without overwriting other accounts."],
  ["#connect-agents", "Connect all"],
  ["#view-providers .page-head h1", "Providers & rotation"],
  ["#view-providers .page-head .lede", "Prioritize providers with free models and quotas without upfront balance (OpenCode Zen, OpenRouter, Groq, Gemini, CheaperInference, RunComputer, Cloudflare, Fortytwo, Hugging Face, NVIDIA). You can also add paid providers, local Ollama, or custom endpoints."],
  ["#toggle-add", "Add provider"],
  ['.prov-tier-btn[data-tier-filter="all"]', "All"],
  ['.prov-tier-btn[data-tier-filter="free"]', "Free ($0)"],
  ['.prov-tier-btn[data-tier-filter="paid_verify"]', "Paid / Verify"],
  ["#view-workflows .page-head h1", "Workflows & routes guide"],
  ["#view-workflows .page-head .lede", "Pick the task you are working on today. Selva ranks models per workflow (DeepSeek V4.1 Flash for agentic, Muse Ember for vibecoding, Nemotron for reasoning, Gemini Hydrogen for visual prototyping) and retries the same model on another provider before switching models."],
  ['#view-workflows .page-head button[data-jump="providers"]', "Manage keys"],
  [".policy-copy strong", "Strict free-quota priority ($0 first)"],
  ["#policy-status-text", "Routes selva/auto-* use only free or zero-cost quota models. Paid models remain direct-call only."],
  [".switch-row span", "Allow paid fallback if free models fail"],
  ["#virtual-routes-title", "Virtual failover aliases (selva/auto-*)"],
  ["#view-workflows .block-head .block-sub", "Copy any of these aliases into OpenCode, KiloCode, ZCode, Codex, or Claude Code."],
  ["#view-models .page-head h1", "Models"],
  ["#view-models .page-head .lede", "Each row shows whether the model is free ($0), verify-balance, or paid, along with ideal workflows, context window, and real latency."],
  ["#check-all-models", "Check all"],
  ['#model-provider-filter option[value="all"]', "All providers"],
  ['#model-workflow-filter option[value="all"]', "All workflows"],
  ['#model-workflow-filter option[value="agentic"]', "Agentic"],
  ['#model-workflow-filter option[value="vibecoding"]', "Vibecoding"],
  ['#model-workflow-filter option[value="reasoning"]', "Reasoning"],
  ['#model-workflow-filter option[value="fast"]', "Fast"],
  ['#model-workflow-filter option[value="long_context"]', "Long context"],
  ['#model-workflow-filter option[value="multimodal"]', "Multimodal"],
  ['#model-workflow-filter option[value="visual"]', "Visual"],
  ['#model-pricing-filter option[value="all"]', "All pricing"],
  ['#model-pricing-filter option[value="free"]', "Free only ($0)"],
  ['#model-pricing-filter option[value="verify"]', "Verify balance"],
  ['#model-pricing-filter option[value="paid"]', "Paid"],
  ['.health-filter-btn[data-health-filter="all"]', "All"],
  ['.health-filter-btn[data-health-filter="ok"]', "Healthy"],
  ['.health-filter-btn[data-health-filter="issue"]', "Failing"],
  ['.health-filter-btn[data-health-filter="unknown"]', "Untested"],
  ["#view-models thead th:nth-child(1)", "Model"],
  ["#view-models thead th:nth-child(2)", "Provider"],
  ["#view-models thead th:nth-child(3)", "Context"],
  ["#view-models thead th:nth-child(4)", "Status"],
  ["#view-models thead th:nth-child(5)", "Actions"],
  ["#view-discover .page-head h1", "Provider & model discovery"],
  ["#view-discover .page-head .lede", "Detect new free providers and models live and inspect what each provider offers before adding it to your pool."],
  ["#run-discover", "Refresh radar"],
  ["#radar-title", "Provider radar"],
  ["#radar-status", "Idle. Radar scans OpenRouter :free, OpenCode Zen, Hugging Face, and any saved provider keys."],
  ["#radar-scanned", "Not scanned yet"],
  ["#discover-providers-title", "Discovered free providers"],
  ["#discover-providers-sub", "Click any provider or 'View models' to inspect its free catalog and ideal use cases before adding it to your pool."],
  ["#discover-models-title", "Live free & Open Source models"],
  ['.disc-filter-btn[data-disc-filter="all"]', "All"],
  ['.disc-filter-btn[data-disc-filter="new"]', "Recent"],
  ['.disc-filter-btn[data-disc-filter="agentic"]', "Agentic"],
  ['.disc-filter-btn[data-disc-filter="vibecoding"]', "Vibecoding"],
  ['.disc-filter-btn[data-disc-filter="reasoning"]', "Reasoning"],
  ["#view-news .page-head h1", "News & open source releases"],
  ["#view-news .page-head .lede", "Model launches, CLI agents, actionable free drops, and quota changes that matter for SELVA's daily work."],
  ["#news-title", "AI News & Open Source Releases"],
  ["#refresh-news", "Refresh news"],
  ["#view-news .block:nth-of-type(3) h2", "Monitored sources, forums & communities"],
  ["#view-hardware .page-head h1", "Local Machine & Open Source Models"],
  ["#view-hardware .page-head .lede", "Analyze your laptop's memory and GPU (e.g. 8 GB MacBook Air or 16 GB MacBook) to see which open-source models run offline with Ollama while still prioritizing free cloud APIs."],
  ["#hw-add-ollama", "Add local Ollama"],
  ["#view-hardware .policy-copy strong", "SELVA Priority: Free cloud APIs first"],
  ["#hw-api-advice", "On 8 GB and 16 GB RAM laptops, calling OpenCode Zen, OpenRouter, Groq, Gemini, or Cerebras gives you 70B-671B models without heating up your machine. Use local Ollama only for offline backup or full privacy."],
  ['#view-hardware .policy-bar button[data-jump="providers"]', "View free APIs"],
  ["#hw-spec-title", "Hardware diagnostics"],
  ["#hw-refresh-btn", "Re-scan machine"],
  [".preset-heading", "Simulate team laptop profile"],
  [".hw-custom-label", "Custom RAM (GB)"],
  ['#hw-custom-form button[type="submit"]', "Simulate"],
  ["#hw-models-title", "Compatible open-source models to install"],
  ['.hw-fit-btn[data-hw-fit="all"]', "All"],
  ['.hw-fit-btn[data-hw-fit="optimal"]', "Smooth only"],
  ['.hw-fit-btn[data-hw-fit="usable"]', "Smooth + Tight"],
  ["#pd-cancel", "Close"],
  ["#pd-add-provider", "Add provider"],
  ["#modal-title", "Add provider"],
  ["#modal-cancel", "Cancel"],
  ["#modal-save", "Save provider"],
  ["#detect-models", "Detect models"],
  ["#confirm-cancel", "Cancel"],
];

function applyStaticI18n(lang) {
  for (const [selector, enVal, multiline] of STATIC_EN_TEXT) {
    const node = document.querySelector(selector);
    if (!node) continue;
    if (multiline) {
      if (node.dataset.i18nEsHtml === undefined) {
        node.dataset.i18nEsHtml = node.innerHTML;
      }
      node.innerHTML = lang === "en" ? enVal.replace("\n", "<br>") : node.dataset.i18nEsHtml;
    } else {
      if (node.dataset.i18nEs === undefined) {
        node.dataset.i18nEs = node.textContent;
      }
      node.textContent = lang === "en" ? enVal : node.dataset.i18nEs;
    }
  }
  const search = $("#model-search");
  if (search) {
    if (search.dataset.i18nPhEs === undefined) search.dataset.i18nPhEs = search.placeholder;
    search.placeholder = lang === "en" ? "Search by model, alias, or provider…" : search.dataset.i18nPhEs;
  }
  const revealBtn = $("#reveal-token");
  if (revealBtn) {
    revealBtn.textContent = state.tokenRevealed ? t("Ocultar", "Hide") : t("Mostrar", "Show");
  }
}

function applyLanguage(lang, rerender = true) {
  const next = lang === "en" ? "en" : "es";
  state.lang = next;
  WORKFLOW_LABELS = WORKFLOW_LABELS_I18N[next];
  document.documentElement.lang = next;
  try {
    localStorage.setItem("selva_lang", next);
  } catch {
    /* ignore */
  }
  for (const btn of document.querySelectorAll(".lang-btn")) {
    const active = btn.dataset.lang === next;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  }
  applyStaticI18n(next);
  applyTheme(document.documentElement.dataset.theme || "light");
  const crumb = $("#workspace-crumb");
  if (crumb && VIEW_CRUMBS_I18N[next][state.activeView]) {
    crumb.textContent = VIEW_CRUMBS_I18N[next][state.activeView];
  }
  if (rerender) {
    renderFlowSummary();
    renderConnection();
    renderAgents();
    renderWorkflows();
    renderProviders();
    renderModels();
    if (state.discoverData) {
      renderDiscoverProviders();
      renderDiscoverModels();
    }
    if (state.newsData) {
      renderNews();
    }
    if (state.hardwareData) {
      renderHardware();
    }
    const count = state.providers.reduce((total, p) => total + p.models.length, 0);
    const statusLabel = $("#status .state-label");
    if (statusLabel && !$("#status").classList.contains("error")) {
      statusLabel.textContent = t(`Activo · ${count} modelos`, `Active · ${count} models`);
    }
  }
}

function setupThemeAndRail() {
  let savedLang = "es";
  try {
    savedLang = localStorage.getItem("selva_lang") || "es";
  } catch {
    savedLang = "es";
  }
  applyLanguage(savedLang, false);

  for (const btn of document.querySelectorAll(".lang-btn")) {
    btn.addEventListener("click", () => applyLanguage(btn.dataset.lang || "es", true));
  }

  let savedTheme = "light";
  try {
    savedTheme = localStorage.getItem("selva_theme") || "light";
  } catch {
    savedTheme = "light";
  }
  applyTheme(savedTheme);

  const themeBtn = $("#theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
      applyTheme(current === "light" ? "dark" : "light");
    });
  }

  const clampRail = (w) => Math.max(184, Math.min(380, Math.round(w)));
  let savedWidth = 252;
  let savedCollapsed = false;
  try {
    const rawW = parseInt(localStorage.getItem("selva_rail_w") || "", 10);
    if (Number.isFinite(rawW) && rawW >= 184 && rawW <= 380) savedWidth = rawW;
    savedCollapsed = localStorage.getItem("selva_rail_collapsed") === "1";
  } catch {
    /* ignore */
  }
  document.documentElement.style.setProperty("--rail-w", savedWidth + "px");

  const collapseBtn = $("#rail-collapse-btn");
  const resizer = $("#rail-resizer");

  const setCollapsed = (collapsed) => {
    document.body.classList.toggle("rail-collapsed", collapsed);
    if (collapseBtn) {
      collapseBtn.setAttribute("aria-expanded", String(!collapsed));
      collapseBtn.setAttribute("aria-label", collapsed ? "Expandir barra lateral" : "Contraer barra lateral");
      collapseBtn.title = collapsed ? "Expandir barra lateral" : "Contraer barra lateral";
    }
    try {
      localStorage.setItem("selva_rail_collapsed", collapsed ? "1" : "0");
    } catch {
      /* ignore */
    }
  };

  setCollapsed(savedCollapsed);

  if (collapseBtn) {
    collapseBtn.addEventListener("click", () => {
      setCollapsed(!document.body.classList.contains("rail-collapsed"));
    });
  }

  if (resizer) {
    resizer.addEventListener("dblclick", () => {
      setCollapsed(!document.body.classList.contains("rail-collapsed"));
    });

    resizer.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        setCollapsed(!document.body.classList.contains("rail-collapsed"));
        return;
      }
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        if (document.body.classList.contains("rail-collapsed")) setCollapsed(false);
        const cur = parseInt(getComputedStyle(document.documentElement).getPropertyValue("--rail-w"), 10) || 252;
        const next = clampRail(cur + (e.key === "ArrowRight" ? 16 : -16));
        document.documentElement.style.setProperty("--rail-w", next + "px");
        try { localStorage.setItem("selva_rail_w", String(next)); } catch {}
      }
    });

    resizer.addEventListener("pointerdown", (e) => {
      if (window.matchMedia("(max-width: 960px)").matches) return;
      e.preventDefault();
      if (document.body.classList.contains("rail-collapsed")) {
        setCollapsed(false);
      }
      resizer.classList.add("dragging");
      document.body.classList.add("resizing-rail");

      const onMove = (ev) => {
        if (ev.clientX < 110) {
          setCollapsed(true);
          return;
        }
        setCollapsed(false);
        const next = clampRail(ev.clientX);
        document.documentElement.style.setProperty("--rail-w", next + "px");
      };

      const onUp = () => {
        resizer.classList.remove("dragging");
        document.body.classList.remove("resizing-rail");
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        if (!document.body.classList.contains("rail-collapsed")) {
          const finalW = parseInt(getComputedStyle(document.documentElement).getPropertyValue("--rail-w"), 10) || 252;
          try { localStorage.setItem("selva_rail_w", String(clampRail(finalW))); } catch {}
        }
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    });
  }
}

const ICONS = {
  eye: [
    "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z",
    "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z",
  ],
  eyeOff: [
    "M3 3l18 18",
    "M10.6 10.6a3 3 0 0 0 4.2 4.2",
    "M9.9 5.2A9.6 9.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1",
    "M6.1 6.1A17 17 0 0 0 2 12s3.6 7 10 7a9.7 9.7 0 0 0 4-.8",
  ],
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] || []) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function monogramText(label) {
  const parts = String(label || "S").trim().split(/[^A-Za-z0-9]+/).filter(Boolean);
  if (!parts.length) return "S";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function tileModeForProvider(providerId) {
  if (FULL_BLEED_IDS.has(providerId)) return "tile-full";
  if (DARK_TILE_IDS.has(providerId)) return "tile-dark";
  return "tile-light";
}

function tileModeForModel(modelId, providerId) {
  const lower = String(modelId || "").toLowerCase();
  if (FULL_BLEED_MODEL_KEYS.some((k) => lower.includes(k))) return "tile-full";
  if (DARK_TILE_MODEL_KEYS.some((k) => lower.includes(k))) return "tile-dark";
  if (!lower) return tileModeForProvider(providerId);
  return "tile-light";
}

function safeHttpsUrl(url) {
  const val = String(url || "").trim();
  return val.startsWith("https://") && !/[\s\r\n]/.test(val) ? val : null;
}

function tierLabel(tier) {
  if (tier === "promo") return t("Promoción limitada", "Limited promotion");
  if (tier === "paid") return t("De pago", "Paid");
  if (tier === "verify") return t("Verificar saldo", "Verify balance");
  return t("Gratis $0", "Free $0");
}

function tierClass(tier) {
  if (tier === "promo") return "tier-text-verify";
  if (tier === "paid") return "tier-text-paid";
  if (tier === "verify") return "tier-text-verify";
  return "tier-text-free";
}

function createLogoFrame({ src, fallbackSrc, label, tileMode = "tile-light", size = "", hasLogo = true }) {
  const frame = el("div", `logo-frame ${size} ${tileMode}`.trim());
  if (hasLogo === false) {
    frame.classList.remove("tile-light", "tile-dark", "tile-full");
    frame.replaceChildren(el("span", "logo-monogram", monogramText(label)));
    return frame;
  }
  const img = document.createElement("img");
  img.alt = "";
  img.src = src;
  let triedFallback = false;
  img.onerror = () => {
    if (fallbackSrc && !triedFallback) {
      triedFallback = true;
      img.src = fallbackSrc;
      return;
    }
    frame.classList.remove("tile-light", "tile-dark", "tile-full");
    frame.replaceChildren(el("span", "logo-monogram", monogramText(label)));
  };
  frame.append(img);
  return frame;
}

function switchView(viewId) {
  state.activeView = viewId;
  for (const button of document.querySelectorAll(".rail-link")) {
    button.classList.toggle("active", button.dataset.view === viewId);
  }
  for (const view of document.querySelectorAll(".view")) {
    view.hidden = view.id !== "view-" + viewId;
  }
  const crumb = $("#workspace-crumb");
  const crumbs = VIEW_CRUMBS_I18N[state.lang] || VIEW_CRUMBS_I18N.es;
  if (crumb && crumbs[viewId]) {
    crumb.textContent = crumbs[viewId];
  }
  if (viewId === "discover") {
    if (!state.discoverLoaded && !state.discoverLoading) {
      runDiscover(false);
    }
  }
  if (viewId === "news") {
    if (!state.newsLoaded && !state.newsLoading) {
      loadNews(false);
    }
    if (!state.novedadesLoaded && !state.novedadesLoading) {
      loadNovedades(false);
    }
    if (!state.youtubeLoaded) loadYoutubeChannels();
  }
  if (viewId === "hardware" && !state.hardwareLoaded && !state.hardwareLoading) {
    loadHardware(false);
  }
}

function setupNav() {
  for (const button of document.querySelectorAll(".rail-link")) {
    button.addEventListener("click", () => switchView(button.dataset.view));
  }
  for (const jump of document.querySelectorAll("[data-jump]")) {
    jump.addEventListener("click", () => switchView(jump.dataset.jump));
  }
}

function askConfirm({ title, message, confirmLabel = "Confirmar" }) {
  const modal = $("#confirm-modal");
  $("#confirm-title").textContent = title;
  $("#confirm-message").textContent = message;
  $("#confirm-accept").textContent = confirmLabel;
  return new Promise((resolve) => {
    const cleanup = (value) => {
      modal.close();
      $("#confirm-accept").onclick = null;
      $("#confirm-cancel").onclick = null;
      $("#confirm-close").onclick = null;
      modal.oncancel = null;
      resolve(value);
    };
    $("#confirm-accept").onclick = () => cleanup(true);
    $("#confirm-cancel").onclick = () => cleanup(false);
    $("#confirm-close").onclick = () => cleanup(false);
    modal.oncancel = (e) => {
      e.preventDefault();
      cleanup(false);
    };
    modal.showModal();
  });
}

async function postResult(path, payload, retried = false) {
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
      body: JSON.stringify(payload),
    });
    // A restarted local service forgets in-memory sessions. Renew the
    // cookie once and repeat instead of failing the button silently.
    if (response.status === 403 && !retried) {
      await fetch("/", { cache: "no-store" });
      return postResult(path, payload, true);
    }
    let body = {};
    try {
      body = await response.json();
    } catch {
      body = {};
    }
    return {
      ok: response.ok,
      status: response.status,
      data: body,
      error: response.ok ? null : (body.error || body.error_code || "Error de servidor"),
    };
  } catch {
    return { ok: false, status: 0, data: {}, error: "Sin conexión con el servidor local" };
  }
}

async function ensureToken() {
  if (state.gatewayToken) return state.gatewayToken;
  const response = await fetch("/api/token", { headers: { Accept: "application/json" } });
  if (!response.ok) return null;
  const data = await response.json();
  state.gatewayToken = data.token || null;
  return state.gatewayToken;
}

function renderFlowSummary() {
  const totalProviders = state.providers.length;
  const keyedProviders = state.providers.filter((p) => p.has_key).length;
  const totalModels = state.providers.reduce((acc, p) => acc + p.models.length, 0);
  const checkedOk = state.providers.reduce(
    (acc, p) => acc + p.models.filter((m) => m.health && m.health.status === "ok").length,
    0,
  );
  const connectedAgents = state.agents.filter((a) => a.status === "connected").length;
  const totalAgents = state.agents.length || 7;

  $("#flow-providers-summary").textContent = t(`${keyedProviders} de ${totalProviders} con clave`, `${keyedProviders} of ${totalProviders} with key`);
  const routeCount = state.virtualRoutes.length || 7;
  $("#flow-models-summary").textContent = checkedOk > 0
    ? t(`${totalModels} modelos · ${checkedOk} operativos`, `${totalModels} models · ${checkedOk} healthy`)
    : t(`${totalModels} modelos · ${routeCount} rutas auto`, `${totalModels} models · ${routeCount} auto routes`);
  $("#flow-agents-summary").textContent = t(`${connectedAgents} de ${totalAgents} conectados`, `${connectedAgents} of ${totalAgents} connected`);

  $("#nav-count-agents").textContent = `${connectedAgents}/${totalAgents}`;
  $("#nav-count-routes").textContent = String(routeCount);
  $("#nav-count-providers").textContent = String(totalProviders);
  $("#nav-count-models").textContent = String(totalModels);
}

function renderConnection() {
  const baseRoot = "http://127.0.0.1:" + (state.port || 8768);
  const baseUrl = baseRoot + "/v1";
  $("#base-url").textContent = baseUrl;
  $("#anthropic-url").textContent = baseRoot;

  const tokenText = state.tokenRevealed && state.gatewayToken ? state.gatewayToken : "$SELVA_API_KEY";
  $("#curl-snippet").textContent =
    `# OpenAI / OpenCode / Codex / KiloCode\n` +
    `curl ${baseUrl}/chat/completions \\\n` +
    `  -H "Authorization: Bearer ${tokenText}" \\\n` +
    `  -H "Content-Type: application/json" \\\n` +
    `  -d '{"model":"selva/auto-agentic","messages":[{"role":"user","content":"Hola"}]}'\n\n` +
    `# Claude Code (ANTHROPIC_BASE_URL=${baseRoot})\n` +
    `curl ${baseRoot}/v1/messages \\\n` +
    `  -H "x-api-key: ${tokenText}" \\\n` +
    `  -H "Content-Type: application/json" \\\n` +
    `  -d '{"model":"selva/auto-agentic","max_tokens":256,"messages":[{"role":"user","content":"Hola"}]}'`;

  const display = $("#token-display");
  if (state.tokenRevealed && state.gatewayToken) {
    display.textContent = state.gatewayToken;
    display.classList.remove("masked");
    $("#reveal-token").textContent = "Ocultar";
  } else {
    display.textContent = state.token_ready === false ? "Se genera al copiar" : "sk-selva-••••••••••••••••••••••••";
    display.classList.add("masked");
    $("#reveal-token").textContent = "Mostrar";
  }
}

function renderAgents() {
  const grid = $("#agents");
  grid.replaceChildren();
  const labels = {
    connected: "Conectado a Selva",
    other: "Apunta a otro gateway",
    missing: "Sin configurar",
  };
  for (const agent of state.agents) {
    const card = el("article", `agent ${agent.status}${agent.primary ? " primary-agent" : ""}`);
    const head = el("div", "agent-head-row");
    const logo = createLogoFrame({
      src: "/agent-logo/" + encodeURIComponent(agent.id) + ".svg",
      label: agent.name,
      tileMode: tileModeForProvider(agent.id),
      size: "sm",
    });
    const headText = el("div", "agent-head-text");
    headText.append(el("strong", "", agent.name));
    if (agent.primary) {
      headText.append(el("span", "agent-role", "Principal del equipo SELVA"));
    }
    head.append(logo, headText);
    card.append(head);

    card.append(el("span", "agent-state", labels[agent.status] || agent.status));
    if (agent.note) card.append(el("p", "agent-note", agent.note));

    const pathEl = el("code", "", agent.base || agent.config_path || "");
    pathEl.title = agent.base || agent.config_path || "";
    card.append(pathEl);

    const foot = el("div", "agent-foot");
    if (agent.id === "antigravity") {
      const copyBtn = el("button", "ghost small", "Copiar config");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", async () => {
        const token = (await ensureToken()) || "$SELVA_API_KEY";
        const snippet = `Base URL: http://127.0.0.1:${state.port || 8768}/v1\nAPI Key: ${token}\nModel: selva/auto-agentic`;
        if (await copyText(snippet)) toast("Configuración de Antigravity copiada");
      });
      foot.append(copyBtn);
    } else {
      const btn = el("button", agent.status === "connected" ? "ghost small" : "solid small",
        agent.status === "connected" ? "Resincronizar" : "Conectar");
      btn.type = "button";
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const res = await postResult("/api/agents/connect", { agent: agent.id });
        btn.disabled = false;
        if (res.ok) {
          toast(`${agent.name} configurado con Selva`);
          await load();
        } else {
          toast(res.error || `No se pudo configurar ${agent.name}`);
        }
      });
      foot.append(btn);
    }
    card.append(foot);
    grid.append(card);
  }
}

function renderWorkflows() {
  const tabs = $("#workflow-tabs");
  const detail = $("#workflow-detail");
  const routesGrid = $("#virtual-routes-grid");
  tabs.replaceChildren();
  detail.replaceChildren();
  routesGrid.replaceChildren();

  const paidToggle = $("#toggle-paid-fallback");
  const policyText = $("#policy-status-text");
  if (paidToggle && policyText) {
    const allowPaid = Boolean(state.settings?.allow_paid_fallback);
    paidToggle.checked = allowPaid;
    policyText.textContent = allowPaid
      ? "Respaldo de pago activo: selva/auto-* prioriza modelos gratuitos y usa los de pago solo si todos los gratuitos fallan."
      : "Solo gratuitos activos: las rutas selva/auto-* excluyen modelos de pago (siguen disponibles por alias directo).";
  }

  const guide = state.workflowGuide || [];
  if (guide.length && !guide.some((g) => g.id === state.selectedWorkflow)) {
    state.selectedWorkflow = guide[0].id;
  }

  for (const item of guide) {
    const btn = el("button", "wf-tab" + (item.id === state.selectedWorkflow ? " active" : ""), item.title);
    btn.type = "button";
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", String(item.id === state.selectedWorkflow));
    btn.addEventListener("click", () => {
      state.selectedWorkflow = item.id;
      renderWorkflows();
    });
    tabs.append(btn);
  }

  const active = guide.find((g) => g.id === state.selectedWorkflow);
  if (active) {
    const route = state.virtualRoutes.find((r) => r.alias === active.route);
    const top = el("div", "wf-top");
    const topText = el("div");
    topText.append(el("h2", "", active.title), el("p", "wf-summary", active.summary));
    const copyAliasBtn = el("button", "solid", `Copiar ${active.route}`);
    copyAliasBtn.type = "button";
    copyAliasBtn.addEventListener("click", async () => {
      if (await copyText(active.route)) toast(`Alias copiado: ${active.route}`);
    });
    top.append(topText, copyAliasBtn);

    const metaGrid = el("div", "wf-meta-grid");
    const m1 = el("div", "wf-meta-item");
    m1.append(el("span", "", "Ruta inteligente"), el("code", "", active.route));
    const m2 = el("div", "wf-meta-item");
    m2.append(el("span", "", "Agentes ideales"), el("strong", "", active.agents));
    const m3 = el("div", "wf-meta-item");
    m3.append(el("span", "", "Destino activo"),
      el("strong", "", route?.primary_target
        ? `${route.primary_target}${route.model_count ? ` · ${route.model_count} modelos con respaldo` : ""}`
        : "Falta configurar al menos una clave"));
    metaGrid.append(m1, m2, m3);

    const tipEl = el("p", "provider-note", "Consejo SELVA: " + active.tip);

    const candBox = el("div", "wf-candidates");
    candBox.append(el("span", "wf-candidates-title", "Orden automático de failover (modelo primero, APIs gratuitas primero):"));
    const candidates = route?.candidates || [];
    if (!candidates.length) {
      const empty = el("div", "empty-box");
      empty.append(
        el("strong", "", "Aún no hay modelos listos para este flujo"),
        el("p", "", "Guarda la API key de CheaperInference, RunComputer, Fortytwo, Groq o Gemini en la sección Proveedores para activar el failover."),
      );
      candBox.append(empty);
    } else {
      candidates.forEach((c, idx) => {
        const row = el("div", "wf-candidate-row");
        const left = el("div", "wf-cand-left");
        left.append(el("span", "wf-cand-rank", String(idx + 1).padStart(2, "0")));
        const modelRawId = c.alias.split("/").slice(1).join("/");
        const logo = createLogoFrame({
          src: "/brand-logo/" + encodeURIComponent(modelRawId) + "?provider=" + encodeURIComponent(c.provider),
          fallbackSrc: "/logo/" + encodeURIComponent(c.provider) + ".svg",
          label: c.name,
          tileMode: tileModeForModel(c.alias, c.provider),
          size: "sm",
        });
        const info = el("div");
        const sameModel = candidates.filter((other) => other.canonical && other.canonical === c.canonical);
        const backups = sameModel.length > 1
          ? t(` · ${sameModel.length} proveedores`, ` · ${sameModel.length} providers`)
          : "";
        info.append(
          el("span", "wf-cand-title", `${cleanModelName(c.name)} · ${c.provider_name}`),
          el("span", "wf-cand-sub",
            `${c.alias} · ${contextLabel(c.context)} · ${tierLabel(c.pricing || "free")} · ${t("afinidad", "fit")} ${c.workflow_quality ?? "—"}${backups}`),
        );
        left.append(logo, info);

        const right = el("div", "wf-cand-right");
        const st = c.health;
        const stLabel = st?.status === "ok"
          ? `Operativo${st.ms ? " · " + st.ms + " ms" : ""}`
          : (st?.cooldown_s ? `En espera (${st.cooldown_s}s)` : (st ? st.status : "Listo"));
        const stSpan = el("span", "status-text " + (st?.status === "ok" ? "ok" : (st?.cooldown_s ? "bad" : "unknown")), stLabel);
        const copyOne = el("button", "ghost small", "Copiar alias");
        copyOne.type = "button";
        copyOne.addEventListener("click", async () => {
          if (await copyText(c.alias)) toast(`Copiado: ${c.alias}`);
        });
        right.append(stSpan, copyOne);
        row.append(left, right);
        candBox.append(row);
      });
    }

    detail.append(top, metaGrid, tipEl, candBox);
  }

  for (const route of state.virtualRoutes || []) {
    const card = el("article", "route-card");
    const head = el("div", "route-card-head");
    head.append(el("code", "route-alias", route.alias));
    const copyBtn = el("button", "ghost small", "Copiar");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", async () => {
      if (await copyText(route.alias)) toast(`Alias copiado: ${route.alias}`);
    });
    head.append(copyBtn);

    const targetText = route.primary_target
      ? `Activo: ${route.primary_target} · ${route.model_count || 0} modelos · ${route.ready_count} respaldos`
      : "Sin claves configuradas todavía";
    const target = el("div", "route-target" + (route.primary_target ? "" : " warn"), targetText);
    const recent = state.recentRoutes?.[route.alias];
    card.append(
      head,
      el("strong", "", route.name),
      el("p", "route-desc", route.description),
      target,
    );
    if (recent) {
      card.append(el("span", "provider-meta",
        `Última petición (${recent.at}): ${recent.resolved} · ${recent.ms} ms`));
    }
    routesGrid.append(card);
  }
}

let planTimer;
let planBusy = false;
async function planAction(action) {
  if (planBusy) return;
  clearTimeout(planTimer);
  planBusy = true;
  const buttons = document.querySelectorAll(".plan-actions button");
  buttons.forEach(b => b.disabled = true);
  const status = $("#plan-status");
  try {
    if (action === "login") status.textContent = "Abriendo la autorización de ChatGPT en tu navegador…";
    const result = await postResult("/api/chatgpt/" + action, {});
    if (!result.ok) {
      if (result.status === 403 && action !== "status") {
        status.textContent = "La sesión del panel expiró. Recargando…";
        setTimeout(() => location.reload(), 600);
        return;
      }
      status.textContent = result.error;
      return;
    }
    const { connected, signed_in, pending, models, revoked } = result.data;
    $("#plan-sync").hidden = !connected;
    $("#plan-logout").hidden = !signed_in && !pending;
    $("#plan-login").hidden = pending;
    $("#plan-login").textContent = signed_in ? "Volver a autorizar" : "Continuar con ChatGPT";
    $("#plan-list").hidden = !models.length;
    $("#plan-list ul").replaceChildren(...models.map(name => {
      const item = document.createElement("li");
      item.textContent = name;
      return item;
    }));
    status.textContent = pending ? "Termina la autorización en tu navegador."
      : revoked === false ? "Sesión local cerrada. Revisa el acceso en los ajustes de ChatGPT."
      : connected ? `Plan conectado. Modelos disponibles: ${models.length}.`
      : signed_in ? "Sesión iniciada sin permiso para usar el plan."
      : "Sin conectar. OpenAI te pedirá autorización en el navegador.";
    if (pending) planTimer = setTimeout(() => planAction("status"), 2000);
  } finally {
    planBusy = false;
    buttons.forEach(b => b.disabled = false);
  }
}
for (const action of ["login", "sync", "logout"]) {
  $("#plan-" + action).addEventListener("click", () => planAction(action));
}
planAction("status");

function renderProviders() {
  const grid = $("#providers");
  grid.replaceChildren();
  const keyedCount = state.providers.filter((p) => p.has_key).length;
  const freeCount = state.providers.filter((p) => (p.tier || "free") === "free").length;
  $("#provider-count").textContent = `${state.providers.length} proveedores (${freeCount} gratis $0)`;
  $("#provider-keys-count").textContent = `${keyedCount} listos para rutear`;

  const tierOrder = { free: 0, verify: 1, paid: 2 };
  const sorted = [...state.providers].sort((a, b) => {
    if (Boolean(a.is_local) !== Boolean(b.is_local)) return a.is_local ? 1 : -1;
    const ta = tierOrder[a.tier || "free"] ?? 0;
    const tb = tierOrder[b.tier || "free"] ?? 0;
    return ta - tb;
  });

  const visible = sorted.filter((p) => {
    const t = p.tier || "free";
    if (state.providerTierFilter === "free") return t === "free";
    if (state.providerTierFilter === "paid_verify") return ["paid","verify","promo"].includes(t);
    return true;
  });

  if (!visible.length) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", state.providers.length ? "No hay proveedores en este filtro" : "No hay proveedores en el catálogo"),
      el("p", "", "Pulsa «Añadir proveedor» para conectar OpenCode Zen, OpenRouter, Groq, Gemini o un proveedor de pago."),
    );
    grid.append(empty);
    return;
  }

  for (const provider of visible) {
    const card = el("article", "provider");
    const head = el("div", "provider-head");
    const idWrap = el("div", "provider-id-wrap");
    const logo = createLogoFrame({
      src: "/logo/" + encodeURIComponent(provider.id) + ".svg",
      label: provider.name,
      tileMode: tileModeForProvider(provider.id),
      hasLogo: provider.has_logo !== false,
    });

    const info = el("div");
    info.append(el("strong", "", provider.name));
    let keySummary = "Sin clave";
    if (provider.is_local) {
      keySummary = "Local sin API key";
    } else if (provider.has_key) {
      keySummary = provider.keys_count > 1 ? `${provider.keys_count} claves (rotación)` : `Clave ${provider.hint || "guardada"}`;
    }
    const meta = el("span", "provider-meta" + (provider.has_key ? " has-key" : ""));
    const tSpan = el("span", tierClass(provider.tier), provider.is_local ? "Local $0" : tierLabel(provider.tier));
    meta.append(tSpan, document.createTextNode(` · ${keySummary} · ${provider.models.length} modelos`));
    if (provider.enabled === false) {
      meta.append(el("span", "verify-mark", " · Apagado"));
    }
    info.append(meta);
    idWrap.append(logo, info);
    head.append(idWrap);

    if (provider.signup && safeHttpsUrl(provider.signup)) {
      const link = el("a", "link-btn", provider.is_local ? "Descargar ↗" : "Obtener clave ↗");
      link.href = provider.signup;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      head.append(link);
    }

    card.append(head);

    if (provider.free_note) {
      card.append(el("p", "provider-note", provider.free_note));
    }

    if (provider.needs_account_id) {
      const cfBox = el("div", "cf-account-box");
      const cfInput = document.createElement("input");
      cfInput.type = "text";
      cfInput.placeholder = "Cloudflare Account ID (32 caracteres)";
      cfInput.setAttribute("aria-label", "Cloudflare Account ID");
      const cfBtn = el("button", "ghost small", "Fijar Account ID");
      cfBtn.type = "button";
      cfBtn.addEventListener("click", async () => {
        const accountId = cfInput.value.trim();
        if (!accountId) {
          toast("Pega tu Account ID de Cloudflare");
          cfInput.focus();
          return;
        }
        cfBtn.disabled = true;
        const res = await postResult("/api/providers/cloudflare-account", { account_id: accountId });
        cfBtn.disabled = false;
        if (res.ok) {
          toast("URL de Cloudflare Workers AI actualizada");
          await load();
        } else {
          toast(res.error || "Account ID inválido");
        }
      });
      cfBox.append(cfInput, cfBtn);
      card.append(cfBox);
    }

    if (!provider.is_local && provider.key_hints && provider.key_hints.length > 0) {
      const pool = el("div", "key-pool");
      for (const kh of provider.key_hints) {
        const row = el("div", "key-pool-row");
        const pausa = kh.cooldown > 0 ? ` · en pausa ~${Math.ceil(kh.cooldown / 60)} min (quota)` : "";
        row.append(el("span", "", `${kh.primary ? "Principal" : "Respaldo " + (kh.index + 1)}: ${kh.hint}${pausa}`));
        const rm = el("button", "key-pool-remove", "Quitar");
        rm.type = "button";
        rm.setAttribute("aria-label", `Quitar clave ${kh.index + 1} de ${provider.name}`);
        rm.addEventListener("click", async () => {
          const res = await postResult("/api/keys/delete", { provider: provider.id, index: kh.index });
          if (res.ok) {
            toast(`Clave eliminada de ${provider.name}`);
            await load();
          } else {
            toast(res.error);
          }
        });
        row.append(rm);
        pool.append(row);
      }
      card.append(pool);
    }

    const actions = el("div", "actions");

    if (!provider.is_local) {
      const field = el("div", "key-field");
      const input = document.createElement("input");
      input.type = "password";
      input.placeholder = provider.has_key ? "Pega otra clave para rotación o reemplazo" : "Pega aquí la API key del proveedor";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.setAttribute("aria-label", "Clave de " + provider.name);

      const eye = el("button", "eye");
      eye.type = "button";
      eye.setAttribute("aria-label", "Mostrar clave de " + provider.name);
      eye.append(icon("eye"));
      eye.addEventListener("click", () => {
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        eye.replaceChildren(icon(show ? "eyeOff" : "eye"));
        eye.setAttribute("aria-label", (show ? "Ocultar" : "Mostrar") + " clave de " + provider.name);
        input.focus();
      });
      field.append(input, eye);
      card.append(field);

      const save = el("button", "solid small", provider.has_key ? "Reemplazar" : "Guardar clave");
      save.type = "button";
      save.addEventListener("click", async () => {
        const value = input.value.trim();
        if (!value) {
          toast("Escribe o pega una API key");
          input.focus();
          return;
        }
        save.disabled = true;
        const res = await postResult("/api/keys", { provider: provider.id, key: value, mode: "replace" });
        save.disabled = false;
        if (res.ok) {
          input.value = "";
          input.type = "password";
          toast(`Clave de ${provider.name} guardada`);
          await load();
        } else {
          toast(res.error || "No se pudo guardar la clave");
        }
      });
      actions.append(save);

      if (provider.has_key) {
        const addBackup = el("button", "ghost small", "+ Respaldo");
        addBackup.type = "button";
        addBackup.title = "Añadir clave de respaldo para rotar cuando llegue a 429";
        addBackup.addEventListener("click", async () => {
          const value = input.value.trim();
          if (!value) {
            toast("Pega la segunda API key arriba primero");
            input.focus();
            return;
          }
          addBackup.disabled = true;
          const res = await postResult("/api/keys", { provider: provider.id, key: value, mode: "append" });
          addBackup.disabled = false;
          if (res.ok) {
            input.value = "";
            input.type = "password";
            toast(`Clave de respaldo añadida (${res.data.keys_count} activas)`);
            await load();
          } else {
            toast(res.error || "No se pudo añadir respaldo");
          }
        });
        actions.append(addBackup);
      }
    }

    const isSyncing = state.syncingProviders.has(provider.id);
    const syncBtn = el("button", "ghost small", isSyncing ? "Sincronizando…" : "Sincronizar");
    syncBtn.type = "button";
    syncBtn.disabled = isSyncing || provider.needs_account_id;
    syncBtn.addEventListener("click", async () => {
      state.syncingProviders.add(provider.id);
      renderProviders();
      const res = await postResult("/api/providers/sync", { provider: provider.id });
      state.syncingProviders.delete(provider.id);
      if (res.ok) {
        toast(`${provider.name}: ${res.data.added} modelos añadidos, ${res.data.updated || 0} capacidades actualizadas`);
        await load();
      } else {
        toast(res.error || "No se pudo sincronizar /models");
        renderProviders();
      }
    });
    actions.append(syncBtn);

    const provToggle = el("button", "ghost small", provider.enabled === false ? "Encender proveedor" : "Apagar proveedor");
    provToggle.type = "button";
    provToggle.title = provider.enabled === false
      ? "Encender: el proveedor vuelve a rutas y agentes"
      : "Apagar: ningún modelo de este proveedor se enruta (sin borrar nada)";
    provToggle.addEventListener("click", async () => {
      const next = provider.enabled === false;
      const res = await postResult("/api/providers/toggle", { provider: provider.id, enabled: next });
      if (res.ok) {
        toast(next ? `${provider.name} encendido` : `${provider.name} apagado`);
        await load();
      } else {
        toast(res.error || "No se pudo cambiar el proveedor");
      }
    });
    actions.append(provToggle);

    const detectBtn = el("button", "ghost small", "Modelos");
    detectBtn.type = "button";
    detectBtn.addEventListener("click", () => {
      openModal({
        id: provider.id,
        name: provider.name,
        base_url: provider.base_url || "",
        tier: provider.tier || "free",
        signup: provider.signup || "",
        models: provider.models
          .map((m) => `${m.modelId} | ${cleanModelName(m.name)} | ${m.context || ""}`)
          .join("\n"),
        autoDetectWithSavedKey: provider.has_key && !provider.needs_account_id,
      });
    });
    actions.append(detectBtn);

    const delProv = el("button", "ghost small spacer", "Quitar");
    delProv.type = "button";
    delProv.setAttribute("aria-label", "Quitar proveedor " + provider.name);
    delProv.addEventListener("click", async () => {
      const confirmed = await askConfirm({
        title: `Quitar ${provider.name}`,
        message: `Se eliminará ${provider.name} y sus ${provider.models.length} modelos del catálogo local.`,
        confirmLabel: "Quitar proveedor",
      });
      if (!confirmed) return;
      const res = await postResult("/api/providers/delete", { provider: provider.id });
      if (res.ok) {
        toast(`${provider.name} eliminado`);
        await load();
      } else {
        toast(res.error);
      }
    });
    actions.append(delProv);

    card.append(actions);
    grid.append(card);
  }
}

function healthDescriptor(model, provider) {
  if (provider.needs_account_id) {
    return { cls: "warn", label: "Falta Account ID", category: "issue" };
  }
  if (!provider.has_key) {
    return { cls: "warn", label: "Sin clave", category: "issue" };
  }
  const h = model.health;
  if (!h) {
    return { cls: "unknown", label: "Sin comprobar", category: "unknown" };
  }
  const ms = h.ms ? ` · ${h.ms} ms` : "";
  const cd = h.cooldown_s ? ` · espera ${h.cooldown_s}s` : "";
  if (h.status === "ok") {
    return { cls: "ok", label: `Operativo${ms}`, category: "ok" };
  }
  const reasons = {
    auth: "Clave inválida (401)",
    no_credit: "Sin saldo (402)",
    blocked: "Bloqueado (403)",
    missing: "No existe (404)",
    rate_limited: "Límite (429)",
    overloaded: "Saturado (503)",
    timeout: "Sin respuesta",
    error: `Error HTTP ${h.http || ""}`.trim(),
  };
  return { cls: "bad", label: `${reasons[h.status] || "Fallo"}${cd || ms}`, category: "issue" };
}

function syncProviderFilterOptions() {
  const select = $("#model-provider-filter");
  const current = state.providerFilter;
  select.replaceChildren();
  select.append(el("option", "", "Todos los proveedores"));
  select.firstChild.value = "all";
  for (const p of state.providers) {
    const opt = el("option", "", `${p.name} (${p.models.length})`);
    opt.value = p.id;
    select.append(opt);
  }
  if ([...select.options].some((o) => o.value === current)) {
    select.value = current;
  } else {
    state.providerFilter = "all";
    select.value = "all";
  }
}

function renderModels() {
  syncProviderFilterOptions();
  const body = $("#models");
  body.replaceChildren();

  const query = state.modelSearch.trim().toLowerCase();
  const allRows = [];
  for (const provider of state.providers) {
    for (const model of provider.models) {
      allRows.push({ provider, model, status: healthDescriptor(model, provider) });
    }
  }

  const filtered = allRows.filter(({ provider, model, status }) => {
    if (state.providerFilter !== "all" && provider.id !== state.providerFilter) return false;
    if (state.workflowFilter !== "all" && !(model.workflows || []).includes(state.workflowFilter)) return false;
    if (state.pricingFilter !== "all" && (model.pricing || "free") !== state.pricingFilter) return false;
    if (state.healthFilter !== "all" && status.category !== state.healthFilter) return false;
    if (query) {
      const hay = `${model.name} ${model.alias} ${provider.name} ${(model.workflows || []).join(" ")}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  $("#models-summary").textContent = filtered.length === allRows.length
    ? `${allRows.length} modelos en el catálogo`
    : `Mostrando ${filtered.length} de ${allRows.length} modelos`;

  if (!filtered.length) {
    const tr = document.createElement("tr");
    const td = el("td", "empty-cell", allRows.length
      ? "Ningún modelo coincide con los filtros actuales."
      : "No hay modelos en el catálogo. Añade uno desde Proveedores o Descubrir.");
    td.colSpan = 5;
    tr.append(td);
    body.append(tr);
    return;
  }

  for (const { provider, model, status } of filtered) {
    const tr = document.createElement("tr");

    const nameTd = document.createElement("td");
    const wrap = el("div", "model-cell");
    const modelLogo = createLogoFrame({
      src: "/brand-logo/" + encodeURIComponent(model.modelId) + "?provider=" + encodeURIComponent(provider.id),
      fallbackSrc: "/logo/" + encodeURIComponent(provider.id) + ".svg",
      label: cleanModelName(model.name),
      tileMode: tileModeForModel(model.modelId, provider.id),
      size: "sm",
    });
    const textWrap = el("div");
    textWrap.append(el("span", "model-title", cleanModelName(model.name)));

    const subLine = el("div", "model-sub-line");
    const aliasBtn = el("button", "alias-btn", model.alias);
    aliasBtn.type = "button";
    aliasBtn.title = "Copiar identificador del modelo";
    aliasBtn.addEventListener("click", async () => {
      if (await copyText(model.alias)) toast(`Alias copiado: ${model.alias}`);
    });
    subLine.append(aliasBtn);

    const wfMeta = el("span", "model-wf-meta");
    const pricing = model.pricing || "free";
    if (pricing === "free") {
      wfMeta.append(el("span", "free-mark", "Gratis $0"));
    } else if (pricing === "promo") {
      wfMeta.append(el("span", "verify-mark", "[PROMO]"));
    } else if (pricing === "paid") {
      wfMeta.append(el("span", "paid-mark", "De pago"));
    } else {
      wfMeta.append(el("span", "verify-mark", "Verificar"));
    }
    const wfNames = (model.workflows || []).slice(0, 3).map((w) => WORKFLOW_LABELS[w] || w);
    if (wfNames.length) {
      wfMeta.append(document.createTextNode(" · " + wfNames.join(" · ")));
    }
    if (model.reasoning?.supported) {
      const levels = Object.keys(model.reasoning.efforts || {});
      wfMeta.append(document.createTextNode(" · " + (levels.length ? `Razonamiento: ${levels.join(", ")}` : "Razonamiento: niveles no informados")));
    }
    if (model.capabilities?.tools) {
      wfMeta.append(document.createTextNode(" · Herramientas"));
    }
    if (model.enabled === false) {
      wfMeta.append(el("span", "verify-mark", "Apagado"));
    }
    subLine.append(wfMeta);

    const profile = model.profile || {};
    if (profile.para_que) {
      const capLine = el("div", "model-cap-line");
      capLine.textContent = [profile.para_que, profile.fortalezas, profile.limites]
        .filter(Boolean).join(" ");
      capLine.title = [profile.para_que, profile.fortalezas, profile.limites, profile.recomendado ? `Recomendado: ${profile.recomendado}` : ""]
        .filter(Boolean).join("\n\n");
      textWrap.append(capLine);
      if (profile.recomendado) {
        const rec = el("span", "model-rec", `Recomendado: ${profile.recomendado}`);
        subLine.append(rec);
      }
    }

    textWrap.append(subLine);
    wrap.append(modelLogo, textWrap);
    nameTd.append(wrap);

    const provTd = document.createElement("td");
    const provWrap = el("div", "provider-cell");
    const provLogo = createLogoFrame({
      src: "/logo/" + encodeURIComponent(provider.id) + ".svg",
      label: provider.name,
      tileMode: tileModeForProvider(provider.id),
      size: "xs",
      hasLogo: provider.has_logo !== false,
    });
    provWrap.append(provLogo, el("span", "", provider.name));
    provTd.append(provWrap);

    const ctxTd = document.createElement("td", "context", contextLabel(model.context));

    const stateTd = document.createElement("td");
    stateTd.append(el("span", `status-text ${status.cls}`, status.label));

    const actTd = document.createElement("td");
    const actWrap = el("div", "row-actions");
    const isChecking = state.checkingModels.has(model.alias) || state.checkingAll;
    const checkBtn = el("button", "ghost small", isChecking ? "Probando…" : "Comprobar");
    checkBtn.type = "button";
    checkBtn.disabled = isChecking || !provider.has_key || provider.needs_account_id;
    checkBtn.title = provider.has_key ? "Enviar petición de prueba" : "Configura primero la clave del proveedor";
    checkBtn.addEventListener("click", async () => {
      state.checkingModels.add(model.alias);
      renderModels();
      const res = await postResult("/api/health/check", {
        model: { provider: provider.id, id: model.modelId },
      });
      state.checkingModels.delete(model.alias);
      if (res.ok) {
        toast(`${cleanModelName(model.name)}: ${res.data.status === "ok" ? "operativo" : res.data.status}`);
        await load();
      } else {
        toast(res.error || "No se pudo comprobar");
        renderModels();
      }
    });

    const delBtn = el("button", "ghost small", "Quitar");
    delBtn.type = "button";
    delBtn.setAttribute("aria-label", `Quitar modelo ${cleanModelName(model.name)}`);
    delBtn.addEventListener("click", async () => {
      const confirmed = await askConfirm({
        title: `Quitar ${cleanModelName(model.name)}`,
        message: `El alias ${model.alias} dejará de estar disponible para tus agentes.`,
        confirmLabel: "Quitar modelo",
      });
      if (!confirmed) return;
      const res = await postResult("/api/models/delete", {
        provider: provider.id,
        id: model.modelId,
      });
      if (res.ok) {
        toast("Modelo eliminado del catálogo");
        await load();
      } else {
        toast(res.error);
      }
    });

    const toggleBtn = el("button", "ghost small", model.enabled === false ? "Encender" : "Apagar");
    toggleBtn.type = "button";
    toggleBtn.title = model.enabled === false
      ? "Encender: vuelve a estar en rutas y en tus agentes"
      : "Apagar: sale de rutas y de tus agentes sin borrarse del catálogo";
    toggleBtn.addEventListener("click", async () => {
      const next = model.enabled === false;
      const res = await postResult("/api/models/toggle", {
        provider: provider.id,
        id: model.modelId,
        enabled: next,
      });
      if (res.ok) {
        toast(next ? `${cleanModelName(model.name)} encendido` : `${cleanModelName(model.name)} apagado`);
        await load();
      } else {
        toast(res.error || "No se pudo cambiar el estado");
      }
    });

    actWrap.append(toggleBtn, checkBtn, delBtn);
    actTd.append(actWrap);

    tr.append(nameTd, provTd, ctxTd, stateTd, actTd);
    body.append(tr);
  }
}

async function load() {
  try {
    const response = await fetch("/api/state", { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("state");
    const data = await response.json();
    state.providers = data.providers || [];
    state.agents = data.agents || [];
    state.virtualRoutes = data.virtual_routes || [];
    state.workflowGuide = data.workflow_guide || [];
    state.recommendations = data.recommendations || [];
    state.retiredModels = data.retired_models || [];
    renderAssistantBoxes();
    state.recentRoutes = data.recent_routes || {};
    state.settings = data.settings || { allow_paid_fallback: false };
    state.newsCategories = data.news_categories || state.newsCategories;
    state.port = data.port || 8768;
    state.token_ready = data.token_ready;
    state.storageBackend = data.storage_backend || "Almacén local";

    renderFlowSummary();
    renderConnection();
    renderAgents();
    renderWorkflows();
    renderProviders();
    renderModels();
    renderSources(data.discovery_sources || []);
    if (state.discoverData) {
      renderDiscoverProviders();
      renderDiscoverModels();
    }
    if (state.activeProviderDetail) {
      renderProviderDetailModal(state.activeProviderDetail);
    }
    if (state.newsData) {
      renderNews();
    }
    if (state.hardwareData) {
      renderHardware();
    }

    const count = state.providers.reduce((total, p) => total + p.models.length, 0);
    $("#status .state-label").textContent = t(`Activo · ${count} modelos`, `Active · ${count} models`);
    $("#status").classList.remove("error");
    $("#storage-backend").textContent = state.storageBackend;
  } catch {
    $("#status .state-label").textContent = t("Sin conexión", "Offline");
    $("#status").classList.add("error");
  }
}

/* Connection Actions */
for (const button of document.querySelectorAll("[data-copy]")) {
  button.addEventListener("click", async () => {
    const target = document.getElementById(button.dataset.copy);
    if (await copyText(target.textContent)) toast("URL copiada al portapapeles");
  });
}

$("#reveal-token").addEventListener("click", async () => {
  if (!state.tokenRevealed) {
    const token = await ensureToken();
    if (!token) {
      toast("No se pudo obtener la clave");
      return;
    }
    state.tokenRevealed = true;
  } else {
    state.tokenRevealed = false;
  }
  renderConnection();
});

$("#copy-token").addEventListener("click", async () => {
  const token = await ensureToken();
  if (!token) {
    toast("No se pudo obtener la clave");
    return;
  }
  const copied = await copyText(token);
  if (!copied) {
    await fetch("/api/token/copy", {
      method: "POST",
      headers: { "X-Selva-Request": "1" },
    }).catch(() => {});
  }
  toast("API key copiada");
  renderConnection();
});

$("#toggle-curl").addEventListener("click", () => {
  const panel = $("#curl-panel");
  const open = panel.hidden;
  panel.hidden = !open;
  $("#toggle-curl").textContent = open ? "Ocultar curl" : "Ver ejemplos curl";
});

$("#copy-curl").addEventListener("click", async () => {
  if (await copyText($("#curl-snippet").textContent)) toast("Comandos curl copiados");
});

async function connectAllAgents(triggerBtn) {
  const prev = triggerBtn.textContent;
  triggerBtn.disabled = true;
  triggerBtn.textContent = "Conectando…";
  const res = await postResult("/api/agents/connect", {});
  triggerBtn.disabled = false;
  triggerBtn.textContent = prev;
  if (res.ok) {
    toast(`Agentes sincronizados (${res.data.models || 0} modelos)`);
    await load();
  } else {
    toast(res.error || "No se pudieron conectar los agentes");
  }
}

$("#connect-agents").addEventListener("click", () => connectAllAgents($("#connect-agents")));
$("#flow-connect-btn").addEventListener("click", () => connectAllAgents($("#flow-connect-btn")));

/* Policy Toggle & Filters */
const paidFallbackToggle = $("#toggle-paid-fallback");
if (paidFallbackToggle) {
  paidFallbackToggle.addEventListener("change", async () => {
    const wantPaid = paidFallbackToggle.checked;
    paidFallbackToggle.disabled = true;
    const res = await postResult("/api/settings", { allow_paid_fallback: wantPaid });
    paidFallbackToggle.disabled = false;
    if (res.ok) {
      toast(wantPaid
        ? "Respaldo de pago activado como último recurso en selva/auto-*"
        : "Rutas selva/auto-* configuradas solo con modelos gratuitos ($0)");
      await load();
    } else {
      paidFallbackToggle.checked = !wantPaid;
      toast(res.error || "No se pudo guardar la preferencia");
    }
  });
}

for (const btn of document.querySelectorAll(".prov-tier-btn")) {
  btn.addEventListener("click", () => {
    for (const other of document.querySelectorAll(".prov-tier-btn")) {
      other.classList.toggle("active", other === btn);
    }
    state.providerTierFilter = btn.dataset.tierFilter || "all";
    renderProviders();
  });
}

/* Models Search & Filters */
$("#model-search").addEventListener("input", (e) => {
  state.modelSearch = e.target.value;
  renderModels();
});

$("#model-provider-filter").addEventListener("change", (e) => {
  state.providerFilter = e.target.value;
  renderModels();
});

$("#model-workflow-filter").addEventListener("change", (e) => {
  state.workflowFilter = e.target.value;
  renderModels();
});

$("#model-pricing-filter").addEventListener("change", (e) => {
  state.pricingFilter = e.target.value;
  renderModels();
});

for (const btn of document.querySelectorAll(".health-filter-btn")) {
  btn.addEventListener("click", () => {
    for (const other of document.querySelectorAll(".health-filter-btn")) {
      other.classList.toggle("active", other === btn);
    }
    state.healthFilter = btn.dataset.healthFilter;
    renderModels();
  });
}

function renderAssistantBoxes() {
  const recBox = $("#recommendations-box");
  if (recBox) {
    recBox.replaceChildren();
    const head = el("h3", "", "Qué dejar encendido (estudio vivo de proveedores)");
    recBox.append(head);
    for (const rec of state.recommendations || []) {
      const item = el("div", "model-cap-line");
      item.textContent = `${rec.titulo}: ${(rec.modelos || []).join(" · ")} — ${rec.nota || ""}`;
      recBox.append(item);
    }
  }
  const retiredBox = $("#retired-box");
  if (retiredBox) {
    retiredBox.replaceChildren();
    const retired = state.retiredModels || [];
    if (retired.length) {
      retiredBox.append(el("h3", "", "Retirados automáticamente (gratis → pago)"));
      for (const m of retired) {
        const item = el("div", "model-cap-line");
        item.textContent = `${m.alias} — ${m.reason}${m.retired_at ? ` (${m.retired_at})` : ""}`;
        retiredBox.append(item);
      }
    }
  }
}

$("#catalog-sync")?.addEventListener("click", async () => {
  const btn = $("#catalog-sync");
  btn.disabled = true;
  btn.textContent = "Sincronizando…";
  const res = await postResult("/api/catalog/sync", {});
  btn.disabled = false;
  btn.textContent = "Sincronizar catálogo";
  if (res.ok) {
    toast("Catálogo sincronizado con precios en vivo");
    await load();
  } else {
    toast(res.error || "No se pudo sincronizar");
  }
});

$("#assistant-insights")?.addEventListener("click", async () => {
  const out = $("#assistant-answer");
  out.textContent = "Analizando cambios con Nemotron Ultra…";
  const res = await postResult("/api/assistant/insights", {});
  if (res.ok) {
    const notes = res.data.ai_notes || [];
    out.textContent = notes.length ? notes.join("\n\n") : "Sin cambios nuevos: ningún modelo cambió de gratis a pago ni aparecieron gratis nuevos en este ciclo.";
    await load();
  } else {
    out.textContent = res.error || "El asistente no está disponible (configura tu clave gratuita de NVIDIA).";
  }
});

$("#assistant-ask")?.addEventListener("click", async () => {
  const q = $("#assistant-question")?.value?.trim() || "";
  const out = $("#assistant-answer");
  if (!q) { out.textContent = "Escribe una pregunta primero."; return; }
  out.textContent = "Preguntando a Nemotron Ultra…";
  const res = await postResult("/api/assistant/ask", { question: q });
  out.textContent = res.ok ? (res.data.answer || "") : (res.error || "Sin respuesta del asistente.");
});

$("#assistant-question")?.addEventListener("keydown", (event) => {
  if (event.key === "Enter") $("#assistant-ask")?.click();
});

$("#check-all-models").addEventListener("click", async () => {
  const btn = $("#check-all-models");
  state.checkingAll = true;
  btn.disabled = true;
  btn.textContent = "Comprobando…";
  renderModels();
  const res = await postResult("/api/health/check-all", {});
  state.checkingAll = false;
  btn.disabled = false;
  btn.textContent = "Comprobar todos";
  if (res.ok) {
    toast(`Comprobados ${res.data.checked} modelos (${res.data.skipped} omitidos)`);
    await load();
  } else {
    toast(res.error || "Error al comprobar modelos");
    renderModels();
  }
});

/* Provider Modal */
const modal = $("#provider-modal");
let presetsLoaded = false;
let presets = [];

function updatePreview() {
  const id = $("#new-id").value.trim().toLowerCase();
  const name = $("#new-name").value.trim();
  const frame = $("#modal-logo-frame");
  $("#modal-logo-name").textContent = name || id || "Proveedor";
  $("#modal-logo-sub").textContent = $("#new-base").value.trim() || "Endpoint compatible con OpenAI";

  const preset = presets.find((p) => p.id === id);
  const signup = $("#modal-signup-link");
  if (preset && preset.signup && safeHttpsUrl(preset.signup)) {
    signup.href = preset.signup;
    signup.hidden = false;
  } else {
    signup.hidden = true;
  }

  for (const chip of document.querySelectorAll(".preset")) {
    chip.classList.toggle("active", chip.dataset.presetId === id);
  }

  const hasLogo = preset ? preset.has_logo !== false : true;
  const target = id ? "/logo/" + encodeURIComponent(id) + ".svg" : "/favicon.svg";
  const newFrame = createLogoFrame({
    src: target,
    fallbackSrc: "/favicon.svg",
    label: name || id || "S",
    tileMode: id ? tileModeForProvider(id) : "tile-full",
    hasLogo,
  });
  newFrame.id = "modal-logo-frame";
  frame.replaceWith(newFrame);
}

function buildPresetChip(preset) {
  const chip = el("button", "preset");
  chip.type = "button";
  chip.dataset.presetId = preset.id;
  const logo = createLogoFrame({
    src: "/logo/" + encodeURIComponent(preset.id) + ".svg",
    label: preset.name,
    tileMode: tileModeForProvider(preset.id),
    size: "xs",
    hasLogo: preset.has_logo !== false,
  });
  chip.append(logo, el("span", "", preset.name));
  chip.addEventListener("click", () => {
    $("#new-id").value = preset.id;
    $("#new-name").value = preset.name;
    $("#new-base").value = preset.base_url;
    $("#new-tier").value = preset.tier || "free";
    if (Array.isArray(preset.starter_models) && preset.starter_models.length && !$("#new-models").value.trim()) {
      $("#new-models").value = preset.starter_models
        .map((m) => `${m.id} | ${m.name} | ${m.context || ""}`)
        .join("\n");
    }
    updatePreview();
    $("#new-token").focus();
  });
  return chip;
}

async function loadPresets() {
  if (presetsLoaded) return;
  try {
    const response = await fetch("/api/providers/available");
    if (!response.ok) return;
    const data = await response.json();
    presets = data.providers || [];
    presetsLoaded = true;
    const freeRow = $("#preset-row-free");
    const paidRow = $("#preset-row-paid");
    freeRow.replaceChildren();
    paidRow.replaceChildren();
    for (const preset of presets) {
      const chip = buildPresetChip(preset);
      if ((preset.tier || "free") === "free") {
        freeRow.append(chip);
      } else {
        paidRow.append(chip);
      }
    }
    updatePreview();
  } catch {
    /* presets optional */
  }
}

async function detectModelsNow() {
  const base = $("#new-base").value.trim();
  const key = $("#new-token").value.trim();
  const providerId = $("#new-id").value.trim().toLowerCase();
  const tier = $("#new-tier").value || "free";
  const status = $("#detect-status");
  const box = $("#detected");
  const hasSavedKey = state.providers.some((p) => p.id === providerId && p.has_key);

  if (!base || (!key && !hasSavedKey && !["opencode", "openrouter", "fortytwo", "ollama"].includes(providerId))) {
    status.textContent = "Escribe la URL base y pega una API key para detectar modelos.";
    status.classList.add("error");
    return;
  }

  const button = $("#detect-models");
  button.disabled = true;
  button.textContent = "Detectando…";
  status.classList.remove("error");
  status.textContent = "Consultando el catálogo del proveedor…";

  const res = await postResult("/api/detect-models", {
    base_url: base,
    key,
    provider: providerId,
    include_paid: tier === "paid" || tier === "verify",
  });

  button.disabled = false;
  button.textContent = "Detectar modelos";
  $("#new-token").value = "";

  if (!res.ok) {
    status.textContent = res.error || "No se pudo detectar";
    status.classList.add("error");
    return;
  }

  const free = res.data.free || [];
  const verify = res.data.verify || [];
  const paid = res.data.paid || [];
  const rows = [...free, ...verify, ...paid];
  if (!rows.length) {
    status.textContent = `Se revisaron ${res.data.total} modelos sin candidatos nuevos. Puedes añadirlos manualmente abajo.`;
    box.hidden = true;
    return;
  }

  status.textContent = `${free.length} gratuitos, ${verify.length} por verificar y ${paid.length} de pago (de ${res.data.total}).`;
  box.replaceChildren();
  for (const model of rows.slice(0, 60)) {
    const label = el("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = model.status === "GRATIS";
    check.dataset.id = model.id;
    check.dataset.name = cleanModelName(model.name);
    check.dataset.context = model.context || "";
    check.dataset.pricing = model.pricing || (model.status === "GRATIS" ? "free" : "paid");
    const tagText = model.status === "GRATIS" ? "gratis" : (model.status === "PAGO" ? "pago" : "verificar");
    const tag = el("span", "tag" + (model.status === "GRATIS" ? " free" : ""), tagText);
    label.append(
      check,
      el("span", "", cleanModelName(model.name) + (model.context ? " · " + contextLabel(model.context) : "")),
      tag,
    );
    box.append(label);
  }
  box.hidden = false;
  syncDetected();
  box.onchange = syncDetected;
}

function syncDetected() {
  const existingLines = $("#new-models").value
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  const existingMap = new Map();
  for (const line of existingLines) {
    const id = line.split("|")[0]?.trim();
    if (id) existingMap.set(id, line);
  }
  for (const c of document.querySelectorAll("#detected input:checked")) {
    existingMap.set(
      c.dataset.id,
      `${c.dataset.id} | ${c.dataset.name} | ${c.dataset.context || ""}`,
    );
  }
  $("#new-models").value = [...existingMap.values()].join("\n");
}

function openModal(prefill) {
  $("#modal-title").textContent = prefill?.id ? `Configurar ${prefill.name || prefill.id}` : "Añadir proveedor";
  $("#new-id").value = prefill?.id || "";
  $("#new-name").value = prefill?.name || "";
  $("#new-base").value = prefill?.base_url || "";
  $("#new-tier").value = prefill?.tier || "free";
  $("#new-models").value = prefill?.models || "";
  $("#new-token").value = "";
  $("#detected").hidden = true;
  $("#detected").replaceChildren();
  $("#detect-status").textContent = "";
  $("#detect-status").classList.remove("error");
  updatePreview();
  loadPresets();
  modal.showModal();
  if (prefill?.autoDetectWithSavedKey) {
    detectModelsNow();
  } else {
    $("#new-id").focus();
  }
}

$("#toggle-add").addEventListener("click", () => openModal());
$("#modal-close").addEventListener("click", () => modal.close());
$("#modal-cancel").addEventListener("click", () => modal.close());
for (const input of [$("#new-id"), $("#new-name"), $("#new-base")]) {
  input.addEventListener("input", updatePreview);
}
$("#detect-models").addEventListener("click", detectModelsNow);

$("#provider-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const tier = $("#new-tier").value || "free";
  const defaultPricing = tier === "paid" ? "paid" : (tier === "verify" ? "verify" : "free");
  const lines = $("#new-models").value.split("\n").map((line) => line.trim()).filter(Boolean);
  const models = [];
  for (const line of lines) {
    const [id, name, context] = line.split("|").map((part) => part.trim());
    if (!id) continue;
    models.push({
      id,
      name: cleanModelName(name || id),
      context: parseContext(context),
      pricing: defaultPricing,
    });
  }
  if (!models.length && tier === "paid") {
    toast("Añade al menos un modelo");
    return;
  }
  const payload = {
    id: $("#new-id").value.trim().toLowerCase(),
    name: $("#new-name").value.trim(),
    base_url: $("#new-base").value.trim(),
    tier,
    models,
  };
  const button = $("#modal-save");
  button.disabled = true;
  const res = await postResult("/api/providers", payload);
  button.disabled = false;
  if (res.ok) {
    toast("Proveedor guardado");
    modal.close();
    await load();
  } else {
    toast(res.error || "Revisa los datos del proveedor");
  }
});

/* Provider Detail Inspection Modal */
const pdModal = $("#provider-detail-modal");
if (pdModal) {
  $("#pd-close").addEventListener("click", () => {
    state.activeProviderDetail = null;
    pdModal.close();
  });
  $("#pd-cancel").addEventListener("click", () => {
    state.activeProviderDetail = null;
    pdModal.close();
  });
  pdModal.addEventListener("close", () => {
    state.activeProviderDetail = null;
  });
}

function renderProviderDetailModal(prov) {
  if (!prov || !pdModal) return;
  const latestProv = (state.discoverData?.providers || []).find((p) => p.id === prov.id) || prov;
  state.activeProviderDetail = latestProv;

  const existing = existingProviderSet();
  const existingModels = existingModelSet();
  const alreadyProv = existing.has(latestProv.id);

  const logoFrame = createLogoFrame({
    src: "/logo/" + encodeURIComponent(latestProv.id) + ".svg",
    label: latestProv.name,
    tileMode: tileModeForProvider(latestProv.id),
    hasLogo: latestProv.has_logo !== false,
  });
  logoFrame.id = "pd-logo-frame";
  $("#pd-logo-frame").replaceWith(logoFrame);

  $("#pd-title").textContent = latestProv.name;
  $("#pd-quota").textContent = latestProv.quota_summary || tierLabel(latestProv.tier);
  $("#pd-note").textContent = latestProv.free_note || "";
  $("#pd-base-url").textContent = latestProv.base_url || "";

  const signup = $("#pd-signup");
  if (latestProv.signup && safeHttpsUrl(latestProv.signup)) {
    signup.href = latestProv.signup;
    signup.hidden = false;
  } else {
    signup.hidden = true;
  }

  const offered = latestProv.offered_models || latestProv.models || [];
  $("#pd-models-count").textContent = `${offered.length} modelos gratuitos ofrecidos`;

  const list = $("#pd-models-list");
  list.replaceChildren();
  for (const m of offered) {
    const row = el("div", "pd-model-row");
    const info = el("div", "pd-model-info");
    const logo = createLogoFrame({
      src: "/brand-logo/" + encodeURIComponent(m.id) + "?provider=" + encodeURIComponent(latestProv.id),
      fallbackSrc: "/logo/" + encodeURIComponent(latestProv.id) + ".svg",
      label: m.name,
      tileMode: tileModeForModel(m.id, latestProv.id),
      size: "sm",
    });

    const text = el("div", "pd-model-text");
    text.append(el("strong", "", cleanModelName(m.name)));
    text.append(el("span", "pd-model-id", m.id));

    const wfText = (m.workflows || []).slice(0, 3).map((w) => WORKFLOW_LABELS[w] || w).join(" · ");
    const metaParts = [tierLabel(m.pricing || latestProv.tier), contextLabel(m.context)];
    if (wfText) metaParts.push(wfText);
    if (m.supports_tools) metaParts.push("Tools");
    text.append(el("span", "pd-model-meta", metaParts.filter(Boolean).join(" · ")));

    if (m.use_case) {
      text.append(el("p", "pd-model-use", m.use_case));
    }
    info.append(logo, text);

    const isAdded = existingModels.has(`${latestProv.id}/${m.id}`);
    const addModelBtn = el("button", isAdded ? "ghost small" : "solid small", isAdded ? "En catálogo" : "Añadir modelo");
    addModelBtn.type = "button";
    addModelBtn.disabled = isAdded;
    addModelBtn.addEventListener("click", () => addDiscoveredModel({
      provider: latestProv.id,
      provider_name: latestProv.name,
      base_url: latestProv.base_url,
      id: m.id,
      name: m.name,
      context: m.context,
      pricing: m.pricing || latestProv.tier || "free",
      workflows: m.workflows,
    }, addModelBtn));

    row.append(info, addModelBtn);
    list.append(row);
  }

  const addProvBtn = $("#pd-add-provider");
  addProvBtn.textContent = alreadyProv ? "Proveedor en catálogo" : "Añadir proveedor";
  addProvBtn.className = alreadyProv ? "ghost" : "solid";
  addProvBtn.disabled = alreadyProv;
  addProvBtn.onclick = async () => {
    addProvBtn.disabled = true;
    const res = await postResult("/api/providers", {
      id: latestProv.id,
      name: latestProv.name,
      base_url: latestProv.base_url,
      tier: latestProv.tier || "free",
      models: latestProv.models || offered,
    });
    if (res.ok) {
      toast(`${latestProv.name} añadido. Configura tu API key en Proveedores.`);
      await load();
    } else {
      addProvBtn.disabled = false;
      toast(res.error || "No se pudo añadir el proveedor");
    }
  };
}

function openProviderDetail(prov) {
  if (!pdModal) return;
  renderProviderDetailModal(prov);
  if (!pdModal.open) pdModal.showModal();
}

/* Discover Agent & AI Magazine Radar */
function existingModelSet() {
  const set = new Set();
  for (const p of state.providers) {
    for (const m of p.models) set.add(`${p.id}/${m.modelId}`);
  }
  return set;
}

function existingProviderSet() {
  return new Set(state.providers.map((p) => p.id));
}

async function addDiscoveredModel(modelObj, triggerBtn) {
  triggerBtn.disabled = true;
  const res = await postResult("/api/models", {
    provider: modelObj.provider,
    model: {
      id: modelObj.id,
      name: modelObj.name,
      context: modelObj.context,
      pricing: modelObj.pricing || "free",
      workflows: modelObj.workflows,
    },
  });
  if (res.ok) {
    toast(`${modelObj.name} añadido al catálogo`);
    triggerBtn.textContent = "En catálogo";
    triggerBtn.className = "ghost small";
    await load();
    return;
  }
  if (res.data && res.data.error_code === "provider_unknown") {
    const provRes = await postResult("/api/providers", {
      id: modelObj.provider,
      name: modelObj.provider_name || modelObj.provider,
      base_url: modelObj.base_url || "https://openrouter.ai/api/v1",
      tier: "free",
      models: [{
        id: modelObj.id,
        name: modelObj.name,
        context: modelObj.context,
        pricing: "free",
        workflows: modelObj.workflows,
      }],
    });
    if (provRes.ok) {
      toast(`${modelObj.provider_name} y ${modelObj.name} añadidos`);
      triggerBtn.textContent = "En catálogo";
      triggerBtn.className = "ghost small";
      await load();
      return;
    }
  }
  triggerBtn.disabled = false;
  toast(res.error || "No se pudo añadir");
}

function renderDiscoverProviders() {
  const wrap = $("#discover-providers");
  const countEl = $("#discover-providers-count");
  if (!wrap) return;
  wrap.replaceChildren();
  const list = state.discoverData?.providers || [];
  const existing = existingProviderSet();
  const pendingFree = list.filter((p) => !existing.has(p.id) && p.tier === "free").length;
  countEl.textContent = pendingFree > 0
    ? t(`${pendingFree} gratuitos por añadir`, `${pendingFree} free to add`)
    : t(`${list.length} proveedores monitoreados`, `${list.length} monitored providers`);

  if (!list.length) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", t("Radar de proveedores", "Provider radar")),
      el("p", "", t("Pulsa «Actualizar radar» para buscar nuevos proveedores gratuitos.", "Press \"Refresh radar\" to look for new free providers.")),
    );
    wrap.append(empty);
    return;
  }

  for (const prov of list) {
    const already = existing.has(prov.id);
    const offered = prov.offered_models || prov.models || [];
    const card = el("article", "disc-prov-card");
    const head = el("div", "disc-prov-head");
    const left = el("div", "disc-prov-left");
    const logo = createLogoFrame({
      src: "/logo/" + encodeURIComponent(prov.id) + ".svg",
      label: prov.name,
      tileMode: tileModeForProvider(prov.id),
      size: "sm",
      hasLogo: prov.has_logo !== false,
    });
    const text = el("div");
    text.append(el("strong", "", prov.name));
    const quotaText = state.lang === "en" ? (prov.quota_summary_en || prov.quota_summary) : prov.quota_summary;
    const kicker = el("span", `disc-prov-kicker ${prov.tier === "verify" ? "verify" : "free"}`, quotaText || tierLabel(prov.tier));
    text.append(kicker);
    left.append(logo, text);
    head.append(left);

    if (prov.signup && safeHttpsUrl(prov.signup)) {
      const link = el("a", "link-btn", "Web ↗");
      link.href = prov.signup;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      head.append(link);
    }

    card.append(head);
    const noteText = state.lang === "en" ? (prov.free_note_en || prov.free_note) : prov.free_note;
    card.append(el("p", "disc-prov-note", noteText || ""));
    const trackerMeta = prov.tracker || {};
    const trackerBits = [];
    if (trackerMeta.models_total) trackerBits.push(`${trackerMeta.models_total} modelos en tracker`);
    if (trackerMeta.max_context) trackerBits.push(`ctx ${trackerMeta.max_context}`);
    if (trackerMeta.access) trackerBits.push(`acceso: ${trackerMeta.access}`);
    if (trackerMeta.rate_limit) trackerBits.push(trackerMeta.rate_limit);
    if ((trackerMeta.modalities || []).length) trackerBits.push(trackerMeta.modalities.join(", "));
    if (trackerBits.length) card.append(el("span", "nov-note", trackerBits.join(" · ")));

    if (offered.length) {
      const preview = el("div", "disc-prov-models-preview");
      preview.append(el("strong", "", t(`Modelos ofrecidos (${offered.length})`, `Offered models (${offered.length})`)));
      const names = offered.slice(0, 3).map((m) => cleanModelName(m.name)).join(" · ");
      const more = offered.length > 3 ? t(` +${offered.length - 3} más`, ` +${offered.length - 3} more`) : "";
      preview.append(el("span", "disc-prov-models-list", names + more));
      card.append(preview);
    }

    const foot = el("div", "disc-prov-foot");
    const inspectBtn = el("button", "ghost small", t(`Ver modelos (${offered.length})`, `View models (${offered.length})`));
    inspectBtn.type = "button";
    inspectBtn.addEventListener("click", () => openProviderDetail(prov));

    const btn = el("button", already ? "ghost small" : "solid small", already ? t("En catálogo", "In catalog") : t("Añadir", "Add"));
    btn.type = "button";
    btn.disabled = already;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      const res = await postResult("/api/providers", {
        id: prov.id,
        name: prov.name,
        base_url: prov.base_url,
        tier: prov.tier || "free",
        models: prov.models || offered,
      });
      if (res.ok) {
        toast(t(`${prov.name} añadido. Configura tu API key en Proveedores.`, `${prov.name} added. Set your API key under Providers.`));
        await load();
      } else {
        btn.disabled = false;
        toast(res.error || t("No se pudo añadir el proveedor", "The provider could not be added"));
      }
    });

    const actWrap = el("div", "disc-prov-foot-actions");
    actWrap.append(inspectBtn, btn);
    foot.append(actWrap);
    card.append(foot);
    wrap.append(card);
  }
}

function renderDiscoverModels() {
  const box = $("#discover-results");
  if (!box) return;
  box.replaceChildren();
  const data = state.discoverData;
  if (!data) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", t("Escaneando modelos gratuitos…", "Scanning free models…")),
      el("p", "", t("Consultando OpenCode Zen, OpenRouter :free y Hugging Face Open Source.", "Querying OpenCode Zen, OpenRouter :free, and Hugging Face Open Source.")),
    );
    box.append(empty);
    return;
  }

  const existing = existingModelSet();
  const all = data.candidates || [];
  const filtered = all.filter((c) => {
    if (state.discoverFilter === "all") return true;
    if (state.discoverFilter === "new") return Boolean(c.is_new);
    return (c.workflows || []).includes(state.discoverFilter);
  });

  $("#discover-count").textContent = t(
    `${filtered.length} modelos gratuitos listados (${all.filter((c) => c.is_new).length} recientes)`,
    `${filtered.length} free models listed (${all.filter((c) => c.is_new).length} recent)`,
  );

  if (!filtered.length) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", t("Sin modelos para este filtro", "No models match this filter")),
      el("p", "", (data.errors || []).join(" · ") || t("Prueba otro filtro o pulsa «Actualizar radar».", "Try another filter or press \"Refresh radar\".")),
    );
    box.append(empty);
    return;
  }

  for (const candidate of filtered) {
    const row = el("div", "result");
    const left = el("div", "result-left");
    const logo = createLogoFrame({
      src: "/brand-logo/" + encodeURIComponent(candidate.id) + "?provider=" + encodeURIComponent(candidate.provider),
      fallbackSrc: "/logo/" + encodeURIComponent(candidate.provider) + ".svg",
      label: candidate.name,
      tileMode: tileModeForModel(candidate.id, candidate.provider),
    });

    const info = el("div");
    info.append(el("strong", "", candidate.name));
    const meta = el("div", "result-meta");
    if (candidate.is_new) {
      meta.append(el("span", "new-mark", "Reciente"));
      meta.append(document.createTextNode(" · "));
    }
    const metaParts = [candidate.source_label || candidate.provider_name, "Gratis $0", contextLabel(candidate.context)];
    const wfNames = (candidate.workflows || []).slice(0, 2).map((w) => WORKFLOW_LABELS[w] || w);
    if (wfNames.length) metaParts.push(wfNames.join(" · "));
    if (candidate.released_at) metaParts.push(candidate.released_at);
    meta.append(document.createTextNode(metaParts.join(" · ")));
    info.append(meta);
    info.append(el("code", "", candidate.id));
    left.append(logo, info);

    const alreadyAdded = existing.has(`${candidate.provider}/${candidate.id}`);
    const add = el("button", alreadyAdded ? "ghost small" : "solid small", alreadyAdded ? "En catálogo" : "Añadir");
    add.type = "button";
    add.disabled = alreadyAdded;
    add.addEventListener("click", () => addDiscoveredModel(candidate, add));
    row.append(left, add);
    box.append(row);
  }
}

async function runDiscover(forceNotify = true) {
  const btn = $("#run-discover");
  const statusEl = $("#radar-status");
  const scannedEl = $("#radar-scanned");
  state.discoverLoading = true;
  if (btn) {
    btn.disabled = true;
    btn.textContent = t("Consultando…", "Scanning…");
  }
  if (statusEl) {
    statusEl.textContent = t(
      "Escaneando fuentes en paralelo. Puedes seguir usando el panel; el resultado aparece al terminar.",
      "Scanning sources in parallel. Keep using the panel; results appear when the scan finishes.",
    );
  }
  if (!state.discoverData) renderDiscoverModels();

  // Read quietly from cache on first visit; force a fresh scan only on click.
  const path = forceNotify ? "/api/discover?refresh=1" : "/api/discover";
  const res = await postResult(path, { refresh: Boolean(forceNotify) });
  state.discoverLoading = false;
  state.discoverLoaded = true;
  if (btn) {
    btn.disabled = false;
    btn.textContent = t("Actualizar radar", "Refresh radar");
  }

  if (!res.ok) {
    if (statusEl) statusEl.textContent = t("No se pudo completar el escaneo.", "The scan could not be completed.");
    $("#discover-count").textContent = t("No se pudo completar el escaneo", "The scan could not be completed");
    if (forceNotify) toast(res.error || t("Error consultando catálogos", "Error while querying catalogs"));
    return;
  }

  state.discoverData = res.data;
  renderDiscoverProviders();
  renderDiscoverModels();
  renderSources(res.data.sources || []);
  const total = (res.data.candidates || []).length;
  if (statusEl) {
    const failed = (res.data.source_status || []).filter((s) => !s.ok);
    const detail = failed.length
      ? t(` Fuentes con error: ${failed.map((s) => s.name).join(", ")}.`, ` Sources with errors: ${failed.map((s) => s.name).join(", ")}.`)
      : "";
    statusEl.textContent = t(
      `Radar actualizado: ${total} modelos gratuitos detectados.${detail}`,
      `Radar updated: ${total} free models detected.${detail}`,
    );
  }
  if (scannedEl) {
    const stamp = res.data.scanned_at ? new Date(res.data.scanned_at) : new Date();
    const time = stamp.toLocaleTimeString(state.lang === "en" ? "en-US" : "es-MX", { hour: "2-digit", minute: "2-digit" });
    scannedEl.textContent = t(`Última lectura ${time}`, `Last scan ${time}`);
  }
  if (forceNotify) {
    toast(
      t(
        `Radar actualizado: ${total} modelos gratuitos`,
        `Radar updated: ${total} free models`,
      ),
    );
  }
}

const NEWS_CAT_LABELS_I18N = {
  es: {
    free_models: "Modelos Gratis y Open Source",
    coding_agents: "Agentes y By Code",
    vibecoding: "Vibecoding y UI",
    github_builds: "GitHub y Productos IA",
    genai_marketing: "GenAI, Marketing e Ideas",
    budgets: "Cuotas y Proveedores",
    local_models: "Modelos Locales (en tu máquina)",
    homelab: "Homelab y Comunidad",
  },
  en: {
    free_models: "Free & Open Source Models",
    coding_agents: "Coding Agents & CLI",
    vibecoding: "Vibecoding & UI",
    github_builds: "GitHub & AI Builds",
    genai_marketing: "GenAI, Marketing & Ideas",
    budgets: "Quotas & Providers",
  },
};

const MEDIA_TYPE_EN = {
  "Artículo": "Article",
  "Modelo Gratis": "Free Model",
  "Cuotas": "Quotas",
  "Revista": "Magazine",
  "Foro": "Forum",
};

function renderNews() {
  const tabs = $("#news-categories");
  const feed = $("#news-feed");
  const metaEl = $("#news-meta");
  if (!tabs || !feed) return;
  tabs.replaceChildren();
  feed.replaceChildren();

  const cats = state.newsData?.categories || state.newsCategories || [
    { id: "all", label: "Portada", label_en: "Front Page" },
    { id: "free_models", label: "Modelos Gratis y Open Source", label_en: "Free & Open Source Models" },
    { id: "coding_agents", label: "Agentes y By Code", label_en: "Coding Agents & CLI" },
    { id: "vibecoding", label: "Vibecoding y UI", label_en: "Vibecoding & UI" },
    { id: "github_builds", label: "GitHub y Productos IA", label_en: "GitHub & AI Builds" },
    { id: "genai_marketing", label: "GenAI, Marketing e Ideas", label_en: "GenAI, Marketing & Ideas" },
    { id: "budgets", label: "Cuotas y Proveedores", label_en: "Quotas & Providers" },
  ];

  for (const cat of cats) {
    const catLabel = state.lang === "en" ? (cat.label_en || NEWS_CAT_LABELS_I18N.en[cat.id] || cat.label) : cat.label;
    const btn = el("button", "wf-tab" + (cat.id === state.newsCategory ? " active" : ""), catLabel);
    btn.type = "button";
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", String(cat.id === state.newsCategory));
    btn.addEventListener("click", () => {
      state.newsCategory = cat.id;
      renderNews();
    });
    tabs.append(btn);
  }

  if (!state.newsData) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", t("Cargando revista IA SELVA…", "Loading SELVA AI Magazine…")),
      el("p", "", t("Consultando YouTube, Reddit, Gizmodo, Hugging Face, GitHub, OpenCode y OpenRouter.", "Fetching YouTube, Reddit, Gizmodo, Hugging Face, GitHub, OpenCode, and OpenRouter.")),
    );
    feed.append(empty);
    return;
  }

  const allItems = state.newsData.items || [];
  const filtered = state.newsCategory === "all"
    ? allItems
    : allItems.filter((item) => item.category === state.newsCategory);

  if (metaEl && state.newsData.updated_at) {
    const dateStr = state.newsData.updated_at.slice(0, 10);
    metaEl.textContent = t(
      `Edición (${dateStr}) · ${filtered.length} historias de YouTube, Reddit, GitHub, Gizmodo y Open Source`,
      `Edition (${dateStr}) · ${filtered.length} stories from YouTube, Reddit, GitHub, Gizmodo & Open Source`,
    );
  } else if (metaEl) {
    metaEl.textContent = t(
      "Lanzamientos de modelos, agentes CLI y cambios de cuotas relevantes para el uso diario de SELVA.",
      "Model launches, CLI agents, and quota updates relevant for daily SELVA use.",
    );
  }

  if (!filtered.length) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", t("Sin historias en esta sección", "No stories in this section")),
      el("p", "", t("Selecciona «Portada» o pulsa «Actualizar noticias».", "Select «Front Page» or click «Refresh news».")),
    );
    feed.append(empty);
    return;
  }

  const existing = existingModelSet();
  const catMap = NEWS_CAT_LABELS_I18N[state.lang] || NEWS_CAT_LABELS_I18N.es;
  filtered.forEach((item, idx) => {
    const itemTitle = state.lang === "en" ? (item.title_en || item.title) : (item.title_es || item.title);
    const itemSummary = state.lang === "en" ? (item.summary_en || item.summary) : (item.summary_es || item.summary);
    const card = el("article", idx === 0 ? "news-item featured" : "news-item");
    const safeHref = safeHttpsUrl(item.url);

    const coverSrc = item.image && (item.image.startsWith("/") || safeHttpsUrl(item.image))
      ? item.image
      : (item.fallback_image || "/covers/open_models.jpg");
    const fallbackSrc = item.fallback_image || "/covers/open_models.jpg";

    const coverWrap = document.createElement(safeHref ? "a" : "div");
    coverWrap.className = "news-cover-link";
    if (safeHref) {
      coverWrap.href = safeHref;
      coverWrap.target = "_blank";
      coverWrap.rel = "noopener noreferrer";
    }
    const img = document.createElement("img");
    img.className = "news-cover";
    img.alt = itemTitle || "";
    img.loading = idx === 0 ? "eager" : "lazy";
    img.referrerPolicy = "no-referrer";
    img.src = coverSrc;
    img.onerror = () => {
      if (img.src !== location.origin + fallbackSrc) {
        img.src = fallbackSrc;
      }
    };
    coverWrap.append(img);
    card.append(coverWrap);

    const content = el("div", "news-content");
    const body = el("div", "news-body");

    const kicker = el("div", "news-kicker");
    const catCls = item.category === "coding_agents"
      ? "cat-agents"
      : (item.category === "budgets"
        ? "cat-budgets"
        : (item.category === "github_builds"
          ? "cat-github"
          : (item.category === "genai_marketing" ? "cat-genai" : "")));
    kicker.append(el("span", `news-cat ${catCls}`.trim(), catMap[item.category] || item.category));
    const tail = [item.source, item.published_at].filter(Boolean).join(" · ");
    if (tail) kicker.append(document.createTextNode(" · " + tail));
    body.append(kicker);

    if (safeHref) {
      const link = el("a", "news-title-link", itemTitle);
      link.href = safeHref;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      body.append(link);
    } else {
      body.append(el("strong", "news-title-link", itemTitle));
    }

    if (itemSummary) {
      body.append(el("p", "news-summary", itemSummary));
    }

    const actions = el("div", "news-actions");
    const mediaLabel = state.lang === "en" ? (MEDIA_TYPE_EN[item.media_type] || item.media_type || "Editorial") : (item.media_type || "Editorial");
    actions.append(el("span", "news-media-label", mediaLabel));

    if (item.action_model) {
      const am = item.action_model;
      const already = existing.has(`${am.provider}/${am.id}`);
      const addBtn = el("button", already ? "ghost small" : "solid small", already ? t("En catálogo", "In catalog") : t("Añadir modelo", "Add model"));
      addBtn.type = "button";
      addBtn.disabled = already;
      addBtn.addEventListener("click", () => addDiscoveredModel(am, addBtn));
      actions.append(addBtn);
    } else if (safeHref) {
      const readLink = el("a", "link-btn", item.media_type === "YouTube" ? t("Ver video ↗", "Watch video ↗") : t("Abrir ↗", "Open ↗"));
      readLink.href = safeHref;
      readLink.target = "_blank";
      readLink.rel = "noopener noreferrer";
      actions.append(readLink);
    }

    content.append(body, actions);
    card.append(content);
    feed.append(card);
  });
}

async function loadNews(force = false) {
  const btn = $("#refresh-news");
  state.newsLoading = true;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Actualizando…";
  }
  if (!state.newsData) renderNews();
  try {
    const response = await fetch(force ? "/api/news?refresh=1" : "/api/news", { headers: { Accept: "application/json" } });
    if (response.ok) {
      state.newsData = await response.json();
      state.newsLoaded = true;
      if (force) toast("Revista IA actualizada");
    }
  } catch {
    /* keep existing state */
  } finally {
    state.newsLoading = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Actualizar noticias";
    }
    renderNews();
  }
}

$("#run-discover").addEventListener("click", () => {
  runDiscover(true);
  loadNews(true);
});

$("#refresh-news").addEventListener("click", () => loadNews(true));

async function loadYoutubeChannels() {
  try {
    const response = await fetch("/api/youtube/channels", { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const data = await response.json();
    state.youtubeChannels = data.channels || [];
    state.youtubeLoaded = true;
    renderYoutubeChannels();
  } catch {
    /* keep previous list */
  }
}

function renderYoutubeChannels() {
  const list = $("#yt-list");
  if (!list) return;
  list.replaceChildren();
  for (const ch of state.youtubeChannels) {
    const item = document.createElement("li");
    const info = document.createElement("span");
    const link = document.createElement("a");
    link.href = ch.url || "#";
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = ch.name || ch.handle || ch.channel_id;
    info.append(link);
    if (ch.handle) info.append(" ", el("small", "", ch.handle));
    if (!ch.custom) info.append(" ", el("small", "", " · incluido"));
    item.append(info);
    if (ch.custom) {
      const del = document.createElement("button");
      del.type = "button";
      del.className = "ghost";
      del.textContent = "Quitar";
      del.addEventListener("click", async () => {
        const res = await postResult("/api/youtube/channels/remove", { channel_id: ch.channel_id });
        if (!res.ok) {
          $("#yt-status").textContent = res.error || "No se pudo quitar el canal";
          return;
        }
        state.youtubeChannels = res.data.channels || [];
        renderYoutubeChannels();
        $("#yt-status").textContent = `Canal quitado: ${res.data.removed || ""}`;
        loadNews(true);
      });
      item.append(del);
    }
    list.append(item);
  }
}

if ($("#yt-add")) {
  $("#yt-add").addEventListener("click", async () => {
    const input = $("#yt-url");
    const status = $("#yt-status");
    const value = (input.value || "").trim();
    if (!value) {
      status.textContent = "Pega el enlace o @handle del canal";
      return;
    }
    const btn = $("#yt-add");
    btn.disabled = true;
    status.textContent = "Buscando el canal en YouTube…";
    const res = await postResult("/api/youtube/channels", { url: value });
    btn.disabled = false;
    if (!res.ok) {
      status.textContent = res.error || "No se pudo añadir el canal";
      return;
    }
    input.value = "";
    state.youtubeChannels = res.data.channels || [];
    renderYoutubeChannels();
    status.textContent = res.data.added
      ? `Canal añadido: ${res.data.channel.name}. Sus videos nuevos apareceran al actualizar Novedades.`
      : `Ese canal ya estaba en la lista: ${res.data.channel.name}.`;
    if (res.data.added) loadNews(true);
  });
}

function novStatusClass(status) {
  if (status === "catalogo publico") return "free";
  if (status === "en el catalogo") return "added";
  return "verify";
}

function novEsc(str) {
  return el("span", "", String(str == null ? "" : str));
}

function renderNovedades() {
  const data = state.novedadesData;
  const syncWrap = $("#novedades-sync");
  const provWrap = $("#novedades-providers");
  const findWrap = $("#novedades-findings");
  if (!syncWrap || !provWrap || !findWrap) return;
  syncWrap.replaceChildren();
  provWrap.replaceChildren();
  findWrap.replaceChildren();
  if (!data) {
    syncWrap.append(el("p", "empty-box", "Pulsa «Actualizar detección» para sondear trackers y catálogos."));
    return;
  }

  const sync = data.sync || {};
  const audit = data.audit || {};
  const statusLabel = sync.run_status || audit.run_status || "sin datos";
  const statusClass = statusLabel === "ok" ? "free" : (statusLabel === "partial" ? "verify" : "verify");
  const syncLine = el("div", "disc-prov-card nov-sync-card");
  const syncHead = el("div", "disc-prov-head");
  const syncText = el("div");
  syncText.append(
    el("strong", "", `Sincronización automática: ${statusLabel}`),
    el("span", "disc-prov-kicker " + statusClass, sync.last_run_at || audit.ran_at || "nunca corrido"),
  );
  syncHead.append(syncText);
  syncLine.append(syncHead);
  const providers = sync.providers || {};
  const changed = Object.entries(providers).filter(([, r]) => (r.added || []).length || (r.retired || []).length);
  if (changed.length) {
    const rows = el("ul", "nov-list");
    for (const [pid, r] of changed.slice(0, 8)) {
      rows.append(el("li", "", `${pid}: +${(r.added || []).length} nuevos, -${(r.retired || []).length} retirados`));
    }
    syncLine.append(rows);
  }
  const probes = data.probes || [];
  if (probes.length) {
    const probeRows = el("ul", "nov-list");
    for (const p of probes.slice(0, 6)) {
      probeRows.append(el("li", "", `sonda ${p.model}: ${p.verdict}${p.error ? " (" + p.error + ")" : ""}`));
    }
    syncLine.append(probeRows);
  }
  syncWrap.append(syncLine);

  const topModels = (data.trackers && data.trackers.top_models) || [];
  if (topModels.length) {
    const top = el("article", "disc-prov-card");
    const topHead = el("div", "disc-prov-head");
    const topText = el("div");
    topText.append(el("strong", "", "Top modelos gratis por uso semanal"));
    topText.append(el("span", "disc-prov-kicker free", "freellm.net · referencia"));
    topHead.append(topText);
    top.append(topHead);
    const topList = el("ul", "nov-list");
    for (const model of topModels.slice(0, 8)) {
      const li = el("li");
      const link = el("a", "nov-link", model.name);
      const url = safeHttpsUrl(model.url);
      if (url) {
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
      li.append(link, el("span", "nov-note", ` · ${model.provider} · ${model.context || "ctx n/d"} · ${model.weekly_usage || ""}`));
      topList.append(li);
    }
    top.append(topList);
    provWrap.append(top);
  }

  const candidates = (data.trackers && data.trackers.candidates) || [];
  if (!candidates.length) {
    provWrap.append(el("p", "empty-box", "Sin candidatos de trackers todavía."));
  } else {
    for (const cand of candidates.slice(0, 24)) {
      const card = el("article", "disc-prov-card");
      const head = el("div", "disc-prov-head");
      const text = el("div");
      text.append(el("strong", "", cand.name));
      text.append(el("span", `disc-prov-kicker ${novStatusClass(cand.status)}`, cand.status || "revisar"));
      if (cand.quota) text.append(el("span", "nov-note", cand.quota));
      head.append(text);
      card.append(head);
      card.append(el("code", "nov-url", cand.base_url));
      if (cand.notes) card.append(el("span", "nov-note", cand.notes));
      const meta = cand.meta || {};
      const bits = [];
      if (meta.models_total) bits.push(`${meta.models_total} modelos`);
      if (meta.max_context) bits.push(`ctx ${meta.max_context}`);
      if (meta.access) bits.push(`acceso: ${meta.access}`);
      if (meta.rate_limit) bits.push(meta.rate_limit);
      if ((meta.modalities || []).length) bits.push(meta.modalities.join(", "));
      if (bits.length) card.append(el("span", "nov-note", bits.join(" · ")));
      if (meta.description) card.append(el("span", "nov-note", meta.description));
      if ((meta.models || []).length) {
        const list = el("ul", "nov-list");
        for (const model of meta.models.slice(0, 4)) {
          const parts = [model.id];
          if (model.context) parts.push("ctx " + model.context);
          if (model.max_output) parts.push("salida " + model.max_output);
          if ((model.modalities || []).length) parts.push(model.modalities.join(", "));
          if (model.rate_limit) parts.push(model.rate_limit);
          const li = el("li");
          const url = safeHttpsUrl(model.url);
          if (url) {
            const link = el("a", "nov-link", model.id);
            link.href = url;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            li.append(link);
            parts.shift();
            li.append(el("span", "nov-note", " · " + parts.join(" · ")));
          } else {
            li.textContent = parts.join(" · ");
          }
          list.append(li);
        }
        if (meta.extra_models) list.append(el("li", "nov-note", `+${meta.extra_models} modelos más en la referencia`));
        card.append(list);
      }
      const metaLinks = el("div", "nov-links");
      for (const [label, raw] of [["Obtener clave", meta.key_url], ["Referencia", meta.reference_url]]) {
        const url = safeHttpsUrl(raw);
        if (!url) continue;
        const a = el("a", "nov-link", label);
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        metaLinks.append(a);
      }
      if (metaLinks.childNodes.length) card.append(metaLinks);
      const sources = (cand.sources || []).join(", ");
      if (sources) card.append(el("span", "nov-note", "Fuente: " + sources));
      provWrap.append(card);
    }
  }

  const findings = (data.findings && data.findings.items) || [];
  if (!findings.length) {
    findWrap.append(el("p", "empty-box", "Sin hallazgos del barrido semanal todavía."));
  } else {
    for (const f of findings.slice(0, 24)) {
      const card = el("article", "disc-prov-card");
      const head = el("div", "disc-prov-head");
      const text = el("div");
      text.append(el("strong", "", f.name || f.id || "hallazgo"));
      const tagClass = f.status === "GRATIS" ? "free" : "verify";
      text.append(el("span", `disc-prov-kicker ${tagClass}`, f.status || "VERIFICAR"));
      head.append(text);
      card.append(head);
      if (f.base_url) card.append(el("code", "nov-url", f.base_url));
      if (f.summary) card.append(el("span", "nov-note", f.summary));
      if (f.warning) card.append(el("span", "nov-note nov-warning", "Advertencia: " + f.warning));
      if ((f.evidence || []).length) {
        const links = el("div", "nov-links");
        for (const url of f.evidence.slice(0, 3)) {
          const a = el("a", "nov-link", "evidencia");
          a.href = url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          links.append(a);
        }
        card.append(links);
      }
      findWrap.append(card);
    }
  }
}

async function loadNovedades(force = false) {
  const btn = $("#refresh-novedades");
  state.novedadesLoading = true;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Detectando…";
  }
  try {
    const response = await fetch(force ? "/api/novedades?refresh=1" : "/api/novedades", { headers: { Accept: "application/json" } });
    if (response.ok) {
      state.novedadesData = await response.json();
      state.novedadesLoaded = true;
      if (force) toast("Detección actualizada");
    }
  } catch {
    /* keep existing state */
  } finally {
    state.novedadesLoading = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Actualizar detección";
    }
    renderNovedades();
  }
}

$("#refresh-novedades").addEventListener("click", () => loadNovedades(true));

for (const btn of document.querySelectorAll(".disc-filter-btn")) {
  btn.addEventListener("click", () => {
    for (const other of document.querySelectorAll(".disc-filter-btn")) {
      other.classList.toggle("active", other === btn);
    }
    state.discoverFilter = btn.dataset.discFilter || "all";
    renderDiscoverModels();
  });
}

function renderSources(list) {
  const container = $("#sources");
  if (!container) return;
  container.replaceChildren();

  const grouped = new Map();
  for (const source of list || []) {
    const safeUrl = safeHttpsUrl(source.url);
    if (!safeUrl) continue;
    const groupName = source.group || "Otras fuentes";
    if (!grouped.has(groupName)) grouped.set(groupName, []);
    grouped.get(groupName).push({ name: source.name, url: safeUrl });
  }

  for (const [groupTitle, entries] of grouped.entries()) {
    const box = el("section", "source-group");
    box.append(el("h3", "source-group-title", groupTitle));
    const ul = el("ul", "sources");
    for (const entry of entries) {
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.href = entry.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = entry.name + " ↗";
      li.append(link);
      ul.append(li);
    }
    box.append(ul);
    container.append(box);
  }
}

/* Hardware Analyzer & Local Open Source Models */

async function loadHardware(forceToast = false) {
  const btn = $("#hw-refresh-btn");
  state.hardwareLoading = true;
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/hardware", { headers: { Accept: "application/json" } });
    if (res.ok) {
      state.hardwareData = await res.json();
      state.hardwareLoaded = true;
      state.hardwarePreset = "auto";
      if (forceToast) toast("Hardware reanalizado");
    }
  } catch {
    /* ignore */
  } finally {
    state.hardwareLoading = false;
    if (btn) btn.disabled = false;
    renderHardware();
  }
}

async function simulateHardware(presetId, ramGb, unifiedMemory) {
  const res = await postResult("/api/hardware/recommend", {
    ram_gb: ramGb,
    unified_memory: unifiedMemory,
  });
  if (res.ok) {
    state.hardwareData = res.data;
    state.hardwarePreset = presetId;
    renderHardware();
  } else {
    toast(res.error || "No se pudo simular ese perfil");
  }
}

function renderHardware() {
  const data = state.hardwareData;
  const statsEl = $("#hw-stats");
  const presetsEl = $("#hw-preset-group");
  const grid = $("#hw-models-grid");
  const addOllamaBtn = $("#hw-add-ollama");
  if (!statsEl || !presetsEl || !grid) return;

  const existingProvs = existingProviderSet();
  const hasOllama = existingProvs.has("ollama");
  if (addOllamaBtn) {
    addOllamaBtn.textContent = hasOllama ? "Ollama en catálogo" : "Añadir Ollama local";
    addOllamaBtn.className = hasOllama ? "ghost" : "solid";
    addOllamaBtn.disabled = hasOllama;
  }

  if (!data) {
    $("#hw-host-summary").textContent = "Analizando equipo local…";
    return;
  }

  const host = data.host || {};
  const rec = data.recommendation || {};
  const isSim = Boolean(data.simulated);
  const ramVal = rec.ram_gb || host.ram_gb || 16;

  $("#hw-host-summary").textContent = isSim
    ? `Simulando perfil de ${ramVal} GB RAM · Equipo real: ${host.os || ""} (${host.ram_gb || "?"} GB)`
    : `${host.os || "Local"} · ${host.profile_label || ""}`;

  if (rec.api_first_advice) {
    $("#hw-api-advice").textContent = rec.api_first_advice;
  }
  if (rec.tier_summary) {
    $("#hw-tier-summary").textContent = `${rec.tier_summary} (Presupuesto seguro para modelo: ~${rec.usable_gb || "?"} GB)`;
  }

  statsEl.replaceChildren();
  const statItems = [
    ["Sistema y CPU", `${host.os || "—"} · ${host.cpu || "Estándar"} (${host.cores || 4} núcleos)`],
    ["Memoria objetivo", `${ramVal} GB RAM${rec.unified_memory ? " unificada" : ""} (~${rec.usable_gb || "?"} GB libres)`],
    ["Aceleración GPU", host.gpu_name ? `${host.gpu_name}${host.vram_gb ? " (" + host.vram_gb + " GB)" : ""}` : "CPU / Memoria compartida"],
    ["Runtimes locales", host.ollama_running ? `Ollama activo (${(host.ollama_models || []).length} modelos)` : (host.ollama_installed ? "Ollama instalado (inactivo)" : "Ollama no detectado aún")],
  ];
  for (const [k, v] of statItems) {
    const box = el("div", "hw-stat");
    box.append(el("span", "", k), el("strong", "", v));
    statsEl.append(box);
  }

  presetsEl.replaceChildren();
  for (const preset of rec.presets || []) {
    const btn = el("button", "seg-btn" + (state.hardwarePreset === preset.id ? " active" : ""), preset.label);
    btn.type = "button";
    btn.addEventListener("click", () => {
      if (preset.id === "auto") {
        loadHardware(false);
      } else {
        simulateHardware(preset.id, preset.ram_gb, Boolean(preset.unified_memory));
      }
    });
    presetsEl.append(btn);
  }

  const allModels = rec.models || [];
  const filtered = allModels.filter((m) => {
    if (state.hardwareFitFilter === "optimal") return m.fit === "optimal";
    if (state.hardwareFitFilter === "usable") return m.fit === "optimal" || m.fit === "tight";
    return true;
  });

  $("#hw-models-count").textContent = `${filtered.length} modelos mostrados · ${rec.optimal_count || 0} fluidos en ${ramVal} GB RAM`;

  grid.replaceChildren();
  if (!filtered.length) {
    const empty = el("div", "empty-box");
    empty.append(
      el("strong", "", "Ningún modelo en este filtro de memoria"),
      el("p", "", "Prueba «Todos» o aumenta la RAM simulada; recuerda que las APIs gratuitas no dependen de tu RAM local."),
    );
    grid.append(empty);
    return;
  }

  for (const m of filtered) {
    const card = el("article", `hw-model-card fit-${m.fit}`);
    const head = el("div", "hw-model-head");
    const left = el("div", "hw-model-left");
    const logo = createLogoFrame({
      src: "/brand-logo/" + encodeURIComponent(m.id),
      fallbackSrc: "/logo/ollama.svg",
      label: m.name,
      tileMode: tileModeForModel(m.id, "ollama"),
      size: "sm",
    });
    const text = el("div");
    text.append(
      el("strong", "", m.name),
      el("span", "hw-model-specs", `${m.params} · ${m.quant} · ~${m.ram_gb} GB RAM · ${contextLabel(m.context)}`),
    );
    left.append(logo, text);
    const fitBadge = el("span", `hw-fit-label ${m.fit}`, m.installed ? `${m.fit_label} · Instalado` : m.fit_label);
    head.append(left, fitBadge);

    card.append(head);
    card.append(el("p", "provider-note", m.use_case));
    if (m.api_note) {
      card.append(el("p", "hw-api-note", m.api_note));
    }

    const foot = el("div", "hw-model-foot");
    foot.append(el("code", "", m.pull_cmd));
    const copyBtn = el("button", "ghost small", "Copiar pull");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", async () => {
      if (await copyText(m.pull_cmd)) toast(`Comando copiado: ${m.pull_cmd}`);
    });
    foot.append(copyBtn);
    card.append(foot);
    grid.append(card);
  }
}

if ($("#hw-refresh-btn")) {
  $("#hw-refresh-btn").addEventListener("click", () => loadHardware(true));
}

if ($("#hw-custom-form")) {
  $("#hw-custom-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = parseFloat($("#hw-custom-ram").value);
    if (!Number.isFinite(val) || val < 2 || val > 512) {
      toast("Introduce una RAM válida (entre 2 y 512 GB)");
      return;
    }
    simulateHardware("custom", val, true);
  });
}

for (const btn of document.querySelectorAll(".hw-fit-btn")) {
  btn.addEventListener("click", () => {
    for (const other of document.querySelectorAll(".hw-fit-btn")) {
      other.classList.toggle("active", other === btn);
    }
    state.hardwareFitFilter = btn.dataset.hwFit || "all";
    renderHardware();
  });
}

if ($("#hw-add-ollama")) {
  $("#hw-add-ollama").addEventListener("click", async () => {
    const btn = $("#hw-add-ollama");
    btn.disabled = true;
    const recModels = (state.hardwareData?.recommendation?.models || [])
      .filter((m) => m.fit === "optimal" || m.fit === "tight")
      .slice(0, 3)
      .map((m) => ({
        id: m.id,
        name: `${m.name} (Local)`,
        context: m.context,
        pricing: "free",
        workflows: m.workflows,
      }));
    const models = recModels.length ? recModels : [
      { id: "qwen3:4b", name: "Qwen3 4B (Local)", context: 32768, pricing: "free", workflows: ["vibecoding", "fast"] },
      { id: "qwen2.5-coder:7b", name: "Qwen 2.5 Coder 7B (Local)", context: 32768, pricing: "free", workflows: ["agentic", "vibecoding"] },
    ];
    const res = await postResult("/api/providers", {
      id: "ollama",
      name: "Ollama (Local)",
      base_url: "http://127.0.0.1:11434/v1",
      tier: "free",
      models,
    });
    if (res.ok) {
      toast("Ollama local añadido al gateway (prioridad por debajo de APIs cloud)");
      await load();
    } else {
      btn.disabled = false;
      toast(res.error || "No se pudo añadir Ollama");
    }
  });
}

setupThemeAndRail();
setupNav();
load();
