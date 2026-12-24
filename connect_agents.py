"""Point OpenCode, KiloCode, ZCode, DeepSeek Harness, Codex CLI, and Claude Code at Selva API.

Idempotent. Preserves every other provider and account. Never prints secrets.
"""
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import control
import auto_sync
import chatgpt_plan
import keychain
import routing

BASE = "http://127.0.0.1:8768/v1"
ANTHROPIC_BASE = "http://127.0.0.1:8768"
PROVIDER = "selva"
HOME = Path.home()


# Un agente ausente no debe recibir configuracion: el instalador tiene que
# dejar intacto lo que no existe y configurar solo lo que la persona usa.
AGENT_MARKERS = {
    "opencode": [HOME / ".config/opencode", HOME / ".opencode", Path("/Applications/OpenCode.app")],
    "kilo": [HOME / ".config/kilo", Path("/Applications/Kilo.app")],
    "zcode": [HOME / ".zcode", Path("/Applications/ZCode.app")],
    "dsh": [HOME / ".dsh", Path("/Applications/DeepSeek Harness.app")],
    "codex": [HOME / ".codex"],
    "claude": [HOME / ".claude"],
}


def agent_present(agent_id: str) -> bool:
    """Installed or previously configured: the marker file/dir or its command."""
    if agent_id not in AGENT_MARKERS:
        return False
    if any(path.exists() for path in AGENT_MARKERS[agent_id]):
        return True
    return shutil.which(agent_id) is not None


def agent_command(agent_id: str) -> bool:
    """Is the command on PATH? Config alone does not prove a usable agent.

    Codex CLI and Claude Code can leave a config folder behind after an
    uninstall, and the DeepSeek Harness CLI cannot use custom providers
    without its Electron profile. Saying this out loud avoids claiming a
    compatibility that this machine cannot demonstrate.
    """
    return shutil.which(agent_id) is not None


def detected_agents() -> list:
    return [name for name in AGENT_MARKERS if agent_present(name)]


def models():
    catalog = control.load_catalog()
    snapshot = auto_sync.endpoint_snapshot()
    out = []
    for route in routing.VIRTUAL_ROUTES:
        out.append({
            # Sin el prefijo `selva/`: OpenCode, Kilo y ZCode ya lo anteponen
            # con el id del proveedor. El servidor acepta ambos.
            "id": route["alias"].split("/", 1)[1],
            "name": "[AUTO] " + route["name"] + (" | Ctx 1.000.000" if route["alias"] == "selva/auto-agentic-1m" else " | Contexto variable"),
            "capabilities": {"tools": True} if route["alias"] == "selva/auto-agentic-1m" else {},
            "context": route["context"],
        })
    allow_paid = bool((catalog.get("settings") or {}).get("allow_paid_fallback", False))
    for provider_id, provider in catalog["providers"].items():
        if provider.get("enabled", True) is False:
            continue
        # Sin clave no hay llamada posible: no se le ofrece al agente un
        # modelo que va a responder 503.
        if provider_id not in auto_sync.LOCAL_RUNTIMES and not keychain.get_keys(provider_id):
            continue
        for model_id, meta in provider["models"].items():
            meta = auto_sync.effective_model(provider_id, model_id, meta, snapshot)
            if meta is None:
                continue
            if meta.get("pricing") in ("retired","verify") or meta.get("enabled", True) is False:
                continue
            if not allow_paid and meta.get("pricing") in ("paid", "credits"):
                continue
            out.append({
                "id": f"{provider_id}/{model_id}",
                "pricing": meta.get("pricing", "verify"),
                "declared_context": meta.get("context"),
                "name": auto_sync.agent_label(meta, model_id, provider.get("name") or provider_id),
                "context": meta.get("context") or 262144,
                "reasoning": meta.get("reasoning"),
                "capabilities": meta.get("capabilities") or {},
            })
    virtual = [m for m in out if "/" not in m["id"]]
    concrete = [m for m in out if "/" in m["id"]]
    concrete.sort(key=lambda m: (m["pricing"] != "free", (m["declared_context"] or 0) < 1000000,
                                 not routing.long_agent(m), -(m["declared_context"] or 0)))
    out = virtual + concrete
    if not any(routing.long_agent(m) and (allow_paid or m.get("pricing") == "free")
               for m in out if "/" in m["id"]):
        out = [m for m in out if m["id"] != "auto-agentic-1m"]
    if os.environ.get("SELVA_ALLOW_PROXY") != "1":
        out.extend(chatgpt_plan.available())
    return out


def atomic_write(path, content, mode=0o600):
    if path.is_file() and path.read_text() == content and path.stat().st_mode & 0o777 == mode:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def inputs(model):
    declared = (model.get("capabilities") or {}).get("modalities") or []
    return ["text"] + [kind for kind in ("image", "audio", "video", "pdf") if kind in declared]


def output_limit(model):
    limit = (model.get("capabilities") or {}).get("output_limit")
    return min(model["context"], limit if type(limit) is int and limit > 0 else 8192)


