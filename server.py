"""Selva API: lightweight OpenAI & Anthropic-compatible gateway with smart failover.

Local only. ChatGPT authorization uses the bundled JWT libraries.
"""
import argparse
import copy
import hmac
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote
from urllib.request import Request, urlopen

import auto_sync
import chatgpt_plan as plan
import control
import detect
import discover_radar
import youtube_channels
import trackers
import hardware
import health
import keychain
import logos
import profiles
import routing

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = control.CATALOG_PATH
SESSION_PATH = ROOT / "sessions.json"
PORT = int(os.environ.get("SELVA_PORT", "8768"))
ALLOW_PROXY = os.environ.get("SELVA_ALLOW_PROXY") == "1"

CATALOG = control.load_catalog()
ALLOWED_FIELDS = {
    "model", "messages", "stream", "stream_options", "temperature", "top_p",
    "max_tokens", "max_completion_tokens", "tools", "tool_choice",
    "response_format", "reasoning_effort", "stop", "seed", "user",
    "presence_penalty", "frequency_penalty", "parallel_tool_calls",
    "logprobs", "top_logprobs", "n",
}

STATE_TTL = 20.0
_STATE_CACHE = [None, None]

# Providers that reject requests without a stable, non-PII safety_identifier.
SAFETY_IDENTIFIER_PROVIDERS = {"kado"}
SAFETY_IDENTIFIER = hashlib.sha256(b"svgvisual-selva-api-gateway").hexdigest()

PRESETS = [
    # Gratuitos / Sin tarjeta ($0)
    {
        "id": "opencode", "name": "OpenCode Zen", "tier": "free",
        "base_url": "https://opencode.ai/zen/v1",
        "signup": "https://opencode.ai/auth",
        "free_note": "Gratis $0 · Modelos -free activos para OpenCode y coding agéntico.",
    },
    {
        "id": "openrouter", "name": "OpenRouter", "tier": "free",
        "base_url": "https://openrouter.ai/api/v1",
        "signup": "https://openrouter.ai/settings/keys",
        "free_note": "Gratis $0 · Catálogo :free (50 req/día sin saldo, 1000/día con $10).",
    },
    {
        "id": "groq", "name": "Groq", "tier": "free",
        "base_url": "https://api.groq.com/openai/v1",
        "signup": "https://console.groq.com/keys",
        "free_note": "Gratis $0 · Plan gratuito ultrarrápido (Llama 3.3 70B, Qwen3 32B, Kimi K2).",
    },
    {
        "id": "gemini", "name": "Google AI Studio", "tier": "free",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "signup": "https://aistudio.google.com/apikey",
        "free_note": "Gratis $0 · Gemini 2.5 Flash/Pro con 1M de contexto. Admite multi-clave.",
    },
    {
        "id": "cheaperinference", "name": "CheaperInference", "tier": "free",
        "base_url": "https://api.cheaperinference.com/v1",
        "signup": "https://www.cheaperinference.com",
        "free_note": "Gratis $0 · Nivel gratuito para DeepSeek V4.1 Flash, Nemotron 3.5 y Muse Ember.",
    },
    {
        "id": "runcomputer", "name": "RunComputer", "tier": "free",
        "base_url": "https://api.runcomputer.id/v1",
        "signup": "https://runcomputer.id",
        "free_note": "Catalogo mixto pago/promo. Los '-free' cuestan $0.0027-$0.0054 por 1M y requieren saldo: la cuenta responde 402 sin credito.",
    },
    {
        "id": "cloudflare", "name": "Cloudflare Workers AI", "tier": "free",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/v1",
        "signup": "https://dash.cloudflare.com/?to=/:account/ai/workers-ai",
        "free_note": "Gratis $0 · 10.000 neurons/día sin costo. Requiere tu Account ID.",
        "requires_account_id": True,
    },
    {
        "id": "fortytwo", "name": "Fortytwo", "tier": "free",
        "base_url": "https://api.fortytwo.network/v1",
        "signup": "https://fortytwo.network",
        "free_note": "Gratis $0 · Razonamiento swarm gratuito (:free) con Qwen 3.8 y DeepSeek.",
    },
    {
        "id": "huggingface", "name": "Hugging Face", "tier": "free",
        "base_url": "https://router.huggingface.co/v1",
        "signup": "https://huggingface.co/settings/tokens",
        "free_note": "Gratis $0 · HF Inference Providers router con créditos mensuales gratuitos.",
    },
    {
        "id": "nvidia", "name": "NVIDIA NIM", "tier": "free",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "signup": "https://build.nvidia.com",
        "free_note": "Gratis $0 · Créditos gratuitos de desarrollo para DeepSeek R1, Qwen3 y Nemotron.",
    },
    {
        "id": "cerebras", "name": "Cerebras Inference", "tier": "free",
        "base_url": "https://api.cerebras.ai/v1",
        "signup": "https://cloud.cerebras.ai",
        "free_note": "Gratis $0 · 1M tokens/día gratis sin tarjeta y latencia extrema.",
        "starter_models": [
            {"id": "qwen-3-32b", "name": "Qwen 3 32B", "context": 131072, "pricing": "free"},
            {"id": "llama-3.3-70b", "name": "Llama 3.3 70B", "context": 131072, "pricing": "free"},
        ],
    },
    {
        "id": "sambanova", "name": "SambaNova Cloud", "tier": "free",
        "base_url": "https://api.sambanova.ai/v1",
        "signup": "https://cloud.sambanova.ai",
        "free_note": "Gratis $0 · Tier gratuito sin tarjeta para DeepSeek R1 y Llama 3.3.",
        "starter_models": [
            {"id": "gpt-oss-120b", "name": "GPT OSS 120B", "context": 131072, "pricing": "free"},
            {"id": "gemma-4-31B-it", "name": "Gemma 4 31B IT", "context": 262144, "pricing": "free"},
        ],
    },
    {
        "id": "github", "name": "GitHub Models", "tier": "free",
        "base_url": "https://models.inference.ai.azure.com",
        "signup": "https://github.com/settings/tokens",
        "free_note": "Gratis $0 · Cuota diaria gratuita con tu token personal de GitHub.",
        "starter_models": [
            {"id": "DeepSeek-R1", "name": "DeepSeek R1 (GitHub)", "context": 128000, "pricing": "free"},
            {"id": "gpt-4o", "name": "GPT-4o (GitHub Free)", "context": 128000, "pricing": "free"},
        ],
    },
    {
        "id": "cohere", "name": "Cohere", "tier": "free",
        "base_url": "https://api.cohere.ai/compatibility/v1",
        "signup": "https://dashboard.cohere.com/api-keys",
        "free_note": "Gratis $0 · Trial key gratuita sin tarjeta para Command A.",
        "starter_models": [
            {"id": "command-a-03-2025", "name": "Command A", "context": 256000, "pricing": "free"},
        ],
    },
    {
        "id": "ollama", "name": "Ollama (Local)", "tier": "free",
        "base_url": "http://127.0.0.1:11434/v1",
        "signup": "https://ollama.com/download",
        "free_note": "Local $0 · Modelos open source en tu equipo sin API key (las APIs cloud siguen primero).",
        "is_local": True,
        "starter_models": [
            {"id": "qwen3:4b", "name": "Qwen3 4B (Local)", "context": 32768, "pricing": "free"},
            {"id": "qwen2.5-coder:7b", "name": "Qwen 2.5 Coder 7B (Local)", "context": 32768, "pricing": "free"},
        ],
    },
    {
        "id": "zai", "name": "Z.AI", "tier": "free",
        "base_url": "https://api.z.ai/api/paas/v4",
        "signup": "https://z.ai/manage-apikey/apikey-list",
        "free_note": "Gratis $0 · GLM 4.7 Flash, 4.5 Flash y 4.6V Flash gratis sin tarjeta según la página de precios.",
    },
    {
        "id": "kilo", "name": "Kilo Gateway", "tier": "free",
        "base_url": "https://api.kilo.ai/api/gateway",
        "signup": "https://kilo.ai",
        "free_note": "Gratis $0 · Modelos :free y -free con 200 req/hora por IP según la lista verificada.",
    },
    {
        "id": "kado", "name": "Kado", "tier": "free",
        "base_url": "https://api.kado.so/v1",
        "signup": "https://kado.so/sign-up",
        "free_note": "Gratis $0 · Sin tarjeta, permanente según docs oficiales. Requiere safety_identifier por request; avisos de partners pueden aparecer en consultas comerciales.",
    },
    # Verificar saldo / Opcional
    {
        "id": "mistral", "name": "Mistral", "tier": "verify",
        "base_url": "https://api.mistral.ai/v1",
        "signup": "https://console.mistral.ai/api-keys",
        "free_note": "Verificar saldo · Tier Experiment: comprueba si tu cuenta requiere crédito previo.",
        "starter_models": [
            {"id": "ministral-8b-latest", "name": "Ministral 8B", "context": None, "pricing": "verify"},
            {"id": "ministral-14b-latest", "name": "Ministral 14B", "context": None, "pricing": "verify"},
            {"id": "mistral-small-latest", "name": "Mistral Small", "context": None, "pricing": "verify"},
            {"id": "mistral-medium-latest", "name": "Mistral Medium", "context": None, "pricing": "verify"},
            {"id": "codestral-latest", "name": "Codestral Latest", "context": 262144, "pricing": "verify"},
            {"id": "magistral-small-latest", "name": "Magistral Small", "context": None, "pricing": "verify"},
        ],
    },
    {
        "id": "requesty", "name": "Requesty", "tier": "verify",
        "base_url": "https://router.requesty.ai/v1",
        "signup": "https://app.requesty.ai/api-keys",
        "free_note": "Verificar · 200 req/día en modelos gratis según la lista; confirma precio 0 en /models antes de usar.",
    },
    {
        "id": "sensenova", "name": "SenseNova", "tier": "verify",
        "base_url": "https://token.sensenova.ai/v1",
        "signup": "https://token.sensenova.ai",
        "free_note": "Verificar · Cuota por puntos sin monto público. El modelo siempre razona: usa max_tokens grande (2000 o más).",
    },
    {
        "id": "sea-lion", "name": "SEA-LION", "tier": "verify",
        "base_url": "https://api.sea-lion.ai/v1",
        "signup": "https://playground.sea-lion.ai/key-manager",
        "free_note": "Promo trial · Clave trial para prototipos, 10 req/min sin tope diario publicado.",
    },
    # Pago / Con saldo (opcionales para el equipo)
    {
        "id": "deepseek", "name": "DeepSeek Direct", "tier": "paid",
        "base_url": "https://api.deepseek.com/v1",
        "signup": "https://platform.deepseek.com/api_keys",
        "free_note": "De pago · API oficial muy económica para DeepSeek Chat y Reasoner.",
        "starter_models": [
            {"id": "deepseek-chat", "name": "DeepSeek V3 Chat", "context": 128000, "pricing": "paid"},
            {"id": "deepseek-reasoner", "name": "DeepSeek R1 Reasoner", "context": 128000, "pricing": "paid"},
        ],
    },
    {
        "id": "openai", "name": "OpenAI", "tier": "paid",
        "base_url": "https://api.openai.com/v1",
        "signup": "https://platform.openai.com/api-keys",
        "free_note": "De pago · Endpoint oficial para GPT-4.1, o3, o4-mini y Codex.",
        "starter_models": [
            {"id": "gpt-4.1", "name": "GPT-4.1", "context": 1047576, "pricing": "paid"},
            {"id": "o4-mini", "name": "o4-mini", "context": 200000, "pricing": "paid"},
        ],
    },
    {
        "id": "anthropic", "name": "Anthropic", "tier": "paid",
        "base_url": "https://api.anthropic.com/v1",
        "signup": "https://console.anthropic.com/settings/keys",
        "free_note": "De pago · Endpoint OpenAI-compatible oficial para Claude Sonnet y Opus.",
        "starter_models": [
            {"id": "claude-sonnet-4-20250514", "name": "Claude Sonnet 4", "context": 200000, "pricing": "paid"},
        ],
    },
    {
        "id": "moonshot", "name": "Moonshot / Kimi", "tier": "paid",
        "base_url": "https://api.moonshot.ai/v1",
        "signup": "https://platform.moonshot.ai/console/api-keys",
        "free_note": "De pago · API oficial de Kimi K2 para coding y contexto amplio.",
        "starter_models": [
            {"id": "kimi-k2-0711-preview", "name": "Kimi K2", "context": 131072, "pricing": "paid"},
        ],
    },
    {
        "id": "zhipu", "name": "Z.ai / GLM", "tier": "paid",
        "base_url": "https://api.z.ai/api/paas/v4",
        "signup": "https://z.ai/manage-apikey/apikey-list",
        "free_note": "De pago · API oficial de GLM-4.5 / Coding Plan.",
        "starter_models": [
            {"id": "glm-4.5", "name": "GLM-4.5", "context": 128000, "pricing": "paid"},
        ],
    },
    {
        "id": "together", "name": "Together AI", "tier": "paid",
        "base_url": "https://api.together.xyz/v1",
        "signup": "https://api.together.xyz/settings/api-keys",
        "free_note": "De pago · Modelos open-weights dedicados sin límite diario estricto.",
        "starter_models": [
            {"id": "Qwen/Qwen3-Coder-480B-A35B-Instruct-FP8", "name": "Qwen3 Coder 480B FP8", "context": 262144, "pricing": "paid"},
        ],
    },
]
PRESET_MAP = {p["id"]: p for p in PRESETS}


