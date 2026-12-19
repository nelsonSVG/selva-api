"""Model health checks, runtime cooldown tracking, and status persistence for Selva API.

State is nonsecret: status, timestamp, latency, cooldowns, and last route telemetry.
"""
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


def record_runtime_result(provider_id: str, model_id: str, http_status: int, ms: int):
    alias = f"{provider_id}/{model_id}"
    kind = "timeout" if http_status == 0 else classify(http_status)
    cd = 0 if http_status == 200 else cooldown_seconds(http_status)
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
