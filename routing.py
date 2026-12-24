"""Smart virtual routing, model-first failover ranking, and Anthropic <-> OpenAI translation.

Ranking philosophy: the *model* decides. Candidates are grouped by canonical
model identity, scored per workflow, and only then compared across providers.
Within the same model, direct provider endpoints always run before
aggregators (OpenRouter, Hugging Face, GitHub Models) so a 429 on a fast
direct connection retries the identical model elsewhere instead of silently
downgrading quality.
"""
import json
import re
import secrets

VIRTUAL_ROUTES = [
    {
        "alias": "selva/auto-agentic-1m",
        "name": "Agéntico 1M | Tools",
        "workflow": "agentic",
        "context": 1000000,
        "description": "Solo modelos con herramientas declaradas y al menos 1.000.000 de tokens. Sin respaldo de ventana menor.",
        "recommended_for": ["ZCode", "OpenCode", "KiloCode"],
    },
    {
        "alias": "selva/auto-agentic",
        "name": "Auto · Agéntico (OpenCode / Tool Calling)",
        "workflow": "agentic",
        "context": 262144,
        "description": "Edición multiarchivo y tool calling estricto. Empieza por DeepSeek V4.1 Flash (directo, luego RunComputer y Fortytwo), después Muse Ember y Nemotron.",
        "recommended_for": ["OpenCode", "KiloCode", "Claude Code", "Codex CLI"],
    },
    {
        "alias": "selva/auto-vibecoding",
        "name": "Auto · Vibecoding (Fluidez UI + Código)",
        "workflow": "vibecoding",
        "context": 262144,
        "description": "Iteración rápida de UI. Empieza por Muse Ember 1.1 (CheaperInference, con OpenRouter como respaldo del mismo modelo), sigue DeepSeek V4.1 Flash y Gemma 4.",
        "recommended_for": ["OpenCode", "ZCode", "Antigravity"],
    },
    {
        "alias": "selva/auto-reasoning",
        "name": "Auto · Razonamiento (Arquitectura y Debug)",
        "workflow": "reasoning",
        "context": 163840,
        "description": "Planes técnicos y bugs difíciles. Empieza por Nemotron 3 Ultra 550B y SubQ Savant 1.4, luego DeepSeek V4.1 Flash y Nemotron 3.5.",
        "recommended_for": ["OpenCode", "DeepSeek Harness", "Claude Code"],
    },
    {
        "alias": "selva/auto-fast",
        "name": "Auto · Rápido (Baja latencia)",
        "workflow": "fast",
        "context": 131072,
        "description": "Autocompletado y cambios puntuales. GPT-OSS 120B y 20B en Groq, Qwen en Groq y Gemini Flash por debajo de 400 ms.",
        "recommended_for": ["Codex CLI", "ZCode", "OpenCode"],
    },
    {
        "alias": "selva/auto-long",
        "name": "Auto · Contexto largo (1M a 4M tokens)",
        "workflow": "long_context",
        "context": 1048576,
        "description": "Repositorios completos y logs extensos. SubQ Savant 1.4 (4.2M), DeepSeek V4.1 Flash y Muse Ember (1M), Gemini Flash.",
        "recommended_for": ["OpenCode", "KiloCode", "Claude Code"],
    },
    {
        "alias": "selva/auto-visual",
        "name": "Auto · Visual (Prototipos e Iteración UI)",
        "workflow": "visual",
        "context": 1048576,
        "description": "Maquetas HTML y capturas. Gemini 4 Hydrogen y Gemini Flash primero, luego Muse Ember y DeepSeek V4.1 Flash.",
        "recommended_for": ["Antigravity", "OpenCode", "ZCode"],
    },
    {
        "alias": "selva/auto",
        "name": "Auto · Respaldo general",
        "workflow": None,
        "context": 131072,
        "description": "Respaldo automático entre todos los proveedores con clave activa y salud operativa.",
        "recommended_for": ["Todos los clientes OpenAI"],
    },
]

VIRTUAL_MAP = {r["alias"]: r for r in VIRTUAL_ROUTES}