def build_index(catalog):
    index, by_model = {}, {}
    snapshot = auto_sync.endpoint_snapshot()
    for provider_id, provider in catalog.get("providers", {}).items():
        provider_enabled = provider.get("enabled", True) is not False
        for model_id, meta in provider.get("models", {}).items():
            meta = auto_sync.effective_model(provider_id, model_id, meta, snapshot)
            if meta is None:
                continue
            alias = f"{provider_id}/{model_id}"
            workflows = meta.get("workflows")
            if not isinstance(workflows, list) or not workflows:
                workflows = detect.infer_workflows(model_id, meta.get("context"), True, provider_id)
            if meta.get("pricing") in ("retired", "verify"):
                continue
            if not provider_enabled or meta.get("enabled", True) is False:
                continue
            entry = {
                "alias": alias,
                "provider": provider_id,
                "provider_name": provider["name"],
                "model_id": model_id,
                "base_url": provider["base_url"].rstrip("/"),
                "name": meta.get("name", model_id),
                "context": meta.get("context"),
                "pricing": meta.get("pricing", "verify"),
                "workflows": workflows,
                "reasoning": meta.get("reasoning"),
                "capabilities": meta.get("capabilities"),
            }
            index[alias] = entry
            by_model.setdefault(model_id, []).append(entry)
    return index, by_model


INDEX, BY_MODEL = build_index(CATALOG)


def reload_catalog():
    global CATALOG, INDEX, BY_MODEL
    CATALOG = control.load_catalog()
    INDEX, BY_MODEL = build_index(CATALOG)


def _session_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load_sessions() -> list:
    """Session hashes persisted across service restarts. Never raw tokens."""
    try:
        rows = json.loads(SESSION_PATH.read_text())
        return [str(h) for h in rows if isinstance(h, str)][-64:] if isinstance(rows, list) else []
    except (OSError, ValueError, TypeError):
        return []


def _save_sessions(hashes: list) -> None:
    try:
        temp = SESSION_PATH.with_name(".sessions.json.tmp")
        temp.write_text(json.dumps(list(hashes)[-64:]) + "\n")
        os.chmod(temp, 0o600)
        temp.replace(SESSION_PATH)
    except OSError:
        pass


