"""Discover a provider's models, classify free-tier candidates, and tag workflows.

Reads only the provider's /models endpoint. Validates public HTTPS URLs against
loopback/private/metadata targets before connecting.
"""
import ipaddress
import json
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def validate_public_https(base_url: str) -> str:
    base = str(base_url or "").strip().rstrip("/")
    if not base.startswith("https://"):
        raise ValueError("URL HTTPS requerida")
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError("Host local no permitido")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("Dirección IP privada no permitida")
    except ValueError as err:
        if "no permitida" in str(err):
            raise
    return base


LOCAL_RUNTIME_URLS = {
    "ollama": ("http://127.0.0.1:11434/v1", "http://localhost:11434/v1"),
    "lmstudio": ("http://127.0.0.1:1234/v1", "http://localhost:1234/v1"),
}


def validate_provider_url(base_url: str, provider_id: str = "") -> str:
    base = str(base_url or "").strip().rstrip("/")
    pid = str(provider_id or "").strip().lower()
    if pid in LOCAL_RUNTIME_URLS and base in LOCAL_RUNTIME_URLS[pid]:
        return base
    return validate_public_https(base)


def _zero(value):
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def classify(item, provider_id=""):
    pricing = item.get("pricing") or {}
    model_id = str(item.get("id", "")).lower()
    paid = pricing.get("prompt") or pricing.get("completion")
    if pricing:
        zero = _zero(pricing.get("prompt")) and _zero(pricing.get("completion"))
        for _, value in pricing.items():
            if not _zero(value):
                zero = False
                break
        return "GRATIS" if zero else "PAGO"
    if model_id.endswith(":free") or model_id.endswith("-free") or "-free" in model_id:
        return "GRATIS"
    if provider_id in ("opencode", "fortytwo", "openrouter"):
        return "PAGO"
    if provider_id in ("cheaperinference", "runcomputer", "groq", "gemini", "nvidia", "cloudflare", "cerebras", "sambanova", "github", "cohere", "huggingface", "ollama"):
        return "GRATIS"
    if provider_id in ("openai", "anthropic", "deepseek", "moonshot", "zhipu", "together", "fireworks"):
        return "PAGO"
    if paid:
        return "PAGO"
    return "VERIFICAR"


def context_of(item):
    top = item.get("top_provider") or {}
    for value in (top.get("context_length"), item.get("context_length"),
                  item.get("context_window"), item.get("max_context_length"),
                  item.get("input_token_limit")):
        if isinstance(value, int) and value > 0:
            return value
    return None


def infer_workflows(model_id: str, context: int | None = None, supports_tools: bool = True, provider_id: str = "") -> list[str]:
    lower = (model_id or "").lower()
    tags = []
    if any(k in lower for k in ("coder", "codestral", "devstral", "deepseek", "qwen3", "qwen-2.5-coder", "qwen2.5-coder", "nemotron", "kimi", "north", "minimax", "flint", "toolcall", "claude", "gpt")):
        tags.append("agentic")
    elif supports_tools and not any(k in lower for k in ("r1", "think")):
        tags.append("agentic")
    if any(k in lower for k in ("flash", "mimo", "gemma", "llama-3.3", "kimi", "codestral", "deepseek", "qwen3", "muse", "flint", "claude", "gpt")):
        tags.append("vibecoding")
    if any(k in lower for k in ("r1", "qwq", "think", "reason", "savant", "nemotron", "pro", "235b", "480b", "32b", "qwen3.8", "o1", "o3", "o4")):
        tags.append("reasoning")
    if any(k in lower for k in ("flash", "mini", "fast", "fp8", "groq", "8b", "27b", "32b", "mimo", "lightning", "haiku")) or provider_id in ("groq", "cerebras", "sambanova"):
        tags.append("fast")
    if isinstance(context, int) and context >= 200000:
        tags.append("long_context")
    if any(k in lower for k in ("gemini", "gemma-3", "vision", "vl", "pixtral", "4o", "claude", "super-vl")):
        tags.append("multimodal")
    if not tags:
        tags = ["vibecoding", "agentic"]
    return list(dict.fromkeys(tags))


def discover(base_url, token=None, existing=None, provider_id="", include_paid=False):
    base = validate_provider_url(base_url, provider_id)
    if token is not None and any(c in str(token) for c in "\r\n"):
        raise ValueError("Clave inválida")
    known = {m.lower() for m in (existing or [])}
    headers = {"User-Agent": "SelvaAPI/1.0", "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + str(token).strip()
    request = Request(base + "/models", headers=headers)
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read(4_000_000)
        data = json.loads(raw)
    except HTTPError as error:
        if error.code in (401, 403) and not token:
            raise ValueError("Este proveedor requiere API key para listar modelos") from None
        raise ValueError("El proveedor respondió " + str(error.code)) from None
    except (URLError, TimeoutError, OSError, socket.gaierror):
        raise ValueError("El proveedor no respondió") from None
    except ValueError:
        raise ValueError("El catálogo no es JSON válido") from None
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        rows = data.get("models") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        rows = data.get("result") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Catálogo no reconocido")
    models, seen = [], set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("name")
        if not isinstance(model_id, str) or not model_id or model_id in seen:
            continue
        if any(word in model_id.lower() for word in ("embed", "whisper", "tts", "transcribe", "rerank", "moderation", "flux", "stable-diffusion", "lucid-origin")):
            continue
        seen.add(model_id)
        normalized = model_id.replace("models/", "", 1) if model_id.startswith("models/") else model_id
        if normalized.lower() in known:
            continue
        status = classify(item, provider_id=provider_id)
        if status == "PAGO" and not include_paid:
            continue
        ctx = context_of(item)
        supports_tools = "tools" in (item.get("supported_parameters") or [])
        pricing_val = "free" if status == "GRATIS" else ("paid" if status == "PAGO" else "verify")
        models.append({
            "id": normalized,
            "name": (item.get("name") or normalized).replace(" (free)", ""),
            "context": ctx,
            "status": status,
            "pricing": pricing_val,
            "workflows": infer_workflows(normalized, ctx, supports_tools, provider_id),
        })
    free = [m for m in models if m["status"] == "GRATIS"]
    verify = [m for m in models if m["status"] == "VERIFICAR"]
    paid = [m for m in models if m["status"] == "PAGO"]
    free.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    verify.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    paid.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    return {"free": free, "verify": verify, "paid": paid, "total": len(rows)}
