"""Local, opt-in ChatGPT plan. Never participates in automatic routing."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
import uuid

ISSUER = "https://auth.openai.com"
AUTH = ISSUER + "/api/accounts"
RESOURCE = "https://api.openai.com/v1"
USE = "chatgpt.tokens.use.direct"
STORE = Path.home() / ".config/svgvisual/selva/chatgpt.session"
SERVICE = "com.svgvisual.selva-api.chatgpt"
LOCK = threading.RLock()
_pending = None
_cipher = None


class LimitReached(Exception):
    """The plan's usage limit is exhausted; retry later, do not retry now."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _http(url, *, form=None, access=None, body=None):
    headers = {}
    data = None
    if form:
        data = urlencode(form).encode()
    if access:
        headers["Authorization"] = "Bearer " + access
    if body:
        headers.update({"Content-Type": "application/json", "Accept": "text/event-stream"})
        data = json.dumps(body).encode()
    response = build_opener(NoRedirect()).open(Request(url, data, headers), timeout=180 if body else 20)
    if body:
        return response
    with response:
        return json.loads(response.read(4_000_000) or b"{}")


def _vault():
    global _cipher
    if _cipher is None:
        if sys.platform != "darwin":
            raise RuntimeError("macOS required")
        from cryptography.fernet import Fernet
        result = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", SERVICE,
                                 "-a", "session", "-w"], capture_output=True)
        key = result.stdout.strip()
        if result.returncode == 44 and not STORE.exists():
            key = Fernet.generate_key()
            line = f'add-generic-password -s {SERVICE} -a session -w "{key.decode()}"\n'
            subprocess.run(["/usr/bin/security", "-i"], input=line.encode(), capture_output=True, check=True)
            check = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", SERVICE,
                                    "-a", "session", "-w"], capture_output=True, check=True)
            if not hmac.compare_digest(key, check.stdout.strip()):
                raise RuntimeError("Keychain unavailable")
        _cipher = Fernet(key)
    return _cipher


def _load():
    if not STORE.exists():
        return {}
    return json.loads(_vault().decrypt(STORE.read_bytes()))


