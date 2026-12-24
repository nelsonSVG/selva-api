"""Free-provider trackers: parse community-maintained GitHub lists into
verified candidate cards for the Novedades panel.

Reads a FIXED list of raw.githubusercontent.com URLs (SSRF-safe, no user
input in URLs), parses markdown tables and provider links, dedupes by
base URL, and runs a cheap no-key verification ladder against each
candidate /models endpoint:

  200        -> catalogo publico detectado
  401 / 403  -> API detectada, requiere clave
  otro       -> sin API detectada en esa ruta

Results cache to trackers-cache.json for TRACKER_TTL_SECONDS. Keys are
never involved here: this module is public-HTTP only.
"""
from concurrent.futures import ThreadPoolExecutor
import html as _html
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
CACHE_PATH = ROOT / "trackers-cache.json"
TRACKER_TTL_SECONDS = 6 * 3600
USER_AGENT = "SelvaAPI/1.0"

TRACKERS = [
    {
        "id": "aditya1271/free-llm-list",
        "url": "https://raw.githubusercontent.com/aditya1271/free-llm-list/main/README.md",
        "label": "Free LLM API list",
        "note": "Probado con request real; tabla con base URL y cuota.",
    },
    {
        "id": "mnfst/awesome-free-llm-apis",
        "url": "https://raw.githubusercontent.com/mnfst/awesome-free-llm-apis/main/README.md",
        "label": "Awesome Free LLM APIs",
        "note": "Lista awesome de tiers permanentes gratuitos.",
    },
    {
        "id": "open-free-llm-api/awesome-freellm-apis",
        "url": "https://raw.githubusercontent.com/open-free-llm-api/awesome-freellm-apis/main/README.md",
        "label": "Awesome FreeLLM APIs",
        "note": "Segundo awesome mantenido activamente.",
    },
    {
        "id": "AILookup/free-llm-resources",
        "url": "https://raw.githubusercontent.com/AILookup/free-llm-resources/main/README.md",
        "label": "Free LLM Resources",
        "note": "Indice de proveedores con free tier.",
    },
    {
        "id": "zukixa/cool-ai-stuff",
        "url": "https://raw.githubusercontent.com/zukixa/cool-ai-stuff/main/README.md",
        "label": "Cool AI Stuff",
        "note": "Lista historica de APIs gratuitas y abiertas.",
    },
]

SKIP_DOMAINS = (
    "github.com", "raw.githubusercontent.com", "opencollective.com",
    "manifest.build", "go.manifest.build", "awesome.re", "shields.io",
    "img.shields.io", "discord.gg", "t.me", "x.com", "twitter.com",
)

_TABLE_ROW = re.compile(r"^\s*\|(.+)\|\s*$")


def _fetch(url, timeout=12, limit=2_000_000):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return response.read(limit).decode("utf-8", "ignore")


def _split_row(line):
    return [cell.strip() for cell in line.split("|")[1:-1]]


def parse_tables(text):
    """Extract provider rows from markdown tables that carry a Base URL column."""
    rows = []
    lines = text.splitlines()
    header = None
    for line in lines:
        if not _TABLE_ROW.match(line):
            header = None
            continue
        cells = _split_row(line)
        if all(set(c) <= {"-", ":", " "} for c in cells if c):
            continue
        low = [c.lower() for c in cells]
        if header is None:
            if any("provider" in c or "service" in c for c in low) and any("base url" in c or "endpoint" in c or "url" in c for c in low):
                header = low
            continue
        if len(cells) < 3 or len(cells) != len(header):
            continue
        try:
            url_col = next(i for i, c in enumerate(header) if "base url" in c or "endpoint" in c)
            name_col = next(i for i, c in enumerate(header) if "provider" in c or "service" in c or "name" in c)
        except StopIteration:
            continue
        raw_name = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cells[name_col]).strip()
        base_url = cells[url_col].strip().strip("`").replace("<ACCOUNT_ID>", "{ACCOUNT_ID}")
        quota = ""
        for i, c in enumerate(header):
            if "quota" in c or "free" in c or "tier" in c:
                quota = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cells[i]).strip()
                break
        notes = ""
        for i, c in enumerate(header):
            if "note" in c or "model" in c:
                notes = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cells[i]).strip()
                break
        if raw_name and base_url.startswith("https://"):
            rows.append({"name": raw_name[:60], "base_url": base_url, "quota": quota[:120], "notes": notes[:160]})
    return rows


