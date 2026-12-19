"""Bounded live probes for catalog models.

One minimal chat call plus one tool call per model. Keys are resolved by
the caller (keychain inside the gateway process or vault-backed scripts)
and are never printed, logged, or placed in argv. Output only carries
model ids, verdicts, and error classes, never provider response bodies.

Pacing stays under the tightest documented free tier (NVIDIA NIM ~40 RPM,
OpenRouter ~20 RPM): one request every PACE_SECONDS across the whole run.
"""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PACE_SECONDS = 2.6
MAX_TOKENS = 768
DEFAULT_TIMEOUT = 60

ERROR_CLASSES = {
    401: "auth",
    402: "credits_or_payment",
    403: "forbidden",
    404: "not_found",
    429: "rate_limited",
}


def _post_chat(base_url, key, model, extra, timeout=DEFAULT_TIMEOUT):
    body = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "temperature": 0,
        "messages": [{"role": "user", "content": "Reply with exactly OK."}],
    }
    body.update(extra)
    request = Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "SelvaAPI/1.0",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(1_000_000))


def _tool_call_ok(base_url, key, model):
    extra = {
        "messages": [{"role": "user", "content": "Call add with a=2 and b=3. Do not calculate yourself."}],
        "tools": [{
            "type": "function",
            "function": {
                "name": "add",
                "description": "Add two integers",
                "parameters": {
                    "type": "object",
                    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                    "required": ["a", "b"],
                },
            },
        }],
        "tool_choice": "auto",
    }
    data = _post_chat(base_url, key, model, extra)
    message = (data.get("choices") or [{}])[0].get("message") or {}
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        if fn.get("name") != "add":
            continue
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        if args == {"a": 2, "b": 3}:
            return True
    return False


def probe_model(base_url, key, model_id):
    """Probe one model. Returns {model, chat, tools, verdict, error}."""
    result = {"model": model_id, "chat": False, "tools": False, "verdict": "verify", "error": None}
    try:
        data = _post_chat(base_url, key, model_id, {})
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        result["chat"] = "OK" in text.upper()
        time.sleep(PACE_SECONDS)
        try:
            result["tools"] = _tool_call_ok(base_url, key, model_id)
        except HTTPError as error:
            # Tool stage only: 400 usually means no native tool support.
            if error.code == 400:
                result["tools"] = False
            else:
                raise
        if result["chat"] and result["tools"]:
            result["verdict"] = "free"
        elif result["chat"]:
            result["verdict"] = "free_no_tools"
    except HTTPError as error:
        result["error"] = ERROR_CLASSES.get(error.code, "http_" + str(error.code))
        if error.code in (401, 403, 404):
            result["verdict"] = "dead"
        elif error.code == 402:
            result["verdict"] = "credits"
    except (URLError, TimeoutError, OSError):
        result["error"] = "network"
    except ValueError:
        result["error"] = "bad_response"
    return result


def probe_models(base_url, key, model_ids, cap=6, pace=PACE_SECONDS):
    """Probe up to cap models with strict pacing. Returns list of results."""
    results = []
    for index, model_id in enumerate(list(model_ids)[:cap]):
        results.append(probe_model(base_url, key, model_id))
        if index < len(model_ids) - 1:
            time.sleep(pace)
    return results