def _save(record):
    STORE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    encrypted = _vault().encrypt(json.dumps(record).encode())
    fd, path = tempfile.mkstemp(dir=STORE.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(encrypted)
        os.replace(path, STORE)
    finally:
        Path(path).unlink(missing_ok=True)


def _granted(record):
    return bool(record.get("access_token") and USE in record.get("scope", "").split())


def available():
    try:
        record = _load()
        return record.get("models", []) if _granted(record) else []
    except Exception:
        return []


def status():
    record = _load()
    return {"connected": _granted(record), "signed_in": bool(record.get("access_token")),
            "pending": bool(_pending and _pending["until"] > time.monotonic()),
            "models": [m["name"] for m in available()]}


def start(port):
    global _pending
    with LOCK:
        record = _load()
        if "host" not in record:
            record["host"] = uuid.uuid4().urn
            _save(record)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        _pending = {"state":secrets.token_urlsafe(32), "nonce":secrets.token_urlsafe(32),
                    "verifier":verifier, "until":time.monotonic()+600, "client":record.get("client_id"),
                    "uri":f"http://127.0.0.1:{port}/auth/callback"}
        params = dict(client_id=record.get("client_id") or "dynamic_agent_client",
                      response_type="code", redirect_uri=_pending["uri"], resource=RESOURCE,
                      scope="openid profile email offline_access resource.invoke " + USE,
                      state=_pending["state"], nonce=_pending["nonce"], ext_agent_host_id=record["host"],
                      code_challenge=challenge, code_challenge_method="S256")
        if not _pending["client"]:
            params["agent_name_hint"] = "Selva API"
        elif not _granted(record):
            params["prompt"] = "consent"
        # No access tokens, account hints or refresh tokens in the launch URL.
        subprocess.run(["/usr/bin/open", AUTH + "/authorize?" + urlencode(params)],
                       capture_output=True, check=True, timeout=10)
        return _pending["uri"]


def _identity(token, client, nonce):
    import jwt
    header = jwt.get_unverified_header(token)
    if header["alg"] != "RS256":
        raise ValueError()
    keys = _http(ISSUER + "/.well-known/jwks.json")["keys"]
    jwk = next(k for k in keys if k["kid"] == header["kid"] and k["kty"] == "RSA" and k.get("use","sig") == "sig")
    claims = jwt.decode(token, jwt.PyJWK.from_dict(jwk).key, algorithms=["RS256"], issuer=ISSUER,
                        audience=client, options={"require":["exp","iss","sub","aud","nonce"]})
    if not hmac.compare_digest(claims["nonce"], nonce) or claims.get("azp", client) != client:
        raise ValueError()
    return claims["sub"]


def _tokens(record, data):
    if not data.get("access_token") or data.get("token_type","").lower() != "bearer":
        raise ValueError()
    for k in ("access_token", "refresh_token", "scope"):
        if k in data:
            record[k] = data[k]
    record["expires"] = time.time() + int(data["expires_in"])
    if not _granted(record):
        record.pop("models", None)
    _save(record)


def callback(query):
    global _pending
    args = parse_qs(query, max_num_fields=20)
    with LOCK:
        attempt = _pending
        if not attempt or args.get("state") != [attempt["state"]]:
            raise ValueError()
        _pending = None
        if time.monotonic() >= attempt["until"] or "error" in args or len(args.get("code",[])) != 1:
            raise ValueError()
        client = args.get("client_id", [attempt["client"]])[0]
        if not client or (attempt["client"] and client != attempt["client"]):
            raise ValueError()
        data = _http(AUTH + "/oauth/token", form=dict(grant_type="authorization_code",
                     client_id=client, code=args["code"][0], redirect_uri=attempt["uri"],
                     code_verifier=attempt["verifier"], resource=RESOURCE))
        sub = _identity(data["id_token"], client, attempt["nonce"])
        old = _load()
        if old.get("sub", sub) != sub:
            raise ValueError()
        record = {"host":old["host"], "client_id":client, "sub":sub}
        _tokens(record, data)
        if _granted(record):
            sync()
        return _granted(record)


def _access():
    with LOCK:
        record = _load()
        if not _granted(record):
            raise PermissionError()
        if record["expires"] <= time.time()+45:
            if not record.get("refresh_token"):
                raise PermissionError()
            data = _http(AUTH + "/oauth/token", form=dict(grant_type="refresh_token",
                         client_id=record["client_id"], refresh_token=record["refresh_token"], resource=RESOURCE))
            _tokens(record, data)
            if not _granted(record):
                raise PermissionError()
        return record["access_token"]


def disconnect():
    global _pending
    with LOCK:
        _pending = None
        record = _load()
        confirmed = False
        try:
            if record.get("refresh_token"):
                _http(AUTH + "/oauth/revoke", form=dict(token=record["refresh_token"],
                      token_type_hint="refresh_token", client_id=record["client_id"]))
                confirmed = True
        except Exception:
            pass
        _save({k:record[k] for k in ("host","client_id","sub") if k in record})
        return confirmed


def catalog(data):
    result = []
    for m in data["models"]:
        slug = m.get("slug","")
        if m.get("visibility") != "list" or not re.fullmatch(r"[\w.-]+", slug, re.ASCII):
            continue
        ctx = m.get("context_window") or m.get("context_length")
        ctx = ctx if type(ctx) is int and ctx > 0 else None
        modalities = [k for k in ("text","image") if k in (m.get("input_modalities") or [])]
        name = "[SUSCRIPCIÓN] " + (m.get("display_name") or slug) + " | ChatGPT"
        name += f" | Ctx {ctx:,}" if ctx else " | Ctx sin confirmar"
        result.append({"id":"chatgpt/"+slug,"name":name,"context":ctx or 8192,
                       "declared_context":ctx, "pricing":"subscription",
                       "capabilities":{"modalities":modalities}})
    return result


def sync():
    with LOCK:
        models = catalog(_http(RESOURCE + "/models", access=_access()))
        _save({**_load(), "models":models})


def request_body(payload):
    alias = payload["model"]
    if alias not in {m["id"] for m in available()}:
        raise ValueError("Unavailable model")
    items = []
    for msg in payload["messages"]:
        role = msg["role"]
        content = msg.get("content")
        if role == "tool":
            items.append({"type":"function_call_output", "call_id":msg["tool_call_id"],
                          "output":content if isinstance(content,str) else json.dumps(content)})
            continue
        if role not in ("system","developer","user","assistant"):
            raise ValueError()
        if isinstance(content, list):
            parts = []
            for part in content:
                if part["type"] == "text":
                    parts.append({"type":"output_text" if role=="assistant" else "input_text","text":part["text"]})
                elif role=="user" and part["type"]=="image_url":
                    parts.append({"type":"input_image","image_url":part["image_url"]["url"]})
                else:
                    raise ValueError()
            content = parts
        if content:
            items.append({"role":"developer" if role=="system" else role,"content":content})
        for call in msg.get("tool_calls") or []:
            fn = call["function"]
            items.append({"type":"function_call","namespace":"selva","call_id":call["id"],
                          "name":fn["name"],"arguments":fn["arguments"]})
    if not items:
        raise ValueError()
    body = {"model":alias.split("/",1)[1],"input":items,"store":False,"stream":True}
    tools = []
    for tool in payload.get("tools") or []:
        if tool["type"] != "function":
            raise ValueError()
        fn = tool["function"]
        tools.append({"type":"function","name":fn["name"],"description":fn.get("description") or "",
                      "parameters":fn.get("parameters") or {"type":"object","properties":{}},"strict":False})
    if tools:
        body["tools"] = [{"type":"namespace","name":"selva","description":"Local agent functions","tools":tools}]
        choice = payload.get("tool_choice")
        if isinstance(choice,dict):
            choice = {"type":"function","namespace":"selva","name":choice["function"]["name"]}
        if choice:
            body["tool_choice"] = choice
    return body


def infer(payload):
    body = request_body(payload)
    return _http(RESOURCE + "/responses", access=_access(), body=body)


def chunks(lines, alias):
    base = {"id":"chatcmpl-"+secrets.token_hex(12),"object":"chat.completion.chunk",
            "created":int(time.time()),"model":alias}
    def frame(delta, finish=None):
        return {**base, "choices":[{"index":0,"delta":delta,"finish_reason":finish}]}
    sent_text = False
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        event = json.loads(line[5:])
        kind = event.get("type")
        if kind == "response.output_text.delta":
            sent_text = True
            yield frame({"content":event["delta"]})
        elif kind in ("error","response.failed","response.incomplete"):
            detail = json.dumps(event).lower()
            if "usage limit" in detail or "rate limit" in detail or "too many requests" in detail:
                raise LimitReached("Usage limit")
            raise ValueError("Incomplete Responses stream")
        elif kind == "response.completed":
            response = event["response"]
            calls = []
            for item in response["output"]:
                if item["type"] == "function_call":
                    calls.append({"index":len(calls),"id":item["call_id"],"type":"function",
                                  "function":{"name":item["name"],"arguments":item["arguments"]}})
                if item["type"] == "message":
                    for part in item["content"]:
                        if part["type"]=="output_text" and not sent_text:
                            yield frame({"content":part["text"]})
                        elif part["type"]=="refusal":
                            yield frame({"content":part["refusal"]})
            if calls:
                yield frame({"tool_calls":calls})
            usage = response.get("usage") or {}
            yield {**frame({}, "tool_calls" if calls else "stop"),
                   "usage":{"prompt_tokens":usage.get("input_tokens",0),
                            "completion_tokens":usage.get("output_tokens",0),
                            "total_tokens":usage.get("total_tokens",0)}}
            return
    raise ValueError("Missing response.completed")


def collect(stream):
    text = []
    message = {"role":"assistant"}
    for chunk in stream:
        choice = chunk["choices"][0]
        delta = choice["delta"]
        if "content" in delta:
            text.append(delta["content"])
        if "tool_calls" in delta:
            message["tool_calls"] = [{k:v for k,v in c.items() if k!="index"} for c in delta["tool_calls"]]
    message["content"] = "".join(text) or None
    return {**chunk,"object":"chat.completion",
            "choices":[{"index":0,"message":message,"finish_reason":choice["finish_reason"]}]}
