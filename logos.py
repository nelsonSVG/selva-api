"""Serve official brand marks and Selva API favicon from logos/.

Primary files are favicons and brand marks stored in logos/. Ensures exact
Content-Type detection (PNG vs SVG) so strict browsers with nosniff never
reject PNG brand marks.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGO_DIR = ROOT / "logos"
CONTENT_TYPES = {
    ".png": "image/png",
    ".svg": "image/svg+xml; charset=utf-8",
    ".ico": "image/x-icon",
}

PROVIDER_FILES = {
    "openrouter": "brand-openrouter.png",
    "cheaperinference": "brand-cheaperinference.png",
    "runcomputer": "brand-runcomputer.png",
    "cloudflare": "cloudflare.svg",
    "fortytwo": "brand-fortytwo.svg",
    "groq": "brand-groq.svg",
    "huggingface": "huggingface.svg",
    "gemini": "brand-gemini.png",
    "google": "brand-gemini.png",
    "nvidia": "brand-nvidia.svg",
    "cerebras": "brand-cerebras.svg",
    "sambanova": "brand-sambanova.svg",
    "github": "brand-github.svg",
    "cohere": "brand-cohere.png",
    "together": "brand-together.png",
    "ollama": "brand-ollama.png",
    "openai": "brand-openai.png",
    "codex": "brand-openai.png",
    "anthropic": "brand-anthropic.png",
    "claude": "brand-anthropic.png",
    "deepseek": "brand-deepseek.png",
    "opencode": "brand-opencode.png",
    "kilo": "brand-kilo.svg",
    "kilocode": "brand-kilo.svg",
    "zcode": "brand-zcode.svg",
    "antigravity": "brand-antigravity.png",
    "moonshot": "brand-moonshot.png",
    "mistral": "brand-mistral.png",
    "qwen": "brand-qwen.png",
    "zhipu": "brand-chatglm.png",
    "chatglm": "brand-chatglm.png",
}

AGENT_FILES = {
    "opencode": "brand-opencode.png",
    "kilo": "brand-kilo.svg",
    "zcode": "brand-zcode.svg",
    "dsh": "brand-deepseek.png",
    "codex": "brand-openai.png",
    "claude": "brand-anthropic.png",
    "antigravity": "brand-antigravity.png",
}

MODEL_BRANDS = (
    ("deepseek", "brand-deepseek.png"),
    ("qwen", "brand-qwen.png"),
    ("gemma", "gemma.svg"),
    ("gemini", "brand-gemini.png"),
    ("kimi", "brand-moonshot.png"),
    ("moonshot", "brand-moonshot.png"),
    ("glm", "brand-chatglm.png"),
    ("nemotron", "brand-nvidia.svg"),
    ("command", "brand-cohere.png"),
    ("llama", "meta.svg"),
    ("meta-llama", "meta.svg"),
    ("@cf/meta", "meta.svg"),
    ("@cf/qwen", "brand-qwen.png"),
    ("@cf/mistral", "brand-mistral.png"),
    ("@cf/deepseek", "brand-deepseek.png"),
    ("@cf/google", "gemma.svg"),
    ("@cf/", "cloudflare.svg"),
    ("mistral", "brand-mistral.png"),
    ("codestral", "brand-mistral.png"),
    ("devstral", "brand-mistral.png"),
    ("ministral", "brand-mistral.png"),
    ("mixtral", "brand-mistral.png"),
    ("gpt-oss", "brand-openai.png"),
    ("gpt", "brand-openai.png"),
    ("o1", "brand-openai.png"),
    ("o3", "brand-openai.png"),
    ("o4", "brand-openai.png"),
    ("claude", "brand-anthropic.png"),
    ("muse", "brand-fortytwo.svg"),
    ("ember", "brand-fortytwo.svg"),
    ("flint", "brand-openrouter.png"),
    ("savant", "brand-runcomputer.png"),
    ("subq", "brand-runcomputer.png"),
    ("mimo", "brand-opencode.png"),
    ("minimax", "brand-opencode.png"),
    ("big-pickle", "brand-opencode.png"),
    ("north", "brand-opencode.png"),
    ("fish", "brand-cheaperinference.png"),
)

# Marks that have dark foregrounds on transparent backgrounds and need a light tile.
NEEDS_LIGHT_TILE = {
    "brand-openai.png",
    "brand-opencode.png",
    "brand-openrouter.png",
    "brand-cheaperinference.png",
    "brand-gemini.png",
    "brand-anthropic.png",
    "brand-deepseek.png",
    "brand-qwen.png",
    "brand-moonshot.png",
    "brand-chatglm.png",
    "brand-mistral.png",
    "gemma.svg",
}

SELVA_FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    b'<rect width="64" height="64" rx="16" fill="#0d1b14"/>'
    b'<rect x="2" y="2" width="60" height="60" rx="14" fill="none" stroke="#367a56" stroke-width="2"/>'
    b'<path d="M32 14c10 9 16 16 16 24a16 16 0 0 1-32 0c0-8 6-15 16-24Z" '
    b'fill="#5fbf8c" fill-opacity=".16" stroke="#5fbf8c" stroke-width="2.8" stroke-linejoin="round"/>'
    b'<path d="M32 28v17M32 35l6-5M32 39l-6-4" stroke="#8bd9ae" stroke-width="2.4" stroke-linecap="round"/>'
    b'</svg>'
)

FALLBACK = SELVA_FAVICON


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
        if b"<svg" not in head and not head.startswith(b"<?xml"):
            return None
    return data


def _mime_for(name, data=None):
    if name:
        ext = Path(name).suffix.lower()
        if ext in CONTENT_TYPES:
            return CONTENT_TYPES[ext]
    if data and data.startswith(b"\x89PNG"):
        return "image/png"
    return "image/svg+xml; charset=utf-8"


def content_type(provider_id):
    name = PROVIDER_FILES.get(provider_id, "")
    return _mime_for(name)


def provider_logo(provider_id):
    """Official mark when one exists; None lets the UI render a clean monogram."""
    return _read(PROVIDER_FILES.get(provider_id, ""))


def agent_content_type(agent_id):
    name = AGENT_FILES.get(agent_id, "")
    return _mime_for(name)


def agent_logo(agent_id):
    return _read(AGENT_FILES.get(agent_id, "")) or FALLBACK


def _brand_file(model_id):
    text = (model_id or "").lower()
    for key, file in MODEL_BRANDS:
        if key in text:
            if _read(file):
                return file
    return None


def brand_content_type(model_id):
    file = _brand_file(model_id)
    return _mime_for(file) if file else "image/svg+xml; charset=utf-8"


def brand_logo(model_id):
    file = _brand_file(model_id)
    return _read(file) if file else None


def monogram_svg(label: str) -> bytes:
    parts = [p for p in "".join(c if c.isalnum() else " " for c in (label or "S")).split() if p]
    if not parts:
        initials = "S"
    elif len(parts) == 1:
        initials = parts[0][:2].upper()
    else:
        initials = (parts[0][0] + parts[1][0]).upper()
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="#1a2d23"/>'
        f'<text x="32" y="39" text-anchor="middle" font-family="ui-monospace, monospace" '
        f'font-size="24" font-weight="700" fill="#5fbf8c">{initials}</text>'
        f'</svg>'
    ).encode()


def favicon():
    return SELVA_FAVICON
