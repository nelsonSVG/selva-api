"""Canales de YouTube que el usuario sigue, con resolucion de @handle sin clave.

Los canales por defecto viven aqui; los que el usuario agrega se guardan en
youtube-channels.json (local, 0600). El radar de Novedades lee el feed RSS de
cada canal y, si YouTube lo bloquea, cae a la pagina publica /videos.

Uso por linea de comandos:
    python3 youtube_channels.py list
    python3 youtube_channels.py add https://youtube.com/@canal
    python3 youtube_channels.py remove @canal
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STORE_PATH = ROOT / "youtube-channels.json"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
MAX_CUSTOM = 40
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")

DEFAULT_CHANNELS = [
    {"name": "DotCSV", "channel_id": "UCyANQmCzCZLC51giixF3Jww", "handle": "@DotCSV",
     "url": "https://www.youtube.com/@DotCSV", "category": "free_models"},
    {"name": "Midudev", "channel_id": "UC8Leimhzds1dW5DbkUStnIQ", "handle": "@midudev",
     "url": "https://www.youtube.com/@midudev", "category": "coding_agents"},
    {"name": "Fireship", "channel_id": "UCsBjURrPoezykLs9EqgamOA", "handle": "@Fireship",
     "url": "https://www.youtube.com/@Fireship", "category": "github_builds"},
    {"name": "Matt Wolfe", "channel_id": "UChpleBmo18P08aKCIgti38g", "handle": "@mreflow",
     "url": "https://www.youtube.com/@mreflow", "category": "genai_marketing"},
    {"name": "Aleja Rivera", "channel_id": "UCxcDzs-4quJV4QsairlFYNg", "handle": "@alejavirivera",
     "url": "https://youtube.com/@alejavirivera", "category": "genai_marketing"},
    {"name": "La Inteligencia Artificial", "channel_id": "UCl5-lvQyfILb-l2abPk4Ntg",
     "handle": "@la_inteligencia_artificial",
     "url": "https://youtube.com/@la_inteligencia_artificial", "category": "genai_marketing"},
]


def _load():
    try:
        data = json.loads(STORE_PATH.read_text())
    except (OSError, ValueError):
        return []
    rows = data.get("channels") if isinstance(data, dict) else data
    return [r for r in rows if isinstance(r, dict) and CHANNEL_ID.match(str(r.get("channel_id", "")))] if isinstance(rows, list) else []


def _save(rows):
    temp = STORE_PATH.with_name(".youtube-channels.json.tmp")
    temp.write_text(json.dumps({"channels": rows}, ensure_ascii=False, indent=2) + "\n")
    os.chmod(temp, 0o600)
    temp.replace(STORE_PATH)


def custom_channels():
    return _load()


def all_channels():
    seen, out = set(), []
    for row in DEFAULT_CHANNELS + custom_channels():
        cid = row["channel_id"]
        if cid in seen:
            continue
        seen.add(cid)
        out.append({**row, "custom": row not in DEFAULT_CHANNELS})
    return out


def _extract_channel_id(html_text):
    for pat in (r'"externalId":"(UC[A-Za-z0-9_-]{22})"',
                r'"browseId":"(UC[A-Za-z0-9_-]{22})"',
                r'channel_id=(UC[A-Za-z0-9_-]{22})'):
        match = re.search(pat, html_text)
        if match:
            return match.group(1)
    return None


def _extract_name(html_text):
    for pat in (r'"channelMetadataRenderer":\{"title":"([^"]{1,80})"',
                r'<meta property="og:title" content="([^"]{1,80})"',
                r"<title>([^<]{1,80}?)\s*-\s*YouTube</title>"):
        match = re.search(pat, html_text)
        if match:
            return json.loads('"' + match.group(1) + '"') if "\\u" in match.group(1) else match.group(1)
    return None


def _validate_input(raw):
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Pega el enlace o @handle del canal")
    if text.startswith("@"):
        handle = text
        path = "/" + handle
        base = "https://www.youtube.com" + path
    else:
        parsed = urlparse(text if "://" in text else "https://" + text)
        host = (parsed.hostname or "").lower()
        if host not in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
            raise ValueError("Solo se admiten enlaces de youtube.com")
        path = parsed.path.rstrip("/")
        base = "https://www.youtube.com" + path
    if not path or path == "/":
        raise ValueError("Falta el nombre del canal en el enlace")
    handle_match = re.match(r"^/@([A-Za-z0-9._-]{3,60})", path)
    cid_match = re.match(r"^/channel/(UC[A-Za-z0-9_-]{22})", path)
    return base, handle_match.group(1) if handle_match else None, cid_match.group(1) if cid_match else None


def resolve(raw):
    """Resolve a channel URL or @handle into {channel_id, name, handle, url}."""
    base, handle, channel_id = _validate_input(raw)
    name = None
    if not channel_id:
        target = base.rstrip("/") + "/videos"
        request = Request(target, headers={"User-Agent": USER_AGENT,
                                           "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"})
        try:
            with urlopen(request, timeout=20) as response:
                html_text = response.read(1_500_000).decode("utf-8", "ignore")
        except Exception as error:
            raise ValueError("No se pudo leer el canal en YouTube: " + type(error).__name__)
        channel_id = _extract_channel_id(html_text)
        name = _extract_name(html_text)
        if not channel_id:
            raise ValueError("No se encontro el ID del canal. Prueba con el enlace /channel/UC...")
    url = base
    if handle:
        url = "https://youtube.com/@" + handle
        if not name:
            name = handle
    elif not name:
        name = channel_id
    return {"channel_id": channel_id, "name": (name or channel_id).strip()[:80],
            "handle": ("@" + handle) if handle else "", "url": url,
            "category": "genai_marketing"}


def add(raw, name=None):
    info = resolve(raw)
    if name:
        info["name"] = str(name).strip()[:80]
    rows = _load()
    if any(r.get("channel_id") == info["channel_id"] for r in rows):
        return info, False
    if len(rows) >= MAX_CUSTOM:
        raise ValueError("Ya hay %d canales personalizados" % MAX_CUSTOM)
    rows.append(info)
    _save(rows)
    return info, True


def remove(raw):
    text = str(raw or "").strip()
    rows = _load()
    keep = []
    removed = None
    for row in rows:
        match = row.get("channel_id") == text or (text.startswith("@") and row.get("handle") == text) \
            or row.get("url") == text or row.get("name", "").lower() == text.lower()
        if match and removed is None:
            removed = row
        else:
            keep.append(row)
    if removed is not None:
        _save(keep)
    return removed


def public_list():
    return [{"name": c["name"], "handle": c.get("handle", ""), "url": c.get("url", ""),
             "channel_id": c["channel_id"], "custom": bool(c.get("custom"))}
            for c in all_channels()]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Canales de YouTube de Selva API")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    add_p = sub.add_parser("add")
    add_p.add_argument("url")
    add_p.add_argument("--name")
    add_p.add_argument("--category")
    rem_p = sub.add_parser("remove")
    rem_p.add_argument("target")
    args = parser.parse_args(argv)
    if args.cmd == "list":
        for row in all_channels():
            print(("%s  %s  %s" % (row["channel_id"], row["name"], row.get("handle", ""))))
        return 0
    if args.cmd == "add":
        info, added = add(args.url, args.name)
        print(("agregado" if added else "ya existia") + ": " + info["name"] + " (" + info["channel_id"] + ")")
        return 0
    removed = remove(args.target)
    print("quitado: " + removed["name"] if removed else "no encontrado")
    return 0 if removed else 1


if __name__ == "__main__":
    sys.exit(main())
