"""Selva API: lightweight OpenAI-compatible gateway with macOS Keychain secrets.

Stdlib only. Binds 127.0.0.1. No dependency on the main Selva Gateway.
"""
import hmac
import json
import secrets
import subprocess
import threading
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import keychain
import control
import health
import logos
import detect

ROOT = Path(__file__).resolve().parent
PORT = 8768
CATALOG = json.loads((ROOT / "catalog.json").read_text())
ALLOWED_FIELDS = {
    "model", "messages", "stream", "stream_options", "temperature", "top_p",
    "max_tokens", "max_completion_tokens", "tools", "tool_choice",
    "response_format", "reasoning_effort", "stop", "seed", "user",
    "presence_penalty", "frequency_penalty", "parallel_tool_calls",
    "logprobs", "top_logprobs", "n",
}


def build_index(catalog):
    index, by_model = {}, {}
    for provider_id, provider in catalog["providers"].items():
        for model_id, meta in provider["models"].items():
            alias = f"{provider_id}/{model_id}"
            entry = {
                "alias": alias, "provider": provider_id,
                "provider_name": provider["name"], "model_id": model_id,
                "base_url": provider["base_url"].rstrip("/"),
                "name": meta.get("name", model_id),
                "context": meta.get("context"),
            }
            index[alias] = entry
            by_model.setdefault(model_id, []).append(entry)
    return index, by_model


INDEX, BY_MODEL = build_index(CATALOG)


def reload_catalog():
    global CATALOG, INDEX, BY_MODEL
    CATALOG = json.loads(CATALOG_PATH.read_text())
    INDEX, BY_MODEL = build_index(CATALOG)


def resolve_model(requested):
    if requested in INDEX:
        return INDEX[requested]
    matches = BY_MODEL.get(requested, [])
    return matches[0] if len(matches) == 1 else None


def sanitize(body, upstream_model):
    clean = {key: body[key] for key in body if key in ALLOWED_FIELDS}
    if not isinstance(clean.get("messages"), list) or not clean["messages"]:
        raise ValueError("messages required")
    tools = clean.get("tools")
    if isinstance(tools, list):
        if not tools:
            clean.pop("tools", None)
            clean.pop("tool_choice", None)
        elif len(tools) > 256:
            seen, kept = set(), []
            for tool in tools:
                name = tool.get("function", {}).get("name") if isinstance(tool, dict) else None
                if not name or name in seen:
                    continue
                seen.add(name)
                kept.append(tool)
                if len(kept) == 256:
                    break
            clean["tools"] = kept
            choice = clean.get("tool_choice")
            if isinstance(choice, dict) and choice.get("function", {}).get("name") not in seen:
                clean.pop("tool_choice", None)
    clean["model"] = upstream_model
    return clean


def provider_key(provider):
    return keychain.get(provider)


PRESETS = [
    {"id": "openrouter", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "signup": "https://openrouter.ai/settings/keys"},
    {"id": "groq", "name": "Groq", "base_url": "https://api.groq.com/openai/v1", "signup": "https://console.groq.com/keys"},
    {"id": "gemini", "name": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "signup": "https://aistudio.google.com/apikey"},
    {"id": "nvidia", "name": "NVIDIA NIM", "base_url": "https://integrate.api.nvidia.com/v1", "signup": "https://build.nvidia.com"},
    {"id": "fortytwo", "name": "Fortytwo", "base_url": "https://api.fortytwo.network/v1", "signup": "https://fortytwo.network"},
    {"id": "cheaperinference", "name": "CheaperInference", "base_url": "https://api.cheaperinference.com/v1", "signup": "https://www.cheaperinference.com"},
    {"id": "runcomputer", "name": "RunComputer", "base_url": "https://api.runcomputer.id/v1", "signup": "https://runcomputer.id"},
    {"id": "mistral", "name": "Mistral", "base_url": "https://api.mistral.ai/v1", "signup": "https://console.mistral.ai/api-keys"},
]


