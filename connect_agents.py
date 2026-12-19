"""Point OpenCode, KiloCode, ZCode, DeepSeek Harness, Codex CLI, and Claude Code at Selva API.

Idempotent. Preserves every other provider and account. Never prints secrets.
"""
import json
import os
import re
import tempfile
from pathlib import Path

import control
import keychain
import routing

BASE = "http://127.0.0.1:8768/v1"
ANTHROPIC_BASE = "http://127.0.0.1:8768"
PROVIDER = "selva"
HOME = Path.home()


def models():
    catalog = control.load_catalog()
    out = []
    for route in routing.VIRTUAL_ROUTES:
        out.append({
            "id": route["alias"],
            "name": route["name"],
            "context": route["context"],
        })
    for provider_id, provider in catalog["providers"].items():
        if provider.get("enabled", True) is False:
            continue
        for model_id, meta in provider["models"].items():
            if meta.get("pricing") == "retired" or meta.get("enabled", True) is False:
                continue
            out.append({
                "id": f"{provider_id}/{model_id}",
                "name": meta.get("name", model_id),
                "context": meta.get("context") or 262144,
                "reasoning": meta.get("reasoning"),
            })
    return out


def atomic_write(path, content, mode=0o600):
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
        m["id"]: {"modelID": m["id"], "name": m["name"],
                  "limit": {"context": m["context"], "output": 262144}}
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
    entry["models"] = {m["id"]: {"name": m["name"]} for m in entries}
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
            "config": {"enabled": True, "properties": {"contextWindow": model["context"]},
                       "optionSpecs": {"maxOutputTokens": {"max": 262144,
                                                           "map": '{"max_tokens": maxOutputTokens}'}}},
        })
    config["providerOrder"] = list(dict.fromkeys([*(config.get("providerOrder") or []), PROVIDER]))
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
        block.append("            maxTokens: 262144")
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


def connect_all():
    entries = models()
    token = keychain.ensure_gateway_token()
    results = {
        "opencode": opencode(entries, token),
        "kilo": kilo(entries, token),
        "zcode": zcode(entries, token),
        "dsh": dsh(entries, token),
        "codex": codex(entries, token),
        "claude": claude(entries, token),
        "models": len(entries),
    }
    return results


if __name__ == "__main__":
    print(json.dumps(connect_all(), ensure_ascii=False, indent=1))
