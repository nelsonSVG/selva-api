"""Model health checks, runtime cooldown tracking, and status persistence for Selva API.

State is nonsecret: status, timestamp, latency, cooldowns, and last route telemetry.
"""
import hashlib
import json
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "health.json"
_lock = threading.Lock()
_cooldowns: dict[str, float] = {}
_key_cooldowns: dict[str, float] = {}
_last_routes: dict[str, dict] = {}
_usage_stats: dict[str, dict] = {}


def record_usage(provider_id: str, model_id: str, canonical: str, ms: int, ok: bool):
    """Accumulate per-model usage counters for the panel (success/error/latency).

    Purely informational for now: it does not alter ranking. Once enough real
    traffic accumulates, the panel can suggest "best models for your workflow".
    """
    key = canonical or model_id
    with _lock:
        stat = _usage_stats.setdefault(key, {
            "canonical": key, "ok": 0, "errors": 0, "total_ms": 0, "last_at": "",
        })
        if ok:
            stat["ok"] += 1
            stat["total_ms"] += max(0, int(ms))
        else:
            stat["errors"] += 1
        stat["last_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def usage_stats() -> list[dict]:
    with _lock:
        rows = []
        for stat in _usage_stats.values():
            ok = stat["ok"]
            avg = int(stat["total_ms"] / ok) if ok else None
            rows.append({**stat, "avg_ms": avg, "score": ok - stat["errors"]})
    rows.sort(key=lambda r: (-r["ok"], r["errors"], r["canonical"]))
    return rows


def load_state():
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state):
    temp = STATE_PATH.with_name(".health.json.tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    temp.replace(STATE_PATH)


def classify(status):
    return {
        200: "ok",
        401: "auth",
        402: "no_credit",
        403: "blocked",
        404: "missing",
        429: "rate_limited",
        503: "overloaded",
    }.get(status, "error")


def cooldown_seconds(http_status: int) -> int:
    if http_status == 429:
        return 60
    if http_status in (502, 503, 504):
        return 30
    if http_status in (401, 402, 403):
        return 180
    if http_status == 0:
        return 45
    return 0


def cooldown_remaining(provider_id: str, model_id: str) -> int:
    key = f"{provider_id}/{model_id}"
    until = _cooldowns.get(key, 0.0)
    rem = int(until - time.monotonic())
    return rem if rem > 0 else 0


# ---------------------------------------------------------------------------
# Per-key quota rotation
#
# A provider/model cooldown punishes every key of the provider when only
# one key exhausted its quota. These helpers track the pause per key
# (identified by a one-way fingerprint, never the secret itself) so the
# failover loop can skip an exhausted key, try the next healthy one, and
# stop wasting a failed call on the dead key in every request.
# ---------------------------------------------------------------------------

_QUOTA_MARKERS = (
    "resource_exhausted", "resource exhausted", "quota",
    "rate_limit", "rate limit exceeded", "too many requests",
    "requests per day", "requests per minute", "tokens per day",
    "tokens per minute", "usage limit", "limit exceeded",
    "insufficient_quota", "billing",
)
_MODEL_GONE_MARKERS = (
    "unavailable for free", "model not found", "model_not_found",
    "no such model", "does not exist", "unknown model", "invalid model",
    "not a valid model", "model is not available", "model unavailable",
    "decommissioned", "has been deprecated", "no longer available",
)
_AUTH_DEAD_MARKERS = (
    "api_key_invalid", "invalid api key", "api key not valid",
    "api_key_expired", "unauthenticated", "authentication failed",
    "invalid authentication credentials",
)

QUOTA_KEY_COOLDOWN_SECONDS = 3600
AUTH_KEY_COOLDOWN_SECONDS = 1800


def key_fingerprint(key: str | None) -> str:
    if not key or key == "local":
        return "local"
    return hashlib.sha256(str(key).encode()).hexdigest()[:12]


def looks_like_quota(raw) -> bool:
    if not raw:
        return False
    text = raw.decode("utf-8", "ignore").lower() if isinstance(raw, (bytes, bytearray)) else str(raw).lower()
    return any(marker in text for marker in _QUOTA_MARKERS)


def looks_like_auth_dead(raw) -> bool:
    if not raw:
        return False
    text = raw.decode("utf-8", "ignore").lower() if isinstance(raw, (bytes, bytearray)) else str(raw).lower()
    return any(marker in text for marker in _AUTH_DEAD_MARKERS)


def looks_like_model_gone(raw) -> bool:
    """True when the provider says the model itself no longer exists.

    Distinct from a bad key or a quota hit: retiring the model and moving to
    the next candidate is the only useful reaction, and it should never pause
    the key that asked.
    """
    if not raw:
        return False
    text = raw.decode("utf-8", "ignore").lower() if isinstance(raw, (bytes, bytearray)) else str(raw).lower()
    return any(marker in text for marker in _MODEL_GONE_MARKERS)


def _key_alias(provider_id: str, key: str | None) -> str:
    return f"{provider_id}#key:{key_fingerprint(key)}"


def key_cooldown_remaining(provider_id: str, key: str | None) -> int:
    until = _key_cooldowns.get(_key_alias(provider_id, key), 0.0)
    rem = int(until - time.monotonic())
    return rem if rem > 0 else 0


def record_key_result(provider_id: str, key: str | None, http_status: int,
                      quota: bool = False, retry_after: int | None = None):
    """Pause one key (never the provider) based on how it failed.

    Quota exhaustion and dead auth pause that key for a long stretch;
    a plain 429 pauses briefly; success clears the pause. The state
    file records only the fingerprint and timestamps, no secrets.
    """
    alias = _key_alias(provider_id, key)
    if http_status == 200:
        seconds = 0
    elif quota:
        seconds = retry_after if retry_after and retry_after > 0 else QUOTA_KEY_COOLDOWN_SECONDS
        seconds = min(seconds, 21600)
    elif http_status == 429:
        seconds = retry_after if retry_after and retry_after > 0 else 60
    elif http_status in (401, 403):
        seconds = AUTH_KEY_COOLDOWN_SECONDS
    elif http_status == 402:
        seconds = QUOTA_KEY_COOLDOWN_SECONDS
    elif http_status in (502, 503, 504, 0):
        seconds = 30
    else:
        seconds = 0
    with _lock:
        if seconds > 0:
            _key_cooldowns[alias] = time.monotonic() + seconds
        else:
            _key_cooldowns.pop(alias, None)
        state = load_state()
        kind = "quota" if quota else classify(http_status)
        state[alias] = {
            "status": kind,
            "http": http_status,
            "provider": provider_id,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cooldown_until": int(time.time() + seconds) if seconds else 0,
        }
        save_state(state)
    return seconds


def any_key_available(provider_id: str, keys) -> bool:
    keys = list(keys or [])
    if not keys:
        return False
    return any(key_cooldown_remaining(provider_id, k) == 0 for k in keys)


def order_keys(provider_id: str, keys):
    """Original indices paired with keys, healthy keys first (stable)."""
    indexed = list(enumerate(keys or []))
    indexed.sort(key=lambda pair: key_cooldown_remaining(provider_id, pair[1]))
    return indexed


def record_runtime_result(provider_id: str, model_id: str, http_status: int, ms: int, quota: bool = False):
    alias = f"{provider_id}/{model_id}"
    kind = "quota" if quota else ("timeout" if http_status == 0 else classify(http_status))
    # A single key hitting its quota must not pause the model for every
    # key of the provider: the per-key pause carries that signal.
    cd = 0 if (http_status == 200 or quota) else cooldown_seconds(http_status)
    with _lock:
        if cd > 0:
            _cooldowns[alias] = time.monotonic() + cd
        elif http_status == 200:
            _cooldowns.pop(alias, None)
        state = load_state()
        state[alias] = {
            "status": kind,
            "http": http_status,
            "ms": ms,
            "provider": provider_id,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        save_state(state)
    return state[alias]


def record_route_event(requested_model: str, resolved_alias: str, ms: int, attempt: int, ok: bool):
    with _lock:
        _last_routes[requested_model] = {
            "requested": requested_model,
            "resolved": resolved_alias,
            "ms": ms,
            "attempts": attempt,
            "ok": ok,
            "at": time.strftime("%H:%M:%S", time.localtime()),
        }


def recent_routes() -> dict:
    with _lock:
        return dict(_last_routes)


def probe(provider, model_id, key):
    body = json.dumps({"model": model_id, "messages": [{"role": "user", "content": "Reply with OK."}],
                       "max_tokens": 16}).encode()
    request = Request(provider["base_url"].rstrip("/") + "/chat/completions", data=body,
                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                               "User-Agent": "SelvaAPI/1.0"})
    started = time.monotonic()
    try:
        with urlopen(request, timeout=45) as response:
            response.read(65536)
            status = response.status
    except HTTPError as error:
        status = error.code
        try:
            error.read(4096)
        except OSError:
            pass
    except (URLError, TimeoutError, OSError):
        status = 0
    latency = int((time.monotonic() - started) * 1000)
    kind = "timeout" if status == 0 else classify(status)
    return {"status": kind, "http": status, "ms": latency, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def check_model(provider_id, model_id, provider, key):
    result = probe(provider, model_id, key)
    result["provider"] = provider_id
    alias = provider_id + "/" + model_id
    with _lock:
        if result["status"] == "ok":
            _cooldowns.pop(alias, None)
        state = load_state()
        state[alias] = result
        save_state(state)
    return result


def state_for(provider_id, model_id):
    info = load_state().get(provider_id + "/" + model_id)
    if not info:
        return None
    rem = cooldown_remaining(provider_id, model_id)
    if rem > 0:
        copy = dict(info)
        copy["cooldown_s"] = rem
        return copy
    return info


def start_background_check(catalog, key_lookup, interval=6 * 60 * 60):
    def loop():
        for provider_id, provider in catalog.get("providers", {}).items():
            key = key_lookup(provider_id)
            if not key:
                continue
            for model_id in provider.get("models", {}):
                check_model(provider_id, model_id, provider, key)

    timer = threading.Timer(interval, loop)
    timer.daemon = True
    timer.start()
    return timer
