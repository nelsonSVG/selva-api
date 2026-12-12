"""Model health checks and status persistence for Selva API.

State is nonsecret: status, timestamp, latency and a short reason code.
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
    with _lock:
        state = load_state()
        state[provider_id + "/" + model_id] = result
        save_state(state)
    return result


def state_for(provider_id, model_id):
    return load_state().get(provider_id + "/" + model_id)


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
