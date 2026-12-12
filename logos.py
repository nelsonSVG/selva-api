"""Serve official brand marks from logos/.

Primary files are favicons taken from each provider's own site, normalized to a
consistent size. Brand marks come from the standard icon set where the product
site has no usable favicon. Nothing is redrawn here.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGO_DIR = ROOT / "logos"
CONTENT_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}

PROVIDER_FILES = {
    "openrouter": "brand-openrouter.png",
    "cheaperinference": "brand-cheaperinference.png",
    "runcomputer": "brand-runcomputer.png",
    "fortytwo": "brand-fortytwo.svg",
    "groq": "brand-groq.svg",
    "gemini": "brand-gemini.png",
    "google": "brand-gemini.png",
    "nvidia": "brand-nvidia.png",
    "openai": "brand-openai.png",
    "anthropic": "brand-anthropic.png",
    "claude": "brand-anthropic.png",
    "deepseek": "brand-deepseek.png",
    "opencode": "brand-opencode.png",
    "kilo": "brand-kilo.svg",
    "kilocode": "brand-kilo.svg",
    "zcode": "brand-zcode.png",
    "moonshot": "brand-moonshot.png",
    "mistral": "brand-mistral.png",
    "qwen": "brand-qwen.png",
    "zhipu": "brand-chatglm.png",
    "chatglm": "brand-chatglm.png",
}

AGENT_FILES = {
    "opencode": "brand-opencode.png",
    "kilo": "brand-kilo.svg",
    "zcode": "brand-zcode.png",
    "dsh": "brand-deepseek.png",
}

MODEL_BRANDS = (
    ("deepseek", "brand-deepseek.png"), ("qwen", "brand-qwen.png"),
    ("gemma", "brand-gemini.png"), ("gemini", "brand-gemini.png"),
    ("kimi", "brand-moonshot.png"), ("moonshot", "brand-moonshot.png"),
    ("glm", "brand-chatglm.png"), ("nemotron", "brand-nvidia.png"),
    ("llama", "brand-nvidia.png"), ("mistral", "brand-mistral.png"),
    ("gpt-oss", "brand-openai.png"), ("gpt", "brand-openai.png"),
    ("claude", "brand-anthropic.png"), ("muse", "brand-fortytwo.svg"),
    ("ember", "brand-fortytwo.svg"), ("flint", "brand-openrouter.png"),
    ("savant", "brand-cheaperinference.png"), ("subq", "brand-cheaperinference.png"),
)

FALLBACK = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    b'<rect width="64" height="64" rx="14" fill="#16261d"/>'
    b'<path d="M32 16c9 8 14 14 14 21a14 14 0 0 1-28 0c0-7 5-13 14-21Z" '
    b'fill="none" stroke="#5fbf8c" stroke-width="2.6"/>'
    b'<path d="M32 31v13" stroke="#5fbf8c" stroke-width="2.6" stroke-linecap="round"/></svg>'
)


def _read(name):
    if not name:
        return None
    path = LOGO_DIR / name
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < 80:
        return None
    if name.endswith(".svg"):
        head = data[:600].lower()
        if b"<svg" not in head and not head.startswith(b'<?xml'):
            return None
    return data


def content_type(provider_id):
    name = PROVIDER_FILES.get(provider_id, "")
    return CONTENT_TYPES.get(Path(name).suffix.lower(), "image/svg+xml")


def provider_logo(provider_id):
    """Official mark when one exists; None lets the UI hide the image."""
    return _read(PROVIDER_FILES.get(provider_id, ""))


def agent_content_type(agent_id):
    name = AGENT_FILES.get(agent_id, "")
    return CONTENT_TYPES.get(Path(name).suffix.lower(), "image/svg+xml")


def agent_logo(agent_id):
    return _read(AGENT_FILES.get(agent_id, "")) or _read("brand-deepseek.png") or FALLBACK


def brand_logo(model_id):
    text = (model_id or "").lower()
    for key, file in MODEL_BRANDS:
        if key in text:
            data = _read(file)
            if data:
                return data
    return None