WORKFLOW_GUIDE = [
    {
        "id": "agentic",
        "title": "Programación Agéntica",
        "route": "selva/auto-agentic",
        "summary": "Edición autónoma de múltiples archivos, ejecución de terminal y tool calling estricto.",
        "agents": "OpenCode (principal), KiloCode, Claude Code, Codex CLI",
        "tip": "DeepSeek V4.1 Flash 1017 es la primera opción: existe en CheaperInference, RunComputer y Fortytwo, así que si un proveedor da 429 el mismo modelo se reintenta en el siguiente.",
    },
    {
        "id": "vibecoding",
        "title": "Vibecoding e Iteración UI",
        "route": "selva/auto-vibecoding",
        "summary": "Respuestas ágiles para prototipar pantallas, estilos y refactorizar en conversación continua.",
        "agents": "OpenCode, ZCode, Antigravity",
        "tip": "Muse Ember 1.1 responde muy rápido en CheaperInference; OpenRouter queda solo como respaldo del mismo modelo cuando se agota la cuota directa. Razonamiento interno: pide max_tokens de 1024 o más.",
    },
    {
        "id": "reasoning",
        "title": "Planificación y Debugging",
        "route": "selva/auto-reasoning",
        "summary": "Análisis de arquitectura, migraciones y bugs complejos antes de editar código.",
        "agents": "OpenCode (plan), DeepSeek Harness, Claude Code",
        "tip": "Nemotron 3 Ultra 550B y SubQ Savant 1.4 sostienen trazas largas. Muse Ember razona antes de responder, así que pide max_tokens de 1024 o más.",
    },
    {
        "id": "fast",
        "title": "Velocidad y Autocompletado",
        "route": "selva/auto-fast",
        "summary": "Respuestas en milisegundos para commits, utilidades y ediciones pequeñas.",
        "agents": "Codex CLI, ZCode, tareas rápidas en OpenCode",
        "tip": "Groq con GPT-OSS es el más veloz (alrededor de 277 ms) con 131K de contexto; Gemini Flash ayuda cuando necesitas más ventana.",
    },
    {
        "id": "long_context",
        "title": "Contexto Largo (1M a 4M)",
        "route": "selva/auto-long",
        "summary": "Auditoría de codebases grandes, logs extensos o documentación completa en un solo prompt.",
        "agents": "OpenCode, KiloCode",
        "tip": "SubQ Savant 1.4 llega a 4.2M de contexto; DeepSeek V4.1 Flash y Muse Ember cubren 1M con mejor calidad de código.",
    },
    {
        "id": "visual",
        "title": "Prototipos Visuales",
        "route": "selva/auto-visual",
        "summary": "Maquetas HTML, pantallas y capturas para iterar diseño rápido.",
        "agents": "Antigravity, OpenCode, ZCode",
        "tip": "Gemini 4 Hydrogen es el mejor para iterar prototipos visuales por su multimodalidad y velocidad; Gemini Flash como respaldo.",
    },
]

# Direct provider endpoints first, aggregators last. OpenRouter, Hugging Face
# and GitHub Models stay in the rotation as same-model backups only.
DIRECT_PROVIDERS = {
    "cheaperinference",
    "runcomputer",
    "fortytwo",
    "groq",
    "gemini",
    "nvidia",
    "cerebras",
    "sambanova",
    "cloudflare",
    "mistral",
    "cohere",
}
AGGREGATOR_PROVIDERS = {"openrouter", "huggingface", "github"}

PREFERRED_PROVIDER_ORDER = {
    "cheaperinference": 0,
    "runcomputer": 1,
    "fortytwo": 2,
    "gemini": 3,
    "groq": 4,
    "nvidia": 5,
    "cerebras": 6,
    "sambanova": 7,
    "cloudflare": 8,
    "opencode": 9,
    "openrouter": 30,
    "huggingface": 31,
    "github": 32,
    "cohere": 33,
    "mistral": 34,
    "deepseek": 40,
    "moonshot": 41,
    "zhipu": 42,
    "openai": 45,
    "anthropic": 46,
    "together": 47,
    "ollama": 60,
    "lmstudio": 61,
}

