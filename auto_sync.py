"""Automatic free-catalog reconciliation for Selva API.

For every provider with a configured key this module:
  1. reads the provider /models endpoint (detect.discover),
  2. classifies each model with detect.classify (pricing-aware),
  3. RETIRES models that were marked free but are now paid or gone
     from the free list (the free-to-paid drift),
  4. ADDS newly free models as candidates,
  5. PROBES a bounded batch of new "verify" models (one chat call plus
     one tool call, paced under the tightest free tier) so the GRATIS
     label always carries call evidence.

Run status and per-provider errors are ALWAYS written to the state and
audit files, even when every provider fails: a silent no-op cycle is a
bug, not a success.

Provider URLs go through detect.validate_provider_url (https enforced,
loopback/private/reserved hosts rejected). Keys are read only through
key_lookup (keychain) inside this process and are never printed, logged,
or placed in argv.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen
from pathlib import Path

import detect
import probe_models

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "auto-sync-state.json"
ENDPOINT_PATH = ROOT / "openrouter-health.json"


def endpoint_info(data):
    rows = data.get("endpoints") or []
    if not rows:
        return None
    live = [r for r in rows if (r.get("uptime_last_5m") or 0) > 0]
    if not live:
        if all(r.get("uptime_last_5m") == 0 and r.get("uptime_last_30m") == 0 for r in rows):
            return {"down": True}
        return None
    info = {"down": False}
    caps = {}
    modes = detect.capabilities_of(data)["modalities"]
    if modes:
        caps["modalities"] = modes
    if all(isinstance(r.get("supported_parameters"), list) for r in live):
        caps.update(tools=all("tools" in r["supported_parameters"] for r in live), tools_declared=True)
    for field, dest, key in (("context_length", info, "context"), ("max_completion_tokens", caps, "output_limit")):
        values = [r.get(field) for r in live]
        if all(type(v) is int and v > 0 for v in values):
            dest[key] = min(values)
    info["capabilities"] = caps
    return info


def endpoint_snapshot():
    try:
        raw = json.loads(ENDPOINT_PATH.read_text())
        return {k: v["info"] for k, v in raw.items() if time.time() - v["at"] < 3600}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def effective_model(pid, mid, meta, snapshot):
    info = snapshot.get(mid) if pid == "openrouter" else None
    if not info:
        return meta
    if info["down"]:
        return None
    return {**meta, "context": info.get("context", meta.get("context")),
            "capabilities": {**(meta.get("capabilities") or {}), **info["capabilities"]}}


def refresh_endpoints(catalog):
    provider = catalog.get("providers", {}).get("openrouter") or {}
    if not provider.get("enabled", True):
        return
    ids = [mid for mid, m in provider.get("models", {}).items()
           if m.get("enabled", True) and m.get("pricing") == "free"
           and re.fullmatch(r"[\w~-]+/[\w.~-]+:free", mid, re.ASCII)]
    def fetch(mid):
        try:
            with urlopen("https://openrouter.ai/api/v1/models/" + mid + "/endpoints", timeout=7) as response:
                return endpoint_info(json.loads(response.read(2000000))["data"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
    try:
        previous = json.loads(ENDPOINT_PATH.read_text())
    except (ValueError, OSError):
        previous = {}
    result = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for mid, info in zip(ids, pool.map(fetch, ids)):
            if info is not None:
                result[mid] = {"at": time.time(), "info": info}
            elif isinstance(previous, dict) and mid in previous:
                result[mid] = previous[mid]
    temp = ENDPOINT_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(result))
    temp.replace(ENDPOINT_PATH)
AUDIT_PATH = ROOT / "auto-sync-audit.jsonl"

# Providers whose /models is meaningful as a free-tier catalog.
SYNC_PROVIDERS = (
    "openrouter", "opencode", "groq", "gemini", "nvidia", "fortytwo",
    "cheaperinference", "runcomputer", "cloudflare", "huggingface",
    "zai", "sambanova", "kilo", "kado", "cerebras",
    "mistral", "requesty", "cohere", "sensenova", "sea-lion",
)

# Providers retired upstream. Kept here so future /models probes and
# radar suggestions stay blocked even if a stale key reappears.
RETIRED_PROVIDERS = ("github",)

# New models from these providers enter as "verify" until the bounded
# probe passes (nvidia) or until the operator enables them by hand
# (gemini, kilo: their /models payload carries no pricing, so a blanket
# GRATIS would be unverified and would flood the routing pool).
DEFAULT_ADD_PRICING = {"nvidia": "verify", "gemini": "verify", "kilo": "verify"}

# Providers whose /models mixes paid and free offerings with no pricing
# signal at all: auto additions are blocked; only curated entries and
# drift retirement apply.
ADD_BLOCKED = {"huggingface", "runcomputer"}

# Providers whose /models is legitimately public: additions without a
# stored key are accepted from these and only these.
PUBLIC_MODELS_PROVIDERS = {"openrouter", "opencode", "kilo"}

LOCAL_RUNTIMES = {"ollama", "lmstudio"}

PRICE_TAGS = {
    "promo": "[PROMO]",
    "free": "[GRATIS]",
    "verify": "[VERIFICAR]",
    "credits": "[CRÉDITOS]",
    "paid": "[PAGO]",
}


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    tmp = STATE_PATH.with_name(".auto-sync-state.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(STATE_PATH)


def _audit(entry: dict) -> None:
    try:
        with AUDIT_PATH.open("a") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def agent_label(meta, model_id, provider_name):
    name = str(meta.get("name") or model_id).split("|", 1)[0].strip()
    name = re.sub(r"^(?:\[[^]]+\]\s*)+", "", name) or model_id
    tag = PRICE_TAGS.get(meta.get("pricing"), "[VERIFICAR]")
    context = meta.get("context")
    window = f"{context:,}".replace(",", ".") if type(context) is int and context > 0 else "sin confirmar"
    caps = meta.get("capabilities") or {}
    fields = [f"{tag} {name}", provider_name, "Ctx " + window]
    if caps.get("output_limit"):
        fields.append("Salida " + str(caps["output_limit"]))
    for key, label in (("image", "IMG"), ("pdf", "PDF"), ("audio", "Audio"), ("video", "Video")):
        if key in (caps.get("modalities") or []):
            fields.append(label)
    if caps.get("tools"):
        fields.append("Tools")
    elif caps.get("probed_at") or caps.get("tools_declared"):
        fields.append("Sin tools")
    return " | ".join(fields)


def display_name(pricing, name, provider_name, context):
    """Catalog display format: [ESTADO] Modelo | Proveedor | Contexto."""
    tag = PRICE_TAGS.get(pricing, "[VERIFICAR]")
    line = "%s %s | %s" % (tag, str(name or "").strip() or "modelo", provider_name)
    if isinstance(context, int) and context > 0:
        if context >= 1_000_000:
            line += " | %dM" % round(context / 1_000_000)
        elif context >= 1000:
            line += " | %dK" % round(context / 1000)
    return line


def _provider_display(catalog, provider_id):
    provider = (catalog.get("providers") or {}).get(provider_id) or {}
    return provider.get("name") or provider_id.title()


def probe_added_models(catalog, summary, key_lookup, cap_per_provider=6, total_cap=12):
    """Probe new verify-priced additions and flip verdicts with evidence.

    Only providers listed in DEFAULT_ADD_PRICING as verify are probed;
    free-first providers already enter active without a probe. Total
    probes per cycle are capped so the background thread stays bounded.
    """
    probed = []
    budget = total_cap
    providers = catalog.get("providers") or {}
    for pid in DEFAULT_ADD_PRICING:
        if DEFAULT_ADD_PRICING.get(pid) != "verify":
            continue
        added = ((summary.get("providers") or {}).get(pid) or {}).get("added") or []
        candidates = [mid for mid in added if (providers.get(pid, {}).get("models") or {}).get(mid, {}).get("pricing") == "verify"]
        if not candidates or budget <= 0:
            continue
        provider = providers.get(pid) or {}
        base_url = provider.get("base_url") or ""
        if not base_url or "{" in base_url:
            continue
        try:
            keys = key_lookup(pid)
        except Exception as exc:
            summary.setdefault("probe_notes", []).append("%s: key_lookup %s" % (pid, type(exc).__name__))
            continue
        if not keys:
            summary.setdefault("probe_notes", []).append("%s: sin clave para sondar" % pid)
            continue
        batch = candidates[: min(cap_per_provider, budget)]
        for index, mid in enumerate(batch):
            result = probe_models.probe_model(base_url, keys[0], mid)
            entry = provider["models"][mid]
            display = entry.get("name", mid)
            for tag in PRICE_TAGS.values():
                display = display.replace(tag + " ", "")
            display = display.split(" | ")[0].strip()
            ctx = entry.get("context")
            verdict = result["verdict"]
            note = {"model": pid + "/" + mid, "verdict": verdict, "error": result["error"]}
            if verdict == "free":
                entry["pricing"] = "free"
                entry["enabled"] = True
                entry["name"] = display_name("free", display, provider.get("name", pid), ctx)
                entry["capabilities"] = {**(entry.get("capabilities") or {}), "tools": True, "streaming": True,
                                         "probed_at": _utc_now()}
            elif verdict == "free_no_tools":
                entry["pricing"] = "free"
                entry["enabled"] = True
                entry["name"] = display_name("free", display, provider.get("name", pid), ctx)
                entry["capabilities"] = {**(entry.get("capabilities") or {}), "tools": False, "streaming": True,
                                         "probed_at": _utc_now()}
            elif verdict == "dead":
                entry["pricing"] = "retired"
                entry["enabled"] = False
                entry["retired_reason"] = "sonda: " + str(result["error"])
            elif verdict == "credits":
                entry["pricing"] = "credits"
                entry["enabled"] = False
                entry["name"] = display_name("credits", display, provider.get("name", pid), ctx)
            else:
                entry["enabled"] = False
                entry["name"] = display_name("verify", display, provider.get("name", pid), ctx)
                entry["probe_note"] = result["error"] or "sin respuesta OK"
            probed.append(note)
            budget -= 1
            if budget <= 0:
                break
            if index < len(batch) - 1:
                time.sleep(probe_models.PACE_SECONDS)
    summary["probes"] = probed
    return probed


def reconcile_provider(provider_id: str, provider: dict, key_lookup) -> dict:
    """Reconcile one provider. Returns {added, retired, kept, notes}."""
    result = {"provider": provider_id, "added": [], "retired": [], "kept": 0, "notes": []}
    if provider_id in LOCAL_RUNTIMES:
        result["notes"].append("runtime local: no aplica reconciliacion gratis/pago")
        return result
    base_url = provider.get("base_url") or ""
    if "{ACCOUNT_ID}" in base_url or "{" in base_url:
        result["notes"].append("sin Account ID configurado")
        return result
    try:
        keys = key_lookup(provider_id)
    except Exception as exc:
        result["notes"].append("claves no legibles: %s" % type(exc).__name__)
        return result
    key = keys[0] if keys else None
    existing = list((provider.get("models") or {}).keys())
    allow_additions = bool(key) or provider_id in PUBLIC_MODELS_PROVIDERS
    allow_drift = bool(key)
    if not key:
        result["notes"].append(
            "sin clave en el llavero: sin retiros por drift, altas solo si el catalogo es publico")
    try:
        probe = detect.discover(base_url, key, [], provider_id=provider_id, include_paid=True)
    except ValueError as err:
        result["notes"].append("sondeo fallido, sin cambios: %s" % err)
        return result
    except Exception as exc:
        result["notes"].append("sondeo interrumpido: %s" % type(exc).__name__)
        return result

    free_ids = {m["id"] for m in probe.get("free", [])}
    paid_ids = {m["id"] for m in probe.get("paid", [])}
    verify_ids = {m["id"] for m in probe.get("verify", [])}
    all_ids = free_ids | paid_ids | verify_ids

    catalog_models = provider.setdefault("models", {})
    for group in ("free", "verify", "paid"):
        for item in probe.get(group, []):
            meta = catalog_models.get(item["id"])
            if not meta:
                continue
            old = meta.get("capabilities") or {}
            fresh = item.get("capabilities") or {}
            merged = {**old, **fresh}
            for field in ("modalities", "output_limit"):
                if not fresh.get(field) and old.get(field):
                    merged[field] = old[field]
            if old.get("probed_at") and not fresh.get("tools_declared"):
                merged["tools"] = old.get("tools")
            if merged:
                meta["capabilities"] = merged
            if item.get("context"):
                meta["context"] = item["context"]
            if item.get("reasoning"):
                meta["reasoning"] = item["reasoning"]
            if group == "verify" and meta.get("pricing") == "free":
                meta["pricing"] = "verify"
                meta["price_pending"] = True
                meta["name"] = re.sub(r"^\[GRATIS\]", "[VERIFICAR]", meta.get("name") or item["id"])
            elif group == "free" and meta.pop("price_pending", False) and meta.get("pricing") == "verify":
                meta["pricing"] = "free"
                meta["name"] = re.sub(r"^\[VERIFICAR\]", "[GRATIS]", meta.get("name") or item["id"])
    display = provider.get("name") or provider_id.title()
    add_pricing = DEFAULT_ADD_PRICING.get(provider_id, "free")
    for model_id in existing:
        meta = catalog_models.get(model_id) or {}
        if meta.get("pricing") != "free" and not meta.get("price_pending"):
            result["kept"] += 1
            continue
        if model_id in paid_ids and allow_drift:
            meta["pricing"] = "retired"
            meta["retired_reason"] = "paso a pago segun /models del proveedor"
            meta["retired_at"] = _utc_now()
            result["retired"].append(model_id)
        elif model_id not in all_ids and allow_drift and len(all_ids) >= 3:
            meta["pricing"] = "retired"
            meta["retired_reason"] = "desaparecio del catalogo /models del proveedor"
            meta["retired_at"] = _utc_now()
            result["retired"].append(model_id)
        else:
            result["kept"] += 1

    if not allow_additions or provider_id in ADD_BLOCKED:
        return result

    for item in probe.get("free", []):
        mid = item["id"]
        pricing = add_pricing if provider_id in DEFAULT_ADD_PRICING else "free"
        if mid not in catalog_models:
            catalog_models[mid] = {
                "name": display_name(pricing, item.get("name") or mid, display, item.get("context")),
                "context": item.get("context"),
                "pricing": pricing,
                "enabled": pricing == "free",
                "workflows": item.get("workflows") or ["vibecoding"],
                **({"capabilities": item["capabilities"]} if item.get("capabilities") else {}),
                **({"reasoning": item["reasoning"]} if item.get("reasoning") else {}),
            }
            result["added"].append(mid)
    return result


def reconcile_all(catalog: dict, key_lookup, ai_notes: list | None = None) -> dict:
    """Reconcile every syncable provider. Mutates `catalog` in memory.

    Per-provider failures never abort the cycle: every provider gets a
    verdict, run status is ok/partial/failed, and state plus audit are
    written on every path. Caller persists with control.save_catalog and
    rebuilds INDEX.
    """
    summary = {"ran_at": _utc_now(), "run_status": "ok", "errors": 0,
               "providers": {}, "ai_notes": ai_notes or []}
    providers = catalog.get("providers") or {}
    attempted = 0
    for pid in SYNC_PROVIDERS:
        provider = providers.get(pid)
        if not provider or pid in RETIRED_PROVIDERS:
            continue
        attempted += 1
        try:
            summary["providers"][pid] = reconcile_provider(pid, provider, key_lookup)
        except Exception as exc:
            summary["providers"][pid] = {"provider": pid, "added": [], "retired": [],
                                         "kept": 0, "notes": ["error: " + type(exc).__name__]}
    failed = sum(1 for r in summary["providers"].values()
                 if any(str(n).startswith(("error:", "sondeo fallido", "sondeo interrumpido", "claves no legibles"))
                        for n in r.get("notes", [])))
    summary["errors"] = failed
    if attempted and failed >= attempted:
        summary["run_status"] = "failed"
    elif failed:
        summary["run_status"] = "partial"

    try:
        probe_added_models(catalog, summary, key_lookup)
    except Exception as exc:
        summary["probe_notes"] = (summary.get("probe_notes") or []) + ["probe %s" % type(exc).__name__]
        if summary["run_status"] == "ok":
            summary["run_status"] = "partial"

    state = _load_state()
    state["last_run_at"] = summary["ran_at"]
    state["run_status"] = summary["run_status"]
    state["providers"] = {
        pid: {"added": r["added"], "retired": r["retired"], "notes": r["notes"]}
        for pid, r in summary["providers"].items()
    }
    _save_state(state)
    _audit(summary)
    return summary


def auto_sync_if_due(catalog: dict, key_lookup, interval_seconds: int = 4 * 3600) -> dict | None:
    """Run reconciliation only if the last run is older than the interval."""
    state = _load_state()
    last = state.get("last_run_at") or ""
    try:
        last_ts = time.mktime(time.strptime(last, "%Y-%m-%dT%H:%M:%SZ"))
        due = (time.time() - last_ts) >= interval_seconds
    except (ValueError, OverflowError):
        due = True
    if not due:
        return None
    return reconcile_all(catalog, key_lookup)