class Handler(BaseHTTPRequestHandler):
    server_version = "SelvaAPI"
    sys_version = ""

    def log_message(self, *args):
        pass

    def _send(self, status, payload, content_type="application/json; charset=utf-8", cookie=False):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            token = secrets.token_urlsafe(32)
            with self.server.session_lock:
                if len(self.server.sessions) >= 64:
                    self.server.sessions.pop(0)
                self.server.sessions.append(token)
            self.send_header("Set-Cookie", "selva_api_session=" + token + "; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _host_ok(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def _session_ok(self):
        try:
            jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            value = jar["selva_api_session"].value
            with self.server.session_lock:
                return any(secrets.compare_digest(value, token) for token in self.server.sessions)
        except (KeyError, cookies.CookieError):
            return False

    def _bearer_ok(self):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return False
        expected = keychain.ensure_gateway_token()
        return hmac.compare_digest(header[7:].encode(), expected.encode())

    def _state(self):
        providers = []
        for provider_id, provider in CATALOG["providers"].items():
            secret = keychain.get(provider_id)
            providers.append({
                "id": provider_id, "name": provider["name"],
                "has_key": bool(secret),
                "hint": (secret[:4] + "…" + secret[-4:]) if secret and len(secret) > 12 else None,
                "models": [
                    {"alias": f"{provider_id}/{model_id}", "modelId": model_id,
                     "name": meta.get("name", model_id),
                     "context": meta.get("context"),
                     "health": health.state_for(provider_id, model_id),
                     "verified": not str(meta.get("name", "")).startswith("[VERIFICAR]")}
                    for model_id, meta in provider["models"].items()
                ],
            })
        return {"providers": providers, "token_ready": bool(keychain.get("gateway-token")),
                "port": self.server.server_port, "agents": control.agents_state()}

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "Host no permitido"})
        if self.path == "/":
            panel = (ROOT / "panel.html").read_bytes()
            return self._send(200, panel, "text/html; charset=utf-8", cookie=True)
        if self.path in ("/styles.css", "/app.js"):
            name = self.path.lstrip("/")
            content_type = "text/css; charset=utf-8" if name.endswith(".css") else "text/javascript; charset=utf-8"
            return self._send(200, (ROOT / name).read_bytes(), content_type)
        if self.path == "/health":
            return self._send(200, {"status": "ok"})
        if self.path == "/api/state":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, self._state())
        if self.path == "/api/providers/available":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"providers": PRESETS})
        if self.path.startswith("/agent-logo/") and self.path.endswith(".svg"):
            agent_id = self.path[len("/agent-logo/"):-4]
            names = {"opencode": "OpenCode", "kilo": "KiloCode", "zcode": "ZCode", "dsh": "DeepSeek Harness"}
            if agent_id not in names:
                return self._send(404, {"error": "Not found"})
            return self._send(200, logos.agent_logo(agent_id),
                              logos.agent_content_type(agent_id))
        if self.path.startswith("/brand-logo/"):
            from urllib.parse import unquote
            model_id = unquote(self.path[len("/brand-logo/"):])
            data = logos.brand_logo(model_id)
            if not data:
                return self._send(404, {"error": "Not found"})
            return self._send(200, data, "image/svg+xml; charset=utf-8")
        if self.path == "/api/agents":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"agents": control.agents_state()})
        if self.path.startswith("/logo/") and self.path.endswith(".svg"):
            provider_id = self.path[len("/logo/"):-4]
            if not provider_id.isalnum():
                return self._send(404, {"error": "Not found"})
            if logos.provider_logo(provider_id) is None:
                return self._send(404, {"error": "Not found"})
            # Provider logos render even for brands not yet in the catalog, so
            # discovery results and model rows can show the maker's mark.
            return self._send(200, logos.provider_logo(provider_id),
                              logos.content_type(provider_id))
        if self.path == "/api/token/copy":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            token = keychain.ensure_gateway_token()
            script = 'set the clipboard to "' + token.replace('"', '') + '"'
            try:
                subprocess.run(["osascript", "-e", script], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._send(200, {"ok": True})
            except Exception:
                return self._send(500, {"error": "No se pudo copiar"})
        if self.path == "/api/token":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            return self._send(200, {"token": keychain.ensure_gateway_token()})
        if self.path == "/api/agents/connect":
            if not self._session_ok():
                return self._send(403, {"error": "Sesión local requerida"})
            try:
                import connect_agents
                return self._send(200, connect_agents.main())
            except Exception:
                return self._send(500, {"error": "No se pudieron conectar los agentes"})
        if self.path == "/v1/models":
            if not self._bearer_ok():
                return self._send(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
            data = [{"id": entry["alias"], "object": "model",
                     "owned_by": entry["provider"], "name": entry["name"]}
                    for entry in INDEX.values()]
            return self._send(200, {"object": "list", "data": data})
        return self._send(404, {"error": "Not found"})

    def _read_json(self, limit=2_000_000):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = -1
        if not 0 < size <= limit:
            raise ValueError("invalid size")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("incomplete body")
        return json.loads(data)

    def do_POST(self):
        self._payload = None
        if self.path == "/api/token/copy":
            if not self._session_ok() or self.headers.get("X-Selva-Request") != "1":
                return self._send(403, {"error": "Solicitud local no autorizada"})
            token = keychain.ensure_gateway_token()
            script = 'set the clipboard to "' + token.replace('"', '') + '"'
            try:
                subprocess.run(["osascript", "-e", script], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._send(200, {"ok": True})
            except Exception:
                return self._send(500, {"error": "No se pudo copiar"})
        if self.path == "/api/agents/connect":
            if not self._session_ok() or self.headers.get("X-Selva-Request") != "1":
                return self._send(403, {"error": "Solicitud local no autorizada"})
            try:
                import connect_agents
                return self._send(200, connect_agents.connect_all())
            except Exception:
                return self._send(500, {"error": "No se pudieron conectar los agentes"})
        if self.path == "/v1/chat/completions":
            if not self._host_ok():
                return self._send(403, {"error": "Host no permitido"})
            if not self._bearer_ok():
                return self._send(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._send(415, {"error": "Formato no permitido"})
            try:
                payload = self._read_json()
            except (ValueError, UnicodeError):
                return self._send(400, {"error": "JSON inválido"})
            if not isinstance(payload, dict):
                return self._send(400, {"error": "JSON inválido"})
            return self._chat(payload)
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if (not self._host_ok() or not self._session_ok()
                or self.headers.get("X-Selva-Request") != "1"
                or self.headers.get("Origin", origin) != origin):
            return self._send(403, {"error": "Solicitud local no autorizada"})
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(415, {"error": "Formato no permitido"})
        payload = getattr(self, "_payload", None)
        if payload is None:
            try:
                payload = self._read_json()
            except (ValueError, UnicodeError):
                return self._send(400, {"error": "JSON inválido"})
        if not isinstance(payload, dict):
            return self._send(400, {"error": "JSON inválido"})
        if self.path == "/api/detect-models":
            try:
                provider_id = str(payload.get("provider") or "").strip().lower()
                existing = []
                if provider_id in CATALOG["providers"]:
                    existing = list(CATALOG["providers"][provider_id]["models"])
                result = detect.discover(payload.get("base_url"), payload.get("key"), existing)
            except ValueError as error:
                return self._send(400, {"error": str(error), "error_code": "detect_failed"})
            return self._send(200, result)

        if self.path == "/api/keys":
            provider, secret = payload.get("provider"), payload.get("key")
            if not isinstance(provider, str) or provider not in CATALOG["providers"]:
                return self._send(400, {"error": "Proveedor desconocido"})
            if not isinstance(secret, str) or not secret.strip():
                return self._send(400, {"error": "Clave vacía"})
            try:
                keychain.put(provider, secret.strip())
            except Exception:
                return self._send(500, {"error": "No se pudo guardar en el Llavero"})
            return self._send(200, {"ok": True})
        if self.path == "/api/health/check":
            model = payload.get("model") or {}
            provider_id, model_id = model.get("provider"), model.get("id")
            provider = CATALOG["providers"].get(provider_id)
            if not provider or model_id not in provider["models"]:
                return self._send(400, {"error": "Modelo desconocido"})
            key = keychain.get(provider_id)
            if not key:
                return self._send(409, {"error": "Falta la clave del proveedor"})
            return self._send(200, health.check_model(provider_id, model_id, provider, key))
        if self.path == "/api/discover":
            return self._send(200, control.discover_free())
        if self.path == "/api/providers":
            try:
                provider_id, provider = control.validate_provider(payload)
            except ValueError as error:
                return self._send(400, {"error": str(error)})
            CATALOG["providers"][provider_id] = provider
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True, "provider": provider_id})
        if self.path == "/api/models":
            provider_id = payload.get("provider")
            model = payload.get("model")
            if provider_id not in CATALOG["providers"] or not isinstance(model, dict):
                return self._send(400, {"error": "Proveedor desconocido", "error_code": "provider_unknown"})
            model_id = str(model.get("id", "")).strip()
            if not model_id or len(model_id) > 200:
                return self._send(400, {"error": "Modelo inválido"})
            context = model.get("context")
            if context is not None and (not isinstance(context, int) or context <= 0):
                return self._send(400, {"error": "Contexto inválido"})
            CATALOG["providers"][provider_id]["models"][model_id] = {
                "name": str(model.get("name") or model_id)[:160], "context": context}
            control.save_catalog(CATALOG)
            reload_catalog()
            return self._send(200, {"ok": True})
        if self.path == "/api/keys/delete":
            provider = payload.get("provider")
            if not isinstance(provider, str) or provider not in CATALOG["providers"]:
                return self._send(400, {"error": "Proveedor desconocido"})
            keychain.delete(provider)
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "Not found"})

    def _chat(self, payload):
        entry = resolve_model(payload.get("model"))
        if not entry:
            return self._send(404, {"error": {"message": "Model not found", "type": "invalid_request_error"}})
        key = provider_key(entry["provider"])
        if not key:
            return self._send(503, {"error": {"message": "Provider key missing", "type": "provider_key_missing",
                                              "code": "provider_key_missing"}})
        try:
            body = sanitize(payload, entry["model_id"])
        except (ValueError, TypeError, KeyError) as error:
            return self._send(400, {"error": {"message": str(error), "type": "invalid_request_error"}})
        streaming = body.get("stream") is True
        request = Request(entry["base_url"] + "/chat/completions",
                          data=json.dumps(body).encode(),
                          headers={"Authorization": "Bearer " + key,
                                   "Content-Type": "application/json",
                                   "User-Agent": "SelvaAPI/1.0",
                                   "Accept": "text/event-stream" if streaming else "application/json"})
        try:
            with urlopen(request, timeout=300) as response:
                if streaming:
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "text/event-stream"))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    while True:
                        chunk = response.read(8192)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    return
                raw = response.read(8_000_000)
                return self._send(response.status, raw)
        except HTTPError as error:
            raw = error.read(65536)
            return self._send(error.code, raw)
        except (URLError, TimeoutError, OSError):
            return self._send(502, {"error": {"message": "Upstream failed", "type": "upstream_error"}})


def make_server(port=PORT):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.sessions = []
    server.session_lock = threading.Lock()
    server.daemon_threads = True
    return server


def main():
    server = make_server()
    health.start_background_check(CATALOG, keychain.get)
    print(f"Selva API: http://127.0.0.1:{server.server_port}")
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
