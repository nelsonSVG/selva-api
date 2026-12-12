"""Selva API control helpers: agents, logos, discovery, provider validation."""
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen

HOME = Path.home()
CATALOG_PATH = Path(__file__).resolve().parent / "catalog.json"

COLORS = {
    "openrouter": "#475569", "cheaperinference": "#0f766e",
    "runcomputer": "#1d4ed8", "fortytwo": "#b45309",
    "groq": "#dc2626", "gemini": "#2563eb", "google": "#2563eb",
    "nvidia": "#15803d", "sambanova": "#ea580c",
    "cloudflare": "#d97706", "huggingface": "#ca8a04",
    "opencode": "#111827",
}


def logo_svg(provider_id, name):
    color = COLORS.get(provider_id, "#1f3d2b")
    letters = "".join(part[0] for part in re.split(r"[^A-Za-z0-9]+", name) if part)[:2].upper() or "S"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="16" fill="{color}"/>'
        f'<text x="32" y="41" text-anchor="middle" font-family="-apple-system, sans-serif" '
        f'font-size="24" font-weight="700" fill="#fff">{letters}</text></svg>'
    )


def _json_base(path, getter):
    try:
        return getter(json.loads(path.read_text()))
    except Exception:
        return None


def agents_state():
    opencode = _json_base(HOME / ".config/opencode/opencode.json",
                          lambda d: ((d.get("providers") or {}).get("selva") or {}).get("settings", {}).get("baseURL"))
    kilo = _json_base(HOME / ".config/kilo/kilo.json",
                      lambda d: ((d.get("provider") or {}).get("selva") or {}).get("options", {}).get("baseURL"))

    def zcode_base(doc):
        rules = ((doc.get("config") or {}).get("providerConfigRules") or {}).get("providerRules", [])
        for rule in rules:
            if rule.get("providerId") == "selva":
                return ((rule.get("config") or {}).get("api") or {}).get("baseUrl")
        return None

    zcode = _json_base(HOME / ".zcode/v2/provider_config.json", zcode_base)
    dsh = None
    try:
        text = (HOME / ".dsh/profiles/desktop/cordis.patch.yml").read_text()
        if "selva:" in text:
            match = re.search(r"selva:[\s\S]{0,600}?baseURL:\s*['\"]?([^'\"\n]+)", text)
            dsh = match.group(1).strip() if match else ("http://127.0.0.1:8768/v1" if "8768" in text else None)
    except Exception:
        pass

    result = []
    for agent_id, name, base in [
        ("opencode", "OpenCode", opencode), ("kilo", "KiloCode", kilo),
        ("zcode", "ZCode", zcode), ("dsh", "DeepSeek Harness", dsh),
    ]:
        status = "missing" if not base else ("connected" if "8768" in str(base) else "other")
        result.append({"id": agent_id, "name": name, "base": base, "status": status})
    return result


DISCOVERY_SOURCES = [
    {"name": "OpenRouter, modelos gratuitos", "url": "https://openrouter.ai/models?max_price=0", "kind": "catalog"},
    {"name": "CheaperInference, modelos Free", "url": "https://www.cheaperinference.com/models", "kind": "watch"},
    {"name": "RunComputer, precios", "url": "https://runcomputer.id/#harga", "kind": "watch"},
    {"name": "Fortytwo, modelos", "url": "https://docs.fortytwo.network/docs/models", "kind": "watch"},
    {"name": "Groq, rate limits", "url": "https://console.groq.com/docs/rate-limits", "kind": "watch"},
]


def discover_free():
    candidates, errors = [], []
    try:
        request = Request("https://openrouter.ai/api/v1/models", headers={"User-Agent": "SelvaAPI/1.0"})
        with urlopen(request, timeout=25) as response:
            data = json.loads(response.read(8_000_000))
        for model in data.get("data", []):
            if not model.get("id", "").endswith(":free"):
                continue
            if "tools" not in (model.get("supported_parameters") or []):
                continue
            top = model.get("top_provider") or {}
            contexts = [x for x in [model.get("context_length"), top.get("context_length")] if isinstance(x, int)]
            candidates.append({
                "provider": "openrouter", "provider_name": "OpenRouter",
                "id": model["id"], "name": model.get("name", model["id"]).replace(" (free)", ""),
                "context": min(contexts) if contexts else None,
                "source": "https://openrouter.ai/api/v1/models",
            })
    except Exception:
        errors.append("OpenRouter no respondió")
    candidates.sort(key=lambda item: (-(item["context"] or 0), item["id"]))
    return {"candidates": candidates[:12], "sources": DISCOVERY_SOURCES, "errors": errors}


def validate_provider(payload):
    provider_id = str(payload.get("id", "")).strip().lower()
    name = str(payload.get("name", "")).strip()
    base_url = str(payload.get("base_url", "")).strip().rstrip("/")
    models = payload.get("models")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", provider_id):
        raise ValueError("Identificador de proveedor inválido")
    if not name or len(name) > 80:
        raise ValueError("Nombre inválido")
    if not re.match(r"^https://[^\s/]+", base_url):
        raise ValueError("La URL debe ser HTTPS")
    if not isinstance(models, list) or not models:
        raise ValueError("Añade al menos un modelo")
    clean = {}
    for model in models:
        model_id = str(model.get("id", "")).strip()
        if not model_id or len(model_id) > 200 or "/" == model_id:
            raise ValueError("Identificador de modelo inválido")
        context = model.get("context")
        if context is not None and (not isinstance(context, int) or context <= 0):
            raise ValueError("Contexto inválido")
        clean[model_id] = {
            "name": str(model.get("name") or model_id)[:160],
            "context": context,
        }
    return provider_id, {"name": name[:80], "base_url": base_url, "models": clean}


def save_catalog(catalog):
    temp = CATALOG_PATH.with_name(".catalog.json.tmp")
    temp.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")
    temp.replace(CATALOG_PATH)