# Canonical model identity: quality tier per workflow (higher is better).
# Keys are canonical model slugs; values map workflow -> 0..100 score.
MODEL_QUALITY = {
    "deepseek-v4.1-flash-1017": {
        "agentic": 92, "vibecoding": 84, "reasoning": 82,
        "fast": 62, "long_context": 88, "visual": 70,
    },
    "muse-ember-1.1": {
        "agentic": 84, "vibecoding": 92, "reasoning": 80,
        "fast": 70, "long_context": 86, "visual": 76,
    },
    "subq-savant-1.4": {
        "agentic": 74, "vibecoding": 70, "reasoning": 90,
        "fast": 52, "long_context": 95, "visual": 64,
    },
    "nemotron-3-ultra-550b-a55b": {
        "agentic": 80, "vibecoding": 68, "reasoning": 93,
        "fast": 40, "long_context": 84, "visual": 62,
    },
    "nemotron-3.5-lightning-30b-a3b": {
        "agentic": 66, "vibecoding": 72, "reasoning": 64,
        "fast": 80, "long_context": 78, "visual": 58,
    },
    "nemotron-3.5-super-vl-120b-a12b": {
        "agentic": 70, "vibecoding": 68, "reasoning": 66,
        "fast": 60, "long_context": 80, "visual": 88,
    },
    "gemini-4-hydrogen": {
        "agentic": 72, "vibecoding": 88, "reasoning": 74,
        "fast": 82, "long_context": 80, "visual": 95,
    },
    "gemini-3.8-flash": {
        "agentic": 74, "vibecoding": 84, "reasoning": 76,
        "fast": 86, "long_context": 84, "visual": 86,
    },
    "gemini-3.5-flash": {
        "agentic": 68, "vibecoding": 78, "reasoning": 70,
        "fast": 80, "long_context": 78, "visual": 80,
    },
    "gemini-3.5-flash-lite": {
        "agentic": 52, "vibecoding": 68, "reasoning": 50,
        "fast": 88, "long_context": 72, "visual": 70,
    },
    "gpt-oss-120b": {
        "agentic": 76, "vibecoding": 72, "reasoning": 78,
        "fast": 92, "long_context": 60, "visual": 54,
    },
    "gpt-oss-20b": {
        "agentic": 62, "vibecoding": 66, "reasoning": 60,
        "fast": 90, "long_context": 52, "visual": 48,
    },
    "qwen3.8-27b": {
        "agentic": 70, "vibecoding": 74, "reasoning": 72,
        "fast": 84, "long_context": 58, "visual": 56,
    },
    "qwen3.6-27b": {
        "agentic": 66, "vibecoding": 70, "reasoning": 66,
        "fast": 82, "long_context": 56, "visual": 54,
    },
    # Variantes de proveedores del mismo modelo ya tunneado arriba.
    "deepseek-v4.1-flash": {
        "agentic": 90, "vibecoding": 84, "reasoning": 82,
        "fast": 64, "long_context": 88, "visual": 70,
    },
    "z-ai/glm-5.3": {
        "agentic": 78, "vibecoding": 76, "reasoning": 84,
        "fast": 60, "long_context": 80, "visual": 68,
    },
    "~z-ai/glm-latest": {
        "agentic": 76, "vibecoding": 74, "reasoning": 82,
        "fast": 58, "long_context": 78, "visual": 66,
    },
    "nemotron-3.5-lightning": {
        "agentic": 66, "vibecoding": 72, "reasoning": 64,
        "fast": 80, "long_context": 78, "visual": 58,
    },
    "nemotron-3.5-lightning-free": {
        "agentic": 64, "vibecoding": 70, "reasoning": 62,
        "fast": 78, "long_context": 76, "visual": 56,
    },
    "nemotron-3.5-super-vl": {
        "agentic": 70, "vibecoding": 68, "reasoning": 66,
        "fast": 60, "long_context": 80, "visual": 88,
    },
    "glm-4.7-flash": {
        "agentic": 62, "vibecoding": 70, "reasoning": 58,
        "fast": 84, "long_context": 66, "visual": 60,
    },
    "glm-4.5-flash": {
        "agentic": 58, "vibecoding": 66, "reasoning": 54,
        "fast": 82, "long_context": 62, "visual": 56,
    },
    "mimo-v2.6-flash": {
        "agentic": 66, "vibecoding": 72, "reasoning": 58,
        "fast": 86, "long_context": 62, "visual": 56,
    },
    "@cf/openai/gpt-oss-120b": {
        "agentic": 74, "vibecoding": 70, "reasoning": 76,
        "fast": 90, "long_context": 58, "visual": 52,
    },
    "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b": {
        "agentic": 58, "vibecoding": 54, "reasoning": 74,
        "fast": 48, "long_context": 56, "visual": 40,
    },
    "@cf/qwen/qwen2.5-coder-32b-instruct": {
        "agentic": 66, "vibecoding": 72, "reasoning": 58,
        "fast": 74, "long_context": 56, "visual": 50,
    },
    "@cf/qwen/qwen3-30b-a3b-fp8": {
        "agentic": 62, "vibecoding": 68, "reasoning": 60,
        "fast": 78, "long_context": 58, "visual": 50,
    },
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": {
        "agentic": 56, "vibecoding": 60, "reasoning": 52,
        "fast": 80, "long_context": 60, "visual": 44,
    },
    "scaledown/toolcall": {
        "agentic": 52, "vibecoding": 48, "reasoning": 50,
        "fast": 66, "long_context": 50, "visual": 40,
    },
    "gemma-4-31b-it": {
        "agentic": 60, "vibecoding": 80, "reasoning": 62,
        "fast": 58, "long_context": 66, "visual": 74,
    },
    "gemma-4-26b-a4b-it": {
        "agentic": 54, "vibecoding": 74, "reasoning": 56,
        "fast": 66, "long_context": 62, "visual": 70,
    },
    "flint-v1.1": {
        "agentic": 68, "vibecoding": 78, "reasoning": 58,
        "fast": 72, "long_context": 60, "visual": 66,
    },
    "beam-contributor": {
        "agentic": 62, "vibecoding": 60, "reasoning": 58,
        "fast": 64, "long_context": 58, "visual": 56,
    },
}

