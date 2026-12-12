const state = { providers: [], agents: [] };

const $ = (selector) => document.querySelector(selector);

function el(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function contextLabel(tokens) {
  if (!Number.isInteger(tokens) || tokens <= 0) return "Desconocido";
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

const ICONS = {
  plug: ["M9 7V3", "M15 7V3", "M7 7h10v5a5 5 0 0 1-10 0V7Z", "M12 17v4"],
  server: ["M4 4h16v6H4z", "M4 14h16v6H4z", "M8 7h.01", "M8 17h.01"],
  search: ["M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Z", "m20 20-4-4"],
  layers: ["m12 3 9 5-9 5-9-5 9-5Z", "m3 13 9 5 9-5"],
  eye: ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"],
  eyeOff: ["M3 3l18 18", "M10.6 10.6a3 3 0 0 0 4.2 4.2", "M9.9 5.2A9.6 9.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1", "M6.1 6.1A17 17 0 0 0 2 12s3.6 7 10 7a9.7 9.7 0 0 0 4-.8"],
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

function renderNav() {
  for (const button of document.querySelectorAll(".rail-link")) {
    button.addEventListener("click", () => {
      for (const other of document.querySelectorAll(".rail-link")) other.classList.toggle("active", other === button);
      for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== "view-" + button.dataset.view;
    });
  }
}

function renderAgents() {
  const grid = $("#agents");
  grid.replaceChildren();
  const labels = {
    connected: "Conectado",
    other: "Otro gateway",
    missing: "Sin configurar",
  };
  for (const agent of state.agents) {
    const card = el("div", "agent " + agent.status);
    const head = el("div", "agent-head-row");
    const logo = el("img", "agent-logo");
    logo.src = "/agent-logo/" + encodeURIComponent(agent.id) + ".svg";
    logo.alt = "";
    head.append(logo, el("strong", "", agent.name));
    card.append(head);
    card.append(el("span", "agent-state", labels[agent.status] || agent.status));
    if (agent.base) card.append(el("code", "", agent.base));
    grid.append(card);
  }
}

function renderProviders() {
  const grid = $("#providers");
  grid.replaceChildren();
  for (const provider of state.providers) {
    const card = el("div", "provider");
    const head = el("div", "provider-head");
    const logo = el("img");
    logo.src = "/logo/" + encodeURIComponent(provider.id) + ".svg";
    logo.alt = "";
    const info = el("div");
    info.append(el("strong", "", provider.name));
    const statusLine = provider.has_key
      ? "Clave " + (provider.hint ? provider.hint : "guardada") + " · " + provider.models.length + " modelos"
      : "Sin clave · " + provider.models.length + " modelos";
    info.append(el("span", "", statusLine));
    head.append(logo, info);

    const field = el("div", "key-field");
    const input = document.createElement("input");
    input.type = "password";
    input.placeholder = provider.has_key ? "Reemplazar clave" : "Pega la API key";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-label", "Clave de " + provider.name);
    const eye = el("button", "eye");
    eye.type = "button";
    eye.setAttribute("aria-label", "Mostrar clave");
    eye.append(icon("eye"));
    eye.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      eye.replaceChildren(icon(show ? "eyeOff" : "eye"));
      eye.setAttribute("aria-label", show ? "Ocultar clave" : "Mostrar clave");
      input.focus();
      const end = input.value.length;
      input.setSelectionRange(end, end);
    });
    field.append(input, eye);

    const actions = el("div", "actions");
    const save = el("button", "btn", "Guardar");
    save.type = "button";
    save.addEventListener("click", async () => {
      const value = input.value.trim();
      if (!value) { toast("Escribe una clave"); input.focus(); return; }
      save.disabled = true;
      const ok = await post("/api/keys", { provider: provider.id, key: value });
      save.disabled = false;
      if (ok) {
        input.value = "";
        input.type = "password";
        toast("Clave guardada en el Llavero");
        await load();
      } else {
        toast("No se pudo guardar");
      }
    });
    actions.append(save);
    if (provider.has_key) {
      const remove = el("button", "btn danger", "Borrar");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        if (!confirm("¿Borrar la clave de " + provider.name + "?")) return;
        if (await post("/api/keys/delete", { provider: provider.id })) {
          toast("Clave borrada");
          await load();
        }
      });
      actions.append(remove);
    }
    card.append(head, field, actions);
    grid.append(card);
  }
}

function renderModels() {
  const body = $("#models");
  body.replaceChildren();
  for (const provider of state.providers) {
    for (const model of provider.models) {
      const row = document.createElement("tr");
      const nameCell = document.createElement("td");
      const wrap = el("div", "model-name");
      const logo = el("img");
      logo.src = "/logo/" + encodeURIComponent(provider.id) + ".svg";
      logo.alt = "";
      wrap.append(logo, el("span", "", model.name));
      nameCell.append(wrap);
      row.append(nameCell, el("td", "", provider.name), el("td", "context", contextLabel(model.context)));
      body.append(row);
    }
  }
}

