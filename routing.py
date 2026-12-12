"""Smart virtual routing, automatic failover ranking, and Anthropic <-> OpenAI translation."""
import json
import secrets

VIRTUAL_ROUTES = [
    {
        "alias": "selva/auto-agentic",
        "name": "Auto · Agéntico (OpenCode / Tool Calling)",
        "workflow": "agentic",
        "context": 262144,
        "description": "Prioriza modelos con mejor ejecución de herramientas y edición multiarchivo; rota claves y proveedores ante 429.",
        "recommended_for": ["OpenCode", "KiloCode", "Claude Code", "Codex CLI"],
    },
    {
        "alias": "selva/auto-vibecoding",
        "name": "Auto · Vibecoding (Fluidez UI + Código)",
        "workflow": "vibecoding",
        "context": 262144,
        "description": "Equilibra velocidad de respuesta, contexto amplio y calidad creativa para iterar componentes y flujos.",
        "recommended_for": ["OpenCode", "ZCode", "Antigravity"],
    },
    {
        "alias": "selva/auto-reasoning",
        "name": "Auto · Razonamiento (Arquitectura y Debug)",
        "workflow": "reasoning",
        "context": 163840,
        "description": "Enruta a DeepSeek R1, Qwen3, Nemotron y Fortytwo para planes técnicos y errores difíciles.",
        "recommended_for": ["OpenCode", "DeepSeek Harness", "Claude Code"],
    },
    {
        "alias": "selva/auto-fast",
        "name": "Auto · Rápido (Baja latencia)",
        "workflow": "fast",
        "context": 131072,
        "description": "Usa Groq, Cloudflare FP8 y modelos Flash para autocompletado y cambios puntuales.",
        "recommended_for": ["Codex CLI", "ZCode", "OpenCode"],
    },
    {
        "alias": "selva/auto-long",
        "name": "Auto · Contexto largo (1M–4M tokens)",
        "workflow": "long_context",
        "context": 1048576,
        "description": "Selecciona Gemini 1M, SubQ Savant 4M y Qwen3 262K para leer repositorios completos.",
        "recommended_for": ["OpenCode", "KiloCode", "Claude Code"],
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
        "tip": "Usa modelos con contexto >= 128K y evita modelos con fallos de formato JSON en herramientas.",
    },
    {
        "id": "vibecoding",
        "title": "Vibecoding e Iteración UI",
        "route": "selva/auto-vibecoding",
        "summary": "Respuestas ágiles para prototipar pantallas, estilos y refactorizar en conversación continua.",
        "agents": "OpenCode, ZCode, Antigravity",
        "tip": "Gemini 2.5 Flash, Qwen3 Coder y OpenCode Zen Free ofrecen gran fluidez sin agotar rápido las cuotas.",
    },
    {
        "id": "reasoning",
        "title": "Planificación y Debugging",
        "route": "selva/auto-reasoning",
        "summary": "Análisis de arquitectura, migraciones y bugs complejos antes de editar código.",
        "agents": "OpenCode (plan), DeepSeek Harness, Claude Code",
        "tip": "DeepSeek R1, Qwen3 32B/235B y Fortytwo Swarm destacan en trazas largas y validación lógica.",
    },
    {
        "id": "fast",
        "title": "Velocidad y Autocompletado",
        "route": "selva/auto-fast",
        "summary": "Respuestas en milisegundos para commits, utilidades y ediciones pequeñas.",
        "agents": "Codex CLI, ZCode, tareas rápidas en OpenCode",
        "tip": "Groq y Cloudflare Workers AI FP8 suelen responder por debajo de 400 ms en el nivel gratuito.",
    },
    {
        "id": "long_context",
        "title": "Contexto Largo (1M–4M)",
        "route": "selva/auto-long",
        "summary": "Auditoría de codebases grandes, logs extensos o documentación completa en un solo prompt.",
        "agents": "OpenCode, KiloCode",
        "tip": "Gemini 2.5 Flash/Pro (1M) y RunComputer SubQ Savant (4M) evitan truncar el contexto.",
    },
]

PREFERRED_PROVIDER_ORDER = {
    "opencode": 0,
    "openrouter": 1,
    "gemini": 2,
    "groq": 3,
    "cheaperinference": 4,
    "runcomputer": 5,
    "cerebras": 6,
    "sambanova": 7,
    "nvidia": 8,
    "huggingface": 9,
    "fortytwo": 10,
    "cloudflare": 11,
    "github": 12,
    "cohere": 13,
    "mistral": 25,
    "deepseek": 40,
    "moonshot": 41,
    "zhipu": 42,
    "openai": 45,
    "anthropic": 46,
    "together": 47,
    "ollama": 60,
    "lmstudio": 61,
}


def is_virtual(model_name: str) -> bool:
    return model_name in VIRTUAL_MAP


def rank_candidates(requested: str, index: dict, health_mod, key_lookup, allow_paid_fallback: bool = False):
    """Return ordered list of candidate entries for a virtual route.

    Free-tier cloud APIs always rank before local runtimes, verify, and paid
    models. Paid models are excluded unless allow_paid_fallback is True.
    """
    spec = VIRTUAL_MAP.get(requested)
    if not spec:
        return []
    target_wf = spec.get("workflow")

    pool = []
    for entry in index.values():
        base_url = entry.get("base_url") or ""
        if "{ACCOUNT_ID}" in base_url or "{" in base_url:
            continue
        pricing = entry.get("pricing", "free")
        if pricing == "paid" and not allow_paid_fallback:
            continue
        keys = key_lookup(entry["provider"])
        if not keys:
            continue
        workflows = entry.get("workflows") or []
        matches_wf = (target_wf is None) or (target_wf in workflows)
        pool.append((matches_wf, entry))

    if any(m for m, _ in pool):
        candidates = [e for m, e in pool if m]
    else:
        candidates = [e for _, e in pool]

    def sort_key(entry):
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
        ctx = entry.get("context") or 0
        return (1 if cd > 0 else 0, pricing_rank, local_rank, health_tier, prov_rank, ms, -ctx, entry["alias"])

    candidates.sort(key=sort_key)
    return candidates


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