_BASE_URL_RE = re.compile(r"Base URL:\s*`([^`\s]+)`")
# Heading with a provider name: tolerates an optional logo <img> before the
# anchor (open-free-llm-api adds one) and plain [Name](...) markdown links.
_HEADING_LINK_RE = re.compile(r"^#{2,6}\s+(?:<img[^>]*>\s*)?(?:<a[^>]*>)?\[?([^\]\n<]{2,60})", re.M)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_heading(raw):
    name = _HTML_TAG_RE.sub("", raw or "").strip()
    name = re.sub(r"^[^A-Za-z0-9]+", "", name).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:60]


def parse_base_urls(text):
    """Extract providers in section format: heading, prose, `Base URL: ...`.

    Covers mnfst/awesome-free-llm-apis (### [Name](go.manifest.build/...) then
    "Base URL: `https://...`") and open-free sections (<a...>Name</a> then a
    Base URL line). The name is the nearest heading above each Base URL,
    bounded so a stray URL never inherits a distant provider name.
    """
    rows, seen = [], set()
    headings = []
    for match in _HEADING_LINK_RE.finditer(text):
        name = _clean_heading(match.group(1))
        if name and len(name) >= 3:
            headings.append((match.start(), name))
    for match in _BASE_URL_RE.finditer(text):
        base_url = match.group(1).strip().rstrip("/")
        base_url = base_url.replace("<ACCOUNT_ID>", "{ACCOUNT_ID}").replace("{account_id}", "{ACCOUNT_ID}")
        base_url = re.sub(r"\$[A-Za-z_][A-Za-z0-9_]*", "{ACCOUNT_ID}", base_url)
        if not base_url.startswith("https://"):
            continue
        key = base_url.lower()
        if key in seen:
            continue
        name = ""
        for pos, heading in headings:
            if pos >= match.start():
                break
            if match.start() - pos <= 2500:
                name = heading
        if not name:
            continue
        seen.add(key)
        rows.append({"name": name, "base_url": base_url, "quota": "", "notes": ""})
    return rows


def _strip_md(value):
    """Strip markdown/HTML wrappers and collapse whitespace."""
    text = _html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = text.replace("`", " ").replace("*", " ")
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", text).strip()


def _parse_size(value):
    """'1M' -> 1000000, '262K' -> 262144, '128K' -> 128000. None if unknown."""
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([KkMm])?\s*$", str(value or ""))
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "").upper()
    if unit == "M":
        return int(number * 1_000_000)
    if unit == "K":
        return int(number * 1_000)
    return int(number)


def _first_href(cell):
    match = re.search(r'href="(https?://[^"]+)"', str(cell or ""))
    return _html.unescape(match.group(1)) if match else ""


def parse_directory(text):
    """Parse the provider directory table (Provider | Models | Access | Max Ctx | Modalities | API Key)."""
    rows = {}
    lines = text.splitlines()
    header = None
    for line in lines:
        if not _TABLE_ROW.match(line):
            header = None
            continue
        cells = _split_row(line)
        if all(set(c) <= {"-", ":", " "} for c in cells if c):
            continue
        low = [_strip_md(c).lower() for c in cells]
        if header is None:
            has_provider = any("provider" in c for c in low)
            has_models = any("model" in c for c in low)
            has_access = any("access" in c for c in low)
            has_ctx = any("max ctx" in c or "max context" in c or "context" in c for c in low)
            if has_provider and has_models and (has_access or (has_ctx and any("key" in c for c in low))):
                header = low
            continue
        if len(cells) != len(header):
            continue
        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return cells[i]
            return ""
        name = _strip_md(col("provider"))
        if not name:
            continue
        modalities_raw = _strip_md(col("modalit"))
        modalities = [m.strip() for m in re.split(r"[,/]", modalities_raw) if m.strip() and m.strip() != "-"]
        models_raw = _strip_md(col("model"))
        models_count = int(models_raw) if re.fullmatch(r"\d+", models_raw) else None
        key_url = _first_href(col("api key", "key"))
        max_ctx = _strip_md(col("max ctx", "context", "ctx"))
        rows[name.lower()] = {
            "name": name,
            "models_total": models_count,
            "access": _strip_md(col("access"))[:40],
            "max_context": max_ctx[:20],
            "max_context_tokens": _parse_size(max_ctx),
            "modalities": modalities[:8],
            "key_url": key_url,
        }
    return rows


