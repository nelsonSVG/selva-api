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
    if isinstance(pricing, dict) and pricing:
        # Compare only money fields. Some providers add metadata inside
        # pricing (currency, discount_percent, source, nested scopes) that
        # is not a price and would falsely turn a $0 model into PAGO.
        money_keys = (
            "prompt", "completion", "input", "output", "request", "image",
            "input_per_million", "output_per_million",
            "cache_read_input_per_million", "cache_write_input_per_million",
            "list_input_per_million", "list_output_per_million",
            "reference_input_per_million", "reference_output_per_million",
        )
        present = [key for key in money_keys if pricing.get(key) is not None]
        if present:
            if not all(_zero(pricing.get(key)) for key in present):
                return "PAGO"
            if item.get("is_free") is False:
                return "PAGO"
            if any(a in present and b in present for a, b in (
                ("prompt", "completion"), ("input", "output"), ("input_per_million", "output_per_million")
            )):
                return "GRATIS"
    if item.get("is_free") is True:
        return "GRATIS"
    if item.get("is_free") is False:
        return "PAGO"
    if provider_id in ("openrouter","opencode","kilo") and model_id.endswith((":free", "-free")):
        return "GRATIS"
    if provider_id in ("opencode", "fortytwo", "openrouter"):
        return "PAGO"
    if provider_id == "ollama":
        return "GRATIS"
    if provider_id in ("openai", "anthropic", "deepseek", "moonshot", "zhipu", "together", "fireworks"):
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


def _features(item):
    raw = item.get("features")
    return [str(value).lower() for value in raw] if isinstance(raw, list) else []


def _supports_tools(item):
    params = item.get("supported_parameters")
    params = params if isinstance(params, list) else []
    features = _features(item)
    return ("tools" in params or "tool-use" in features or "tool_use" in features
            or "function-calling" in features)


def capabilities_of(item):
    """Real capabilities reported by the provider /models payload.

    Never invents: tools/reasoning only when the provider lists them,
    modalities only when architecture or features declare them. Returns
    a small dict safe to persist in the catalog.
    """
    params = item.get("supported_parameters")
    params = params if isinstance(params, list) else []
    features = _features(item)
    arch = item.get("architecture") or {}
    modalities = arch.get("input_modalities") if isinstance(arch, dict) else None
    if not modalities:
        modalities = item.get("input_modalities")
    if not isinstance(modalities, list):
        modalities = []
    modalities = [str(m).lower() for m in modalities if isinstance(m, str)][:6]
    if not modalities:
        for feature, modality in (("image-input", "image"), ("video-input", "video"),
                                  ("audio-input", "audio"), ("file-input", "file"), ("pdf-input", "pdf")):
            if feature in features and modality not in modalities:
                modalities.append(modality)
    top = item.get("top_provider") or {}
    caps = {
        "tools": _supports_tools(item) or item.get("supports_tools") is True,
        "tools_declared": isinstance(item.get("supports_tools"), bool),
        "reasoning": bool(
            "reasoning" in params or "include_reasoning" in params or "reasoning_effort" in params
            or "reasoning" in features or "reasoning-effort" in features
        ),
        "streaming": True,
        "modalities": modalities,
        "output_limit": top.get("max_completion_tokens") if isinstance(top, dict) else None,
    }
    return caps


def reasoning_metadata(item):
    """Preserve explicit provider metadata; never invent supported effort levels."""
    parameters = item.get("supported_parameters")
    parameters = parameters if isinstance(parameters, list) else []
    raw = item.get("reasoning_efforts", item.get("reasoningEfforts"))
    levels = {}
    allowed = {"minimal", "low", "medium", "high", "xhigh", "max"}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in allowed and isinstance(value, str) and value:
                levels[key] = value
    elif isinstance(raw, list):
        levels = {value: value for value in raw if isinstance(value, str) and value in allowed}
    reasoning = item.get("reasoning")
    supported = bool(levels or "reasoning" in parameters or "reasoning_effort" in parameters or reasoning is True)
    return {"supported": supported, "efforts": levels} if supported else None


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
        with urlopen(request, timeout=45) as response:
            raw = response.read(64_000_000)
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
    models, seen, updates, unavailable = [], set(), [], []
    for item in rows:
        if not isinstance(item, dict):
            continue
        try:
            model_id = item.get("id") or item.get("name")
            if not isinstance(model_id, str) or not model_id or model_id in seen:
                continue
            if item.get("active") is False or str(item.get("status","")).lower() in ("disabled","retired","inactive","offline"):
                unavailable.append(model_id.removeprefix("models/"))
                continue
            mtype = item.get("type")
            if isinstance(mtype, str) and mtype.strip() and mtype.strip().lower() not in ("text", "chat", "llm", "language"):
                continue
            if any(word in model_id.lower() for word in (
                "embed", "whisper", "tts", "transcribe", "rerank", "moderation",
                "flux", "stable-diffusion", "lucid-origin",
                # No-chat specials: embeddings, audio, vision-embed, safety, PII,
                # 3D and document extraction never serve agent chat routes.
                "riva", "nvclip", "nemoguard", "retriever", "arctic-embed",
                "gliner", "video-detector", "safety-guard", "topic-control",
                "ising", "kumo", "trellis", "-parse", "ocr", "nv-embed",
            )):
                continue
            seen.add(model_id)
            normalized = model_id.replace("models/", "", 1) if model_id.startswith("models/") else model_id
            metadata = reasoning_metadata(item)
            if normalized.lower() in known:
                if metadata:
                    updates.append({"id": normalized, "reasoning": metadata})
                continue
            status = classify(item, provider_id=provider_id)
            if status == "PAGO" and not include_paid:
                continue
            ctx = context_of(item)
            supports_tools = _supports_tools(item)
            pricing_val = "free" if status == "GRATIS" else ("paid" if status == "PAGO" else "verify")
            models.append({
                "id": normalized,
                "name": (item.get("name") or normalized).replace(" (free)", ""),
                "context": ctx,
                "status": status,
                "pricing": pricing_val,
                "workflows": infer_workflows(normalized, ctx, supports_tools, provider_id),
                "capabilities": capabilities_of(item),
                **({"reasoning": metadata} if metadata else {}),
            })
        except (KeyError, AttributeError, TypeError, ValueError):
            # Malformed rows from heterogeneous provider payloads are skipped,
            # never fatal: one weird vendor must not break the whole catalog.
            continue
    free = [m for m in models if m["status"] == "GRATIS"]
    verify = [m for m in models if m["status"] == "VERIFICAR"]
    paid = [m for m in models if m["status"] == "PAGO"]
    free.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    verify.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    paid.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    return {"free": free, "verify": verify, "paid": paid, "updates": updates, "total": len(rows),
            "unavailable":unavailable}