def tools_supported(model):
    caps = model.get("capabilities") or {}
    if caps.get("tools") or caps.get("probed_at") or caps.get("tools_declared"):
        return caps.get("tools")
    return None


def zcode_properties(model):
    props = {"contextWindow": model["context"]}
    if (model.get("capabilities") or {}).get("modalities"):
        props["inputFormat"] = {"supports" + k.title(): True for k in inputs(model)}
    if tools_supported(model) is not None:
        props["supportsToolCall"] = tools_supported(model)
    return props


def client_model(model):
    result = {"name": model["name"], "limit": {"context": model["context"], "output": output_limit(model)}}
    if (model.get("capabilities") or {}).get("modalities"):
        result["modalities"] = {"input": inputs(model), "output": ["text"]}
        result["attachment"] = len(inputs(model)) > 1
    if tools_supported(model) is not None:
        result["tool_call"] = tools_supported(model)
    return result


def opencode(entries, token):
    path = HOME / ".config/opencode/opencode.json"
    doc = json.loads(path.read_text()) if path.exists() else {}
    providers = doc.setdefault("providers", {})
    entry = providers.get(PROVIDER, {})
    entry.update({
        "name": "Selva API",
        "env": ["SELVA_API_KEY"],
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": BASE, "apiKey": "{file:~/.config/opencode/.selva-api.key}"},
    })
    entry["models"] = {
        m["id"]: {"modelID": m["id"], **client_model(m)}
        for m in entries
    }
    providers[PROVIDER] = entry
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    atomic_write(HOME / ".config/opencode/.selva-api.key", token + "\n")
    return str(path)


def kilo(entries, token):
    path = HOME / ".config/kilo/kilo.json"
    doc = json.loads(path.read_text()) if path.exists() else {}
    providers = doc.setdefault("provider", {})
    entry = providers.get(PROVIDER, {})
    entry.update({
        "name": "Selva API",
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": BASE, "apiKey": token},
    })
    entry["models"] = {m["id"]: client_model(m) for m in entries}
    providers[PROVIDER] = entry
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return str(path)


def zcode(entries, token):
    path = HOME / ".zcode/v2/provider_config.json"
    doc = json.loads(path.read_text()) if path.exists() else {"schemaVersion": 1, "config": {}}
    config = doc.setdefault("config", {})
    pcr = config.setdefault("providerConfigRules", {})
    mcr = config.setdefault("modelConfigRules", {})
    pcr["providerRules"] = [r for r in pcr.get("providerRules", []) if r.get("providerId") != PROVIDER]
    mcr["providerModelRules"] = [r for r in mcr.get("providerModelRules", []) if r.get("providerId") != PROVIDER]
    mcr["manualProviderModelRules"] = [r for r in mcr.get("manualProviderModelRules", []) if r.get("providerId") != PROVIDER]
    pcr["providerRules"].append({
        "providerId": PROVIDER, "templateId": None, "providerName": "Selva API", "enabled": True,
        "config": {
            "group": "standard-personal",
            "access": {"type": "api-key", "apiKey": token},
            "api": {"type": "openai-chat-completions", "baseUrl": BASE},
            "personalModelIds": [m["id"] for m in entries],
            "modelOrder": [m["id"] for m in entries],
            "visibility": "visible",
        },
    })
    for model in entries:
        mcr["providerModelRules"].append({
            "providerId": PROVIDER, "modelId": model["id"],
            "config": {"enabled": True, "properties": zcode_properties(model),
                       "optionSpecs": {"maxOutputTokens": {"max": output_limit(model),
                                                           "map": '{"max_tokens": maxOutputTokens}'}}},
        })
    # El CLI headless ignora defaultModelSelection y toma el primer proveedor
    # de providerOrder: Selva va primero o ZCode termina llamando a otro.
    order = [p for p in (config.get("providerOrder") or []) if p != PROVIDER]
    config["providerOrder"] = [PROVIDER] + order
    # Una seleccion guardada que apunta a un modelo retirado deja la app
    # rota con 404 al abrir. Se corrige solo cuando el id ya no existe.
    selection = config.get("defaultModelSelection") or {}
    known = {m["id"] for m in entries}
    if selection.get("providerId") == PROVIDER and selection.get("modelId") not in known:
        config["defaultModelSelection"] = {"providerId": PROVIDER, "modelId": "auto"}
    elif not selection:
        config["defaultModelSelection"] = {"providerId": PROVIDER, "modelId": "auto"}
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    zcode_registry(entries, token)
    return str(path)