def _parse_model_rows(block):
    """Parse a provider detail model table (Model ID | Context | Max Output | Modality | Rate Limit)."""
    models = []
    header = None
    for line in block.splitlines():
        if not _TABLE_ROW.match(line):
            header = None
            continue
        cells = _split_row(line)
        if all(set(c) <= {"-", ":", " "} for c in cells if c):
            continue
        low = [_strip_md(c).lower() for c in cells]
        if header is None:
            if any("model" in c for c in low) and any("context" in c for c in low):
                header = low
            continue
        if len(cells) != len(header):
            continue
        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return cells[i]
            return ""
        id_idx = next((i for i, h in enumerate(header) if "model" in h), 0)
        id_cell = cells[id_idx]
        code = re.search(r"<code>([^<]+)</code>", id_cell)
        model_id = _strip_md(code.group(1) if code else id_cell)
        if not model_id or model_id == "-":
            continue
        context_raw = _strip_md(col("context", "ctx"))
        max_out_raw = _strip_md(col("max output", "output"))
        modality_raw = _strip_md(col("modalit"))
        rate_raw = _strip_md(col("rate limit", "rate"))
        model_url = _first_href(cells[0])
        models.append({
            "id": model_id[:120],
            "context": context_raw[:16],
            "context_tokens": _parse_size(context_raw),
            "max_output": max_out_raw[:16],
            "modalities": [m.strip() for m in re.split(r"[,/]", modality_raw) if m.strip() and m.strip() != "-"][:6],
            "rate_limit": "" if rate_raw in ("", "-") else rate_raw[:48],
            "url": model_url,
        })
    return models


def parse_provider_details(text):
    """Parse per-provider sections: heading, prose, Base URL, key link and model table."""
    blocks = re.split(r"(?m)^(#{3,4})\s+(.*)$", text)
    # [pre, hashes, title, body, hashes, title, body ...]
    out = {}
    for i in range(1, len(blocks) - 2, 3):
        heading_raw = blocks[i + 1]
        body = blocks[i + 2] or ""
        name = _clean_heading(heading_raw)
        if not name or len(name) < 2 or name.lower() in _GENERIC_HEADINGS:
            continue
        base_match = _BASE_URL_RE.search(body)
        if not base_match:
            continue
        base_url = base_match.group(1).strip().rstrip("/")
        base_url = base_url.replace("<ACCOUNT_ID>", "{ACCOUNT_ID}").replace("{account_id}", "{ACCOUNT_ID}")
        if not base_url.startswith("https://"):
            continue
        before = body[:base_match.start()]
        description = _strip_md(before)[:220]
        key_url = ""
        key_match = re.search(r'<a href="(https?://[^"]+)"[^>]*>\s*Get (?:API )?Key', body)
        if key_match:
            key_url = _html.unescape(key_match.group(1))
        reference_url = _first_href(heading_raw)
        models = _parse_model_rows(body)[:5]
        extra_match = re.search(r"\+\s*(\d+)\s+more models", body)
        extra = int(extra_match.group(1)) if extra_match else 0
        rate_counts = {}
        for model in models:
            if model["rate_limit"]:
                rate_counts[model["rate_limit"]] = rate_counts.get(model["rate_limit"], 0) + 1
        rate_limit = max(rate_counts, key=rate_counts.get) if rate_counts else ""
        out[name.lower()] = {
            "name": name,
            "base_url": base_url,
            "description": description,
            "key_url": key_url,
            "reference_url": reference_url,
            "models": models,
            "extra_models": extra,
            "rate_limit": rate_limit,
        }
    return out