def _mark_retired(catalog, provider_id, model_id, reason):
    """Mark one catalog model as retired. Pure: mutates the dict it receives.

    Returns True only when the model existed and was still sellable, so a
    repeated upstream 404 for the same model does not rewrite the file.
    """
    provider = (catalog.get("providers") or {}).get(provider_id)
    if not isinstance(provider, dict):
        return False
    models = provider.get("models") or {}
    meta = models.get(model_id)
    if not isinstance(meta, dict) or meta.get("pricing") == "retired":
        return False
    meta["pricing"] = "retired"
    meta["runtime_retired"] = True
    meta["enabled"] = False
    meta["retired_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta["retired_reason"] = (reason or "el proveedor ya no ofrece este modelo")[:200]
    models[model_id] = meta
    return True


_retire_lock = threading.Lock()


_avail_lock = threading.Lock()
_avail_cache = {"at": 0.0, "providers": set()}
AVAIL_TTL = 60.0


def providers_with_keys():
    """Provider ids that can answer right now (a key, or a local runtime).

    Cached: the keychain spawns `security` per provider, so asking on every
    /v1/models request made the endpoint time out on a cold start.
    """
    now = time.monotonic()
    with _avail_lock:
        if _avail_cache["providers"] and now - _avail_cache["at"] < AVAIL_TTL:
            return set(_avail_cache["providers"])
    found = set()
    for provider_id, provider in (CATALOG.get("providers") or {}).items():
        base = (provider.get("base_url") or "").strip().rstrip("/")
        if provider_id in detect.LOCAL_RUNTIME_URLS and base in detect.LOCAL_RUNTIME_URLS[provider_id]:
            found.add(provider_id)
            continue
        try:
            if keychain.get_keys(provider_id):
                found.add(provider_id)
        except Exception:
            continue
    with _avail_lock:
        _avail_cache["providers"] = found
        _avail_cache["at"] = now
    return set(found)


def invalidate_availability():
    with _avail_lock:
        _avail_cache["at"] = 0.0


_agent_sync_timer = None
_agent_sync_lock = threading.Lock()


def _schedule_agent_sync(delay: float = 15.0):
    """Re-point the agents shortly after the catalog changes at runtime.

    A retirement must reach ZCode/Kilo/OpenCode configs without waiting
    for the next 4-hour cycle. Debounced: bursts of 404s collapse into a
    single write instead of rewriting six files per request.
    """
    global _agent_sync_timer
    with _agent_sync_lock:
        if _agent_sync_timer is not None:
            _agent_sync_timer.cancel()
        def run():
            try:
                _connect_agents_once()
            except Exception:
                pass
        _agent_sync_timer = threading.Timer(delay, run)
        _agent_sync_timer.daemon = True
        _agent_sync_timer.start()


def retire_model(provider_id, model_id, reason):
    """Retire a model at runtime after an upstream 404, and refresh the index."""
    with _retire_lock:
        if not _mark_retired(CATALOG, provider_id, model_id, reason):
            return False
        try:
            control.save_catalog(CATALOG)
            reload_catalog()
        except Exception:
            return False
    try:
        _schedule_agent_sync()
    except Exception:
        pass
    try:
        auto_sync._audit({
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "action": "retired_runtime",
            "providers": {provider_id: {"added": [], "retired": [model_id], "notes": [reason]}},
        })
    except Exception:
        pass
    return True


def resolve_model(requested):
    if requested in INDEX:
        return INDEX[requested]
    if "/" not in str(requested or ""):
        # A namespaced client strips the provider prefix and sends `auto`.
        alias = "selva/" + str(requested).strip()
        if alias in INDEX:
            return INDEX[alias]
    matches = BY_MODEL.get(requested, [])
    return matches[0] if len(matches) == 1 else None


def sanitize(body, upstream_model):
    clean = {key: body[key] for key in body if key in ALLOWED_FIELDS}
    if not isinstance(clean.get("messages"), list) or not clean["messages"]:
        raise ValueError("messages required")
    tools = clean.get("tools")
    if isinstance(tools, list):
        if not tools:
            clean.pop("tools", None)
            clean.pop("tool_choice", None)
        elif len(tools) > 256:
            seen, kept = set(), []
            for tool in tools:
                name = tool.get("function", {}).get("name") if isinstance(tool, dict) else None
                if not name or name in seen:
                    continue
                seen.add(name)
                kept.append(tool)
                if len(kept) == 256:
                    break
            clean["tools"] = kept
            choice = clean.get("tool_choice")
            if isinstance(choice, dict) and choice.get("function", {}).get("name") not in seen:
                clean.pop("tool_choice", None)
    clean["model"] = upstream_model
    return clean


def provider_key(provider):
    return keychain.get(provider)


class Handler(BaseHTTPRequestHandler):
    server_version = "SelvaAPI"
    sys_version = ""

    def log_message(self, *args):
        pass

    def _send(self, status, payload, content_type="application/json; charset=utf-8", cookie=False, extra_headers=None):
        if status == 200 and getattr(self.server, "sync_enabled", False) and self.command == "POST" and (
                self.path.startswith(("/api/keys", "/api/providers", "/api/models", "/api/settings"))):
            invalidate_availability()
            _schedule_agent_sync(2)
            if self.path in ("/api/keys", "/api/providers", "/api/providers/cloudflare-account", "/api/providers/toggle"):
                _sync_requested.set()
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for hk, hv in (extra_headers or {}).items():
            self.send_header(hk, hv)
        csp = (
            "default-src 'self'; script-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' https: data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'self'"
        )
        if not ALLOW_PROXY:
            csp += "; frame-ancestors 'none'"
        self.send_header("Content-Security-Policy", csp)
        if cookie:
            token = secrets.token_urlsafe(32)
            with self.server.session_lock:
                if len(self.server.sessions) >= 64:
                    self.server.sessions.pop(0)
                self.server.sessions.append(_session_digest(token))
                if getattr(self.server, "persist_sessions", False):
                    _save_sessions(self.server.sessions)
            if ALLOW_PROXY and self.headers.get("X-Forwarded-Proto") == "https":
                cookie_flags = "HttpOnly; SameSite=None; Secure; Path=/"
            elif ALLOW_PROXY:
                cookie_flags = "HttpOnly; SameSite=Lax; Path=/"
            else:
                cookie_flags = "HttpOnly; SameSite=Strict; Path=/"
            self.send_header("Set-Cookie", "selva_api_session=" + token + "; " + cookie_flags)
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _host_ok(self):
        if ALLOW_PROXY:
            return True
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_port
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _origin_ok(self):
        if ALLOW_PROXY:
            return True
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_port
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def _session_ok(self):
        try:
            jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            value = jar["selva_api_session"].value
            digest = _session_digest(value)
            with self.server.session_lock:
                return any(secrets.compare_digest(digest, token) for token in self.server.sessions)
        except (KeyError, cookies.CookieError):
            return False

    def _bearer_ok(self):
        expected = keychain.ensure_gateway_token()
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            return hmac.compare_digest(header[7:].encode(), expected.encode())
        api_key = self.headers.get("x-api-key", "")
        if api_key:
            return hmac.compare_digest(api_key.encode(), expected.encode())
        return False

    def _allow_paid_fallback(self) -> bool:
        return bool((CATALOG.get("settings") or {}).get("allow_paid_fallback", False))

    def _state(self):
        now = time.monotonic()
        cached_at, cached = _STATE_CACHE[1] if _STATE_CACHE[1] else (0.0, None)
        if cached is not None and now - cached_at < STATE_TTL:
            return cached
        allow_paid = self._allow_paid_fallback()
        # Snapshot from disk (atomic replace), never the live dict: the
        # auto-sync thread and POST handlers may be mutating CATALOG
        # while this iterates.
        catalog_snapshot = control.load_catalog()
        providers = []
        for provider_id, provider in catalog_snapshot.get("providers", {}).items():
            hints = keychain.key_hints(provider_id)
            if not hints:
                fallback_secret = keychain.get(provider_id)
                if fallback_secret:
                    hints = [{"index": 0, "hint": keychain._mask(fallback_secret), "primary": True}]
            pool = keychain.get_keys(provider_id)
            if not pool and hints:
                only_key = keychain.get(provider_id)
                pool = [only_key] if only_key else []
            for hint in hints:
                hint_index = hint.get("index", 0)
                hint["cooldown"] = (health.key_cooldown_remaining(provider_id, pool[hint_index])
                                    if hint_index < len(pool) else 0)
            is_local = self._is_local_runtime(provider_id)
            secret_exists = bool(hints) or is_local
            preset = PRESET_MAP.get(provider_id, {})
            base_url = provider.get("base_url", "")
            models_out = []
            snapshot = auto_sync.endpoint_snapshot() if provider_id == "openrouter" else {}
            for model_id, meta in provider.get("models", {}).items():
                meta = auto_sync.effective_model(provider_id, model_id, meta, snapshot)
                if meta is None or meta.get("pricing") == "retired":
                    continue
                workflows = meta.get("workflows")
                if not isinstance(workflows, list) or not workflows:
                    workflows = detect.infer_workflows(model_id, meta.get("context"), True, provider_id)
                caps = meta.get("capabilities") or {}
                slug = routing.canonical_model_slug(model_id, provider_id)
                models_out.append({
                    "alias": f"{provider_id}/{model_id}",
                    "modelId": model_id,
                    "name": meta.get("name", model_id),
                    "context": meta.get("context"),
                    "pricing": meta.get("pricing", "free"),
                    "enabled": meta.get("enabled", True) is not False and provider.get("enabled", True) is not False,
                    "workflows": workflows,
                    "reasoning": meta.get("reasoning"),
                    "capabilities": caps or None,
                    "profile": profiles.profile_for(slug, caps, meta.get("context")),
                    "retired_reason": meta.get("retired_reason"),
                    "health": health.state_for(provider_id, model_id),
                    "verified": not str(meta.get("name", "")).startswith("[VERIFICAR]"),
                })
            tier = provider.get("tier") or preset.get("tier")
            if not tier:
                if models_out and all(m.get("pricing") == "paid" for m in models_out):
                    tier = "paid"
                elif models_out and all(m.get("pricing") == "verify" for m in models_out):
                    tier = "verify"
                else:
                    tier = "free"
            providers.append({
                "id": provider_id,
                "name": provider["name"],
                "base_url": base_url,
                "tier": tier,
                "is_local": is_local,
                "has_logo": bool(logos.provider_logo(provider_id)),
                "signup": preset.get("signup"),
                "free_note": preset.get("free_note"),
                "requires_account_id": bool(preset.get("requires_account_id")),
                "needs_account_id": "{ACCOUNT_ID}" in base_url,
                "has_key": secret_exists,
                "keys_count": len(hints),
                "key_hints": hints,
                "hint": hints[0]["hint"] if hints else ("local" if is_local else None),
                "models": models_out,
            })

        virtual_routes = []
        for route in routing.VIRTUAL_ROUTES:
            candidates = routing.rank_candidates(
                route["alias"], INDEX, health, self._key_list, allow_paid_fallback=allow_paid
            )
            if route["alias"] == "selva/auto-agentic-1m" and not candidates:
                continue
            primary = candidates[0] if candidates else None
            primary_health = health.state_for(primary["provider"], primary["model_id"]) if primary else None
            families = {}
            for c in candidates:
                slug = routing.canonical_model_slug(c["model_id"], c["provider"])
                families[slug] = families.get(slug, 0) + 1
            virtual_routes.append({
                **route,
                "ready_count": len(candidates),
                "model_count": len(families),
                "primary_target": primary["alias"] if primary else None,
                "primary_provider": primary["provider_name"] if primary else None,
                "primary_health": primary_health,
                "candidates": [
                    {
                        "alias": c["alias"],
                        "name": c["name"],
                        "provider": c["provider"],
                        "provider_name": c["provider_name"],
                        "pricing": c.get("pricing", "free"),
                        "context": c.get("context"),
                        "model_id": c["model_id"],
                        "canonical": routing.canonical_model_slug(c["model_id"], c["provider"]),
                        "workflow_quality": routing.quality_for(
                            routing.canonical_model_slug(c["model_id"], c["provider"]),
                            route.get("workflow"),
                        ),
                        "health": health.state_for(c["provider"], c["model_id"]),
                    }
                    for c in candidates[:8]
                ],
            })

        retired_models = []
        for provider_id, provider in catalog_snapshot.get("providers", {}).items():
            for model_id, meta in (provider.get("models") or {}).items():
                if meta.get("pricing") == "retired":
                    retired_models.append({
                        "alias": f"{provider_id}/{model_id}",
                        "provider": provider_id,
                        "name": meta.get("name", model_id),
                        "reason": meta.get("retired_reason") or "pasó a pago o desapareció del catálogo gratis",
                        "retired_at": meta.get("retired_at"),
                    })
        state = {
            "providers": providers,
            "virtual_routes": virtual_routes,
            "workflow_guide": routing.WORKFLOW_GUIDE,
            "recommendations": profiles.RECOMMENDATIONS,
            "retired_models": retired_models,
            "recent_routes": health.recent_routes(),
            "usage_stats": health.usage_stats(),
            "discovery_sources": control.DISCOVERY_SOURCES,
            "news_categories": discover_radar.NEWS_CATEGORIES,
            "settings": {"allow_paid_fallback": allow_paid},
            "token_ready": bool(keychain.get("gateway-token")),
            "port": self.server.server_port,
            "storage_backend": keychain.backend_name(),
            "agents": control.agents_state(),
            "assistant": {"model": "nvidia/nemotron-3-ultra-550b-a55b", "provider": "nvidia"},
        }
        _STATE_CACHE[0] = _STATE_CACHE[1]
        _STATE_CACHE[1] = (time.monotonic(), state)
        return state

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "Host no permitido"})
        if self.path.startswith("/auth/callback?") and not ALLOW_PROXY:
            try:
                enabled = plan.callback(self.path.partition("?")[2])
                _connect_agents_once()
                message = "ChatGPT conectado. Vuelve a Selva API." if enabled else "Sesión iniciada sin permiso para usar el plan."
                return self._send(200, message.encode(), "text/plain; charset=utf-8")
            except Exception:
                return self._send(400, "No se completó la conexión. Revisa Proveedores en Selva API.".encode(), "text/plain; charset=utf-8")
        if self.path == "/":
            panel = (ROOT / "panel.html").read_bytes()
            return self._send(200, panel, "text/html; charset=utf-8", cookie=True)
        if self.path.startswith("/covers/") and self.path.endswith(".jpg"):
            cover_name = self.path[len("/covers/"):]
            if cover_name not in ("open_models.jpg", "coding_agents.jpg", "github_builds.jpg", "genai_marketing.jpg"):
                return self._send(404, {"error": "Not found"})
            cover_path = ROOT / "logos" / "covers" / cover_name
            if not cover_path.is_file():
                return self._send(404, {"error": "Not found"})
            return self._send(200, cover_path.read_bytes(), "image/jpeg")
        if self.path == "/favicon.svg":
            return self._send(200, logos.favicon(), "image/svg+xml; charset=utf-8")
        if self.path in ("/styles.css", "/app.js"):
            name = self.path.lstrip("/")
            content_type = "text/css; charset=utf-8" if name.endswith(".css") else "text/javascript; charset=utf-8"
            return self._send(200, (ROOT / name).read_bytes(), content_type)
        if self.path == "/health":
            return self._send(200, {"status": "ok"})
        if self.path == "/api/state":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, self._state())
        if self.path == "/api/providers/available":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            available = [{**p, "has_logo": bool(logos.provider_logo(p["id"]))} for p in PRESETS]
            return self._send(200, {"providers": available})
        if self.path == "/api/catalog/sync" or self.path.startswith("/api/catalog/sync?"):
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            try:
                return self._send(200, _run_auto_sync_once() or {"ok": True})
            except Exception:
                return self._send(500, {"error": "No se pudo sincronizar el catálogo"})
        if self.path == "/api/discover" or self.path.startswith("/api/discover?"):
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            force = "refresh=1" in self.path
            return self._send(200, control.discover_free(CATALOG, self._key_list, force=force))
        if self.path == "/api/news" or self.path.startswith("/api/news?"):
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            force = "refresh=1" in self.path
            return self._send(200, discover_radar.fetch_news(CATALOG, force=force))
        if self.path == "/api/youtube/channels":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"channels": youtube_channels.public_list()})
        if self.path == "/api/novedades" or self.path.startswith("/api/novedades?"):
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            force = "refresh=1" in self.path
            return self._send(200, build_novedades(force=force))
        if self.path == "/api/hardware":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, hardware.analyze_machine())
        if self.path.startswith("/agent-logo/") and self.path.endswith(".svg"):
            agent_id = self.path[len("/agent-logo/"):-4]
            if agent_id not in logos.AGENT_FILES:
                return self._send(404, {"error": "Not found"})
            return self._send(200, logos.agent_logo(agent_id), logos.agent_content_type(agent_id))
        if self.path.startswith("/brand-logo/"):
            raw_path = self.path[len("/brand-logo/"):]
            path_part, _, query_part = raw_path.partition("?")
            model_id = unquote(path_part)
            data = logos.brand_logo(model_id)
            if data:
                return self._send(200, data, logos.brand_content_type(model_id))
            prov_id = ""
            for pair in query_part.split("&"):
                if pair.startswith("provider="):
                    prov_id = unquote(pair.split("=", 1)[1])
                    break
            if prov_id and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", prov_id):
                pdata = logos.provider_logo(prov_id)
                if pdata:
                    return self._send(200, pdata, logos.content_type(prov_id))
            return self._send(200, logos.monogram_svg(model_id), "image/svg+xml; charset=utf-8")
        if self.path == "/api/agents":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"agents": control.agents_state()})
        if self.path.startswith("/logo/") and self.path.endswith(".svg"):
            provider_id = self.path[len("/logo/"):-4]
            if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", provider_id):
                return self._send(404, {"error": "Not found"})
            logo_data = logos.provider_logo(provider_id)
            if logo_data is None:
                return self._send(200, logos.monogram_svg(provider_id), "image/svg+xml; charset=utf-8")
            return self._send(200, logo_data, logos.content_type(provider_id))
        if self.path == "/api/token/copy":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            token = keychain.ensure_gateway_token()
            if sys.platform == "darwin":
                script = 'set the clipboard to "' + token.replace('"', '') + '"'
                try:
                    subprocess.run(["osascript", "-e", script], check=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return self._send(200, {"ok": True})
                except Exception:
                    pass
            return self._send(200, {"ok": True, "token": token})
        if self.path == "/api/token":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"token": keychain.ensure_gateway_token()})
        if self.path == "/api/agents/connect":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            try:
                import connect_agents
                return self._send(200, connect_agents.connect_all())
            except Exception:
                return self._send(500, {"error": "No se pudieron conectar los agentes"})
        if self.path == "/v1/models":
            if not self._bearer_ok():
                return self._send(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
            # Only advertise what can actually answer right now: a provider
            # with a key (or a local runtime) and a model that is not paid
            # when the paid fallback is off. A stale entry in the client list
            # is what makes ZCode or OpenCode fail on a model upstream retired.
            allow_paid = self._allow_paid_fallback()
            available = providers_with_keys()
            concrete = []
            for entry in INDEX.values():
                if entry["provider"] not in available:
                    continue
                if not allow_paid and entry.get("pricing") in ("paid", "credits"):
                    continue
                concrete.append(entry)
            data = [
                {"id": r["alias"], "object": "model", "owned_by": "selva", "name": r["name"], "context_length": r["context"]}
                for r in routing.VIRTUAL_ROUTES
                if r["alias"] != "selva/auto-agentic-1m" or any(
                    routing.long_agent(m) and (allow_paid or m["pricing"] == "free") for m in concrete)
            ] + [
                {"id": entry["alias"], "object": "model", "owned_by": entry["provider"],
                 "name": auto_sync.agent_label(entry, entry["model_id"], entry["provider_name"]),
                 "pricing": entry["pricing"],
                 "capabilities": entry.get("capabilities") or {},
                 **({"context_length": entry["context"]} if entry.get("context") else {}),
                 **({"reasoning": entry["reasoning"], "reasoningEfforts": entry["reasoning"].get("efforts", {})} if entry.get("reasoning") else {})}
                for entry in concrete
            ]
            if not ALLOW_PROXY:
                data.extend({"id":m["id"], "object":"model", "owned_by":"chatgpt", "name":m["name"],
                             "pricing":"subscription","context_length":m["declared_context"],
                             "capabilities":m["capabilities"]} for m in plan.available())
            return self._send(200, {"object": "list", "data": data})
        return self._send(404, {"error": "Not found"})

    def _read_json(self, limit=4_000_000):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = -1
        if not 0 < size <= limit:
            raise ValueError("invalid size")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("incomplete body")
        return json.loads(data)

    def do_POST(self):
        self._payload = None
        if self.path in ("/v1/chat/completions", "/v1/messages"):
            if not self._host_ok():
                return self._send(403, {"error": "Host no permitido"})
            if not self._bearer_ok():
                return self._send(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._send(415, {"error": "Formato no permitido"})
            try:
                payload = self._read_json(limit=16_000_000)
            except (ValueError, UnicodeError):
                return self._send(400, {"error": "JSON inválido"})
            if not isinstance(payload, dict):
                return self._send(400, {"error": "JSON inválido"})
            if self.path == "/v1/messages":
                return self._anthropic_messages(payload)
            return self._chat(payload)

        if (not self._host_ok() or not self._session_ok()
                or self.headers.get("X-Selva-Request") != "1"
                or not self._origin_ok()):
            return self._send(403, {"error": "Solicitud local no autorizada"})

        if self.path.startswith("/api/chatgpt/") and not ALLOW_PROXY:
            action = self.path.rsplit("/",1)[1]
            try:
                if action == "login":
                    plan.start(self.server.server_port)
                elif action == "sync":
                    plan.sync()
                    _connect_agents_once()
                elif action == "logout":
                    revoked = plan.disconnect()
                    _connect_agents_once()
                    return self._send(200, {**plan.status(), "revoked":revoked})
                elif action != "status":
                    return self._send(404, {"error":"Acción desconocida"})
                return self._send(200, plan.status())
            except Exception:
                return self._send(502, {"error":"No se pudo actualizar ChatGPT. Revisa la conexión y el acceso al llavero."})

        if self.path == "/api/token/copy":
            token = keychain.ensure_gateway_token()
            if sys.platform == "darwin":
                script = 'set the clipboard to "' + token.replace('"', '') + '"'
                try:
                    subprocess.run(["osascript", "-e", script], check=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return self._send(200, {"ok": True})
                except Exception:
                    pass
            return self._send(200, {"ok": True, "token": token})

        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(415, {"error": "Formato no permitido"})
        payload = getattr(self, "_payload", None)
        if payload is None:
            try:
                payload = self._read_json()
            except (ValueError, UnicodeError):
                return self._send(400, {"error": "JSON inválido"})
        if not isinstance(payload, dict):
            return self._send(400, {"error": "JSON inválido"})

        if self.path == "/api/agents/connect":
            try:
                import connect_agents
                agent = payload.get("agent")
                entries = connect_agents.models()
                token = keychain.ensure_gateway_token()
                fn_map = {
                    "opencode": connect_agents.opencode,
                    "kilo": connect_agents.kilo,
                    "zcode": connect_agents.zcode,
                    "dsh": connect_agents.dsh,
                    "codex": connect_agents.codex,
                    "claude": connect_agents.claude,
                }
                if isinstance(agent, str) and agent in fn_map:
                    path_written = fn_map[agent](entries, token)
                    return self._send(200, {"ok": True, "agent": agent, "path": path_written, "models": len(entries)})
                return self._send(200, connect_agents.connect_all())
            except Exception:
                return self._send(500, {"error": "No se pudieron conectar los agentes"})

        if self.path == "/api/detect-models":
            try:
                provider_id = str(payload.get("provider") or "").strip().lower()
                existing = []
                if provider_id in CATALOG["providers"]:
                    existing = list(CATALOG["providers"][provider_id]["models"])
                base_url = payload.get("base_url") or (CATALOG["providers"].get(provider_id) or {}).get("base_url")
                key = payload.get("key") or (keychain.get(provider_id) if provider_id else None)
                include_paid = bool(payload.get("include_paid"))
                result = detect.discover(base_url, key, existing, provider_id=provider_id, include_paid=include_paid)
            except ValueError as error:
                return self._send(400, {"error": str(error), "error_code": "detect_failed"})
            return self._send(200, result)

        if self.path == "/api/providers/sync":
            provider_id = str(payload.get("provider") or "").strip().lower()
            provider = CATALOG["providers"].get(provider_id)
            if not provider:
                return self._send(400, {"error": "Proveedor desconocido"})
            if provider.get("tier") != "paid" and not payload.get("metadata_only") and provider_id not in detect.LOCAL_RUNTIME_URLS:
                try:
                    result = _sync_provider(provider_id)
                except Exception:
                    return self._send(502, {"error":"No se pudo sincronizar el catálogo"})
                if result.get("notes") and not result["added"] and not result["kept"]:
                    return self._send(409, {"error":result["notes"][0]})
                return self._send(200, {"ok":True,"added":len(result["added"]),
                    "updated":len(result["retired"]), "total":len(CATALOG["providers"][provider_id]["models"])})
            base_url = provider.get("base_url", "")
            if "{ACCOUNT_ID}" in base_url:
                return self._send(400, {"error": "Configura primero tu Cloudflare Account ID"})
            key = keychain.get(provider_id)
            existing = list(provider.get("models", {}))
            is_paid_prov = provider.get("tier") == "paid"
            try:
                result = detect.discover(base_url, key, existing, provider_id=provider_id, include_paid=is_paid_prov)
            except ValueError as error:
                return self._send(400, {"error": str(error)})
            added = 0
            updated = 0
            for item in result.get("updates", []):
                meta = provider["models"].get(item["id"])
                if meta is not None and meta.get("reasoning") != item["reasoning"]:
                    meta["reasoning"] = item["reasoning"]
                    updated += 1
            pool_to_add = result.get("paid") if is_paid_prov and not result.get("free") else result.get("free")
            for item in ([] if payload.get("metadata_only") else (pool_to_add or [])[:12]):
                mid = item["id"]
                if mid not in provider["models"]:
                    provider["models"][mid] = {
                        "name": str(item.get("name") or mid)[:160],
                        "context": item.get("context"),
                        "pricing": item.get("pricing") or ("paid" if is_paid_prov else "free"),
                        "workflows": item.get("workflows") or ["vibecoding"],
                        **({"reasoning": item["reasoning"]} if item.get("reasoning") else {}),
                    }
                    added += 1
            if added or updated:
                control.save_catalog(CATALOG)
                reload_catalog()
            return self._send(200, {
                "ok": True,
                "added": added,
                "updated": updated,
                "available_free": len(result.get("free") or []),
                "total": result.get("total", 0),
            })

        if self.path == "/api/providers/cloudflare-account":
            account_id = str(payload.get("account_id") or "").strip()
            if not re.fullmatch(r"[a-zA-Z0-9_-]{8,64}", account_id):
                return self._send(400, {"error": "Account ID de Cloudflare inválido"})
            if "cloudflare" not in CATALOG["providers"]:
                return self._send(400, {"error": "Cloudflare no está en el catálogo"})
            CATALOG["providers"]["cloudflare"]["base_url"] = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True})

        if self.path == "/api/keys":
            provider, secret = payload.get("provider"), payload.get("key")
            mode = payload.get("mode", "replace")
            if not isinstance(provider, str) or provider not in CATALOG["providers"]:
                return self._send(400, {"error": "Proveedor desconocido"})
            if not isinstance(secret, str) or not secret.strip():
                return self._send(400, {"error": "Clave vacía"})
            try:
                if mode == "append":
                    count = keychain.add_key(provider, secret.strip())
                else:
                    keychain.put(provider, secret.strip())
                    count = len(keychain.get_keys(provider))
                invalidate_availability()
            except Exception:
                return self._send(500, {"error": "No se pudo guardar la clave"})
            return self._send(200, {"ok": True, "keys_count": count})

        if self.path == "/api/keys/delete":
            provider = payload.get("provider")
            if not isinstance(provider, str) or provider not in CATALOG["providers"]:
                return self._send(400, {"error": "Proveedor desconocido"})
            index = payload.get("index")
            if isinstance(index, int):
                count = keychain.remove_key_at(provider, index)
                return self._send(200, {"ok": True, "keys_count": count})
            keychain.delete(provider)
            return self._send(200, {"ok": True, "keys_count": 0})

        if self.path == "/api/health/check":
            model = payload.get("model") or {}
            provider_id, model_id = model.get("provider"), model.get("id")
            provider = CATALOG["providers"].get(provider_id)
            if not provider or model_id not in provider["models"]:
                return self._send(400, {"error": "Modelo desconocido"})
            if "{ACCOUNT_ID}" in (provider.get("base_url") or ""):
                return self._send(409, {"error": "Configura primero el Account ID de Cloudflare"})
            key = keychain.get(provider_id) or ("local" if self._is_local_runtime(provider_id) else None)
            if not key:
                return self._send(409, {"error": "Falta la clave del proveedor"})
            return self._send(200, health.check_model(provider_id, model_id, provider, key))

        if self.path == "/api/health/check-all":
            results = {}
            skipped = 0
            for provider_id, provider in CATALOG.get("providers", {}).items():
                key = keychain.get(provider_id) or ("local" if self._is_local_runtime(provider_id) else None)
                if not key or "{ACCOUNT_ID}" in (provider.get("base_url") or ""):
                    skipped += len(provider.get("models", {}))
                    continue
                for model_id, meta in provider.get("models", {}).items():
                    if meta.get("pricing") != "free" or not meta.get("enabled",True):
                        continue
                    results[f"{provider_id}/{model_id}"] = health.check_model(provider_id, model_id, provider, key)
            return self._send(200, {"results": results, "checked": len(results), "skipped": skipped})

        if self.path == "/api/hardware/recommend":
            raw_ram = payload.get("ram_gb")
            ram_gb = None
            if raw_ram is not None:
                if isinstance(raw_ram, bool) or not isinstance(raw_ram, (int, float)) or not (2 <= float(raw_ram) <= 512):
                    return self._send(400, {"error": "RAM inválida (2 a 512 GB)"})
                ram_gb = float(raw_ram)
            unified = payload.get("unified_memory")
            if unified is not None and not isinstance(unified, bool):
                return self._send(400, {"error": "unified_memory inválido"})
            raw_vram = payload.get("vram_gb")
            vram_gb = None
            if raw_vram is not None:
                if isinstance(raw_vram, bool) or not isinstance(raw_vram, (int, float)) or not (1 <= float(raw_vram) <= 512):
                    return self._send(400, {"error": "VRAM inválida"})
                vram_gb = float(raw_vram)
            return self._send(200, hardware.analyze_machine(ram_gb=ram_gb, unified_memory=unified, vram_gb=vram_gb))

        if self.path == "/api/assistant/ask":
            question = str(payload.get("question") or "").strip()
            if not question or len(question) > 2000:
                return self._send(400, {"error": "Pregunta inválida"})
            entry = None
            for candidate in INDEX.values():
                if candidate.get("provider") == "nvidia" and "nemotron-3-ultra" in str(candidate.get("model_id", "")).lower():
                    entry = candidate
                    break
            if not entry:
                return self._send(503, {"error": "Modelo IA interno no disponible (configura tu clave de NVIDIA)"})
            keys = _model_key_lookup("nvidia")
            if not keys:
                return self._send(503, {"error": "Configura tu clave gratuita de NVIDIA para el asistente"})
            enabled_free = [
                e["alias"] for e in INDEX.values()
                if e.get("pricing") == "free"
            ][:40]
            context = (
                "Contexto Selva API (solo estos alias gratis estan activos): "
                + ", ".join(enabled_free)
                + ". Responde en espanol, breve y claro: que conviene encender/apagar, "
                "que modelo usar por tarea y que novedades vigilar."
            )
            body = {
                "model": entry["model_id"],
                "messages": [
                    {"role": "system", "content": context},
                    {"role": "user", "content": question},
                ],
                "max_tokens": 900,
                "temperature": 0.2,
            }
            provider_url = entry["base_url"].rstrip("/")
            request = Request(
                provider_url + "/chat/completions",
                data=json.dumps(body).encode(),
                headers={
                    "Authorization": "Bearer " + keys[0],
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            try:
                with urlopen(request, timeout=90) as response:
                    data = json.loads(response.read(1_000_000))
            except Exception:
                return self._send(502, {"error": "El modelo IA interno no respondio"})
            choices = data.get("choices") or []
            answer = (((choices[0].get("message") or {}).get("content") or "").strip() if choices else "")
            if not answer:
                return self._send(502, {"error": "Respuesta vacia del asistente"})
            return self._send(200, {"ok": True, "model": entry["alias"], "answer": answer})

        if self.path == "/api/assistant/insights":
            try:
                summary = _run_auto_sync_once() or {}
            except Exception:
                summary = {}
            notes = summary.get("ai_notes") or []
            return self._send(200, {"ok": True, "summary": summary, "ai_notes": notes})

        if self.path == "/api/discover":
            return self._send(200, control.discover_free(CATALOG, self._key_list, force=bool(payload.get("refresh"))))

        if self.path == "/api/news":
            return self._send(200, discover_radar.fetch_news(CATALOG, force=bool(payload.get("refresh"))))

        if self.path == "/api/youtube/channels":
            try:
                info, added = youtube_channels.add(payload.get("url"), payload.get("name"))
            except ValueError as error:
                return self._send(400, {"error": str(error)})
            discover_radar.invalidate_news()
            return self._send(200, {"ok": True, "added": added, "channel": info,
                                    "channels": youtube_channels.public_list()})

        if self.path == "/api/youtube/channels/remove":
            target = payload.get("target") or payload.get("channel_id") or payload.get("url") or ""
            removed = youtube_channels.remove(target)
            if not removed:
                return self._send(404, {"error": "Canal no encontrado entre los personalizados"})
            discover_radar.invalidate_news()
            return self._send(200, {"ok": True, "removed": removed.get("name"),
                                    "channels": youtube_channels.public_list()})

        if self.path == "/api/settings":
            _STATE_CACHE[1] = None
            allow_paid = payload.get("allow_paid_fallback")
            if not isinstance(allow_paid, bool):
                return self._send(400, {"error": "Valor inválido para allow_paid_fallback"})
            CATALOG.setdefault("settings", {})["allow_paid_fallback"] = allow_paid
            control.save_catalog(CATALOG)
            return self._send(200, {"ok": True, "settings": CATALOG["settings"]})

        if self.path == "/api/providers":
            try:
                provider_id, provider = control.validate_provider(payload)
            except ValueError as error:
                return self._send(400, {"error": str(error)})
            if not provider["models"] and provider_id in CATALOG["providers"]:
                return self._send(409, {"error":"El proveedor ya existe. Usa Sincronizar."})
            CATALOG["providers"][provider_id] = provider
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True, "provider": provider_id})

        if self.path == "/api/providers/delete":
            provider_id = payload.get("provider")
            if not isinstance(provider_id, str) or provider_id not in CATALOG["providers"]:
                return self._send(400, {"error": "Proveedor desconocido"})
            CATALOG["providers"].pop(provider_id, None)
            control.save_catalog(CATALOG)
            keychain.delete(provider_id)
            reload_catalog()
            return self._send(200, {"ok": True})

        if self.path == "/api/models":
            provider_id = payload.get("provider")
            model = payload.get("model")
            if provider_id not in CATALOG["providers"] or not isinstance(model, dict):
                return self._send(400, {"error": "Proveedor desconocido", "error_code": "provider_unknown"})
            model_id = str(model.get("id", "")).strip()
            if not model_id or len(model_id) > 200:
                return self._send(400, {"error": "Modelo inválido"})
            context = model.get("context")
            if context is not None and (not isinstance(context, int) or context <= 0):
                return self._send(400, {"error": "Contexto inválido"})
            workflows = model.get("workflows")
            if not isinstance(workflows, list) or not workflows:
                workflows = detect.infer_workflows(model_id, context, True, provider_id)
            pricing = model.get("pricing") if model.get("pricing") in ("free", "verify", "paid") else "free"
            CATALOG["providers"][provider_id]["models"][model_id] = {
                "name": str(model.get("name") or model_id)[:160],
                "context": context,
                "pricing": pricing,
                "workflows": workflows[:6],
            }
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True})

        if self.path == "/api/models/toggle":
            provider_id = payload.get("provider")
            model_id = payload.get("id")
            enabled = payload.get("enabled")
            provider = CATALOG["providers"].get(provider_id) if isinstance(provider_id, str) else None
            if not provider or not isinstance(model_id, str) or model_id not in provider.get("models", {}):
                return self._send(400, {"error": "Modelo desconocido"})
            if not isinstance(enabled, bool):
                return self._send(400, {"error": "Valor inválido para enabled"})
            provider["models"][model_id]["enabled"] = enabled
            if not enabled:
                provider["models"][model_id].pop("probe_pending",None)
                provider["models"][model_id].pop("runtime_retired",None)
            control.save_catalog(CATALOG)
            reload_catalog()
            _STATE_CACHE[1] = None
            try:
                import connect_agents
                connect_agents.connect_all()
            except Exception:
                pass
            return self._send(200, {"ok": True, "provider": provider_id, "id": model_id, "enabled": enabled})

        if self.path == "/api/providers/toggle":
            provider_id = payload.get("provider")
            enabled = payload.get("enabled")
            provider = CATALOG["providers"].get(provider_id) if isinstance(provider_id, str) else None
            if not provider:
                return self._send(400, {"error": "Proveedor desconocido"})
            if not isinstance(enabled, bool):
                return self._send(400, {"error": "Valor inválido para enabled"})
            provider["enabled"] = enabled
            control.save_catalog(CATALOG)
            reload_catalog()
            _STATE_CACHE[1] = None
            try:
                import connect_agents
                connect_agents.connect_all()
            except Exception:
                pass
            return self._send(200, {"ok": True, "provider": provider_id, "enabled": enabled})

        if self.path == "/api/models/delete":
            provider_id = payload.get("provider")
            model_id = payload.get("id")
            provider = CATALOG["providers"].get(provider_id)
            if not provider or model_id not in provider.get("models", {}):
                return self._send(400, {"error": "Modelo desconocido"})
            provider["models"].pop(model_id, None)
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True})

        return self._send(404, {"error": "Not found"})

    def _is_local_runtime(self, provider_id: str) -> bool:
        prov = CATALOG.get("providers", {}).get(provider_id) or {}
        base = (prov.get("base_url") or "").strip().rstrip("/")
        return provider_id in detect.LOCAL_RUNTIME_URLS and base in detect.LOCAL_RUNTIME_URLS[provider_id]

    def _key_list(self, provider_id: str) -> list[str]:
        keys = keychain.get_keys(provider_id)
        if not keys:
            single = provider_key(provider_id)
            if single:
                return [single]
            if self._is_local_runtime(provider_id):
                return ["local"]
        return keys

    def _run_failover(self, requested_model: str, body_builder, is_anthropic: bool = False):
        allow_paid = self._allow_paid_fallback()
        if routing.is_virtual(requested_model):
            candidates = routing.rank_candidates(
                requested_model, INDEX, health, self._key_list, allow_paid_fallback=allow_paid
            )
            if not candidates:
                return self._send(503, {"error": {
                    "message": ("No hay modelos disponibles con herramientas y 1.000.000 de tokens. No se redujo el contexto."
                                if routing.normalize_virtual(requested_model) == "selva/auto-agentic-1m"
                                else f"No hay modelos con clave configurada para la ruta {requested_model}"),
                    "type": "provider_key_missing",
                    "code": "provider_key_missing",
                }})
        else:
            entry = resolve_model(requested_model)
            if not entry and is_anthropic:
                # Seamless Claude Code fallback when client sends claude-* without direct mapping
                candidates = routing.rank_candidates(
                    "selva/auto-agentic", INDEX, health, self._key_list, allow_paid_fallback=allow_paid
                )
                if not candidates:
                    return self._send(503, {"error": {
                        "message": "Configura al menos un proveedor con API key para usar Claude Code vía Selva",
                        "type": "provider_key_missing",
                    }})
            elif not entry:
                return self._send(404, {"error": {
                    "message": (f"El modelo {requested_model} no esta disponible en Selva API. "
                                "Puede que el proveedor lo haya retirado: refresca la lista de "
                                "modelos o usa selva/auto."),
                    "type": "invalid_request_error",
                    "code": "model_not_found",
                }})
            else:
                candidates = [entry]

        _dbg = os.environ.get("SELVA_DEBUG") == "1"

        def _log(line):
            if _dbg:
                try:
                    with open("/tmp/selva-dbg.log", "a") as fh:
                        fh.write(line + "\n")
                except OSError:
                    pass

        _log(f"REQ model={requested_model} candidatos={len(candidates)}")

        last_status = 503
        last_raw = json.dumps({"error": {"message": "Provider key missing", "type": "provider_key_missing",
                                         "code": "provider_key_missing"}}).encode()
        attempt = 0
        tried = []

        for candidate in candidates:
            keys = self._key_list(candidate["provider"])
            if not keys:
                continue
            if "{ACCOUNT_ID}" in candidate["base_url"]:
                continue
            try:
                body = body_builder(candidate)
            except (ValueError, TypeError, KeyError) as error:
                return self._send(400, {"error": {"message": str(error), "type": "invalid_request_error"}})

            streaming = body.get("stream") is True
            if candidate["provider"] in SAFETY_IDENTIFIER_PROVIDERS and not body.get("safety_identifier"):
                # Stable non-PII id required by the provider; derived from the gateway, never rotated.
                body = dict(body)
                body["safety_identifier"] = SAFETY_IDENTIFIER
            for key_index, key in health.order_keys(candidate["provider"], keys):
                attempt += 1
                tried.append(candidate["alias"])
                started = time.monotonic()
                request = Request(
                    candidate["base_url"] + "/chat/completions",
                    data=json.dumps(body).encode(),
                    headers={
                        "Authorization": "Bearer " + key,
                        "Content-Type": "application/json",
                        "User-Agent": "SelvaAPI/1.0",
                        "Accept": "text/event-stream" if streaming else "application/json",
                    },
                )
                try:
                    with urlopen(request, timeout=300) as response:
                        ms = int((time.monotonic() - started) * 1000)
                        _log(f"  OK route={candidate['alias']} status={response.status}")
                        health.record_runtime_result(candidate["provider"], candidate["model_id"], response.status, ms)
                        health.record_key_result(candidate["provider"], key, response.status)
                        health.record_route_event(requested_model, candidate["alias"], ms, attempt, True)
                        health.record_usage(
                            candidate["provider"], candidate["model_id"],
                            routing.canonical_model_slug(candidate["model_id"], candidate["provider"]),
                            ms, True,
                        )
                        if streaming:
                            self.send_response(response.status)
                            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                            self.send_header("Cache-Control", "no-store")
                            self.send_header("X-Selva-Route", candidate["alias"])
                            self.send_header("X-Selva-Model", routing.canonical_model_slug(candidate["model_id"], candidate["provider"]))
                            self.send_header("X-Selva-Tried", ",".join(tried))
                            self.send_header("X-Selva-Key-Index", str(key_index))
                            self.end_headers()
                            if is_anthropic:
                                for frame in routing.iter_openai_sse_to_anthropic_sse(response, requested_model):
                                    self.wfile.write(frame)
                                    self.wfile.flush()
                            else:
                                while True:
                                    chunk = response.read(8192)
                                    if not chunk:
                                        break
                                    self.wfile.write(chunk)
                                    self.wfile.flush()
                            return
                        raw = response.read(8_000_000)
                        headers_out = {
                            "X-Selva-Route": candidate["alias"],
                            "X-Selva-Model": routing.canonical_model_slug(candidate["model_id"], candidate["provider"]),
                            "X-Selva-Tried": ",".join(tried),
                            "X-Selva-Key-Index": str(key_index),
                        }
                        if is_anthropic:
                            oa_json = json.loads(raw)
                            anth_json = routing.openai_to_anthropic(oa_json, requested_model)
                            return self._send(200, anth_json, extra_headers=headers_out)
                        return self._send(response.status, raw, extra_headers=headers_out)
                except HTTPError as error:
                    ms = int((time.monotonic() - started) * 1000)
                    raw = error.read(65536)
                    _log(f"  ERR route={candidate['alias']} code={error.code}")
                    quota_hit = health.looks_like_quota(raw)
                    auth_dead = health.looks_like_auth_dead(raw)
                    # APINEX promo endpoints answer transient 402/404 under
                    # load. Retire them only when the public promo catalog
                    # drops them (auto_sync._promo_sync), never on one request.
                    model_gone = (error.code == 404 and health.looks_like_model_gone(raw)
                                  and candidate["provider"] != "apinex")
                    retry_after = None
                    try:
                        ra_value = error.headers.get("Retry-After") if error.headers else None
                        retry_after = int(ra_value) if ra_value else None
                    except (TypeError, ValueError):
                        retry_after = None
                    if not model_gone:
                        health.record_key_result(candidate["provider"], key, error.code,
                                                 quota=quota_hit, retry_after=retry_after)
                    health.record_runtime_result(candidate["provider"], candidate["model_id"], error.code, ms,
                                                 quota=quota_hit)
                    health.record_usage(
                        candidate["provider"], candidate["model_id"],
                        routing.canonical_model_slug(candidate["model_id"], candidate["provider"]),
                        ms, False,
                    )
                    last_status = error.code
                    last_raw = raw
                    if not model_gone and error.code in (400, 401, 402, 404, 405, 422, 429, 500, 502, 503, 504):
                        # Un 404 o un 400 de un proveedor no condena la
                        # peticion: el mismo modelo puede existir en otro
                        # proveedor (o el slug no tener acceso en esa cuenta).
                        # Se guarda como ultimo recurso y se sigue probando.
                        continue
                    if error.code == 403 and (quota_hit or auth_dead):
                        # Quota or a dead key behind a 403: the next key may work.
                        continue
                    if model_gone:
                        # The provider retired the model (for example a :free
                        # slug that moved to paid). Retire it locally so the
                        # next client listing stops offering it, and fail over.
                        try:
                            retire_model(candidate["provider"], candidate["model_id"],
                                         "el proveedor respondio que el modelo no existe o dejo de ser gratis")
                        except Exception:
                            pass
                        health.record_route_event(requested_model, candidate["alias"], ms, attempt, False)
                        continue
                    health.record_route_event(requested_model, candidate["alias"], ms, attempt, False)
                    continue
                except (URLError, TimeoutError, OSError):
                    ms = int((time.monotonic() - started) * 1000)
                    health.record_runtime_result(candidate["provider"], candidate["model_id"], 0, ms)
                    health.record_key_result(candidate["provider"], key, 0)
                    health.record_usage(
                        candidate["provider"], candidate["model_id"],
                        routing.canonical_model_slug(candidate["model_id"], candidate["provider"]),
                        ms, False,
                    )
                    last_status = 502
                    last_raw = json.dumps({"error": {"message": "Upstream failed", "type": "upstream_error"}}).encode()
                    continue

        health.record_route_event(requested_model, candidates[0]["alias"], 0, attempt, False)
        return self._send(last_status, last_raw, extra_headers={"X-Selva-Tried": ",".join(tried)})

    def _plan_chat(self, payload, anthropic=False):
        if ALLOW_PROXY:
            return self._send(403, {"error":{"message":"ChatGPT requiere una sesión local."}})
        alias = payload["model"]
        started = False
        try:
            body = routing.anthropic_to_openai(payload,alias) if anthropic else payload
            with plan.infer(body) as response:
                chunks = plan.chunks(response, alias)
                if not payload.get("stream"):
                    data = plan.collect(chunks)
                    return self._send(200, routing.openai_to_anthropic(data,alias) if anthropic else data,
                                      extra_headers={"X-Selva-Route":alias})
                def frames():
                    for chunk in chunks:
                        yield b"data: " + json.dumps(chunk).encode() + b"\n\n"
                    yield b"data: [DONE]\n\n"
                stream = routing.iter_openai_sse_to_anthropic_sse(frames(),alias) if anthropic else frames()
                for frame in stream:
                    if not started:
                        self.send_response(200)
                        self.send_header("Content-Type","text/event-stream")
                        self.send_header("Cache-Control","no-store")
                        self.send_header("X-Selva-Route",alias)
                        self.end_headers()
                        started = True
                    self.wfile.write(frame)
                    self.wfile.flush()
                return
        except Exception as exc:
            if started:
                self.close_connection = True
                return
            if isinstance(exc, plan.LimitReached):
                code = 429
            elif isinstance(exc, HTTPError):
                code = exc.code
            elif isinstance(exc, PermissionError):
                code = 401
            elif isinstance(exc, (KeyError, TypeError, ValueError)):
                code = 400
            else:
                code = 502
            if isinstance(exc,HTTPError):
                exc.close()
            message = {429:"Límite de ChatGPT alcanzado.",401:"Vuelve a conectar ChatGPT.",
                       403:"Tu plan no autoriza esta solicitud.",400:"Modelo, entrada o herramienta no compatible con ChatGPT."}
            return self._send(code, {"error":{"message":message.get(code,"No se completó la solicitud de ChatGPT.")}})

    def _chat(self, payload):
        requested = str(payload.get("model") or "")
        if requested.startswith("chatgpt/"):
            return self._plan_chat(payload)
        return self._run_failover(
            requested,
            lambda entry: sanitize(payload, entry["model_id"]),
            is_anthropic=False,
        )

    def _anthropic_messages(self, payload):
        requested = str(payload.get("model") or "selva/auto-agentic")
        if requested.startswith("chatgpt/"):
            return self._plan_chat(payload, True)
        if not isinstance(payload.get("messages"), list) or not payload["messages"]:
            return self._send(400, {"error": {"type": "invalid_request_error", "message": "messages required"}})
        return self._run_failover(
            requested,
            lambda entry: routing.anthropic_to_openai(payload, entry["model_id"]),
            is_anthropic=True,
        )


