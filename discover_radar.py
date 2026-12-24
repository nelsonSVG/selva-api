"""Discovery Agent & Categorized AI Releases Radar for Selva API Gateway.

Stdlib-only, parallel public HTTPS fetching with short caching, SSRF-safe fixed
feed endpoints, HTML stripping, and strict https:// link validation.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote
from urllib.request import Request, urlopen

import detect
import hardware
import logos
import trackers
import youtube_channels

USER_AGENT = "SelvaAPI/1.0"
_CACHE_LOCK = threading.Lock()
_TRANSLATE_LOCK = threading.Lock()
_NEWS_CACHE = {"ts": 0.0, "data": None}
_RADAR_CACHE = {"ts": 0.0, "data": None}
_RADAR_LOCK = threading.Lock()
_TRANSLATION_CACHE: dict[tuple[str, str], str] = {}
NEWS_TTL_SECONDS = 15 * 60
RADAR_TTL_SECONDS = 5 * 60

DISCOVERY_SOURCES = [
    {"name": "OpenCode Zen · Modelos Free", "url": "https://opencode.ai/docs/zen/", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "OpenRouter · Catálogo gratuito", "url": "https://openrouter.ai/models?max_price=0", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "Hugging Face · Inference Providers", "url": "https://huggingface.co/docs/inference-providers", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "Cloudflare Workers AI · 10k neurons/día", "url": "https://developers.cloudflare.com/workers-ai/models/", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "Cerebras · Free Inference", "url": "https://cloud.cerebras.ai", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "SambaNova · Free API Tier", "url": "https://cloud.sambanova.ai", "kind": "catalog", "group": "Catálogos Gratis"},
    {"name": "DotCSV (YouTube)", "url": "https://www.youtube.com/@DotCSV", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Midudev (YouTube)", "url": "https://www.youtube.com/@midudev", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Fireship (YouTube)", "url": "https://www.youtube.com/@Fireship", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Matt Wolfe · AI Tools (YouTube)", "url": "https://www.youtube.com/@mreflow", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Matthew Berman (YouTube)", "url": "https://www.youtube.com/@matthew_berman", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "AI Explained (YouTube)", "url": "https://www.youtube.com/@aiexplained-official", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Aleja Rivera (YouTube)", "url": "https://youtube.com/@alejavirivera", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "La Inteligencia Artificial (YouTube)", "url": "https://youtube.com/@la_inteligencia_artificial", "kind": "youtube", "group": "Canales de YouTube"},
    {"name": "Reddit r/LocalLLaMA", "url": "https://www.reddit.com/r/LocalLLaMA/", "kind": "reddit", "group": "Foros y Reddit"},
    {"name": "Reddit r/ClaudeAI", "url": "https://www.reddit.com/r/ClaudeAI/", "kind": "reddit", "group": "Foros y Reddit"},
    {"name": "Reddit r/ArtificialInteligence", "url": "https://www.reddit.com/r/ArtificialInteligence/", "kind": "reddit", "group": "Foros y Reddit"},
    {"name": "Quora · Inteligencia Artificial", "url": "https://www.quora.com/topic/Artificial-Intelligence", "kind": "community", "group": "Foros y Reddit"},
    {"name": "Gizmodo · Inteligencia Artificial", "url": "https://gizmodo.com/tech/artificial-intelligence", "kind": "media", "group": "Medios y Blogs"},
    {"name": "Simon Willison · AI & Coding", "url": "https://simonwillison.net/", "kind": "media", "group": "Medios y Blogs"},
    {"name": "Hugging Face Blog", "url": "https://huggingface.co/blog", "kind": "media", "group": "Medios y Blogs"},
    {"name": "GitHub · ArtCraft (Suite creativa en Rust)", "url": "https://github.com/storytold/photocraft", "kind": "github", "group": "GitHub y Productos Open Source"},
    {"name": "GitHub · Graphite Editor (Rust)", "url": "https://github.com/GraphiteEditor/Graphite", "kind": "github", "group": "GitHub y Productos Open Source"},
    {"name": "GitHub Trending · Open Source", "url": "https://github.com/trending", "kind": "github", "group": "GitHub y Productos Open Source"},
    {"name": "Facebook · OpenCode Avanzado & IA", "url": "https://www.facebook.com/search/groups/?q=opencode%20ai", "kind": "community", "group": "Comunidades Facebook e Instagram"},
    {"name": "Instagram · GenAI & Marketing Tools", "url": "https://www.instagram.com/explore/tags/aitools/", "kind": "community", "group": "Comunidades Facebook e Instagram"},
]

DISCOVERABLE_PROVIDERS = [
    {
        "id": "cerebras",
        "name": "Cerebras Inference",
        "base_url": "https://api.cerebras.ai/v1",
        "signup": "https://cloud.cerebras.ai",
        "tier": "free",
        "quota_summary": "1M tokens/día gratis sin tarjeta",
        "quota_summary_en": "1M tokens/day free, no card",
        "free_note": "Inferencia ultrarrápida (>1500 tok/s) ideal para vibecoding y autocompletado.",
        "free_note_en": "Ultra-fast inference (over 1500 tok/s), ideal for vibecoding and autocomplete.",
        "models": [
            {"id": "qwen-3-32b", "name": "Qwen 3 32B", "context": 131072, "pricing": "free", "workflows": ["fast", "reasoning", "agentic"], "use_case": "Tool calling veloz y razonamiento técnico en <1s."},
            {"id": "llama-3.3-70b", "name": "Llama 3.3 70B", "context": 131072, "pricing": "free", "workflows": ["fast", "vibecoding"], "use_case": "Edición UI e iteración fluida con latencia mínima."},
            {"id": "llama-4-scout-17b-16e-instruct", "name": "Llama 4 Scout 17B", "context": 131072, "pricing": "free", "workflows": ["fast", "agentic"], "use_case": "MoE ligero ideal para respuestas rápidas en OpenCode."},
        ],
    },
    {
        "id": "sambanova",
        "name": "SambaNova Cloud",
        "base_url": "https://api.sambanova.ai/v1",
        "signup": "https://cloud.sambanova.ai",
        "tier": "free",
        "quota_summary": "Tier gratuito sin tarjeta",
        "quota_summary_en": "Free tier, no card",
        "free_note": "Acceso gratuito de alta velocidad a DeepSeek R1, Qwen3 y Llama 3.3.",
        "free_note_en": "Fast free access to DeepSeek R1, Qwen3, and Llama 3.3.",
        "models": [
            {"id": "DeepSeek-R1-Distill-Llama-70B", "name": "DeepSeek R1 Distill 70B", "context": 131072, "pricing": "free", "workflows": ["reasoning", "fast"], "use_case": "Planificación y debugging complejo sin esperar minutos."},
            {"id": "Meta-Llama-3.3-70B-Instruct", "name": "Llama 3.3 70B Instruct", "context": 131072, "pricing": "free", "workflows": ["vibecoding", "fast"], "use_case": "Asistente general rápido para código y explicaciones."},
            {"id": "Qwen3-32B", "name": "Qwen3 32B", "context": 131072, "pricing": "free", "workflows": ["agentic", "reasoning"], "use_case": "Uso agéntico y scripts con soporte sólido de herramientas."},
        ],
    },
    {
        # GitHub Models retired 2026-07-30 upstream; removed from suggestions.

        "id": "cohere",
        "name": "Cohere",
        "base_url": "https://api.cohere.ai/compatibility/v1",
        "signup": "https://dashboard.cohere.com/api-keys",
        "tier": "free",
        "quota_summary": "Trial key gratuita sin tarjeta",
        "quota_summary_en": "Free trial key, no card",
        "free_note": "Clave trial gratuita (límite mensual/minuto) para Command A con tool calling.",
        "free_note_en": "Free trial key (monthly/per-minute limits) for Command A with tool calling.",
        "models": [
            {"id": "command-a-03-2025", "name": "Command A", "context": 256000, "pricing": "free", "workflows": ["agentic", "long_context"], "use_case": "256K de contexto y tool calling estructurado para agentes."},
            {"id": "command-r-plus-08-2024", "name": "Command R+", "context": 128000, "pricing": "free", "workflows": ["agentic", "vibecoding"], "use_case": "Respaldo empresarial gratuito con citas y herramientas."},
        ],
    },
    {
        "id": "opencode",
        "name": "OpenCode Zen",
        "base_url": "https://opencode.ai/zen/v1",
        "signup": "https://opencode.ai/auth",
        "tier": "free",
        "quota_summary": "Modelos -free sin saldo inicial",
        "quota_summary_en": "-free models with no starting balance",
        "free_note": "Catálogo Zen con modelos gratuitos curados para OpenCode y agentes compatibles.",
        "free_note_en": "Zen catalog with curated free models for OpenCode and compatible agents.",
        "models": [
            {"id": "deepseek-v4.1-flash-free", "name": "DeepSeek V4.1 Flash Free", "context": 163840, "pricing": "free", "workflows": ["agentic", "vibecoding", "fast"], "use_case": "Modelo estrella -free para edición multiarchivo en OpenCode."},
            {"id": "mimo-v2.6-flash-free", "name": "MiMo V2.6 Flash Free", "context": 262144, "pricing": "free", "workflows": ["vibecoding", "fast", "long_context"], "use_case": "262K de contexto y respuesta veloz para vibecoding UI."},
            {"id": "subq-savant-1.4-free", "name": "SubQ Savant 1.4 Free", "context": 1048576, "pricing": "free", "workflows": ["reasoning", "long_context"], "use_case": "Arquitectura y lectura de repos completos (1M contexto)."},
        ],
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "signup": "https://openrouter.ai/settings/keys",
        "tier": "free",
        "quota_summary": "50 req/día gratis sin saldo",
        "quota_summary_en": "50 req/day free with no balance",
        "free_note": "Agregador con colección :free (1000 req/día si recargas $10 una vez).",
        "free_note_en": "Aggregator with a :free collection (1000 req/day if you top up $10 once).",
        "models": [
            {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "name": "Nemotron 3 Ultra 550B", "context": 262144, "pricing": "free", "workflows": ["agentic", "reasoning", "long_context"], "use_case": "Modelo de 550B parámetros gratis para planificación pesada."},
            {"id": "meta/muse-ember-1.1:free", "name": "Muse Ember 1.1 Free", "context": 1048576, "pricing": "free", "workflows": ["agentic", "vibecoding"], "use_case": "1M contexto con excelente flujo en OpenCode y KiloCode."},
            {"id": "google/gemma-4-31b-it:free", "name": "Gemma 4 31B IT", "context": 262144, "pricing": "free", "workflows": ["agentic", "vibecoding"], "use_case": "Modelo abierto reciente ideal para refactor y UI."},
        ],
    },
    {
        "id": "groq",
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "signup": "https://console.groq.com/keys",
        "tier": "free",
        "quota_summary": "Plan gratuito sin tarjeta",
        "quota_summary_en": "Free plan, no card",
        "free_note": "LPU ultrarrápido con límites gratuitos diarios para Qwen3, Llama 3.3 y Kimi K2.",
        "free_note_en": "Ultra-fast LPU with free daily limits for Qwen3, Llama 3.3, and Kimi K2.",
        "models": [
            {"id": "qwen/qwen3-32b", "name": "Qwen3 32B", "context": 131072, "pricing": "free", "workflows": ["agentic", "reasoning", "fast"], "use_case": "Respuestas en milisegundos para edición y tool-calling."},
            {"id": "moonshotai/kimi-k2-instruct", "name": "Kimi K2 Instruct", "context": 131072, "pricing": "free", "workflows": ["agentic", "vibecoding"], "use_case": "Muy fuerte en generación de componentes y scripts."},
            {"id": "llama-3.3-70b-versatile", "name": "Llama 3.3 70B Versatile", "context": 131072, "pricing": "free", "workflows": ["vibecoding", "fast"], "use_case": "Respaldo rápido general en plan gratuito."},
        ],
    },
    {
        "id": "gemini",
        "name": "Google AI Studio",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "signup": "https://aistudio.google.com/apikey",
        "tier": "free",
        "quota_summary": "Nivel gratuito 1M contexto",
        "quota_summary_en": "Free tier with 1M context",
        "free_note": "Gemini 2.5 Flash y Pro gratuitos por API key; admite rotación multi-clave.",
        "free_note_en": "Gemini 2.5 Flash and Pro free by API key; supports multi-key rotation.",
        "models": [
            {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash", "context": 1048576, "pricing": "free", "workflows": ["vibecoding", "long_context", "multimodal", "fast"], "use_case": "1M contexto multimodal rápido para vibecoding y capturas."},
            {"id": "gemini-2.5-pro", "name": "Gemini 2.5 Pro", "context": 1048576, "pricing": "free", "workflows": ["agentic", "reasoning", "long_context"], "use_case": "Razonamiento y arquitectura sobre repositorios completos."},
        ],
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "base_url": "https://api.mistral.ai/v1",
        "signup": "https://console.mistral.ai/api-keys",
        "tier": "verify",
        "quota_summary": "Verificar si exige saldo/tarjeta",
        "quota_summary_en": "Check whether balance/card is required",
        "free_note": "No se incluye por defecto: revisa en La Plateforme si tu cuenta exige crédito previo.",
        "free_note_en": "Not included by default: check on La Plateforme whether your account requires prepaid credit.",
        "models": [
            {"id": "codestral-latest", "name": "Codestral Latest", "context": 262144, "pricing": "verify", "workflows": ["agentic", "vibecoding", "fast", "long_context"], "use_case": "Especialista en código y autocompletado FIM/chat."},
            {"id": "devstral-small-latest", "name": "Devstral Small", "context": 131072, "pricing": "verify", "workflows": ["agentic"], "use_case": "Agente de ingeniería de software compatible con OpenCode."},
        ],
    },
]

NEWS_CATEGORIES = [
    {"id": "all", "label": "Portada", "label_en": "Front Page"},
    {"id": "free_models", "label": "Modelos Gratis y Open Source", "label_en": "Free & Open Source Models"},
    {"id": "coding_agents", "label": "Agentes y By Code", "label_en": "Coding Agents & CLI"},
    {"id": "vibecoding", "label": "Vibecoding y UI", "label_en": "Vibecoding & UI"},
    {"id": "github_builds", "label": "GitHub y Productos IA", "label_en": "GitHub & AI Builds"},
    {"id": "genai_marketing", "label": "GenAI, Marketing e Ideas", "label_en": "GenAI, Marketing & Ideas"},
    {"id": "budgets", "label": "Cuotas y Proveedores", "label_en": "Quotas & Providers"},
]

CATEGORY_COVERS = {
    "free_models": "/covers/open_models.jpg",
    "coding_agents": "/covers/coding_agents.jpg",
    "vibecoding": "/covers/coding_agents.jpg",
    "github_builds": "/covers/github_builds.jpg",
    "genai_marketing": "/covers/genai_marketing.jpg",
    "budgets": "/covers/open_models.jpg",
    "local_models": "/covers/open_models.jpg",
    "homelab": "/covers/github_builds.jpg",
}

CURATED_BUDGET_ITEMS = [
    {
        "id": "github-artcraft-rust",
        "category": "github_builds",
        "source": "GitHub · Open Source Rust",
        "media_type": "GitHub",
        "title": "ArtCraft (PhotoCraft / VectorCraft): suite creativa open source en Rust alternativa a Adobe",
        "title_en": "ArtCraft (PhotoCraft / VectorCraft): open-source Rust creative suite alternative to Adobe",
        "summary": "Reimplementación limpia en Rust puro de Photoshop (PhotoCraft), Illustrator (VectorCraft), Lightroom y Premiere sin suscripciones.",
        "summary_en": "Clean pure-Rust reimplementation of Photoshop (PhotoCraft), Illustrator (VectorCraft), Lightroom, and Premiere with no subscriptions.",
        "url": "https://github.com/storytold/photocraft",
        "image": "https://opengraph.githubassets.com/1/storytold/photocraft",
        "fallback_image": "/covers/github_builds.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
    {
        "id": "github-graphite-rust",
        "category": "github_builds",
        "source": "GitHub · Diseño Procedural",
        "media_type": "GitHub",
        "title": "Graphite Editor: motor vectorial y raster basado en nodos escrito en Rust",
        "title_en": "Graphite Editor: node-based vector and raster graphics engine written in Rust",
        "summary": "Alternativa gratuita open source en navegador y escritorio para diseño gráfico, ilustración vectorial y flujos procedurales.",
        "summary_en": "Free open-source browser and desktop alternative for graphic design, vector illustration, and procedural workflows.",
        "url": "https://github.com/GraphiteEditor/Graphite",
        "image": "https://opengraph.githubassets.com/1/GraphiteEditor/Graphite",
        "fallback_image": "/covers/github_builds.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
    {
        "id": "genai-marketing-workflow",
        "category": "genai_marketing",
        "source": "GenAI & Marketing · Playbook SELVA",
        "media_type": "GenAI",
        "title": "Flujo GenAI de bajo costo para campañas, copys y producto con Gemini y OpenRouter",
        "title_en": "Low-cost GenAI workflow for campaigns, copy, and product with Gemini and OpenRouter",
        "summary": "Combina Gemini 2.5 Flash (multimodal 1M tokens) y DeepSeek V4.1 Flash para guiones, briefs de Instagram/YouTube y páginas de producto a $0.",
        "summary_en": "Combine Gemini 2.5 Flash (1M multimodal) and DeepSeek V4.1 Flash for scripts, Instagram/YouTube briefs, and product pages at $0.",
        "url": "https://aistudio.google.com",
        "image": "/covers/genai_marketing.jpg",
        "fallback_image": "/covers/genai_marketing.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
    {
        "id": "budget-opencode-zen",
        "category": "budgets",
        "source": "Guía SELVA · Cuotas",
        "media_type": "Cuotas",
        "title": "OpenCode Zen mantiene rotación de modelos -free sin tarjeta",
        "title_en": "OpenCode Zen keeps rotating -free models with no card required",
        "summary": "Usa el botón «Sincronizar» en OpenCode Zen o busca en Descubrir para incorporar modelos -free recién publicados sin tocar tu presupuesto.",
        "summary_en": "Use the Sync button on OpenCode Zen or check Discover to pull newly published -free models without touching your budget.",
        "url": "https://opencode.ai/docs/zen/",
        "image": "/covers/open_models.jpg",
        "fallback_image": "/covers/open_models.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
    {
        "id": "budget-openrouter-free",
        "category": "budgets",
        "source": "Guía SELVA · Cuotas",
        "media_type": "Cuotas",
        "title": "OpenRouter :free — 50 req/día sin saldo y 1000/día con $10",
        "title_en": "OpenRouter :free — 50 req/day with $0 balance and 1000/day with $10",
        "summary": "Combina varias claves en el pool de Selva o usa OpenRouter junto a Groq, Gemini y Cerebras para repartir carga automáticamente.",
        "summary_en": "Combine multiple keys in Selva's pool or pair OpenRouter with Groq, Gemini, and Cerebras to distribute load automatically.",
        "url": "https://openrouter.ai/models?max_price=0",
        "image": "/covers/open_models.jpg",
        "fallback_image": "/covers/open_models.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
    {
        "id": "budget-cloudflare-neurons",
        "category": "budgets",
        "source": "Guía SELVA · Cuotas",
        "media_type": "Cuotas",
        "title": "Cloudflare Workers AI ofrece 10.000 neurons diarios gratuitos",
        "title_en": "Cloudflare Workers AI offers 10,000 free daily neurons",
        "summary": "Ideal como respaldo rápido con Llama 3.3 FP8 y Qwen 2.5 Coder 32B configurando tu Account ID en Proveedores.",
        "summary_en": "Great as a fast fallback with Llama 3.3 FP8 and Qwen 2.5 Coder 32B by configuring your Account ID under Providers.",
        "url": "https://developers.cloudflare.com/workers-ai/models/",
        "image": "/covers/coding_agents.jpg",
        "fallback_image": "/covers/coding_agents.jpg",
        "published_at": "2026-04-01",
        "sort_ts": 0,
    },
]


def _safe_https_url(url: str) -> str | None:
    value = str(url or "").strip()
    if value.startswith("https://") and not any(c in value for c in ("\r", "\n", " ")):
        return value
    return None


def _strip_html(raw: str, limit: int = 210) -> str:
    text = html.unescape(str(raw or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        return text[:limit - 1].rstrip() + "…"
    return text


def _fetch_bytes(url: str, timeout: int = 7, limit: int = 4_000_000, headers: dict | None = None) -> bytes:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = Request(url, headers=req_headers)
    with urlopen(req, timeout=timeout) as resp:
        return resp.read(limit)


def _format_unix_date(ts) -> tuple[str, float]:
    if not isinstance(ts, (int, float)) or ts <= 0:
        return "", 0.0
    # Clamp future or weirdly skewed clock timestamps gracefully while keeping sort key
    try:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d"), float(ts)
    except (OSError, OverflowError, ValueError):
        return "", 0.0


def _parse_iso_or_rfc_date(raw: str) -> tuple[str, float]:
    val = str(raw or "").strip()
    if not val:
        return "", 0.0
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d"), dt.timestamp()
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d"), dt.timestamp()
    except (TypeError, ValueError):
        return val[:10], 0.0


def _fetch_openrouter_free() -> tuple[list[dict], str | None]:
    try:
        raw = _fetch_bytes("https://openrouter.ai/api/v1/models", timeout=8, limit=8_000_000)
        data = json.loads(raw)
    except Exception:
        return [], "OpenRouter no respondió en este momento"

    items = []
    free_rows = [m for m in data.get("data", []) if isinstance(m, dict) and str(m.get("id", "")).endswith(":free")]
    free_rows.sort(key=lambda m: -(m.get("created") or 0))
    for idx, model in enumerate(free_rows):
        mid = str(model.get("id", ""))
        top = model.get("top_provider") or {}
        contexts = [x for x in [model.get("context_length"), top.get("context_length")] if isinstance(x, int) and x > 0]
        ctx = min(contexts) if contexts else None
        supports_tools = "tools" in (model.get("supported_parameters") or [])
        date_str, ts_val = _format_unix_date(model.get("created"))
        clean_name = str(model.get("name") or mid).replace(" (free)", "").strip()
        items.append({
            "provider": "openrouter",
            "provider_name": "OpenRouter",
            "base_url": "https://openrouter.ai/api/v1",
            "has_logo": bool(logos.provider_logo("openrouter")),
            "id": mid,
            "name": clean_name,
            "context": ctx,
            "supports_tools": supports_tools,
            "workflows": detect.infer_workflows(mid, ctx, supports_tools, "openrouter"),
            "pricing": "free",
            "open_source": True,
            "is_new": idx < 5,
            "released_at": date_str,
            "sort_ts": ts_val,
            "source_label": "OpenRouter :free",
            "source": "https://openrouter.ai/api/v1/models",
        })
    return items, None


def _fetch_opencode_zen_free() -> tuple[list[dict], str | None]:
    try:
        raw = _fetch_bytes("https://opencode.ai/zen/v1/models", timeout=7, limit=2_000_000)
        data = json.loads(raw)
    except Exception:
        return [], "OpenCode Zen no respondió en este momento"

    rows = [m for m in data.get("data", []) if isinstance(m, dict)]
    free_rows = [m for m in rows if detect.classify(m, provider_id="opencode") == "GRATIS"]
    free_rows.sort(key=lambda m: -(m.get("created") or 0))
    items = []
    for idx, model in enumerate(free_rows):
        mid = str(model.get("id", ""))
        ctx = detect.context_of(model)
        date_str, ts_val = _format_unix_date(model.get("created"))
        items.append({
            "provider": "opencode",
            "provider_name": "OpenCode Zen",
            "base_url": "https://opencode.ai/zen/v1",
            "has_logo": bool(logos.provider_logo("opencode")),
            "id": mid,
            "name": str(model.get("name") or mid).strip(),
            "context": ctx,
            "supports_tools": True,
            "workflows": detect.infer_workflows(mid, ctx, True, "opencode"),
            "pricing": "free",
            "open_source": True,
            "is_new": idx < 4,
            "released_at": date_str,
            "sort_ts": ts_val,
            "source_label": "OpenCode Zen",
            "source": "https://opencode.ai/zen/v1/models",
        })
    return items, None


def _fetch_huggingface_trending() -> tuple[list[dict], str | None]:
    url = "https://huggingface.co/api/models?filter=text-generation&sort=trendingScore&limit=14"
    try:
        raw = _fetch_bytes(url, timeout=7, limit=1_000_000)
        rows = json.loads(raw)
    except Exception:
        return [], "Hugging Face Hub no respondió en este momento"

    if not isinstance(rows, list):
        return [], None
    items = []
    for model in rows:
        if not isinstance(model, dict) or model.get("private") or model.get("gated"):
            continue
        repo_id = str(model.get("id") or "")
        if not repo_id or "/" not in repo_id:
            continue
        lower = repo_id.lower()
        if any(skip in lower for skip in ("gguf", "awq", "gptq", "exl2", "fp8-dynamic", "base")):
            continue
        if not any(kw in lower for kw in ("qwen", "deepseek", "llama", "gemma", "kimi", "glm", "nemotron", "mistral", "codestral", "minimax", "phi", "smol")):
            continue
        router_id = f"{repo_id}:fastest"
        date_str, ts_val = _parse_iso_or_rfc_date(model.get("createdAt") or "")
        items.append({
            "provider": "huggingface",
            "provider_name": "Hugging Face",
            "base_url": "https://router.huggingface.co/v1",
            "has_logo": bool(logos.provider_logo("huggingface")),
            "id": router_id,
            "name": repo_id.split("/", 1)[1],
            "context": 131072,
            "supports_tools": True,
            "workflows": detect.infer_workflows(repo_id, 131072, True, "huggingface"),
            "pricing": "free",
            "open_source": True,
            "is_new": True,
            "released_at": date_str,
            "sort_ts": ts_val,
            "likes": model.get("likes") or 0,
            "source_label": "HF Trending Open Source",
            "source": f"https://huggingface.co/{repo_id}",
        })
    return items[:8], None


def discover_all(catalog: dict | None = None, key_lookup=None, force: bool = False) -> dict:
    """Scan public free catalogs & emerging providers for the Discovery Agent."""
    now = time.monotonic()
    with _RADAR_LOCK:
        if not force and _RADAR_CACHE["data"] and (now - _RADAR_CACHE["ts"]) < RADAR_TTL_SECONDS:
            cached = dict(_RADAR_CACHE["data"])
            cached["cached"] = True
            return cached

    existing_providers = (catalog or {}).get("providers") or {}
    existing_models = set()
    for pid, prov in existing_providers.items():
        for mid in (prov.get("models") or {}):
            existing_models.add(f"{pid}/{mid}")

    provider_candidates = []
    for spec in DISCOVERABLE_PROVIDERS:
        pid = spec["id"]
        provider_candidates.append({
            "id": pid,
            "name": spec["name"],
            "base_url": spec["base_url"],
            "signup": spec["signup"],
            "tier": spec["tier"],
            "quota_summary": spec["quota_summary"],
            "quota_summary_en": spec.get("quota_summary_en") or spec["quota_summary"],
            "free_note": spec["free_note"],
            "free_note_en": spec.get("free_note_en") or spec["free_note"],
            "has_logo": bool(logos.provider_logo(pid)),
            "already_added": pid in existing_providers,
            "models": spec["models"],
        })
    tracker_index = trackers.cached_meta_index()
    for provider in provider_candidates:
        meta = trackers.meta_for(tracker_index, provider["id"], provider["name"], provider["base_url"])
        if meta and (meta.get("models") or meta.get("models_total")
                     or meta.get("modalities") or meta.get("max_context")):
            provider["tracker"] = meta
    # Show not-yet-added free providers first, then verify/existing
    provider_candidates.sort(key=lambda p: (
        1 if p["already_added"] else 0,
        0 if p["tier"] == "free" else 1,
        p["name"].lower(),
    ))

    with ThreadPoolExecutor(max_workers=4) as pool:
        fut_or = pool.submit(_fetch_openrouter_free)
        fut_oc = pool.submit(_fetch_opencode_zen_free)
        fut_hf = pool.submit(_fetch_huggingface_trending)

        or_items, or_err = fut_or.result()
        oc_items, oc_err = fut_oc.result()
        hf_items, hf_err = fut_hf.result()

    candidates = []
    seen_aliases = set()
    for item in oc_items + or_items + hf_items:
        alias = f"{item['provider']}/{item['id']}"
        if alias in seen_aliases:
            continue
        seen_aliases.add(alias)
        item["already_added"] = alias in existing_models
        candidates.append(item)

    # Also check any keyed free provider in catalog if user already saved a key
    if key_lookup:
        for pid in ("groq", "fortytwo", "nvidia"):
            key = key_lookup(pid)
            prov = existing_providers.get(pid)
            if not key or not prov:
                continue
            try:
                res = detect.discover(prov["base_url"], token=key, existing=[], provider_id=pid)
                for item in (res.get("free") or [])[:5]:
                    alias = f"{pid}/{item['id']}"
                    if alias in seen_aliases:
                        continue
                    seen_aliases.add(alias)
                    candidates.append({
                        "provider": pid,
                        "provider_name": prov["name"],
                        "base_url": prov["base_url"],
                        "has_logo": bool(logos.provider_logo(pid)),
                        "id": item["id"],
                        "name": item["name"],
                        "context": item.get("context"),
                        "supports_tools": "agentic" in (item.get("workflows") or []),
                        "workflows": item.get("workflows") or ["vibecoding"],
                        "pricing": "free",
                        "open_source": True,
                        "is_new": False,
                        "released_at": "",
                        "sort_ts": 0.0,
                        "source_label": f"Tu clave · {prov['name']}",
                        "source": prov["base_url"],
                        "already_added": alias in existing_models,
                    })
            except Exception:
                pass

    candidates.sort(key=lambda c: (
        1 if c.get("already_added") else 0,
        0 if c.get("is_new") else 1,
        -(c.get("sort_ts") or 0),
        0 if c.get("supports_tools") else 1,
        -(c.get("context") or 0),
        c["id"],
    ))

    # Merge live discovered models into each provider card so clicking inspects full model offering
    live_by_provider = {}
    for c in candidates:
        live_by_provider.setdefault(c["provider"], []).append({
            "id": c["id"],
            "name": c["name"],
            "context": c.get("context"),
            "pricing": c.get("pricing", "free"),
            "workflows": c.get("workflows") or ["vibecoding"],
            "supports_tools": bool(c.get("supports_tools")),
            "already_added": bool(c.get("already_added")),
            "use_case": c.get("source_label") or "",
        })
    for prov in provider_candidates:
        merged = []
        seen_ids = set()
        for m in prov.get("models") or []:
            seen_ids.add(m["id"])
            merged.append({
                **m,
                "already_added": f"{prov['id']}/{m['id']}" in existing_models,
            })
        for lm in live_by_provider.get(prov["id"], []):
            if lm["id"] not in seen_ids:
                seen_ids.add(lm["id"])
                merged.append(lm)
        prov["offered_models"] = merged

    errors = [e for e in (or_err, oc_err, hf_err) if e]
    result = {
        "providers": provider_candidates,
        "candidates": candidates[:40],
        "sources": DISCOVERY_SOURCES,
        "source_status": [
            {"name": "OpenRouter :free", "ok": not or_err, "error": or_err, "count": len(or_items)},
            {"name": "OpenCode Zen", "ok": not oc_err, "error": oc_err, "count": len(oc_items)},
            {"name": "Hugging Face", "ok": not hf_err, "error": hf_err, "count": len(hf_items)},
        ],
        "errors": errors,
        "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with _RADAR_LOCK:
        _RADAR_CACHE["ts"] = time.monotonic()
        _RADAR_CACHE["data"] = result
    return result


def _fetch_ollama_library() -> tuple[list[dict], str | None]:
    """Parse https://ollama.com/library (HTML server-rendered): nombre y descripcion.
    Fuente de novedades de modelos locales open source (TS-D016, P-016)."""
    try:
        raw = _fetch_bytes("https://ollama.com/library", timeout=10, limit=2_000_000)
    except Exception:
        return [], "Ollama Library no respondió en este momento"
    text = raw.decode("utf-8", "ignore")
    out = []
    seen = set()
    for m in re.finditer(r'href="/library/([a-z0-9][a-z0-9.-]*)"([^>]*)>([^<]{1,80})<', text):
        name = m.group(1)
        if name in seen:
            continue
        seen.add(name)
        tail = text[m.end():m.end() + 500]
        desc_m = re.search(r"<p[^>]*>([^<]{20,220})</p>", tail)
        desc = _strip_html(html.unescape(desc_m.group(1)), 160) if desc_m else ""
        out.append({"name": name, "description": desc})
        if len(out) >= 8:
            break
    return out, None


def _is_usable_feed_image(url: str | None) -> str | None:
    cand = _safe_https_url(url or "")
    if not cand:
        return None
    low = cand.lower()
    if any(skip in low for skip in (
        "pixel", "1x1", "spacer", "avatar", "avatars.githubusercontent.com",
        "gravatar.com", "identicon", "emoji", "s=40", "s=60",
    )):
        return None
    return cand


def _extract_img_from_html(raw_html: str) -> str | None:
    if not raw_html:
        return None
    text = html.unescape(str(raw_html))
    match = re.search(r'<img[^>]+src=["\'](https://[^"\'>\s]+)["\']', text, re.IGNORECASE)
    if match:
        return _is_usable_feed_image(match.group(1))
    return None


def _cover_for(category: str) -> str:
    return CATEGORY_COVERS.get(category, "/covers/open_models.jpg")


def parse_feed_xml(xml_bytes: bytes, source_name: str, default_category: str, limit: int = 5, media_type: str = "Artículo") -> list[dict]:
    """Parse Atom, YouTube, Reddit, or RSS 2.0 XML safely into magazine story cards."""
    root = ET.fromstring(xml_bytes)
    items = []

    def tag_name(elem):
        return elem.tag.split("}", 1)[-1].lower()

    def walk_image(elem) -> str | None:
        yt_vid = None
        media_img = None
        html_img = None
        for node in elem.iter():
            t = tag_name(node)
            if t == "videoid" and node.text and re.fullmatch(r"[A-Za-z0-9_-]{8,16}", node.text.strip()):
                yt_vid = f"https://i.ytimg.com/vi/{node.text.strip()}/hqdefault.jpg"
            elif t == "thumbnail":
                cand = _is_usable_feed_image(node.attrib.get("url", ""))
                if cand:
                    media_img = cand
            elif t == "content" and node.attrib.get("url") and str(node.attrib.get("medium", "image")).startswith("image"):
                cand = _is_usable_feed_image(node.attrib.get("url", ""))
                if cand:
                    media_img = cand
            elif t == "enclosure":
                etype = str(node.attrib.get("type", "")).lower()
                cand = _is_usable_feed_image(node.attrib.get("url", ""))
                if cand and (etype.startswith("image/") or cand.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                    media_img = cand
            elif t in ("description", "summary", "content") and not html_img:
                raw_inner = "".join(node.itertext())
                html_img = _extract_img_from_html(raw_inner)
        return yt_vid or media_img or html_img

    if tag_name(root) == "feed":
        entries = [el for el in root if tag_name(el) == "entry"]
        for entry in entries[:limit]:
            title = ""
            url = None
            summary = ""
            date_raw = ""
            for child in entry:
                t = tag_name(child)
                if t == "title" and child.text:
                    title = _strip_html(child.text, 120)
                elif t == "link":
                    rel = child.attrib.get("rel", "alternate")
                    href = child.attrib.get("href", "")
                    if rel in ("alternate", "") and _safe_https_url(href):
                        url = href
                elif t in ("summary", "content", "group") and not summary:
                    raw_txt = "".join(child.itertext())
                    summary = _strip_html(raw_txt, 200)
                elif t in ("updated", "published") and not date_raw and child.text:
                    date_raw = child.text
            if title and url:
                date_str, sort_ts = _parse_iso_or_rfc_date(date_raw)
                cat = _categorize_news(title + " " + summary, default_category)
                fallback = _cover_for(cat)
                img = walk_image(entry) or fallback
                items.append({
                    "id": f"{source_name}-{abs(hash(url))}",
                    "category": cat,
                    "source": source_name,
                    "media_type": media_type,
                    "title": title,
                    "summary": summary or f"Actualización publicada en {source_name}.",
                    "url": url,
                    "image": img,
                    "fallback_image": fallback,
                    "published_at": date_str,
                    "sort_ts": sort_ts,
                })
    else:
        channel = next((el for el in root if tag_name(el) == "channel"), root)
        entries = [el for el in channel if tag_name(el) == "item"]
        for entry in entries[:limit]:
            title = ""
            url = None
            summary = ""
            date_raw = ""
            for child in entry:
                t = tag_name(child)
                if t == "title" and child.text:
                    title = _strip_html(child.text, 120)
                elif t == "link" and child.text and _safe_https_url(child.text):
                    url = child.text.strip()
                elif t == "description" and not summary:
                    summary = _strip_html("".join(child.itertext()), 200)
                elif t == "pubdate" and not date_raw and child.text:
                    date_raw = child.text
            if title and url:
                date_str, sort_ts = _parse_iso_or_rfc_date(date_raw)
                cat = _categorize_news(title + " " + summary, default_category)
                fallback = _cover_for(cat)
                img = walk_image(entry) or fallback
                items.append({
                    "id": f"{source_name}-{abs(hash(url))}",
                    "category": cat,
                    "source": source_name,
                    "media_type": media_type,
                    "title": title,
                    "summary": summary or f"Artículo publicado en {source_name}.",
                    "url": url,
                    "image": img,
                    "fallback_image": fallback,
                    "published_at": date_str,
                    "sort_ts": sort_ts,
                })
    return items


def _categorize_news(text: str, default_category: str) -> str:
    lower = text.lower()
    if re.search(r"\b(marketing|seo|ads|startup|product launch|genai|negocio|ventas|contenido|social media)\b", lower):
        return "genai_marketing"
    if re.search(r"\b(rust|photocraft|vectorcraft|artcraft|graphite|recreated|built with|open source app)\b", lower) or "github.com" in lower:
        return "github_builds"
    if re.search(r"\b(opencode|claude code|codex|kilocode|zcode|agent|cli|mcp|tool calling|by code)\b", lower):
        return "coding_agents"
    if re.search(r"\b(vibe|vibecoding|frontend|ui|tailwind|react|figma|css|design|artifact)\b", lower):
        return "vibecoding"
    if re.search(r"\b(free|quota|rate limit|pricing|gratis|token/s|cerebras|groq)\b", lower):
        return "budgets"
    if re.search(r"\b(open-source|open source|weights|qwen|deepseek|llama|gemma|smollm|model|llm)\b", lower):
        return "free_models"
    return default_category


def _fetch_xml_feed(url: str, source_name: str, default_category: str, limit: int = 4, media_type: str = "Artículo") -> list[dict]:
    try:
        raw = _fetch_bytes(url, timeout=6, limit=1_500_000)
        return parse_feed_xml(raw, source_name, default_category, limit=limit, media_type=media_type)
    except Exception:
        return []


def _walk_video_renderers(node, found, limit):
    if len(found) >= limit * 3:
        return
    if isinstance(node, dict):
        renderer = node.get("videoRenderer")
        if isinstance(renderer, dict) and len(found) < limit * 3:
            found.append(renderer)
        lockup = node.get("lockupViewModel")
        if isinstance(lockup, dict) and len(found) < limit * 3:
            found.append({"_lockup": lockup})
        for value in node.values():
            _walk_video_renderers(value, found, limit)
    elif isinstance(node, list):
        for value in node:
            _walk_video_renderers(value, found, limit)


def _youtube_page_items(channel_id: str, source_name: str, default_category: str, limit: int = 2) -> list[dict]:
    """Fallback when YouTube blocks the RSS feed: read the public /videos page."""
    browser_ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
    url = "https://www.youtube.com/channel/" + channel_id + "/videos"
    try:
        raw = _fetch_bytes(url, timeout=7, limit=2_000_000, headers={
            "User-Agent": browser_ua, "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"})
        text = raw.decode("utf-8", "ignore")
        match = re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", text, re.S)
        if not match:
            return []
        data = json.loads(match.group(1))
    except Exception:
        return []
    renderers = []
    _walk_video_renderers(data, renderers, limit)
    out, seen = [], set()
    now = time.time()
    for renderer in renderers:
        summary = ""
        if "_lockup" in renderer:
            lockup = renderer["_lockup"]
            if lockup.get("contentType") != "LOCKUP_CONTENT_TYPE_VIDEO":
                continue
            vid = str(lockup.get("contentId") or "")
            meta = (lockup.get("metadata") or {}).get("lockupMetadataViewModel") or {}
            title = str((meta.get("title") or {}).get("content") or "")
            parts = []
            rows = (((meta.get("metadata") or {}).get("contentMetadataViewModel") or {})
                    .get("metadataRows") or [])
            for row in rows:
                for part in (row.get("metadataParts") or []):
                    text = ((part.get("text") or {}).get("content") or "").strip()
                    if text:
                        parts.append(text)
            summary = " · ".join(parts[:2])
        else:
            vid = str(renderer.get("videoId") or "")
            title_obj = renderer.get("title") or {}
            title = ""
            if isinstance(title_obj.get("runs"), list) and title_obj["runs"]:
                title = "".join(str(r.get("text") or "") for r in title_obj["runs"])
            elif title_obj.get("simpleText"):
                title = str(title_obj["simpleText"])
            snippet = renderer.get("descriptionSnippet") or renderer.get("detailedMetadataSnippets") or {}
            if isinstance(snippet, dict):
                runs = snippet.get("runs") or []
                if runs:
                    summary = "".join(str(r.get("text") or "") for r in runs)
            elif isinstance(snippet, list) and snippet:
                first = snippet[0] if isinstance(snippet[0], dict) else {}
                runs = (first.get("snippetText") or {}).get("runs") or []
                summary = "".join(str(r.get("text") or "") for r in runs)
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,16}", vid) or vid in seen:
            continue
        seen.add(vid)
        title = _strip_html(title, 120)
        if not title:
            continue
        summary = _strip_html(summary, 200)
        link = _safe_https_url("https://www.youtube.com/watch?v=" + vid)
        if not link:
            continue
        cat = _categorize_news(title + " " + summary, default_category)
        fallback = _cover_for(cat)
        out.append({
            "id": f"{source_name}-{vid}",
            "category": cat,
            "source": source_name,
            "media_type": "YouTube",
            "title": title,
            "summary": summary or f"Video nuevo de {source_name}.",
            "url": link,
            "image": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "fallback_image": fallback,
            "published_at": "",
            "sort_ts": now - len(out) * 1800,
        })
        if len(out) >= limit:
            break
    return out


def _fetch_youtube_channel(channel: dict) -> list[dict]:
    source_name = "YouTube · " + str(channel.get("name") or channel.get("channel_id"))
    category = channel.get("category") or "genai_marketing"
    feed = "https://www.youtube.com/feeds/videos.xml?channel_id=" + channel["channel_id"]
    items = _fetch_xml_feed(feed, source_name, category, 2, "YouTube")
    if items:
        return items
    return _youtube_page_items(channel["channel_id"], source_name, category, 2)


def _fetch_github_ai_builds() -> list[dict]:
    """Fetch top recent open-source AI/creative builds from GitHub public search API."""
    url = "https://api.github.com/search/repositories?q=topic:ai+OR+topic:llm+stars:>2000&sort=updated&order=desc&per_page=4"
    try:
        raw = _fetch_bytes(url, timeout=6, limit=800_000, headers={"Accept": "application/vnd.github+json"})
        data = json.loads(raw)
    except Exception:
        return []
    out = []
    for repo in (data.get("items") or [])[:4]:
        if not isinstance(repo, dict):
            continue
        full_name = str(repo.get("full_name") or "")
        html_url = _safe_https_url(repo.get("html_url") or "")
        if not full_name or not html_url:
            continue
        desc = _strip_html(repo.get("description") or "Proyecto open source destacado en GitHub.", 190)
        stars = repo.get("stargazers_count") or 0
        lang = repo.get("language") or "Open Source"
        date_str, ts_val = _parse_iso_or_rfc_date(repo.get("pushed_at") or repo.get("updated_at") or "")
        out.append({
            "id": f"gh-{repo.get('id', full_name)}",
            "category": "github_builds",
            "source": f"GitHub · ★ {stars:,} ({lang})".replace(",", "."),
            "media_type": "GitHub",
            "title": full_name,
            "summary": desc,
            "url": html_url,
            "image": f"https://opengraph.githubassets.com/1/{full_name}",
            "fallback_image": "/covers/github_builds.jpg",
            "published_at": date_str,
            "sort_ts": ts_val,
        })
    return out


def _looks_spanish(text: str) -> bool:
    """Return True if text appears to already be written in Spanish."""
    if not text:
        return False
    if re.search(r"[áéíóúñü¿¡]", text, re.IGNORECASE):
        return True
    lower = f" {text.lower()} "
    hits = len(re.findall(r"\b(el|la|los|las|de|del|para|con|una|uno|como|que|por|en|gratuito|gratis|modelo|modelos|nuevo|nueva|sin|sobre|todo|lanzamiento)\b", lower))
    return hits >= 2


def _translate_text(text: str, target_lang: str = "es", source_lang: str = "auto") -> str:
    """Translate short headline/summary text via public gtx endpoint with in-memory cache."""
    clean = str(text or "").strip()
    if len(clean) < 3:
        return clean
    cache_key = (clean, target_lang)
    with _TRANSLATE_LOCK:
        cached = _TRANSLATION_CACHE.get(cache_key)
    if cached:
        return cached
    try:
        url = (
            "https://translate.googleapis.com/translate_a/single"
            f"?client=gtx&sl={quote(source_lang)}&tl={quote(target_lang)}&dt=t&q={quote(clean)}"
        )
        raw = _fetch_bytes(url, timeout=3, limit=200_000, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(raw)
        translated = "".join(part[0] for part in (data[0] or []) if isinstance(part, list) and part and part[0]).strip()
        if translated:
            with _TRANSLATE_LOCK:
                if len(_TRANSLATION_CACHE) > 800:
                    _TRANSLATION_CACHE.clear()
                _TRANSLATION_CACHE[cache_key] = translated
            return translated
    except Exception:
        pass
    return clean


def _localize_news_items(items: list[dict]) -> None:
    """Ensure every news item has Spanish (`title`, `title_es`, `summary`, `summary_es`) and English (`title_en`, `summary_en`)."""
    jobs: list[tuple[dict, str, str, str, str]] = []
    for item in items:
        source = str(item.get("source") or "")
        is_es_source = source in ("YouTube · DotCSV", "YouTube · Midudev")
        is_repo_slug = item.get("media_type") == "GitHub" and "/" in str(item.get("title") or "") and " " not in str(item.get("title") or "")

        orig_title = str(item.get("title") or "")
        orig_summary = str(item.get("summary") or "")

        if is_repo_slug:
            item.setdefault("title_es", orig_title)
            item.setdefault("title_en", orig_title)
        elif item.get("title_es") and item.get("title_en"):
            pass
        elif is_es_source or _looks_spanish(orig_title):
            item["title_es"] = orig_title
            if not item.get("title_en"):
                jobs.append((item, "title_en", orig_title, "es", "en"))
        else:
            item["title_en"] = orig_title
            if not item.get("title_es"):
                jobs.append((item, "title_es", orig_title, "en", "es"))

        if item.get("summary_es") and item.get("summary_en"):
            pass
        elif is_es_source or _looks_spanish(orig_summary):
            item["summary_es"] = orig_summary
            if not item.get("summary_en"):
                jobs.append((item, "summary_en", orig_summary, "es", "en"))
        else:
            item["summary_en"] = orig_summary
            if not item.get("summary_es"):
                jobs.append((item, "summary_es", orig_summary, "en", "es"))

    if jobs:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = [
                (item, field, pool.submit(_translate_text, text, tgt, src))
                for item, field, text, src, tgt in jobs
            ]
            for item, field, fut in futures:
                try:
                    item[field] = fut.result()
                except Exception:
                    pass

    for item in items:
        item["title_es"] = item.get("title_es") or item.get("title") or ""
        item["title_en"] = item.get("title_en") or item.get("title") or ""
        item["summary_es"] = item.get("summary_es") or item.get("summary") or ""
        item["summary_en"] = item.get("summary_en") or item.get("summary") or ""
        item["title"] = item["title_es"]
        item["summary"] = item["summary_es"]


def invalidate_news() -> None:
    with _CACHE_LOCK:
        _NEWS_CACHE["ts"] = 0.0
        _NEWS_CACHE["data"] = None


def fetch_news(catalog: dict | None = None, force: bool = False) -> dict:
    """Return magazine-ready AI releases, YouTube videos, Reddit/Gizmodo news, and GitHub builds."""
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force and _NEWS_CACHE["data"] and (now - _NEWS_CACHE["ts"]) < NEWS_TTL_SECONDS:
            cached = dict(_NEWS_CACHE["data"])
            cached["cached"] = True
            return cached

    with ThreadPoolExecutor(max_workers=10) as pool:
        f_or = pool.submit(_fetch_openrouter_free)
        f_oc = pool.submit(_fetch_opencode_zen_free)
        f_hf = pool.submit(_fetch_xml_feed, "https://huggingface.co/blog/feed.xml", "Hugging Face Blog", "free_models", 4, "Blog")
        f_opencode_rel = pool.submit(_fetch_xml_feed, "https://github.com/anomalyco/opencode/releases.atom", "OpenCode Releases", "coding_agents", 3, "GitHub")
        f_claude_rel = pool.submit(_fetch_xml_feed, "https://github.com/anthropics/claude-code/releases.atom", "Claude Code Releases", "coding_agents", 2, "GitHub")
        f_codex_rel = pool.submit(_fetch_xml_feed, "https://github.com/openai/codex/releases.atom", "Codex CLI Releases", "coding_agents", 2, "GitHub")
        f_simon = pool.submit(_fetch_xml_feed, "https://simonwillison.net/atom/everything/", "Simon Willison · AI", "vibecoding", 4, "Blog")
        f_gizmodo = pool.submit(_fetch_xml_feed, "https://gizmodo.com/tech/artificial-intelligence/feed", "Gizmodo · IA", "genai_marketing", 3, "Revista")
        f_reddit_llama = pool.submit(_fetch_xml_feed, "https://www.reddit.com/r/LocalLLaMA/top/.rss?t=week", "Reddit · r/LocalLLaMA", "free_models", 3, "Foro")
        yt_channels = youtube_channels.all_channels()[:14]
        yt_futures = [pool.submit(_fetch_youtube_channel, ch) for ch in yt_channels]
        f_gh = pool.submit(_fetch_github_ai_builds)
        f_ol = pool.submit(_fetch_ollama_library)
        f_selva_rel = pool.submit(_fetch_xml_feed, "https://github.com/nelsonSVG/selva-api/releases.atom", "Selva API · Releases", "coding_agents", 2, "GitHub")
        f_selfhost = pool.submit(_fetch_xml_feed, "https://selfh.st/feed/",
                                 "selfh.st · Homelab", "homelab", 3, "Blog")
        f_reddit_sh = pool.submit(_fetch_xml_feed, "https://www.reddit.com/r/selfhosted/top/.rss?t=week",
                                  "Reddit · r/selfhosted", "homelab", 3, "Foro")
        f_latent = pool.submit(_fetch_xml_feed, "https://www.latent.space/feed",
                               "Latent Space · Ingeniería IA", "homelab", 3, "Blog")
        f_trend = pool.submit(_fetch_xml_feed, "https://mshibanami.github.io/GitHubTrendingRSS/daily/all.xml",
                              "GitHub Trending", "homelab", 4, "GitHub")

        or_models, or_err = f_or.result()
        oc_models, oc_err = f_oc.result()
        hf_posts = f_hf.result()
        agent_releases = f_opencode_rel.result() + f_claude_rel.result() + f_codex_rel.result() + f_selva_rel.result()
        simon_posts = [
            p for p in f_simon.result()
            if any(k in (p["title"] + " " + p["summary"]).lower() for k in ("llm", "ai", "model", "qwen", "claude", "gemini", "codex", "deepseek", "gemma", "agent", "code", "mcp", "vibe"))
        ][:3]
        gizmodo_posts = f_gizmodo.result()
        reddit_posts = f_reddit_llama.result()
        yt_posts = []
        for future in yt_futures:
            yt_posts.extend(future.result())
        gh_builds = f_gh.result()
        ol_models, ol_err = f_ol.result()
        sh_posts = (f_selfhost.result() + f_reddit_sh.result()
                    + f_latent.result() + f_trend.result())

    items = []
    # 1. Actionable newly released free models from OpenCode Zen & OpenRouter
    for m in oc_models[:3]:
        wf_txt = ", ".join(m.get("workflows", [])[:2])
        items.append({
            "id": f"drop-oc-{m['id']}",
            "category": "free_models",
            "source": "OpenCode Zen · Nuevo Free",
            "media_type": "Modelo Gratis",
            "title": f"{m['name']} disponible gratis en OpenCode Zen",
            "title_es": f"{m['name']} disponible gratis en OpenCode Zen",
            "title_en": f"{m['name']} available free on OpenCode Zen",
            "summary": f"Modelo gratuito ({m['id']}) listo para {wf_txt or 'coding'}. Añádelo directo a tus rutas selva/auto-*.",
            "summary_es": f"Modelo gratuito ({m['id']}) listo para {wf_txt or 'coding'}. Añádelo directo a tus rutas selva/auto-*.",
            "summary_en": f"Free model ({m['id']}) ready for {wf_txt or 'coding'}. Add it directly to your selva/auto-* routes.",
            "url": "https://opencode.ai/docs/zen/",
            "image": "/covers/open_models.jpg",
            "fallback_image": "/covers/open_models.jpg",
            "published_at": m.get("released_at") or "",
            "sort_ts": m.get("sort_ts") or 0,
            "action_model": {
                "provider": m["provider"],
                "provider_name": m["provider_name"],
                "base_url": m["base_url"],
                "id": m["id"],
                "name": m["name"],
                "context": m.get("context"),
                "pricing": "free",
                "workflows": m.get("workflows") or ["vibecoding"],
            },
        })
    for m in or_models[:3]:
        items.append({
            "id": f"drop-or-{m['id']}",
            "category": "free_models",
            "source": "OpenRouter · Nuevo :free",
            "media_type": "Modelo Gratis",
            "title": f"{m['name']} publicado en el tier :free de OpenRouter",
            "title_es": f"{m['name']} publicado en el tier :free de OpenRouter",
            "title_en": f"{m['name']} published on OpenRouter :free tier",
            "summary": f"Endpoint gratuito ({m['id']})" + (f" con {m['context'] // 1000}K de contexto." if m.get("context") else ".") + (" Soporta tool calling." if m.get("supports_tools") else ""),
            "summary_es": f"Endpoint gratuito ({m['id']})" + (f" con {m['context'] // 1000}K de contexto." if m.get("context") else ".") + (" Soporta tool calling." if m.get("supports_tools") else ""),
            "summary_en": f"Free endpoint ({m['id']})" + (f" with {m['context'] // 1000}K context." if m.get("context") else ".") + (" Supports tool calling." if m.get("supports_tools") else ""),
            "url": "https://openrouter.ai/models?max_price=0",
            "image": "/covers/open_models.jpg",
            "fallback_image": "/covers/open_models.jpg",
            "published_at": m.get("released_at") or "",
            "sort_ts": m.get("sort_ts") or 0,
            "action_model": {
                "provider": m["provider"],
                "provider_name": m["provider_name"],
                "base_url": m["base_url"],
                "id": m["id"],
                "name": m["name"],
                "context": m.get("context"),
                "pricing": "free",
                "workflows": m.get("workflows") or ["vibecoding"],
            },
        })

    # 1b. Novedades de modelos locales open source (Ollama Library) con fit real
    # contra la maquina que corre el gateway (TS-D016: solo lo que cabe).
    if ol_models:
        try:
            hw = hardware.detect_hardware()
            usable = hardware._usable_budget_gb(
                hw.get("ram_gb") or 8.0, hw.get("unified_memory", True), hw.get("vram_gb"))
        except Exception:
            usable = 8.0
        for m in ol_models[:4]:
            name = m["name"]
            local = next((e for e in hardware.LOCAL_OPEN_MODELS
                          if e["id"].split(":")[0] == name), None)
            if local:
                detalle = f"{local['params']} · {local['quant']} · ~{local['ram_gb']} GB"
                veredicto = ("corre en tu máquina" if local["ram_gb"] <= usable
                             else "no cabe en GPU, iría por CPU/RAM")
            else:
                detalle = (m.get("description") or "").strip()
                veredicto = "fit sin analizar: consulta /api/hardware/recommend"
            items.append({
                "id": f"local-ollama-{name}",
                "category": "local_models",
                "source": "Ollama Library",
                "media_type": "Modelo Local",
                "title": f"{name} en Ollama Library",
                "title_es": f"{name} en Ollama Library",
                "title_en": f"{name} on Ollama Library",
                "summary": f"{detalle}. {veredicto} (budget usable ~{usable} GB).",
                "summary_es": f"{detalle}. {veredicto} (budget usable ~{usable} GB).",
                "summary_en": f"{detalle}. {veredicto} (usable budget ~{usable} GB).",
                "url": f"https://ollama.com/library/{name}",
                "published_at": "",
                "sort_ts": 0,
            })

    for post in agent_releases:
        post["category"] = "coding_agents"
        post["image"] = post.get("image") or "/covers/coding_agents.jpg"
        post["fallback_image"] = "/covers/coding_agents.jpg"

    items.extend(yt_posts)
    items.extend(gizmodo_posts)
    items.extend(reddit_posts)
    items.extend(gh_builds)
    items.extend(agent_releases)
    items.extend(hf_posts)
    items.extend(simon_posts)
    items.extend(sh_posts)
    items.extend(CURATED_BUDGET_ITEMS)

    # Mark existing models if catalog passed
    existing_models = set()
    for pid, prov in ((catalog or {}).get("providers") or {}).items():
        for mid in (prov.get("models") or {}):
            existing_models.add(f"{pid}/{mid}")
    for it in items:
        am = it.get("action_model")
        if am:
            it["already_added"] = f"{am['provider']}/{am['id']}" in existing_models
        if not it.get("image"):
            it["image"] = _cover_for(it.get("category", "free_models"))
        if not it.get("fallback_image"):
            it["fallback_image"] = _cover_for(it.get("category", "free_models"))

    # Deduplicate by URL/title and sort newest first
    deduped = []
    seen_urls = set()
    items.sort(key=lambda x: -(x.get("sort_ts") or 0))
    for it in items:
        key = it.get("url") or it.get("id")
        if key in seen_urls:
            continue
        seen_urls.add(key)
        deduped.append(it)

    top_items = [dict(it) for it in deduped[:28]]
    _localize_news_items(top_items)

    feed_errors = [e for e in (or_err, oc_err) if e]
    payload = {
        "categories": NEWS_CATEGORIES,
        "items": top_items,
        "errors": feed_errors,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cached": False,
    }
    with _CACHE_LOCK:
        _NEWS_CACHE["ts"] = now
        _NEWS_CACHE["data"] = payload
    return payload