# Small, stable nudges so a preferred model wins ties without overriding health.
DEFAULT_QUALITY = 55
AGGREGATOR_PENALTY = 6
_BRAND_PREFIXES = (
    "meta/", "nvidia/", "google/", "recursive/", "openai/", "qwen/",
    "moonshotai/", "deepseek-ai/", "deepseek/", "qwen-ai/",
)


def _strip_brand(slug: str) -> str:
    for prefix in _BRAND_PREFIXES:
        if slug.startswith(prefix):
            return slug[len(prefix):]
    return slug


def canonical_model_slug(model_id: str, provider_id: str = "") -> str:
    """Collapse provider-specific ids into one shared model identity.

    CheaperInference `muse-ember-1.1`, OpenRouter `meta/muse-ember-1.1:free`
    and OpenCode `muse-ember-1.1-free` all resolve to `muse-ember-1.1`.
    """
    slug = str(model_id or "").strip()
    for suffix in (":free", ":fastest"):
        if slug.endswith(suffix):
            slug = slug[: -len(suffix)]
    slug = slug.strip()
    slug = _strip_brand(slug)
    if provider_id == "opencode":
        slug = re.sub(r"-free$", "", slug)
    return slug.lower()


def quality_for(canonical_slug: str, workflow: str | None) -> int:
    tiers = MODEL_QUALITY.get(canonical_slug) or {}
    if workflow and workflow in tiers:
        return tiers[workflow]
    if tiers:
        return max(tiers.values())
    return DEFAULT_QUALITY


def normalize_virtual(model_name: str) -> str:
    """Accept both `selva/auto` and the short `auto` a namespaced client sends.

    OpenCode and Kilo prepend their own provider id to every model, so a
    model key of `selva/auto` would arrive as `selva/selva/auto`. The configs
    now use the short key and the server accepts both.
    """
    if model_name in VIRTUAL_MAP:
        return model_name
    short = "selva/" + str(model_name or "").strip()
    return short if short in VIRTUAL_MAP else model_name


def is_virtual(model_name: str) -> bool:
    return normalize_virtual(model_name) in VIRTUAL_MAP


def long_agent(entry):
    return ((entry.get("context") or 0) >= 1000000
            and (entry.get("capabilities") or {}).get("tools") is True)