def zcode_registry(entries, token):
    """Runtime registry del CLI (~/.zcode/v2/config.json).

    El CLI no deriva sus proveedores desde provider_config.json: lee este
    archivo. Sin la entrada aqui, headless no ve Selva aunque la regla
    personal exista. Idempotente y conservando el resto.
    """
    path = HOME / ".zcode/v2/config.json"
    if not path.parent.exists():
        return None
    doc = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(doc, dict):
        raise ValueError("Invalid ZCode registry")
    providers = doc.setdefault("provider", {})
    models = {}
    for model in entries:
        models[model["id"]] = {
            "limit": {"context": model["context"], "output": output_limit(model)},
            "modalities": {"input": inputs(model), "output": ["text"]},
        }
    providers[PROVIDER] = {
        "name": "Selva API",
        "kind": "openai-compatible",
        "options": {"apiKey": token, "baseURL": BASE},
        "source": "custom",
        "models": models,
    }
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return str(path)


def dsh(entries, token):
    path = HOME / ".dsh/profiles/desktop/cordis.patch.yml"
    if not path.exists():
        return None
    text = path.read_text()
    block = ["      " + PROVIDER + ":", "        displayName: Selva API",
             "        apiKeyEnv: SELVA_API_KEY", "        api: openai-completions",
             "        baseURL: " + BASE, "        models:"]
    for model in entries:
        block.append("          - id: " + json.dumps(model["id"], ensure_ascii=False))
        block.append("            name: " + json.dumps(model["name"], ensure_ascii=False))
        block.append("            contextWindow: " + str(model["context"]))
        block.append("            maxTokens: " + str(output_limit(model)))
        if "image" in inputs(model):
            block.append('            input: ["text", "image"]')
        efforts = (model.get("reasoning") or {}).get("efforts") or {}
        if efforts:
            block.append("            reasoningEfforts:")
            for level, value in efforts.items():
                if level in ("minimal", "low", "medium", "high", "xhigh", "max") and isinstance(value, str) and value:
                    block.append("              " + level + ": " + json.dumps(value))
    replacement = "\n".join(block)
    # Remove the old misplaced entry and any previously managed provider entry.
    text = re.sub(r"(?m)^    selva:\n(?: {6,}[^\n]*\n)*", "", text)
    text = re.sub(r"(?m)^      selva:\n(?: {8,}[^\n]*\n)*", "", text)
    match = re.search(r"(?m)^    providers:\n", text)
    if not match:
        return None
    position = match.end()
    text = text[:position] + replacement + "\n" + text[position:]
    atomic_write(path, text)
    env_path = HOME / ".dsh/.env"
    lines = env_path.read_text().splitlines() if env_path.exists() else []
    kept = [line for line in lines if not line.startswith("SELVA_API_KEY=")]
    kept.append("SELVA_API_KEY=" + token)
    atomic_write(env_path, "\n".join(kept) + "\n")
    return str(path)


def codex(entries, token):
    path = HOME / ".codex/config.toml"
    text = path.read_text() if path.exists() else ""
    selva_block = "\n".join([
        "[model_providers.selva]",
        'name = "Selva API"',
        f'base_url = "{BASE}"',
        'env_key = "SELVA_API_KEY"',
        'wire_api = "chat"',
        "",
        "[profiles.selva]",
        'model_provider = "selva"',
        'model = "selva/auto-agentic"',
    ])
    # Replace existing [model_providers.selva] / [profiles.selva] sections cleanly
    cleaned = re.sub(r"\n?\[model_providers\.selva\][\s\S]*?(?=\n\[|\Z)", "", text)
    cleaned = re.sub(r"\n?\[profiles\.selva\][\s\S]*?(?=\n\[|\Z)", "", cleaned).strip()
    new_text = (cleaned + "\n\n" + selva_block).strip() + "\n"
    atomic_write(path, new_text)
    atomic_write(HOME / ".codex/.selva-api.env", f"export SELVA_API_KEY={token}\n")
    return str(path)


def claude(entries, token):
    path = HOME / ".claude/settings.json"
    try:
        doc = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    env = doc.setdefault("env", {})
    env["ANTHROPIC_BASE_URL"] = ANTHROPIC_BASE
    env["ANTHROPIC_AUTH_TOKEN"] = token
    env.setdefault("ANTHROPIC_MODEL", "selva/auto-agentic")
    env.setdefault("ANTHROPIC_SMALL_FAST_MODEL", "selva/auto-fast")
    atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return str(path)


def connect_all(present_only=True):
    """Configure every agent that exists on this machine. Idempotent.

    With present_only, an agent that is not installed is left alone and
    reported in not_installed instead of receiving a config file it will
    never read.
    """
    entries = models()
    token = keychain.ensure_gateway_token()
    writers = {
        "opencode": opencode,
        "kilo": kilo,
        "zcode": zcode,
        "dsh": dsh,
        "codex": codex,
        "claude": claude,
    }
    results = {"models": len(entries), "not_installed": [], "commands": {}, "failed": []}
    for name, writer in writers.items():
        if present_only and not agent_present(name):
            results[name] = None
            results["not_installed"].append(name)
            continue
        try:
            results[name] = writer(entries, token)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            results["failed"].append(name)
            continue
        results["commands"][name] = agent_command(name)
    return results


if __name__ == "__main__":
    print(json.dumps(connect_all(), ensure_ascii=False, indent=1))