def parse_top_models(text):
    """Parse the 'Top Free Models' table (Model | Provider | Context | Weekly Usage)."""
    rows = []
    header = None
    for line in text.splitlines():
        if not _TABLE_ROW.match(line):
            header = None
            continue
        cells = _split_row(line)
        if all(set(c) <= {"-", ":", " "} for c in cells if c):
            continue
        low = [_strip_md(c).lower() for c in cells]
        if header is None:
            if any("model" in c for c in low) and any("provider" in c for c in low) and any("usage" in c for c in low):
                header = low
            continue
        if len(cells) != len(header):
            continue
        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return cells[i]
            return ""
        name = _strip_md(col("model"))
        provider = _strip_md(col("provider"))
        if not name or not provider:
            continue
        context_raw = _strip_md(col("context", "ctx"))
        rows.append({
            "name": name[:80],
            "provider": provider[:40],
            "context": context_raw[:16],
            "context_tokens": _parse_size(context_raw),
            "weekly_usage": _strip_md(col("usage"))[:24],
            "url": _first_href(col("model")),
        })
    return rows[:12]


def _merge_meta(name, base_url, details_by_name, details_by_base, directory):
    detail = details_by_base.get(base_url.lower().rstrip("/")) if base_url else None
    key = (name or "").strip().lower()
    if detail is None:
        detail = details_by_name.get(key)
    direct = directory.get(key)
    if direct is None and detail:
        direct = directory.get(detail["name"].lower())
    merged = {}
    if direct:
        merged.update({
            "models_total": direct.get("models_total"),
            "access": direct.get("access", ""),
            "max_context": direct.get("max_context", ""),
            "max_context_tokens": direct.get("max_context_tokens"),
            "modalities": direct.get("modalities") or [],
            "key_url": direct.get("key_url", ""),
        })
    if detail:
        models = detail.get("models") or []
        total = merged.get("models_total")
        if total is None and models:
            total = len(models) + int(detail.get("extra_models") or 0)
        merged.update({
            "models_total": total,
            "access": merged.get("access", ""),
            "max_context": merged.get("max_context", "") or (models[0]["context"] if models else ""),
            "max_context_tokens": merged.get("max_context_tokens") or (models[0]["context_tokens"] if models else None),
            "modalities": merged.get("modalities") or (models[0]["modalities"] if models else []),
            "key_url": merged.get("key_url") or detail.get("key_url", ""),
            "description": detail.get("description", ""),
            "reference_url": detail.get("reference_url", ""),
            "rate_limit": detail.get("rate_limit", ""),
            "extra_models": detail.get("extra_models", 0),
            "models": models,
        })
    merged = {k: v for k, v in merged.items() if v not in (None, "", [], 0)}
    return merged or None


def _merge_meta_dicts(current, incoming):
    """Merge two tracker metadata dicts, preferring the richer source.

    The open-free directory carries reference URLs and full model tables, so
    its fields win over prose-only notes from other lists.
    """
    out = dict(current or {})
    incoming_pri = 2 if (incoming or {}).get("reference_url") else 1
    current_pri = 2 if out.get("reference_url") else 1
    incoming_wins = incoming_pri > current_pri
    for key, value in (incoming or {}).items():
        if value in (None, "", [], 0):
            continue
        if key == "models":
            if incoming_wins or len(value) > len(out.get("models") or []):
                out["models"] = value
        elif key == "description":
            if not out.get("description") or incoming_wins or len(value) > len(out.get("description") or ""):
                out["description"] = value
        elif incoming_wins or not out.get(key):
            out[key] = value
    return out


def parse_links(text):
    """Extract external provider links (dedup by domain) from link-style lists."""
    found = {}
    bad_paths = ("pricing", "docs", "/models", "rate-limit", "manage-apikey",
                 "free-llm-api", "signup", "settings", "/api-keys", "login",
                 "blog", "/news", "compare", "dashboard", "faq", "billing",
                 "authentication", "guides", "reference")
    skip_names = ("models", "authentication", "billing", "dashboard", "faq",
                  "pricing", "rate limits", "view our", "zj team", "docs")
    for match in re.finditer(r"\[([^\]]{2,50})\]\((https?://[^\)\s]+)\)", text):
        name, url = match.group(1).strip(), match.group(2).strip()
        if "!" in name or name.lower().strip() in skip_names:
            continue
        domain = url.split("/", 3)[2].lower() if "://" in url else ""
        if not domain or any(s in domain for s in SKIP_DOMAINS) or domain in found:
            continue
        path = (url.split("/", 3)[3] if url.count("/") >= 3 else "").lower()
        if any(bad in path for bad in bad_paths):
            continue
        if len(name) < 3 or name.lower().startswith(("http", "badge", "build", "read", "list", "table")):
            continue
        found[domain] = {"name": name[:60], "url": url}
    return list(found.values())