function renderConnection() {
  const base = $("#base-url");
  base.textContent = "http://127.0.0.1:" + (state.port || 8768) + "/v1";
  for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", async () => {
      const target = document.getElementById(button.dataset.copy);
      await navigator.clipboard.writeText(target.textContent);
      toast("Copiado");
    });
  }
}

async function postResult(path, payload) {
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
      body: JSON.stringify(payload),
    });
    let body = {};
    try { body = await response.json(); } catch { body = {}; }
    return { ok: response.ok, status: response.status, error: response.ok ? null : (body.error_code || body.error || null) };
  } catch {
    return { ok: false, status: 0, error: "network" };
  }
}

async function post(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
    body: JSON.stringify(payload),
  });
  return response.ok;
}

async function load() {
  try {
    const response = await fetch("/api/state", { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("state");
    const data = await response.json();
    state.providers = data.providers || [];
    state.agents = data.agents || [];
    state.port = data.port;
    renderConnection();
    renderAgents();
    renderProviders();
    renderModels();
    const count = state.providers.reduce((total, p) => total + p.models.length, 0);
    $("#status span").textContent = "Activo · " + count;
    $("#status").classList.remove("error");
    $("#provider-count").textContent = state.providers.length + " proveedores";
    $("#discover-count").textContent = "";
  } catch {
    $("#status span").textContent = "Sin conexión";
    $("#status").classList.add("error");
  }
}

$("#copy-token").addEventListener("click", async () => {
  try {
    const response = await fetch("/api/token/copy", { method: "POST" });
    if (!response.ok) throw new Error("copy");
    toast("API key copiada");
  } catch {
    toast("No se pudo copiar");
  }
});

const modal = $("#provider-modal");

function updatePreview() {
  const id = $("#new-id").value.trim().toLowerCase();
  const name = $("#new-name").value.trim();
  const logo = $("#modal-logo");
  $("#modal-logo-name").textContent = name || id || "Proveedor";
  // Probe the logo first so the preview only shows a real brand mark.
  const probe = new Image();
  const target = id ? "/logo/" + encodeURIComponent(id) + ".svg" : null;
  if (!target) { logo.removeAttribute("src"); logo.hidden = true; return; }
  probe.onload = () => { logo.src = target; logo.hidden = false; };
  probe.onerror = () => { logo.hidden = true; };
  probe.src = target;
}

let presetsLoaded = false;
let presets = [];

async function loadPresets() {
  if (presetsLoaded) return;
  try {
    const response = await fetch("/api/providers/available");
    if (!response.ok) return;
    const data = await response.json();
    presets = data.providers || [];
    presetsLoaded = true;
    const row = $("#preset-row");
    row.replaceChildren();
    for (const preset of presets) {
      const chip = el("button", "preset");
      chip.type = "button";
      const logo = document.createElement("img");
      logo.src = "/logo/" + preset.id + ".svg";
      logo.alt = "";
      chip.append(logo, el("span", "", preset.name));
      chip.addEventListener("click", () => {
        $("#new-id").value = preset.id;
        $("#new-name").value = preset.name;
        $("#new-base").value = preset.base_url;
        updatePreview();
        $("#new-token").focus();
      });
      row.append(chip);
    }
  } catch { /* presets are optional */ }
}

function openModal(prefill) {
  $("#new-id").value = prefill?.id || "";
  $("#new-name").value = prefill?.name || "";
  $("#new-base").value = prefill?.base_url || "";
  $("#new-models").value = prefill?.models || "";
  $("#detected").hidden = true;
  $("#detected").replaceChildren();
  $("#detect-status").textContent = "";
  $("#detect-status").classList.remove("error");
  updatePreview();
  loadPresets();
  modal.showModal();
  $("#new-id").focus();
}

$("#toggle-add").addEventListener("click", () => openModal());
$("#modal-close").addEventListener("click", () => modal.close());
$("#modal-cancel").addEventListener("click", () => modal.close());
for (const input of [$("#new-id"), $("#new-name")]) input.addEventListener("input", updatePreview);

$("#detect-models").addEventListener("click", async () => {
  const base = $("#new-base").value.trim();
  const key = $("#new-token").value.trim();
  const status = $("#detect-status");
  const box = $("#detected");
  if (!base || !key) { status.textContent = "Escribe la URL y la clave para detectar."; status.classList.add("error"); return; }
  const button = $("#detect-models");
  button.disabled = true;
  status.classList.remove("error");
  status.textContent = "Consultando el catálogo del proveedor...";
  let result;
  try {
    const response = await fetch("/api/detect-models", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
      body: JSON.stringify({ base_url: base, key, provider: $("#new-id").value.trim().toLowerCase() }),
    });
    const body = await response.json().catch(() => ({}));
    result = response.ok ? body : { error: body.error || "No se pudo detectar", error_code: "detect_failed" };
  } catch {
    result = { error: "Sin respuesta del servidor", error_code: "detect_failed" };
  } finally {
    button.disabled = false;
    $("#new-token").value = "";
  }
  if (result.error) {
    status.textContent = result.error;
    status.classList.add("error");
    return;
  }
  const free = result.free || [];
  const verify = result.verify || [];
  status.textContent = free.length + " gratuitos y " + verify.length + " por verificar, de " + result.total + " en el catálogo.";
  box.replaceChildren();
  const rows = [...free, ...verify];
  if (!rows.length) {
    status.textContent = "El catálogo no publica precios. Añade los modelos a mano.";
    box.hidden = true;
    return;
  }
  for (const model of rows) {
    const label = el("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = model.status === "GRATIS";
    check.dataset.id = model.id;
    check.dataset.name = model.name;
    check.dataset.context = model.context || "";
    check.dataset.status = model.status;
    const tag = el("span", "tag" + (model.status === "GRATIS" ? " free" : ""),
      model.status === "GRATIS" ? "gratis" : "verificar");
    label.append(check, el("span", "", model.name + (model.context ? " · " + contextLabel(model.context) : "")), tag);
    box.append(label);
  }
  box.hidden = false;
  syncDetected();
  box.onchange = syncDetected;
});

function syncDetected() {
  const lines = [...document.querySelectorAll("#detected input:checked")].map((c) =>
    c.dataset.id + " | [" + (c.dataset.status === "GRATIS" ? "GRATIS" : "VERIFICAR") + "] " +
    c.dataset.name + " | " + (c.dataset.context || ""));
  if (lines.length) $("#new-models").value = lines.join("\n");
}

$("#provider-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const lines = $("#new-models").value.split("\n").map((line) => line.trim()).filter(Boolean);
  const models = [];
  for (const line of lines) {
    const [id, name, context] = line.split("|").map((part) => part.trim());
    if (!id) continue;
    models.push({ id, name: name || id, context: parseContext(context) });
  }
  if (!models.length) { toast("Añade al menos un modelo"); return; }
  const payload = {
    id: $("#new-id").value.trim().toLowerCase(),
    name: $("#new-name").value.trim(),
    base_url: $("#new-base").value.trim(),
    models,
  };
  const button = $("#modal-save");
  button.disabled = true;
  if (await post("/api/providers", payload)) {
    toast("Proveedor añadido");
    modal.close();
    await load();
  } else {
    toast("Revisa los datos del proveedor");
  }
  button.disabled = false;
});

$("#run-discover").addEventListener("click", async () => {
  const box = $("#discover-results");
  box.replaceChildren(el("p", "hint", "Buscando catálogos oficiales..."));
  const response = await fetch("/api/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
    body: "{}",
  });
  if (!response.ok) { box.replaceChildren(el("p", "hint", "No se pudo buscar.")); return; }
  const data = await response.json();
  box.replaceChildren();
  if (!data.candidates.length) box.append(el("p", "hint", "No hay candidatos nuevos."));
  for (const candidate of data.candidates) {
    const row = el("div", "result");
    const info = el("div");
    info.append(el("strong", "", candidate.name));
    info.append(el("span", "", candidate.provider_name + " · " + contextLabel(candidate.context)));
    info.append(el("code", "", candidate.id));
    const add = el("button", "solid", "Añadir");
    add.type = "button";
    add.addEventListener("click", async () => {
      add.disabled = true;
      const result = await postResult("/api/models", {
        provider: candidate.provider,
        model: { id: candidate.id, name: "[GRATIS] " + candidate.name + " | " + candidate.provider_name + " | " + contextLabel(candidate.context), context: candidate.context },
      });
      add.disabled = false;
      if (result.ok) {
        toast(candidate.name + " añadido");
        add.textContent = "Añadido";
        await load();
      } else if (result.error === "provider_unknown") {
        add.textContent = "Crear proveedor";
        openModal({
          id: candidate.provider,
          name: candidate.provider_name,
          base_url: candidate.base_url || "",
          models: candidate.id + " | [GRATIS] " + candidate.name + " | " + contextLabel(candidate.context),
        });
      } else {
        toast(result.error || "No se pudo añadir");
      }
    });
    row.append(info, add);
    box.append(row);
  }
  const sources = $("#sources");
  sources.replaceChildren();
  for (const source of data.sources || []) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = source.name;
    item.append(link);
    sources.append(item);
  }
});

$("#connect-agents").addEventListener("click", async () => {
  const button = $("#connect-agents");
  button.disabled = true;
  button.textContent = "Conectando...";
  const response = await fetch("/api/agents/connect", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Selva-Request": "1" },
    body: "{}",
  });
  button.disabled = false;
  button.textContent = "Conectar todos";
  toast(response.ok ? "Agentes conectados" : "No se pudieron conectar");
  if (response.ok) await load();
});

renderNav();
load();
