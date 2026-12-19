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
    if catalog:
        for provider in (catalog.get("providers") or {}).values():
            base = provider.get("base_url") or ""
            if base:
                known_urls.add(_candidate_key(base))

    sources, merged = [], {}
    for spec in TRACKERS:
        entry = {"id": spec["id"], "label": spec["label"], "ok": False, "providers": 0}
        try:
            text = _fetch(spec["url"])
            rows = parse_tables(text)
            links = parse_links(text) if len(rows) < 5 else []
            count = 0
            for row in rows + [{"name": l["name"], "base_url": l["url"].rstrip("/"), "quota": "", "notes": ""} for l in links]:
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
                count += 1
            entry.update({"ok": True, "providers": count})
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            entry["ok"] = False
        sources.append(entry)

    candidates = []
    for cand in merged.values():
        cand["already_added"] = _candidate_key(cand["base_url"]) in known_urls
        if verify and not cand["already_added"]:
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
