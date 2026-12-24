"""Selva API control helpers: catalog bootstrap, agents, discovery, provider validation."""
import json
import re
import shutil
from pathlib import Path

import detect
import discover_radar
import keychain

HOME = Path.home()
ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "catalog.json"
EXAMPLE_CATALOG_PATH = ROOT / "catalog.example.json"

DISCOVERY_SOURCES = discover_radar.DISCOVERY_SOURCES


def _merge_example_updates(data: dict) -> dict:
    """Non-destructive schema upgrade keeping user keys/models while prioritizing $0 providers."""
    if not EXAMPLE_CATALOG_PATH.exists():
        return data
    try:
        example = json.loads(EXAMPLE_CATALOG_PATH.read_text())
    except (OSError, ValueError):
        return data
    providers = data.setdefault("providers", {})
    changed = False

    if "settings" not in data or not isinstance(data.get("settings"), dict):
        data["settings"] = {"allow_paid_fallback": False}
        changed = True

    # On v2 -> v3 upgrade, move unkeyed default Mistral out of starter free list
    # (teammates who saved a Mistral key keep it untouched, marked verify).
    if data.get("schema_version", 1) < 3 and "mistral" in providers:
        if not keychain.get_keys("mistral"):
            providers.pop("mistral", None)
            changed = True
        elif "tier" not in providers["mistral"]:
            providers["mistral"]["tier"] = "verify"
            changed = True

    for pid, ex_prov in (example.get("providers") or {}).items():
        if data.get("schema_version", 1) >= 3 and pid != "apinex":
            continue
        if pid not in providers:
            providers[pid] = ex_prov
            changed = True
        else:
            if "tier" not in providers[pid] and "tier" in ex_prov:
                providers[pid]["tier"] = ex_prov["tier"]
                changed = True
            existing_models = providers[pid].setdefault("models", {})
            for mid, ex_meta in (ex_prov.get("models") or {}).items():
                if mid not in existing_models:
                    existing_models[mid] = ex_meta
                    changed = True
                else:
                    if "workflows" not in existing_models[mid] and "workflows" in ex_meta:
                        existing_models[mid]["workflows"] = ex_meta["workflows"]
                        changed = True
                    if "pricing" not in existing_models[mid] and "pricing" in ex_meta:
                        existing_models[mid]["pricing"] = ex_meta["pricing"]
                        changed = True
    if data.get("schema_version", 1) < 4:
        data["schema_version"] = 4
        changed = True
    if changed:
        save_catalog(data)
    return data


def load_catalog():
    if not CATALOG_PATH.exists():
        if EXAMPLE_CATALOG_PATH.exists():
            shutil.copyfile(EXAMPLE_CATALOG_PATH, CATALOG_PATH)
        else:
            save_catalog({"schema_version": 3, "settings": {"allow_paid_fallback": False}, "providers": {}})
    try:
        data = json.loads(CATALOG_PATH.read_text())
        if isinstance(data, dict) and isinstance(data.get("providers"), dict):
            if CATALOG_PATH == ROOT / "catalog.json" and data.get("schema_version", 1) < 4:
                return _merge_example_updates(data)
            if not isinstance(data.get("settings"), dict):
                data["settings"] = {"allow_paid_fallback": False}
            return data
    except (OSError, ValueError):
        pass
    return {"schema_version": 3, "settings": {"allow_paid_fallback": False}, "providers": {}}


def _json_base(path, getter):
    try:
        return getter(json.loads(path.read_text()))
    except Exception:
        return None


