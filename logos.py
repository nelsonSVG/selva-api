"""Serve official brand marks and Selva API favicon from logos/.

Primary files are favicons and brand marks stored in logos/. Ensures exact
Content-Type detection (PNG vs SVG) so strict browsers with nosniff never
reject PNG brand marks.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGO_DIR = ROOT / "logos" / "light-final"
CONTENT_TYPES = {
    ".png": "image/png",
    ".svg": "image/svg+xml; charset=utf-8",
    ".ico": "image/x-icon",
}

PROVIDER_FILES = {
    "openrouter": "openrouter.png",
    "cheaperinference": "cheaperinference.png",
    "runcomputer": "runcomputer.png",
    "cloudflare": "cloudflare.png",
    "fortytwo": "fortytwo.png",
    "groq": "groq.png",
    "huggingface": "huggingface.png",
    "gemini": "gemini.png",
    "google": "gemini.png",
    "nvidia": "nvidia.png",
    "cerebras": "cerebras-light.png",
    "sambanova": "sambanova-light.png",
    "github": "github-light.png",
    "cohere": "cohere-light.png",
    "together": "together-light.png",
    "ollama": "ollama-light.png",
    "openai": "openai.png",
    "codex": "openai.png",
    "anthropic": "anthropic.png",
    "claude": "anthropic.png",
    "deepseek": "deepseek.png",
    "opencode": "opencode.png",
    "kilo": "kilo.png",
    "kilocode": "kilo.png",
    "zcode": "zcode.png",
    "antigravity": "antigravity-light.png",
    "moonshot": "moonshot.png",
    "mistral": "mistral.png",
    "qwen": "qwen.png",
    "zhipu": "chatglm.png",
    "chatglm": "chatglm.png",
}

AGENT_FILES = {
    "opencode": "opencode.png",
    "kilo": "kilo.png",
    "zcode": "zcode.png",
    "dsh": "deepseek.png",
    "codex": "openai.png",
    "claude": "anthropic.png",
    "antigravity": "antigravity-light.png",
}

MODEL_BRANDS = (
    ("deepseek", "deepseek.png"),
    ("qwen", "qwen.png"),
    ("gemma", "gemma.png"),
    ("gemini", "gemini.png"),
    ("kimi", "moonshot.png"),
    ("moonshot", "moonshot.png"),
    ("glm", "chatglm.png"),
    ("nemotron", "nvidia.png"),
    ("command", "cohere-light.png"),
    ("llama", "meta.png"),
    ("meta-llama", "meta.png"),
    ("@cf/meta", "meta.png"),
    ("@cf/qwen", "qwen.png"),
    ("@cf/mistral", "mistral.png"),
    ("@cf/deepseek", "deepseek.png"),
    ("@cf/google", "gemma.png"),
    ("@cf/", "cloudflare.png"),
    ("mistral", "mistral.png"),
    ("codestral", "mistral.png"),
    ("devstral", "mistral.png"),
    ("ministral", "mistral.png"),
    ("mixtral", "mistral.png"),
    ("gpt-oss", "openai.png"),
    ("gpt", "openai.png"),
    ("o1", "openai.png"),
    ("o3", "openai.png"),
    ("o4", "openai.png"),
    ("claude", "anthropic.png"),
    ("muse", "fortytwo.png"),
    ("ember", "fortytwo.png"),
    ("flint", "openrouter.png"),
    ("savant", "runcomputer.png"),
    ("subq", "runcomputer.png"),
    ("mimo", "opencode.png"),
    ("minimax", "opencode.png"),
    ("big-pickle", "opencode.png"),
    ("north", "opencode.png"),
    ("fish", "cheaperinference.png"),
)

# Marks that have dark foregrounds on transparent backgrounds and need a light tile.
NEEDS_LIGHT_TILE = {
    "openai.png",
    "opencode.png",
    "openrouter.png",
    "cheaperinference.png",
    "gemini.png",
    "anthropic.png",
    "deepseek.png",
    "qwen.png",
    "moonshot.png",
    "chatglm.png",
    "mistral.png",
    "gemma.png",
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
