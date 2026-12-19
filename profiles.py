"""Curated, human-readable profiles for free models in Selva API.

Deterministic and offline: no inference, no network. Keyed by canonical
model slug (routing.canonical_model_slug) so the same model reads the
same across providers. The panel falls back to a generated capsule from
live capabilities when a slug has no curated entry here.
"""

# canonical slug -> (para_que_sirve, fortalezas, limites, recomendado_para)
PROFILES: dict[str, dict] = {
    "muse-ember-1.1": {
        "para_que": "Programación agéntica y vibecoding rápido con contexto de 1M. Razonamiento interno antes de responder.",
        "fortalezas": "Muy rápido en edición de código y UI; tool calling sólido; 1M de contexto para repos completos.",
        "limites": "Gratis solo en variantes :free / niveles gratuitos concretos; pide max_tokens de 1024 o más por su razonamiento interno.",
        "recomendado": "agentic, vibecoding, long_context",
    },
    "deepseek-v4.1-flash-1017": {
        "para_que": "Coding agéntico multiarchivo con 1M de contexto. Existe en varios proveedores directos, ideal para failover mismo-modelo.",
        "fortalezas": "Excelente tool calling; si un proveedor da 429, el mismo modelo sigue en otro sin perder calidad.",
        "limites": "La variante 1017 pasó a pago en algunos proveedores; verifica siempre que la ruta concreta siga siendo gratis.",
        "recomendado": "agentic, vibecoding, reasoning",
    },
    "deepseek-v4.1-flash-1214": {
        "para_que": "Sucesor del 1017 en la familia DeepSeek V4.1 Flash. En OpenRouter hoy NO es :free (trae precio), así que Selva lo muestra como pago/verify y no lo enruta gratis.",
        "fortalezas": "Mismo perfil agéntico rápido que el 1017, con ventana amplia.",
        "limites": "No asumir gratis por el nombre: solo cuenta si el proveedor lo lista con precio cero o sufijo -free/:free.",
        "recomendado": "agentic (solo si el proveedor lo da gratis)",
    },
    "deepseek-v4.1-flash": {
        "para_que": "DeepSeek Flash ligero y rápido para edición puntual y tareas agénticas cortas.",
        "fortalezas": "Latencia baja; buen respaldo barato en rutas fast/agentic.",
        "limites": "Contexto menor que la familia 1M; no es el mejor para repos gigantes.",
        "recomendado": "fast, vibecoding",
    },
    "nemotron-3-ultra-550b-a55b": {
        "para_que": "Razonamiento pesado: arquitectura, debugging difícil y planificación. Es además el modelo IA interno de Selva para clasificar novedades (vía NVIDIA, nivel gratuito).",
        "fortalezas": "Muy fuerte razonando; 1M de contexto; gratis en NVIDIA NIM y en OpenRouter :free.",
        "limites": "Más lento que los Flash; úsalo para pensar, no para autocompletar.",
        "recomendado": "reasoning, agentic",
    },
    "nemotron-3.5-lightning-30b-a3b": {
        "para_que": "Velocidad con contexto de 1M: autocompletado, diffs pequeños y lecturas largas rápidas.",
        "fortalezas": "Latencia muy baja en Groq/NVIDIA; ideal para tareas cortas repetidas.",
        "limites": "Modelo ligero: menos preciso que Ultra en problemas difíciles.",
        "recomendado": "fast, vibecoding",
    },
    "nemotron-3.5-super-vl-120b-a12b": {
        "para_que": "Multimodal (visión + texto) con razonamiento: prototipos desde capturas y código con imágenes.",
        "fortalezas": "Entiende imágenes además de código; buen equilibrio calidad/velocidad.",
        "limites": "Más pesado que Lightning; reserva visión para cuando realmente la necesitas.",
        "recomendado": "visual, reasoning",
    },
    "nemotron-3-nano-omni-30b-a3b-reasoning": {
        "para_que": "Razonamiento multimodal ligero (NVLabs Nano Omni): texto e imagen con huella pequeña.",
        "fortalezas": "Rápido y multimodal; útil como respaldo visual barato.",
        "limites": "Nano: menos calidad que Super VL en tareas visuales exigentes.",
        "recomendado": "visual, fast",
    },
    "subq-savant-1.4": {
        "para_que": "Contexto extremo (hasta ~4M) para auditar repos completos y logs gigantes.",
        "fortalezas": "La ventana más grande del catálogo; gran razonamiento sobre lectura total.",
        "limites": "Lecturas enormes cuestan tiempo; no lo uses para chat corto.",
        "recomendado": "long_context, reasoning",
    },
    "flint-v1.1": {
        "para_que": "Desarrollo principal rápido y conversacional con tools; buena opción general en OpenRouter :free y OpenCode Zen.",
        "fortalezas": "Flujo ágil para pair-coding y refactor simple; alias `latest` sigue al más nuevo.",
        "limites": "Contexto medio (262K); para planes muy largos prefiere variantes 1M.",
        "recomendado": "vibecoding, agentic",
    },
    "gemma-4-31b-it": {
        "para_que": "Prototipado visual y código multimodal ligero en OpenRouter :free y NVIDIA.",
        "fortalezas": "Multimodal y rápido; bueno para maquetas HTML y revisión visual.",
        "limites": "No supera a los modelos agénticos grandes en edición multiarchivo compleja.",
        "recomendado": "visual, vibecoding",
    },
    "gemma-4-26b-a4b-it": {
        "para_que": "Variante eficiente de Gemma 4 para prototipos y tareas visuales rápidas.",
        "fortalezas": "Menor latencia que la 31B; mismo rol visual.",
        "limites": "Menos fino que la 31B en detalle visual fino.",
        "recomendado": "visual, fast",
    },
    "glm-5.3": {
        "para_que": "Modelo general con tools y razonamiento en OpenRouter :free (vía Z.AI).",
        "fortalezas": "1M de contexto declarado en la variante :free; buen equilibrio.",
        "limites": "Disponibilidad gratis varía por proveedor/ruta; verifica el precio cero en /models.",
        "recomendado": "agentic, reasoning",
    },
    "lfm-3-1.7b": {
        "para_que": "Modelo mini ultra-rápido para tareas cortas y borradores.",
        "fortalezas": "Casi instantáneo; casi gratis de operar en cualquier sentido.",
        "limites": "Mini de verdad: no le pidas arquitectura ni edición compleja.",
        "recomendado": "fast",
    },
    "toolcall": {
        "para_que": "Especialista en llamadas a herramientas (ScaleDown) con contexto amplio en su variante normal.",
        "fortalezas": "Optimizado para function calling preciso; 1M en la variante toolcall.",
        "limites": "De nicho: brilla con tools, menos como chat general.",
        "recomendado": "agentic",
    },
    "toolcall-fast": {
        "para_que": "La versión rápida y compacta del especialista en tool calling.",
        "fortalezas": "Decisiones de herramientas con latencia mínima.",
        "limites": "Contexto corto (100K); solo para flujos de herramientas cortos.",
        "recomendado": "fast, agentic",
    },
    "gpt-oss-120b": {
        "para_que": "Open-weight grande y rápido en Groq para código y autocompletado.",
        "fortalezas": "Velocidad extrema en Groq (~cientos de ms); tools y 131K.",
        "limites": "Calidad por debajo de los frontier cerrados en planes largos.",
        "recomendado": "fast, agentic",
    },
    "gpt-oss-20b": {
        "para_que": "Open-weight compacto para respuestas y diffs pequeños veloces.",
        "fortalezas": "Latencia mínima en Groq/NVIDIA.",
        "limites": "Ventana y calidad menores; tareas cortas únicamente.",
        "recomendado": "fast",
    },
    "qwen3-coder-480b-a35b-instruct": {
        "para_que": "Coder grande de Qwen vía NVIDIA NIM: edición de código seria con herramientas.",
        "fortalezas": "Muy capaz codificando; 262K de contexto.",
        "limites": "En NVIDIA es nivel gratuito con créditos de desarrollo, no infinitos.",
        "recomendado": "agentic, vibecoding",
    },
}