def build_novedades(force: bool = False) -> dict:
    """Actionable Novedades: tracker candidates, sync changes, research findings.

    Read-only for the catalog: nothing here mutates state. Tracker
    verification (no-key ladder) only runs on explicit refresh.
    """
    sync_state = {}
    try:
        sync_state = json.loads(auto_sync.STATE_PATH.read_text())
    except (OSError, ValueError):
        pass
    last_audit = None
    try:
        lines = auto_sync.AUDIT_PATH.read_text().strip().splitlines()
        if lines:
            last_audit = json.loads(lines[-1])
    except (OSError, ValueError):
        pass
    findings = {"items": [], "updated_at": None}
    try:
        raw = json.loads((Path(__file__).resolve().parent / "radar-findings.json").read_text())
        if isinstance(raw, dict):
            findings = raw
    except (OSError, ValueError):
        pass
    try:
        tracker_data = trackers.collect(CATALOG, verify=bool(force), force=bool(force))
    except Exception:
        tracker_data = {"candidates": [], "sources": [], "generated_at": None}
    return {
        "sync": {
            "last_run_at": sync_state.get("last_run_at"),
            "run_status": sync_state.get("run_status"),
            "providers": sync_state.get("providers") or {},
        },
        "audit": {k: last_audit.get(k) for k in ("ran_at", "run_status", "errors")} if last_audit else None,
        "probes": (last_audit or {}).get("probes") or [],
        "trackers": {
            "generated_at": tracker_data.get("generated_at"),
            "sources": tracker_data.get("sources") or [],
            "candidates": (tracker_data.get("candidates") or [])[:40],
            "top_models": (tracker_data.get("top_models") or [])[:12],
        },
        "findings": findings,
    }