def rank_candidates(requested: str, index: dict, health_mod, key_lookup, allow_paid_fallback: bool = False):
    """Return ordered candidate entries for a virtual route (model-first).

    Grouping: every entry is bucketed by canonical model identity. Groups are
    ordered by workflow quality, then health, then context. Inside a group the
    same model is retried across providers, direct endpoints first, aggregators
    last. Free-tier cloud APIs always rank before local runtimes, verify, and
    paid models. Paid models are excluded unless allow_paid_fallback is True.
    """
    spec = VIRTUAL_MAP.get(normalize_virtual(requested))
    if not spec:
        return []
    target_wf = spec.get("workflow")
    strict_long = spec["alias"] == "selva/auto-agentic-1m"

    pool = []
    for entry in index.values():
        if strict_long and not long_agent(entry):
            continue
        base_url = entry.get("base_url") or ""
        if "{ACCOUNT_ID}" in base_url or "{" in base_url:
            continue
        pricing = entry.get("pricing", "free")
        if pricing in ("promo", "retired", "verify"):
            continue
        if pricing != "free" and not allow_paid_fallback:
            continue
        keys = key_lookup(entry["provider"])
        if not keys:
            continue
        # Una sonda que confirmo ausencia de herramientas saca al modelo de
        # las rutas que las necesitan; vibecoding y rapido lo conservan.
        if target_wf in ("agentic", "reasoning") and (entry.get("capabilities") or {}).get("tools") is False:
            continue
        workflows = entry.get("workflows") or []
        matches_wf = (target_wf is None) or (target_wf in workflows) or (target_wf == "agentic" and long_agent(entry))
        pool.append((matches_wf, entry))

    if any(m for m, _ in pool):
        candidates = [e for m, e in pool if m]
    else:
        candidates = [e for _, e in pool]

    def entry_metrics(entry):
        pid = entry["provider"]
        mid = entry["model_id"]
        base_url = (entry.get("base_url") or "").strip().lower()
        is_local = pid in ("ollama", "lmstudio") or base_url.startswith(("http://127.0.0.1", "http://localhost"))
        h = health_mod.state_for(pid, mid) or {}
        cd = health_mod.cooldown_remaining(pid, mid)
        status = h.get("status")
        if cd > 0:
            health_tier = 4
        elif status == "ok":
            health_tier = 0
        elif not status:
            health_tier = 1
        elif status in ("rate_limited", "overloaded", "timeout"):
            health_tier = 2
        else:
            health_tier = 3
        pricing = entry.get("pricing", "free")
        pricing_rank = 0 if pricing == "free" else (1 if pricing == "verify" else 2)
        local_rank = 1 if (pricing == "free" and is_local) else 0
        ms = h.get("ms") if status == "ok" and isinstance(h.get("ms"), int) else 9999
        prov_rank = PREFERRED_PROVIDER_ORDER.get(pid, 18)
        agg_penalty = 1 if pid in AGGREGATOR_PROVIDERS and pid not in DIRECT_PROVIDERS else 0
        ctx = entry.get("context") or 0
        cooldown_active = 1 if cd > 0 else 0
        return {
            "cooldown": cooldown_active,
            "pricing": pricing_rank,
            "local": local_rank,
            "health": health_tier,
            "prov": prov_rank,
            "agg": agg_penalty,
            "ms": ms,
            "ctx": ctx,
        }

    # Build model groups, preserving the best provider metrics per group.
    groups: dict[str, list[tuple[dict, dict]]] = {}
    for entry in candidates:
        slug = canonical_model_slug(entry["model_id"], entry["provider"])
        groups.setdefault(slug, []).append((entry, entry_metrics(entry)))

    ordered_groups = []
    for slug, members in groups.items():
        best = min(
            (m for _, m in members),
            key=lambda m: (m["cooldown"], m["pricing"], m["local"], m["health"], m["prov"], m["agg"], m["ms"]),
        )
        quality = quality_for(slug, target_wf)
        agg_only = all(m["agg"] for _, m in members)
        ordered_groups.append({
            "slug": slug,
            "quality": quality,
            "agg_only": agg_only,
            "best": best,
            "members": members,
        })

    # Model-first ordering: quality desc, then health, then context, then name.
    def group_key(group):
        b = group["best"]
        return (
            b["cooldown"],
            b["pricing"],
            b["local"],
            -group["quality"],
            b["health"],
            1 if group["agg_only"] else 0,
            b["ms"],
            -b["ctx"],
            group["slug"],
        )

    ordered_groups.sort(key=group_key)

    ordered = []
    for group in ordered_groups:
        def member_key(item):
            entry, m = item
            tools = (entry.get("capabilities") or {}).get("tools")
            return (
                m["health"],
                m["agg"],
                m["prov"],
                # En agentic, tools confirmado gana a tools desconocido con
                # la misma salud: un modelo sin herramientas rompe el turno.
                0 if tools is True else (1 if tools is None else 2),
                m["ms"],
                -m["ctx"],
                entry["alias"],
            )

        for entry, _ in sorted(group["members"], key=member_key):
            ordered.append(entry)

    return ordered