def agents_state():
    opencode_path = HOME / ".config/opencode/opencode.json"
    opencode = _json_base(opencode_path,
                          lambda d: ((d.get("providers") or {}).get("selva") or {}).get("settings", {}).get("baseURL"))
    kilo_path = HOME / ".config/kilo/kilo.json"
    kilo = _json_base(kilo_path,
                      lambda d: ((d.get("provider") or {}).get("selva") or {}).get("options", {}).get("baseURL"))

    def zcode_base(doc):
        rules = ((doc.get("config") or {}).get("providerConfigRules") or {}).get("providerRules", [])
        for rule in rules:
            if rule.get("providerId") == "selva":
                return ((rule.get("config") or {}).get("api") or {}).get("baseUrl")
        return None

    zcode_path = HOME / ".zcode/v2/provider_config.json"
    zcode = _json_base(zcode_path, zcode_base)

    dsh_path = HOME / ".dsh/profiles/desktop/cordis.patch.yml"
    dsh = None
    try:
        text = dsh_path.read_text()
        if "selva:" in text:
            match = re.search(r"selva:[\s\S]{0,600}?baseURL:\s*['\"]?([^'\"\n]+)", text)
            dsh = match.group(1).strip() if match else ("http://127.0.0.1:8768/v1" if "8768" in text else None)
    except Exception:
        pass

    codex_path = HOME / ".codex/config.toml"
    codex = None
    try:
        ctext = codex_path.read_text()
        if "[model_providers.selva]" in ctext:
            cmatch = re.search(r"\[model_providers\.selva\][\s\S]{0,400}?base_url\s*=\s*['\"]([^'\"]+)['\"]", ctext)
            codex = cmatch.group(1).strip() if cmatch else ("http://127.0.0.1:8768/v1" if "8768" in ctext else None)
    except Exception:
        pass

    claude_path = HOME / ".claude/settings.json"
    claude = _json_base(claude_path, lambda d: (d.get("env") or {}).get("ANTHROPIC_BASE_URL"))

    antigravity_path = HOME / ".antigravity/settings.json"
    antigravity = _json_base(antigravity_path, lambda d: (d.get("openai") or {}).get("baseUrl") or d.get("baseUrl"))
    if not antigravity:
        ag_alt = HOME / ".gemini/antigravity/settings.json"
        antigravity = _json_base(ag_alt, lambda d: d.get("baseUrl") or (d.get("openai") or {}).get("baseUrl"))

    agents = [
        ("opencode", "OpenCode", opencode, "~/.config/opencode/opencode.json", True, "Estándar SELVA · OpenAI /v1 + rutas selva/auto-*"),
        ("kilo", "KiloCode", kilo, "~/.config/kilo/kilo.json", False, "Proveedor OpenAI-compatible en Kilo"),
        ("zcode", "ZCode", zcode, "~/.zcode/v2/provider_config.json", False, "Reglas de modelos con contexto exacto"),
        ("dsh", "DeepSeek Harness", dsh, "~/.dsh/profiles/desktop/cordis.patch.yml", False, "Perfil desktop + .dsh/.env"),
        ("codex", "Codex CLI", codex, "~/.codex/config.toml", False, "Usa --profile selva o provider selva"),
        ("claude", "Claude Code", claude, "~/.claude/settings.json", False, "Usa puente nativo Anthropic /v1/messages"),
        ("antigravity", "Antigravity", antigravity, "Ajustes Custom OpenAI Provider", False, "Pega URL base 127.0.0.1:8768/v1 y selva/auto-agentic"),
    ]

    result = []
    for agent_id, name, base, cfg_path, primary, note in agents:
        status = "missing" if not base else ("connected" if "8768" in str(base) else "other")
        result.append({
            "id": agent_id,
            "name": name,
            "base": base,
            "config_path": cfg_path,
            "status": status,
            "primary": primary,
            "note": note,
        })
    return result


def discover_free(catalog=None, key_lookup=None, force=False):
    return discover_radar.discover_all(catalog=catalog, key_lookup=key_lookup, force=force)


def validate_provider(payload):
    provider_id = str(payload.get("id", "")).strip().lower()
    name = str(payload.get("name", "")).strip()
    base_url = detect.validate_provider_url(payload.get("base_url", ""), provider_id)
    tier = payload.get("tier") if payload.get("tier") in ("free", "verify", "paid") else "free"
    models = payload.get("models")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", provider_id):
        raise ValueError("Identificador de proveedor inválido")
    if not name or len(name) > 80:
        raise ValueError("Nombre inválido")
    if not isinstance(models, list) or (not models and tier == "paid"):
        raise ValueError("Añade al menos un modelo")
    default_pricing = "paid" if tier == "paid" else ("verify" if tier == "verify" else "free")
    clean = {}
    for model in models:
        model_id = str(model.get("id", "")).strip()
        if not model_id or len(model_id) > 200 or "/" == model_id:
            raise ValueError("Identificador de modelo inválido")
        context = model.get("context")
        if context is not None and (not isinstance(context, int) or context <= 0):
            raise ValueError("Contexto inválido")
        workflows = model.get("workflows")
        if not isinstance(workflows, list) or not workflows:
            workflows = detect.infer_workflows(model_id, context, True, provider_id)
        pricing = model.get("pricing") if model.get("pricing") in ("free", "verify", "paid") else default_pricing
        clean[model_id] = {
            "name": str(model.get("name") or model_id)[:160],
            "context": context,
            "pricing": pricing,
            "workflows": workflows[:6],
        }
    return provider_id, {"name": name[:80], "base_url": base_url, "tier": tier, "models": clean}


def save_catalog(catalog):
    temp = CATALOG_PATH.with_name(".catalog.json.tmp")
    temp.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")
    temp.replace(CATALOG_PATH)
