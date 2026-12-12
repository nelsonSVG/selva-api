"""Discover a provider's models and classify which ones look free.

Reads only the provider's /models endpoint. Nothing is stored and the key never
leaves this process except as an Authorization header.
"""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def _zero(value):
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def classify(item):
    pricing = item.get("pricing") or {}
    model_id = str(item.get("id", ""))
    paid = pricing.get("prompt") or pricing.get("completion")
    if pricing:
        zero = _zero(pricing.get("prompt")) and _zero(pricing.get("completion"))
        for key, value in pricing.items():
            if not _zero(value):
                zero = False
                break
        return "GRATIS" if zero else "PAGO"
    if model_id.endswith(":free") or "-free" in model_id:
        return "GRATIS"
    if paid:
        return "PAGO"
    return "VERIFICAR"


def context_of(item):
    top = item.get("top_provider") or {}
    for value in (top.get("context_length"), item.get("context_length"),
                  item.get("context_window"), item.get("max_context_length")):
        if isinstance(value, int) and value > 0:
            return value
    return None


def discover(base_url, token, existing=None):
    base = str(base_url or "").strip().rstrip("/")
    if not base.startswith("https://"):
        raise ValueError("URL HTTPS requerida")
    if not token or any(c in token for c in "\r\n"):
        raise ValueError("Clave requerida")
    known = {m.lower() for m in (existing or [])}
    request = Request(base + "/models", headers={
        "Authorization": "Bearer " + token, "User-Agent": "SelvaAPI/1.0",
        "Accept": "application/json"})
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read(4_000_000)
        data = json.loads(raw)
    except HTTPError as error:
        raise ValueError("El proveedor respondió " + str(error.code)) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError("El proveedor no respondió") from None
    except ValueError:
        raise ValueError("El catálogo no es JSON válido") from None
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        rows = data.get("models") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Catálogo no reconocido")
    models, seen = [], set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("name")
        if not isinstance(model_id, str) or not model_id or model_id in seen:
            continue
        if any(word in model_id.lower() for word in ("embed", "whisper", "tts", "transcribe", "rerank", "moderation")):
            continue
        seen.add(model_id)
        normalized = model_id.replace("models/", "", 1) if model_id.startswith("models/") else model_id
        if normalized.lower() in known:
            continue
        status = classify(item)
        if status == "PAGO":
            continue
        models.append({
            "id": normalized,
            "name": (item.get("name") or model_id).replace(" (free)", ""),
            "context": context_of(item),
            "status": status,
        })
    free = [m for m in models if m["status"] == "GRATIS"]
    verify = [m for m in models if m["status"] == "VERIFICAR"]
    free.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    verify.sort(key=lambda m: (-(m["context"] or 0), m["id"]))
    return {"free": free, "verify": verify, "total": len(rows)}
