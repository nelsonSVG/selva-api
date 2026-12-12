import http.client
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import keychain


class StubUpstream(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        StubUpstream.calls.append({"auth": self.headers.get("Authorization"), "body": body})
        payload = json.dumps({"choices": [{"message": {"role": "assistant", "content": "OK"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), StubUpstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        cls.upstream_url = f"http://127.0.0.1:{cls.upstream.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.upstream.shutdown()
        cls.upstream.server_close()

    def setUp(self):
        StubUpstream.calls.clear()
        self.saved = (server.INDEX, server.BY_MODEL, server.CATALOG)
        entry = {
            "alias": "stub/model", "provider": "stub", "provider_name": "Stub",
            "model_id": "model", "base_url": self.upstream_url, "name": "Stub Model",
            "context": 1000,
        }
        server.INDEX = {"stub/model": entry}
        server.BY_MODEL = {"model": [entry]}
        server.CATALOG = {"providers": {"stub": {"name": "Stub", "base_url": self.upstream_url,
                                                  "models": {"model": {"name": "Stub Model", "context": 1000}}}}}
        self.patches = [
            patch.object(keychain, "get", side_effect=lambda p: "synthetic-key" if p == "stub" else None),
            patch.object(keychain, "put"),
            patch.object(keychain, "delete"),
            patch.object(keychain, "ensure_gateway_token", return_value="test-token"),
        ]
        for item in self.patches:
            item.start()
        self.server = server.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.host = "127.0.0.1"
        self.port = self.server.server_port
        self.cookie = None

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for item in self.patches:
            item.stop()
        server.INDEX, server.BY_MODEL, server.CATALOG = self.saved

    def request(self, method, path, body=None, headers=None, auth=False):
        conn = http.client.HTTPConnection(self.host, self.port)
        request_headers = {"Host": f"{self.host}:{self.port}"}
        if self.cookie:
            request_headers["Cookie"] = self.cookie
        if auth:
            request_headers["Authorization"] = "Bearer test-token"
        request_headers.update(headers or {})
        payload = None if body is None else json.dumps(body)
        if payload is not None:
            request_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, payload, request_headers)
        response = conn.getresponse()
        data = response.read()
        set_cookie = response.getheader("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";")[0]
        conn.close()
        return response.status, data

    def session_headers(self):
        self.request("GET", "/")
        return {"Cookie": self.cookie, "X-Selva-Request": "1",
                "Content-Type": "application/json",
                "Origin": f"http://{self.host}:{self.port}"}

    def test_panel_and_state_require_local_session(self):
        status, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertTrue(self.cookie)
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertNotIn(b"synthetic-key", data)
        self.assertEqual(json.loads(data)["providers"][0]["id"], "stub")

    def test_state_without_session_is_rejected(self):
        self.cookie = None
        status, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 403)

    def test_key_save_requires_csrf_and_never_echoes_secret(self):
        body = {"provider": "stub", "key": "synthetic-key-2"}
        status, _ = self.request("POST", "/api/keys", body, {
            "Origin": f"http://{self.host}:{self.port}", "Content-Type": "application/json"})
        self.assertEqual(status, 403)
        headers = self.session_headers()
        status, data = self.request("POST", "/api/keys", body, headers)
        self.assertEqual(status, 200)
        self.assertNotIn(b"synthetic-key-2", data)
        keychain.put.assert_called_with("stub", "synthetic-key-2")

    def test_models_require_bearer(self):
        status, _ = self.request("GET", "/v1/models")
        self.assertEqual(status, 401)
        status, data = self.request("GET", "/v1/models", auth=True)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["data"][0]["id"], "stub/model")

    def test_chat_proxies_and_rewrites_model(self):
        headers = self.session_headers()
        status, data = self.request("POST", "/v1/chat/completions", {
            "model": "stub/model", "messages": [{"role": "user", "content": "hi"}],
        }, headers, auth=True)
        self.assertEqual(status, 200)
        self.assertEqual(StubUpstream.calls[0]["auth"], "Bearer synthetic-key")
        self.assertEqual(StubUpstream.calls[0]["body"]["model"], "model")

    def test_unknown_model_is_404(self):
        headers = self.session_headers()
        status, _ = self.request("POST", "/v1/chat/completions", {
            "model": "missing", "messages": [{"role": "user", "content": "hi"}],
        }, headers, auth=True)
        self.assertEqual(status, 404)

    def test_empty_tools_are_removed(self):
        headers = self.session_headers()
        status, _ = self.request("POST", "/v1/chat/completions", {
            "model": "stub/model", "messages": [{"role": "user", "content": "hi"}],
            "tools": [], "tool_choice": "auto",
        }, headers, auth=True)
        self.assertEqual(status, 200)
        self.assertNotIn("tools", StubUpstream.calls[0]["body"])


class KeychainTests(unittest.TestCase):
    def test_put_sends_secret_on_stdin_not_argv(self):
        captured = {}

        class Result:
            returncode = 0

        def fake_run(args, **kwargs):
            captured["args"] = args
            captured["input"] = kwargs.get("input")
            return Result()

        with patch.object(keychain.subprocess, "run", side_effect=fake_run):
            keychain.put("stub", "secret-value")
        self.assertNotIn("secret-value", " ".join(captured["args"]))
        self.assertIn("secret-value", captured["input"])

    def test_get_returns_none_when_missing(self):
        class Result:
            returncode = 44
            stdout = ""

        with patch.object(keychain.subprocess, "run", return_value=Result()):
            self.assertIsNone(keychain.get("stub"))


if __name__ == "__main__":
    unittest.main()
