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
_HEADING_LINK_RE = re.compile(r"^#{2,5}\s+(?:<a[^>]*>)?\[?([^\]\n<]{2,60})", re.M)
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

    sources, merged = [], {}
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
    for cand in merged.values():
        cand["already_added"] = _candidate_key(cand["base_url"]) in known_urls
        if verify and not cand["already_added"]:
            if cand.get("resolved_status"):
                cand["status"] = cand["resolved_status"]
                cand.pop("resolved_status", None)
                candidates.append(cand)
                continue
            status, count = _verify(cand["base_url"])
            cand["status"] = status
            if isinstance(count, int):
                cand["public_models"] = count
        elif cand["already_added"]:
            cand["status"] = "en el catalogo"
        candidates.append(cand)

    order = {"catalogo publico": 0, "requiere clave": 1, "necesita account id": 2,
             "respuesta no reconocida": 3, "en el catalogo": 4,
             "sin API en esa ruta": 5, "sin respuesta": 6}
    candidates = [c for c in candidates if c.get("status") != "pagina web, no API"]
    candidates.sort(key=lambda c: (1 if c.get("already_added") else 0,
                                   order.get(c.get("status"), 9), c["name"].lower()))
    result = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "generated_ts": now, "sources": sources, "candidates": candidates}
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
