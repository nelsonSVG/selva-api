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
from urllib.request import urlopen, Request
from pathlib import Path

import detect
import health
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
    if pid == "apinex" and (meta.get("pricing") != "promo" or
                            not (meta.get("capabilities") or {}).get("probed_at")):
        return None
    if health.availability_hidden(pid, mid):
        return None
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

# Providers retired upstream. Kept here so future /models probes and
# radar suggestions stay blocked even if a stale key reappears.
RETIRED_PROVIDERS = ("github",)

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

    Only probe pending models with catalog price evidence. A successful
    chat by itself never establishes a zero price.
    """
    probed = []
    budget = total_cap
    providers = catalog.get("providers") or {}
    for pid, result_info in summary["providers"].items():
        if pid == "apinex" or result_info.get("notes"):
            continue
        now = time.time()
        candidates = [mid for mid,meta in providers[pid]["models"].items()
                      if meta.get("probe_pending") and meta.get("pricing") == "verify"
                      and now - meta.get("checked", 0) >= meta.get("probe_wait", 0)]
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
        if isinstance(keys,str):
            keys = [keys]
        if not keys:
            summary.setdefault("probe_notes", []).append("%s: sin clave para sondar" % pid)
            continue
        candidates.sort(key=lambda mid:provider["models"][mid].get("checked",0))
        batch = candidates[: min(cap_per_provider, budget)]
        for index, mid in enumerate(batch):
            result = probe_models.probe_model(base_url, keys[0], mid)
            entry = provider["models"][mid]
            entry["checked"] = int(time.time())
            display = entry.get("name", mid)
            for tag in PRICE_TAGS.values():
                display = display.replace(tag + " ", "")
            display = display.split(" | ")[0].strip()
            ctx = entry.get("context")
            verdict = result["verdict"]
            note = {"model": pid + "/" + mid, "verdict": verdict, "error": result["error"]}
            if verdict == "free":
                entry.pop("probe_pending",None)
                entry.pop("probe_wait",None)
                health.clear_availability(pid, mid)
                entry["pricing"] = "free"
                entry["enabled"] = True
                entry["name"] = display_name("free", display, provider.get("name", pid), ctx)
                entry["capabilities"] = {**(entry.get("capabilities") or {}), "tools": True, "streaming": True,
                                         "probed_at": _utc_now()}
            elif verdict == "free_no_tools":
                entry.pop("probe_pending",None)
                entry.pop("probe_wait",None)
                health.clear_availability(pid, mid)
                entry["pricing"] = "free"
                entry["enabled"] = True
                entry["name"] = display_name("free", display, provider.get("name", pid), ctx)
                entry["capabilities"] = {**(entry.get("capabilities") or {}), "tools": False, "streaming": True,
                                         "probed_at": _utc_now()}
            elif verdict == "dead":
                entry.pop("probe_pending",None)
                entry.pop("probe_wait",None)
                entry["runtime_retired"] = True
                entry["pricing"] = "retired"
                entry["enabled"] = False
                entry["retired_reason"] = "sonda: " + str(result["error"])
            elif verdict == "credits":
                entry.pop("probe_pending",None)
                entry.pop("probe_wait",None)
                entry["pricing"] = "credits"
                entry["enabled"] = False
                entry["name"] = display_name("credits", display, provider.get("name", pid), ctx)
            else:
                entry["enabled"] = False
                entry["name"] = display_name("verify", display, provider.get("name", pid), ctx)
                entry["probe_note"] = result["error"] or "sin respuesta OK"
                entry["probe_wait"] = 120 if result["error"] in ("rate_limited","network","bad_response") else 1800
            probed.append(note)
            budget -= 1
            if budget <= 0 or result["error"] in ("rate_limited","auth","credits_or_payment"):
                break
            if index < len(batch) - 1:
                time.sleep(probe_models.PACE_SECONDS)
    summary["probes"] = probed
    return probed


APINEX = "https://apinex.bond/v1"


def _promo_rows(url, field, key=None):
    headers = {"User-Agent":"SelvaAPI/2.1", "Accept":"application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    with urlopen(Request(url, headers=headers), timeout=20) as response:
        rows = json.loads(response.read(4_000_000))[field]
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and r.get("id") for r in rows):
        raise ValueError("Catálogo APINEX incompleto")
    return rows


def promo_candidates(rows, account):
    result = {}
    for row in rows:
        mid = row["id"]
        if (mid not in account or not re.fullmatch(r"free/[\w.-]+", mid, re.ASCII)
                or row.get("provider") != "Free" or row.get("allowFree") is not True
                or row.get("health") != "live" or row.get("status") != "active"
                or any(row.get(k) is None or not detect._zero(row[k])
                       for k in ("dollarsPer1M", "outputDollarsPer1M"))):
            continue
        window = re.fullmatch(r"(\d+)([KM]?)", str(row.get("contextWindow", "")).upper())
        ctx = int(window[1]) * {"":1,"K":1000,"M":1000000}[window[2]] if window else None
        result[mid] = {"name":row.get("name") or mid, "context":ctx,
                       "modalities":["text","image"] if row.get("supportsVision") is True else ["text"]}
    return result


def _promo_sync(provider, key, result):
    if not key or provider["base_url"].rstrip("/") != APINEX:
        return result
    rows = _promo_rows("https://apinex.bond/api/public/models", "models")
    account = {r["id"] for r in _promo_rows(APINEX+"/models", "data", key)}
    eligible = promo_candidates(rows, account)
    models = provider.setdefault("models", {})
    for mid, meta in models.items():
        if mid not in eligible and meta.get("pricing") != "retired":
            meta.update(pricing="retired", retired_reason="Fuera del catálogo promocional")
            result["retired"].append(mid)
    # Probe only new/recovered candidates, at most two models per cycle:
    # each probe is two requests, so four requests at most, under APINEX's
    # 5 requests per minute budget. Recovered promos go first.
    budget = 2
    now = time.time()
    order = lambda m: (not (models.get(m) or {}).get("runtime_retired"),
                       (models.get(m) or {}).get("checked", 0), m != "free/deepseek-v4.1-flash")
    for mid in sorted(eligible, key=order):
        item = eligible[mid]
        meta = models.setdefault(mid, {
            "name": item["name"], "context": item["context"], "pricing": "verify",
            "capabilities": {"modalities": item["modalities"]},
        })
        done = meta.get("pricing") == "promo" and (meta.get("capabilities") or {}).get("probed_at")
        if not done:
            if meta.get("enabled") is False and not meta.get("runtime_retired"):
                continue
            if meta.get("checked") and now - meta["checked"] < meta.get("probe_wait", 0):
                continue
            if not budget:
                continue
            budget -= 1
            meta["checked"] = int(now)
            probe = probe_models.probe_model(APINEX, key, mid)
            if not probe["chat"] or probe["error"]:
                if probe["error"] in ("rate_limited","auth","credits_or_payment"):
                    budget = 0
                meta["probe_wait"] = 120 if probe["error"] in (
                    "rate_limited","network","bad_response",None) else 1800
                continue
            meta.update(pricing="promo", enabled=True,
                        capabilities={"tools": probe["tools"], "tools_declared": True,
                                      "probed_at": _utc_now(), "modalities": item["modalities"]})
            for field in ("runtime_retired","retired_reason","retired_at","probe_wait","probe_note"):
                meta.pop(field, None)
            health.clear_availability("apinex", mid)
            result["added"].append(mid)
        meta.update(name=item["name"], context=item["context"],
                    workflows=detect.infer_workflows(
                        mid, item["context"], (meta.get("capabilities") or {}).get("tools", False), "apinex"))
        meta.setdefault("capabilities", {})["modalities"] = item["modalities"]
    return result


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
    key = keys if isinstance(keys,str) else keys[0] if keys else None
    if provider_id == "apinex":
        return _promo_sync(provider,key,result)
    existing = list((provider.get("models") or {}).keys())
    allow_additions = bool(key) or provider_id in PUBLIC_MODELS_PROVIDERS
    allow_drift = bool(key)
    if not key:
        result["notes"].append(
            "sin clave en el llavero: sin retiros por drift, altas solo si el catalogo es publico")
        if not allow_additions:
            return result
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
    if not all_ids and not probe.get("unavailable") and probe.get("total") != 0:
        result["notes"].append("sondeo fallido: catálogo sin filas reconocibles")
        return result
    if probe.get("total") == 0:
        provider["empty_reads"] = provider.get("empty_reads",0) + 1
        if provider["empty_reads"] < 2:
            return result
    else:
        provider.pop("empty_reads",None)

    catalog_models = provider.setdefault("models", {})
    for group in ("free", "verify", "paid"):
        for item in probe.get(group, []):
            meta = catalog_models.get(item["id"])
            if not meta:
                continue
            if group == "verify" and meta.pop("probe_pending",None):
                meta["price_pending"] = True
            if (group == "free" and meta.get("pricing") in ("verify","paid","credits")
                    and not meta.get("probe_pending") and meta.get("enabled",True)):
                meta["pricing"] = "free"
                meta.pop("price_pending",None)
                result["added"].append(item["id"])
            if group == "free" and meta.get("pricing") == "retired" and meta.get("runtime_retired"):
                meta.update(pricing="verify",probe_pending=True,enabled=False)
                meta.pop("runtime_retired",None)
            elif group == "free" and meta.get("pricing") == "retired" and meta.get("catalog_retired"):
                if meta.pop("was_pending",False):
                    meta.update(pricing="verify",probe_pending=True)
                else:
                    meta["pricing"] = "free"
                for field in ("catalog_retired","retired_reason","retired_at","price_pending"):
                    meta.pop(field,None)
                result["added"].append(item["id"])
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
    for model_id in existing:
        meta = catalog_models.get(model_id) or {}
        if meta.get("pricing") != "free" and not meta.get("price_pending") and not meta.get("probe_pending"):
            result["kept"] += 1
            continue
        if model_id in paid_ids and allow_drift:
            meta.pop("price_pending",None)
            meta["was_pending"] = meta.pop("probe_pending", False)
            meta["catalog_retired"] = True
            meta["pricing"] = "retired"
            meta["retired_reason"] = "paso a pago segun /models del proveedor"
            meta["retired_at"] = _utc_now()
            result["retired"].append(model_id)
        elif model_id not in all_ids and allow_drift:
            meta.pop("price_pending",None)
            meta["was_pending"] = meta.pop("probe_pending", False)
            meta["catalog_retired"] = True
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
        pricing = "verify"
        if mid not in catalog_models:
            catalog_models[mid] = {
                "name": display_name(pricing, item.get("name") or mid, display, item.get("context")),
                "context": item.get("context"),
                "pricing": pricing,
                "enabled": False,
                "probe_pending": True,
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
    for pid in sorted(providers, key=lambda name: name != "apinex"):
        provider = providers.get(pid)
        if (not provider or pid in RETIRED_PROVIDERS or provider.get("enabled") is False
                or provider.get("tier") == "paid" or pid in LOCAL_RUNTIMES):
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


def _probe_ready(meta, now):
    return not meta.get("checked") or now - meta["checked"] >= meta.get("probe_wait", 0)


def pending_probe_ready(catalog, key_lookup, now=None):
    """True when the fast lane (2 min) has a probe it can try now."""
    now = time.time() if now is None else now
    providers = catalog.get("providers") or {}
    apinex = providers.get("apinex")
    if apinex and apinex.get("enabled", True) and apinex.get("models"):
        try:
            has_key = bool(key_lookup("apinex"))
        except Exception:
            has_key = False
        if has_key:
            for meta in apinex["models"].values():
                if meta.get("pricing") == "verify" or (
                        meta.get("pricing") == "retired" and meta.get("runtime_retired")):
                    if meta.get("enabled") is False and not meta.get("runtime_retired"):
                        continue
                    if _probe_ready(meta, now):
                        return True
    for pid, provider in providers.items():
        if (pid == "apinex" or pid in LOCAL_RUNTIMES or pid in RETIRED_PROVIDERS
                or pid in ADD_BLOCKED or provider.get("enabled") is False
                or provider.get("tier") == "paid" or not provider.get("models")):
            continue
        base = provider.get("base_url") or ""
        if not base or "{" in base:
            continue
        pending = [meta for meta in provider["models"].values()
                   if meta.get("probe_pending") and meta.get("pricing") == "verify"]
        if not pending:
            continue
        try:
            if not key_lookup(pid):
                continue
        except Exception:
            continue
        if any(_probe_ready(meta, now) for meta in pending):
            return True
    return False


def probe_pending(catalog, key_lookup):
    """Fast lane: re-probe APINEX promos and pending verify models only.

    Does not run full catalog discovery; the hourly cycle still does that.
    """
    summary = {"ran_at": _utc_now(), "run_status": "ok", "errors": 0, "providers": {}}
    providers = catalog.get("providers") or {}
    apinex = providers.get("apinex")
    if apinex and apinex.get("enabled", True):
        try:
            keys = key_lookup("apinex")
        except Exception:
            keys = None
        if isinstance(keys, str):
            keys = [keys]
        key = keys[0] if keys else None
        if key:
            result = {"provider": "apinex", "added": [], "retired": [], "kept": 0, "notes": []}
            try:
                summary["providers"]["apinex"] = _promo_sync(apinex, key, result)
            except Exception as exc:
                result["notes"].append("error: " + type(exc).__name__)
                summary["providers"]["apinex"] = result
                summary["errors"] += 1
    for pid, provider in providers.items():
        if (pid == "apinex" or provider.get("enabled") is False
                or provider.get("tier") == "paid" or pid in LOCAL_RUNTIMES):
            continue
        has_pending = any(meta.get("probe_pending") and meta.get("pricing") == "verify"
                          for meta in (provider.get("models") or {}).values())
        if has_pending:
            summary["providers"][pid] = {"provider": pid, "added": [], "retired": [],
                                         "kept": 0, "notes": []}
    try:
        probe_added_models(catalog, summary, key_lookup, cap_per_provider=2, total_cap=3)
    except Exception as exc:
        summary["probe_notes"] = ["probe %s" % type(exc).__name__]
    if summary["errors"] and summary["run_status"] == "ok":
        summary["run_status"] = "partial"
    try:
        _audit(summary)
    except Exception:
        pass
    return summary