_GENERIC_HEADINGS = {
    "contents", "quick comparison", "disclaimer", "inclusion criteria",
    "api tiers overview", "model availability comparison", "project growth",
    "additional resources", "search, crawl, and extraction APIs",
    "free tier model access", "api feature comparison", "provider apis",
    "comparison", "overview", "resources", "local servers",
}
_SKIP_ROOTS = {
    "github.com", "raw.githubusercontent.com", "shields.io", "discord.gg",
    "t.me", "x.com", "twitter.com", "manifest.build", "awesome.re",
    "opencollective.com", "rentry.co",
}
_URL_IN_TEXT = re.compile(r"https?://[^\s)\]\"'<>`]+")
_SECOND_LEVEL = ("co", "com", "org", "net", "ac", "gov")


def _root_domain(host):
    """Registrable domain of a host: console.groq.com -> groq.com."""
    host = (host or "").lower().strip().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    labels = host.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    if len(labels) >= 2:
        return ".".join(labels[-2:])
    return host


def _host_of(url):
    try:
        return url.split("/", 3)[2].lower()
    except (IndexError, AttributeError):
        return ""


def parse_sections(text):
    """Providers described in prose sections (## Name) with no Base URL line.

    AILookup format: a heading per provider, then limits tables and doc
    links, but never an explicit base URL. Returns seed rows carrying the
    first real provider link of each section; collect() resolves the
    actual API base from that seed.
    """
    rows, seen_roots = [], set()
    parts = re.split(r"(?m)^(#{2,4})\s+(.*)$", text)
    # re.split with groups: [pre, hashes, title, body, hashes, title, body...]
    for i in range(1, len(parts) - 2, 3):
        title = _clean_heading(parts[i + 1])
        body = parts[i + 2] or ""
        if not title or len(title) < 3 or title.lower() in _GENERIC_HEADINGS:
            continue
        if title.lower().startswith(("tier ", "api tiers")):
            continue
        seed = ""
        best_score = -99
        for url in _URL_IN_TEXT.findall(body):
            url = url.rstrip(".,;")
            if not url.startswith("https://"):
                continue
            root = _root_domain(_host_of(url))
            if not root or root in _SKIP_ROOTS or any(s in root for s in _SKIP_ROOTS):
                continue
            host = _host_of(url)
            path = url.split("/", 3)[3].lower() if url.count("/") >= 3 else ""
            score = 0
            if "openai" in path or "openai" in host:
                score += 4
            if host.startswith("api.") or "api" in host:
                score += 3
            if "docs" in host or "docs" in path or "reference" in path:
                score += 2
            if "pricing" in path or "billing" in path:
                score -= 3
            if score > best_score:
                best_score = score
                seed = url
        if not seed:
            continue
        root = _root_domain(_host_of(seed))
        if root in seen_roots:
            continue
        seen_roots.add(root)
        rows.append({"name": title, "base_url": seed, "quota": "", "notes": ""})
    return rows