def _text_from_blocks(blocks) -> str:
    if isinstance(blocks, str):
        return blocks
    if not isinstance(blocks, list):
        return ""
    parts = []
    for b in blocks:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, dict) and b.get("type") == "text":
            parts.append(str(b.get("text", "")))
    return "\n".join(p for p in parts if p)


def anthropic_to_openai(payload: dict, resolved_model: str) -> dict:
    messages = []
    system_val = payload.get("system")
    if system_val:
        sys_text = _text_from_blocks(system_val)
        if sys_text:
            messages.append({"role": "system", "content": sys_text})

    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role", "user")
        content = msg.get("content")
        if isinstance(content, str):
            messages.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            messages.append({"role": role, "content": ""})
            continue

        if role == "assistant":
            text_parts = []
            tool_calls = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    text_parts.append(str(block.get("text", "")))
                elif btype == "tool_use":
                    tool_calls.append({
                        "id": block.get("id") or ("call_" + secrets.token_hex(6)),
                        "type": "function",
                        "function": {
                            "name": block.get("name", ""),
                            "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False),
                        },
                    })
            out = {"role": "assistant", "content": "\n".join(text_parts) if text_parts else None}
            if tool_calls:
                out["tool_calls"] = tool_calls
            messages.append(out)
        else:
            other_parts = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "tool_result":
                    if other_parts:
                        messages.append({"role": role, "content": other_parts})
                        other_parts = []
                    tool_content = _text_from_blocks(block.get("content", ""))
                    messages.append({
                        "role": "tool",
                        "tool_call_id": block.get("tool_use_id", ""),
                        "content": tool_content,
                    })
                elif btype == "text":
                    other_parts.append({"type": "text", "text": str(block.get("text", ""))})
                elif btype == "image" and isinstance(block.get("source"), dict):
                    src = block["source"]
                    if src.get("type") == "base64":
                        media = src.get("media_type", "image/png")
                        other_parts.append({
                            "type": "image_url",
                            "image_url": {"url": f"data:{media};base64,{src.get('data', '')}"},
                        })
            if other_parts:
                if len(other_parts) == 1 and other_parts[0]["type"] == "text":
                    messages.append({"role": role, "content": other_parts[0]["text"]})
                else:
                    messages.append({"role": role, "content": other_parts})

    out_body = {"model": resolved_model, "messages": messages}
    if isinstance(payload.get("max_tokens"), int):
        out_body["max_tokens"] = payload["max_tokens"]
    if payload.get("temperature") is not None:
        out_body["temperature"] = payload["temperature"]
    if payload.get("top_p") is not None:
        out_body["top_p"] = payload["top_p"]
    if payload.get("stop_sequences"):
        out_body["stop"] = payload["stop_sequences"]
    if payload.get("stream") is True:
        out_body["stream"] = True

    tools = payload.get("tools")
    if isinstance(tools, list) and tools:
        oa_tools = []
        for t in tools:
            if not isinstance(t, dict) or not t.get("name"):
                continue
            oa_tools.append({
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
                },
            })
        if oa_tools:
            out_body["tools"] = oa_tools

    tc = payload.get("tool_choice")
    if isinstance(tc, dict):
        t = tc.get("type")
        if t == "auto":
            out_body["tool_choice"] = "auto"
        elif t == "any":
            out_body["tool_choice"] = "required"
        elif t == "tool" and tc.get("name"):
            out_body["tool_choice"] = {"type": "function", "function": {"name": tc["name"]}}

    return out_body


def _map_stop_reason(reason: str | None) -> str:
    return {
        "stop": "end_turn",
        "length": "max_tokens",
        "tool_calls": "tool_use",
        "content_filter": "end_turn",
    }.get(reason or "", "end_turn")