def _model_key_lookup(provider_id: str) -> list[str]:
    keys = keychain.get_keys(provider_id)
    if keys:
        return keys
    single = keychain.get(provider_id)
    return [single] if single else []


def _classify_changes_with_ai(summary: dict) -> list:
    """Ask Nemotron Ultra (via the normal gateway path) to prioritize new free models.

    Uses the already-running local gateway logic through routing/health helpers:
    the request goes to the provider base_url stored in the catalog INDEX
    (validated upstream by detect.validate_provider_url), never to a URL
    built from user input here. On any failure returns [] and the
    deterministic reconciliation stands alone.
    """
    retired = [
        f"{pid}/{mid}"
        for pid, res in (summary.get("providers") or {}).items()
        for mid in res.get("retired", [])
    ]
    added = [
        f"{pid}/{mid}"
        for pid, res in (summary.get("providers") or {}).items()
        for mid in res.get("added", [])
    ]
    if not retired and not added:
        return []
    entry = INDEX.get("nvidia/nvidia/nemotron-3-ultra-550b-a55b") or INDEX.get("nvidia/nemotron-3-ultra-550b-a55b")
    if not entry:
        # Fallback: any nvidia nemotron ultra entry by model id.
        for candidate in INDEX.values():
            if candidate.get("provider") == "nvidia" and "nemotron-3-ultra" in str(candidate.get("model_id", "")).lower():
                entry = candidate
                break
    if not entry:
        return []
    keys = _model_key_lookup("nvidia")
    if not keys:
        return []
    prompt = (
        "Cambios en catalogos gratis de LLM. "
        f"Retirados: {retired}. Nuevos gratis: {added}. "
        "Responde SOLO JSON con recomendaciones de prioridad por ruta."
    )
    body = {
        "model": entry["model_id"],
        "messages": [
            {"role": "system", "content": "Clasifica cambios de catalogo. Responde SOLO JSON."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 512,
        "temperature": 0,
    }
    request = Request(
        entry["base_url"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + keys[0],
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=60) as response:
            data = json.loads(response.read(1_000_000))
    except Exception:
        return []
    choices = data.get("choices") or []
    if not choices:
        return []
    content = ((choices[0].get("message") or {}).get("content") or "").strip()
    return [content[:2000]] if content else []


_sync_requested = threading.Event()
_cycle_lock = threading.Lock()
_writers_lock = threading.Lock()


def _sync_provider(pid):
    with _cycle_lock:
        original = copy.deepcopy(CATALOG["providers"][pid])
        work = copy.deepcopy(original)
        result = auto_sync.reconcile_provider(pid, work, _model_key_lookup)
        auto_sync.probe_added_models({"providers":{pid:work}}, {"providers":{pid:result}}, _model_key_lookup)
        if work != original:
            _commit_providers({pid:original}, {pid:work})
        return result


def _commit_providers(before, after):
    with _retire_lock:
        latest = control.load_catalog()
        changed = False
        for pid, provider in after.items():
            if provider == before.get(pid):
                continue
            if latest["providers"].get(pid) != before.get(pid):
                _sync_requested.set()
                continue
            latest["providers"][pid] = provider
            changed = True
        if changed:
            control.save_catalog(latest)
            reload_catalog()
            invalidate_availability()
            _STATE_CACHE[:] = [None, None]
            _schedule_agent_sync(2)


def _run_auto_sync_once():
    with _cycle_lock:
        return _reconcile_cycle()


def _reconcile_cycle() -> dict | None:
    """Reconcile the free catalog against live provider prices.

    Retires free-to-paid drift (e.g. a model that stopped being :free),
    adds newly free models, persists, rebuilds INDEX, and re-points the
    installed agents (ZCode, KiloCode, OpenCode, DeepSeek Harness, ...)
    so every agent sees the same up-to-date catalog. The AI note is
    best-effort only.
    """
    global CATALOG, INDEX, BY_MODEL
    # Reconcile on a deep copy: mutating the live CATALOG while request
    # threads iterate it threw "dictionary changed size during iteration"
    # (seen on /api/state). The reconciled copy goes to disk first, then
    # globals rebind via reload_catalog in one consistent step.
    original = copy.deepcopy(CATALOG)
    work = copy.deepcopy(original)
    summary = auto_sync.reconcile_all(work, _model_key_lookup)
    _commit_providers(original["providers"], work["providers"])
    return summary


def _pending_probe_cycle():
    global CATALOG, INDEX, BY_MODEL
    original = copy.deepcopy(CATALOG)
    work = copy.deepcopy(original)
    summary = auto_sync.probe_pending(work, _model_key_lookup)
    _commit_providers(original["providers"], work["providers"])
    return summary


def _run_pending_probe_once():
    with _cycle_lock:
        return _pending_probe_cycle()


def _auto_sync_due(interval_seconds: int) -> bool:
    try:
        state = json.loads(auto_sync.STATE_PATH.read_text())
        last = str(state.get("last_run_at") or "")
        last_ts = time.mktime(time.strptime(last, "%Y-%m-%dT%H:%M:%SZ"))
        return (time.time() - last_ts) >= interval_seconds
    except Exception:
        return True


def _connect_agents_once() -> dict:
    """Point every agent installed on this machine at Selva API.

    Runs at service start so a machine that installs Selva API keeps any
    agent it already has (and any agent installed later) working, without
    anyone opening a terminal or pressing a button.
    """
    try:
        import connect_agents
        with _writers_lock:
            result = connect_agents.connect_all()
        if result.get("not_installed") is not None:
            return result
    except Exception:
        pass
    return {}


def _start_agent_connect_background() -> None:
    def loop():
        previous = None
        while True:
            try:
                auto_sync.refresh_endpoints(CATALOG)
                snapshot = auto_sync.endpoint_snapshot()
                reload_catalog()
                _STATE_CACHE[:] = [None, None]
                _connect_agents_once()
            except Exception as error:
                print("Endpoint sync:", type(error).__name__, flush=True)
            time.sleep(600)
    threading.Thread(target=loop, daemon=True, name="selva-agent-connect").start()


def _start_availability_background() -> None:
    """Keep /v1/models honest: hide models that stop answering.

    A bounded batch every minute, pacing requests, records a minimal chat
    probe and hides hard failures (model gone, auth dead, no credit, blocked)
    until a later probe succeeds. Transient errors never hide a model.
    """
    def loop() -> None:
        time.sleep(20)
        while True:
            try:
                before = {}
                catalog = CATALOG
                due = health.availability_due(catalog, _model_key_lookup)
                for pid, mid, provider, key in due[:8]:
                    before[pid + "/" + mid] = health.availability_hidden(pid, mid)
                probed = health.availability_batch(catalog, _model_key_lookup, limit=8, pace=1.5)
                changed = False
                for alias, _ in probed:
                    pid, _, mid = alias.partition("/")
                    if before.get(alias, health.availability_hidden(pid, mid)) != health.availability_hidden(pid, mid):
                        changed = True
                if changed:
                    reload_catalog()
                    _schedule_agent_sync(5.0)
            except Exception as exc:
                print("Availability:", type(exc).__name__, flush=True)
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="selva-availability").start()


def _start_auto_sync_background(interval_seconds: int = 3600) -> None:
    def loop() -> None:
        next_full = 0.0
        while True:
            if _sync_requested.is_set() or time.time() >= next_full:
                _sync_requested.clear()
                try:
                    _run_auto_sync_once()
                except Exception as exc:
                    print("Catalog sync:", type(exc).__name__, flush=True)
                next_full = time.time() + interval_seconds
            # Fast lane: pending promos or new free models are probed every
            # 2 minutes instead of waiting for the next hourly discovery.
            if auto_sync.pending_probe_ready(CATALOG, _model_key_lookup):
                _sync_requested.wait(120)
                if _sync_requested.is_set():
                    continue
                try:
                    _run_pending_probe_once()
                except Exception as exc:
                    print("Pending probe:", type(exc).__name__, flush=True)
                continue
            _sync_requested.wait(max(0.0, next_full - time.time()))

    threading.Thread(target=loop, daemon=True, name="selva-auto-sync").start()


def make_server(port=PORT):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.sessions = []
    server.session_lock = threading.Lock()
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description="Selva API local gateway")
    parser.add_argument("--port", type=int, default=PORT, help="Port to bind on 127.0.0.1")
    args, _ = parser.parse_known_args()
    server = make_server(args.port)
    server.sync_enabled = True
    server.sessions = _load_sessions()
    server.persist_sessions = True
    threading.Thread(target=providers_with_keys, daemon=True, name="selva-avail-warm").start()
    _start_agent_connect_background()
    _start_availability_background()
    _start_auto_sync_background()
    print(f"Selva API: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