# Qué dejar prendido por defecto y en qué orden pensar (basado en el
# estudio vivo de 2026-12: OpenRouter :free tiene 14 modelos, el
# DeepSeek 1214 ya NO es gratis ahí, y Muse 1.1 :free sigue vivo en
# OpenRouter aunque en CheaperInference ya pasó a pago).
RECOMMENDATIONS = [
    {
        "titulo": "Base agéntica diaria",
        "modelos": ["deepseek-v4.1-flash (directos)", "muse-ember-1.1:free (OpenRouter)", "nemotron-3-ultra (:free)"],
        "nota": "DeepSeek Flash directo primero (mismo-modelo failover), Muse :free como vibecoding veloz, Nemotron Ultra para razonar. El 1017 solo donde el proveedor aún lo liste gratis.",
    },
    {
        "titulo": "Velocidad (fast)",
        "modelos": ["gpt-oss-120b/20b (Groq)", "nemotron-3.5-lightning", "toolcall-fast:free"],
        "nota": "Groq manda en latencia. Lightning cubre lecturas largas rápidas con 1M.",
    },
    {
        "titulo": "Razonamiento",
        "modelos": ["nemotron-3-ultra-550b-a55b", "subq-savant-1.4", "deepseek-r1"],
        "nota": "Ultra para planes y bugs difíciles (es también el cerebro IA de Selva); Savant cuando hay que leer el repo entero.",
    },
    {
        "titulo": "Visual / prototipos",
        "modelos": ["gemma-4-31b-it:free", "nemotron-3.5-super-vl", "gemini (AI Studio)"],
        "nota": "Gemma y Super VL leen capturas sin costo en rutas gratuitas; Gemini AI Studio sigue siendo el multimodal más pulido en free tier.",
    },
    {
        "titulo": "Apaga o deja en verify hasta confirmar precio cero",
        "modelos": ["deepseek-v4.1-flash-1214 en OpenRouter (tiene precio)", "muse-ember-1.1 en CheaperInference (pasó a pago)", "deepseek-v4.1-flash-1017 donde ya no figure :free/-free"],
        "nota": "El sync automático los retira solo al ver precio > 0 o desaparecer del listado gratis. No pagues un modelo creyéndolo gratis por el nombre.",
    },
]


def profile_for(slug: str, capabilities: dict | None = None, context: int | None = None) -> dict:
    """Human capsule for a canonical slug; deterministic fallback."""
    entry = PROFILES.get(slug)
    if entry:
        out = dict(entry)
    else:
        caps = capabilities or {}
        bits = []
        if caps.get("tools"):
            bits.append("soporta herramientas")
        if caps.get("reasoning"):
            bits.append("incluye razonamiento")
        mods = caps.get("modalities") or []
        if mods:
            bits.append("modalidades: " + ", ".join(mods))
        ctx = f"{context:,} tokens" if context else "contexto no informado"
        out = {
            "para_que": f"Modelo en catálogo ({ctx}). " + ("; ".join(bits) if bits else "Capacidades según el proveedor."),
            "fortalezas": "Revisa sus workflows etiquetas y la salud real en el panel.",
            "limites": "Sin perfil curado: confirma precio y límites en el proveedor antes de depender de él.",
            "recomendado": "vibecoding",
        }
    out["slug"] = slug
    return out