def _probe_models(base_url, timeout=5):
    """Strict ladder for a guessed base: only a JSON catalog counts.

    Returns ("catalogo publico", n) for a JSON list, ("requiere clave", None)
    for a JSON 401/403 (a real API asking for a key), else (None, None).
    """
    probe_url = base_url.rstrip("/") + "/models"
    if "{" in probe_url:
        return "necesita account id", None
    request = Request(probe_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(200_000)
            status = response.status
    except HTTPError as error:
        status = error.code
        try:
            body = error.read(20_000)
        except Exception:
            body = b""
    except (URLError, TimeoutError, OSError):
        return None, None
    try:
        data = json.loads(body)
    except ValueError:
        return None, None
    if status == 200 and isinstance(data, dict):
        rows = data.get("data") or data.get("models") or data.get("result")
        if isinstance(rows, list) and rows:
            return "catalogo publico", len(rows)
        return "respuesta no reconocida", None
    if status in (401, 403) and isinstance(data, dict):
        return "requiere clave", None
    return None, None


def _scrape_api_urls(seed_url, root, limit=6):
    """Find API base URLs mentioned on the provider page linked in the README."""
    try:
        page = _fetch(seed_url, timeout=6, limit=300_000)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return []
    found = []
    for url in _URL_IN_TEXT.findall(page):
        url = _html.unescape(url).rstrip(".,;\"\'").split("#")[0]
        low = url.lower()
        if "/v1" not in low and "/v2" not in low and "/v4" not in low and "openai" not in low:
            continue
        host = _host_of(url)
        if not host or "w3.org" in host or "schema.org" in host:
            continue
        same_root = _root_domain(host) == root
        if same_root or host.startswith("api.") or "openai" in low:
            if url not in found:
                found.append(url)
        if len(found) >= limit:
            break
    found.sort(key=lambda u: (0 if _root_domain(_host_of(u)) == root else 1, len(u)))
    return found


def _probe_chat(base_url, timeout=6):
    """Confirm an OpenAI-compatible chat endpoint with an empty POST.

    Some providers serve no /models list on their OpenAI base (Gemini's
    /v1beta/openai answers 404 there) but still expose
    /chat/completions. Any JSON answer other than 404 proves the
    endpoint is real; calling it for real still needs a key.
    """
    probe_url = base_url.rstrip("/") + "/chat/completions"
    if "{" in probe_url:
        return None
    body = json.dumps({}).encode()
    request = Request(probe_url, data=body, method="POST",
                      headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                               "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(20_000)
            status = response.status
    except HTTPError as error:
        status = error.code
        try:
            raw = error.read(20_000)
        except Exception:
            return None
    except (URLError, TimeoutError, OSError):
        return None
    try:
        json.loads(raw)
    except ValueError:
        return None
    if status != 404:
        return "requiere clave"
    return None


def resolve_base_url(name, seed_url, known_bases=None):
    """Resolve a real OpenAI-compatible base URL starting from a seed link.

    Method, in order: (1) the catalog base if this provider is already
    known, (2) API URLs scraped from the linked page, (3) the standard
    shapes api.<root>/v1 and <root>/v1 probed live. A guess only counts
    when /models answers with a JSON catalog or a JSON auth error.
    Returns (base_url, status, public_count); unresolved keeps the seed.
    """
    root = _root_domain(_host_of(seed_url))
    if root and known_bases and root in known_bases:
        base = known_bases[root]
        status, count = _probe_models(base) if "{" not in base else ("necesita account id", None)
        return base, status or "en el catalogo", count
    guesses = []
    scraped = set()
    for url in _scrape_api_urls(seed_url, root):
        base = url
        for suffix in ("/models", "/chat/completions", "/embeddings", "/images/generations"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
        base = base.rstrip("/")
        if base not in scraped:
            scraped.add(base)
            guesses.append(base)
    if root:
        guesses.append("https://api." + root + "/v1")
        guesses.append("https://" + root + "/v1")
        guesses.append("https://api." + root + "/v2")
    tried = set()
    for base in guesses:
        if not base.startswith("https://") or base in tried:
            continue
        tried.add(base)
        status, count = _probe_models(base)
        if status:
            return base, status, count
        if base in scraped:
            chat_status = _probe_chat(base)
            if chat_status:
                return base, chat_status, None
    return seed_url.rstrip("/"), None, None


def _candidate_key(base_url):
    domain = base_url.split("/", 3)[2].lower() if "://" in base_url else base_url
    return domain.replace("www.", "")


def _verify(base_url):
    """No-key ladder: does this base URL serve a real OpenAI-style catalog?"""
    probe_url = base_url.rstrip("/") + "/models"
    if "{" in probe_url:
        return "necesita account id", None
    request = Request(probe_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=8) as response:
            body = response.read(200_000)
        try:
            data = json.loads(body)
        except ValueError:
            return "pagina web, no API", None
        rows = None
        if isinstance(data, dict):
            rows = data.get("data") or data.get("models") or data.get("result")
        if isinstance(rows, list) and rows:
            return "catalogo publico", len(rows)
        return "respuesta no reconocida", None
    except HTTPError as error:
        if error.code in (401, 403):
            return "requiere clave", None
        return "sin API en esa ruta", None
    except (URLError, TimeoutError, OSError):
        return "sin respuesta", None


def cached_meta_index():
    """Read the last tracker cache and index provider metadata by host and name.

    Read-only, no network: used to enrich Discover provider cards with the
    directory details parsed from the community lists.
    """
    try:
        cache = json.loads(CACHE_PATH.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(cache, dict):
        return {}
    index = {}
    for cand in cache.get("candidates") or []:
        if not isinstance(cand, dict) or not isinstance(cand.get("meta"), dict):
            continue
        meta = cand["meta"]
        host = _candidate_key(cand.get("base_url", ""))
        name = str(cand.get("name") or "").strip().lower()
        if host:
            index.setdefault("host:" + host, meta)
        if name:
            index.setdefault("name:" + name, meta)
    return index


def meta_for(index, provider_id, name, base_url):
    """Look up tracker metadata for a provider by host, name or provider id."""
    if not index:
        return None
    host = _candidate_key(base_url or "")
    for key in ("host:" + host,
                "name:" + str(name or "").strip().lower(),
                "name:" + str(provider_id or "").strip().lower()):
        if key in index:
            return index[key]
    return None


_STATUS_ORDER = {"catalogo publico": 0, "requiere clave": 1, "necesita account id": 2,
                 "respuesta no reconocida": 3, "en el catalogo": 4,
                 "sin API en esa ruta": 5, "sin respuesta": 6}


def _api_like(base_url):
    """True when the URL looks like an API base, not a docs or limits page."""
    low = str(base_url or "").lower()
    host = _host_of(low)
    if "docs" in host:
        return False
    return host.startswith("api.") or any(part in low for part in ("/v1", "/v2", "/v4", "/openai"))


def _candidate_rank(cand):
    return (0 if cand.get("already_added") else 1,
            _STATUS_ORDER.get(cand.get("status"), 9),
            0 if _api_like(cand.get("base_url")) else 1,
            0 if cand.get("meta") else 1)


def _dedupe_candidates(candidates):
    """Collapse same-name candidates from different lists into one card.

    Community lists describe the same provider with different URLs (API base,
    docs page, rate limits). Keep the best entry per name, already-added first,
    then verification status, then an API-looking base; sources and metadata
    are merged into the survivor.
    """
    grouped = {}
    for cand in candidates:
        key = re.sub(r"\s+", " ", str(cand.get("name") or "")).strip().lower()
        if not key:
            key = _candidate_key(cand.get("base_url", ""))
        grouped.setdefault(key, []).append(cand)
    out = []
    for group in grouped.values():
        if len(group) == 1:
            out.append(group[0])
            continue
        group.sort(key=_candidate_rank)
        winner = dict(group[0])
        winner.setdefault("sources", [])
        for loser in group[1:]:
            for source_id in loser.get("sources") or []:
                if source_id not in winner["sources"]:
                    winner["sources"].append(source_id)
            if loser.get("quota") and not winner.get("quota"):
                winner["quota"] = loser["quota"]
            if loser.get("notes") and not winner.get("notes"):
                winner["notes"] = loser["notes"]
            winner["meta"] = _merge_meta_dicts(winner.get("meta"), loser.get("meta"))
            if loser.get("already_added"):
                winner["already_added"] = True
                winner["status"] = "en el catalogo"
        out.append(winner)
    return out


def collect(catalog=None, verify=True, force=False):
    """Fetch trackers, merge candidates, mark already_added, verify ladder."""
    now = time.time()
    if not force:
        try:
            cache = json.loads(CACHE_PATH.read_text())
            if cache.get("generated_ts") and (now - cache["generated_ts"]) < TRACKER_TTL_SECONDS:
                cache["cached"] = True
                return cache
        except (OSError, ValueError):
            pass

    known_urls = set()
    known_bases = {}
    if catalog:
        for provider in (catalog.get("providers") or {}).values():
            base = provider.get("base_url") or ""
            if base:
                known_urls.add(_candidate_key(base))
                known_bases.setdefault(_root_domain(_host_of(base)), base.rstrip("/"))

    sources, merged, top_models = [], {}, []
    for spec in TRACKERS:
        entry = {"id": spec["id"], "label": spec["label"], "ok": False, "providers": 0}
        try:
            text = _fetch(spec["url"])
            rows = parse_tables(text)
            seen_urls = {r["base_url"].lower().rstrip("/") for r in rows}
            for row in parse_base_urls(text):
                if row["base_url"].lower().rstrip("/") not in seen_urls:
                    rows.append(row)
                    seen_urls.add(row["base_url"].lower().rstrip("/"))
            directory = parse_directory(text)
            details_by_name = parse_provider_details(text)
            details_by_base = {d["base_url"].lower().rstrip("/"): d for d in details_by_name.values()}
            source_top = parse_top_models(text)
            if source_top and not top_models:
                top_models = source_top
            seeds = []
            if len(rows) < 5:
                seeds = parse_sections(text)
                seen_roots = {_root_domain(_host_of(r["base_url"])) for r in seeds}
                for link in parse_links(text):
                    root = _root_domain(_host_of(link["url"]))
                    if root and root not in seen_roots:
                        seen_roots.add(root)
                        seeds.append({"name": link["name"], "base_url": link["url"].rstrip("/"), "quota": "", "notes": ""})
            resolved = []
            for row in seeds[:12]:
                if verify:
                    base, status, pcount = resolve_base_url(row["name"], row["base_url"], known_bases)
                    row = {**row, "base_url": base,
                           "notes": (row.get("notes") or "") + ("base resuelta" if status else "")}
                    if isinstance(pcount, int):
                        row["public_models"] = pcount
                    if status:
                        row["resolved_status"] = status
                resolved.append(row)
            count = 0
            for row in rows + resolved:
                key = _candidate_key(row["base_url"])
                if not key:
                    continue
                cand = merged.setdefault(key, {
                    "name": row["name"], "base_url": row["base_url"], "quota": row.get("quota", ""),
                    "notes": row.get("notes", ""), "sources": [],
                })
                if spec["id"] not in cand["sources"]:
                    cand["sources"].append(spec["id"])
                meta = _merge_meta(row["name"], row["base_url"], details_by_name, details_by_base, directory)
                if meta:
                    cand["meta"] = _merge_meta_dicts(cand.get("meta"), meta)
                if row.get("quota") and not cand.get("quota"):
                    cand["quota"] = row["quota"]
                if row.get("notes") and not cand.get("notes"):
                    cand["notes"] = row["notes"]
                if row.get("resolved_status") and not cand.get("resolved_status"):
                    cand["resolved_status"] = row["resolved_status"]
                if isinstance(row.get("public_models"), int) and "public_models" not in cand:
                    cand["public_models"] = row["public_models"]
                count += 1
            entry.update({"ok": True, "providers": count})
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            entry["ok"] = False
        sources.append(entry)

    candidates = []
    to_verify = []
    for cand in merged.values():
        cand["already_added"] = _candidate_key(cand["base_url"]) in known_urls
        if cand["already_added"]:
            cand["status"] = "en el catalogo"
        elif verify:
            if cand.get("resolved_status"):
                cand["status"] = cand.pop("resolved_status")
            else:
                to_verify.append(cand)
        candidates.append(cand)
    if to_verify:
        # Lightweight unauthenticated /models probes; six at a time keeps a
        # manual refresh under a minute instead of four.
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda c: _verify(c["base_url"]), to_verify))
        for cand, (status, count) in zip(to_verify, statuses):
            cand["status"] = status
            if isinstance(count, int):
                cand["public_models"] = count

    candidates = _dedupe_candidates(candidates)
    candidates = [c for c in candidates if c.get("status") != "pagina web, no API"]
    candidates.sort(key=lambda c: (1 if c.get("already_added") else 0,
                                   _STATUS_ORDER.get(c.get("status"), 9), c["name"].lower()))
    result = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "generated_ts": now, "sources": sources, "candidates": candidates}
    if top_models:
        result["top_models"] = top_models
    try:
        tmp = CACHE_PATH.with_name(".trackers-cache.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        tmp.replace(CACHE_PATH)
    except OSError:
        pass
    return result


if __name__ == "__main__":
    import sys
    catalog_path = ROOT / "catalog.json"
    cat = json.loads(catalog_path.read_text()) if catalog_path.exists() else None
    out = collect(cat, verify=("--no-verify" not in sys.argv), force=True)
    print(json.dumps({"sources": out["sources"], "candidates": len(out["candidates"])}, indent=1))