def openai_to_anthropic(oa_data: dict, requested_model: str) -> dict:
    choices = oa_data.get("choices") or [{}]
    choice = choices[0] if choices else {}
    message = choice.get("message") or {}
    content_blocks = []
    text = message.get("content")
    if isinstance(text, str) and text:
        content_blocks.append({"type": "text", "text": text})
    for tc in message.get("tool_calls") or []:
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments") or "{}"
        try:
            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except ValueError:
            parsed_args = {"raw": raw_args}
        content_blocks.append({
            "type": "tool_use",
            "id": tc.get("id") or ("toolu_" + secrets.token_hex(6)),
            "name": fn.get("name", ""),
            "input": parsed_args if isinstance(parsed_args, dict) else {},
        })
    if not content_blocks:
        content_blocks.append({"type": "text", "text": ""})
    usage = oa_data.get("usage") or {}
    return {
        "id": "msg_" + secrets.token_hex(12),
        "type": "message",
        "role": "assistant",
        "model": requested_model,
        "content": content_blocks,
        "stop_reason": _map_stop_reason(choice.get("finish_reason")),
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        },
    }


def _sse_event(name: str, data: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def iter_openai_sse_to_anthropic_sse(lines_iter, requested_model: str):
    """Yield Anthropic SSE frames from upstream OpenAI SSE byte lines."""
    msg_id = "msg_" + secrets.token_hex(12)
    yield _sse_event("message_start", {
        "type": "message_start",
        "message": {
            "id": msg_id, "type": "message", "role": "assistant",
            "model": requested_model, "content": [],
            "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        },
    })
    text_started = False
    text_index = 0
    next_index = 0
    tool_blocks = {}
    stop_reason = "end_turn"
    output_tokens = 0

    for raw_line in lines_iter:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue
        payload_str = line[5:].strip()
        if payload_str == "[DONE]":
            break
        try:
            chunk = json.loads(payload_str)
        except ValueError:
            continue
        usage = chunk.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("completion_tokens"), int):
            output_tokens = usage["completion_tokens"]
        choices = chunk.get("choices") or []
        if not choices:
            continue
        choice = choices[0]
        if choice.get("finish_reason"):
            stop_reason = _map_stop_reason(choice["finish_reason"])
        delta = choice.get("delta") or {}

        text_delta = delta.get("content")
        if text_delta:
            if not text_started:
                text_index = next_index
                next_index += 1
                text_started = True
                yield _sse_event("content_block_start", {
                    "type": "content_block_start",
                    "index": text_index,
                    "content_block": {"type": "text", "text": ""},
                })
            yield _sse_event("content_block_delta", {
                "type": "content_block_delta",
                "index": text_index,
                "delta": {"type": "text_delta", "text": text_delta},
            })

        for tc in delta.get("tool_calls") or []:
            t_idx = tc.get("index", 0)
            if t_idx not in tool_blocks:
                if text_started:
                    yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": text_index})
                    text_started = False
                block_idx = next_index
                next_index += 1
                fn = tc.get("function") or {}
                tool_blocks[t_idx] = block_idx
                yield _sse_event("content_block_start", {
                    "type": "content_block_start",
                    "index": block_idx,
                    "content_block": {
                        "type": "tool_use",
                        "id": tc.get("id") or ("toolu_" + secrets.token_hex(6)),
                        "name": fn.get("name", ""),
                        "input": {},
                    },
                })
            fn = tc.get("function") or {}
            args_part = fn.get("arguments")
            if args_part:
                yield _sse_event("content_block_delta", {
                    "type": "content_block_delta",
                    "index": tool_blocks[t_idx],
                    "delta": {"type": "input_json_delta", "partial_json": args_part},
                })

    if text_started:
        yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": text_index})
    for b_idx in tool_blocks.values():
        yield _sse_event("content_block_stop", {"type": "content_block_stop", "index": b_idx})

    yield _sse_event("message_delta", {
        "type": "message_delta",
        "delta": {"stop_reason": stop_reason, "stop_sequence": None},
        "usage": {"output_tokens": output_tokens},
    })
    yield _sse_event("message_stop", {"type": "message_stop"})
