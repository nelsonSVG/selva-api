import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import connect_agents
import control
import detect
import discover_radar
import hardware
import health
import keychain
import logos
import routing
import server


class StubUpstream(BaseHTTPRequestHandler):
    calls = []
    status_sequence = []
    stream_chunks = None

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        StubUpstream.calls.append({"auth": self.headers.get("Authorization"), "body": body})
        code = StubUpstream.status_sequence.pop(0) if StubUpstream.status_sequence else 200
        if code != 200:
            err = json.dumps({"error": {"message": f"upstream {code}"}}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return
        if body.get("stream") and StubUpstream.stream_chunks is not None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for line in StubUpstream.stream_chunks:
                self.wfile.write((line + "\n").encode())
                self.wfile.flush()
            return
        payload = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        }).encode()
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
        StubUpstream.status_sequence.clear()
        StubUpstream.stream_chunks = None
        health._cooldowns.clear()
        health._last_routes.clear()
        self.saved = (server.INDEX, server.BY_MODEL, server.CATALOG, control.CATALOG_PATH, server.CATALOG_PATH, health.STATE_PATH)
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_catalog = Path(self.tmp_dir.name) / "catalog.json"
        health.STATE_PATH = Path(self.tmp_dir.name) / "health.json"
        initial = {
            "providers": {
                "stub": {
                    "name": "Stub",
                    "base_url": self.upstream_url,
                    "models": {
                        "model": {"name": "Stub Model", "context": 128000, "pricing": "free", "workflows": ["agentic", "vibecoding"]},
                    },
                },
                "backup": {
                    "name": "Backup",
                    "base_url": self.upstream_url,
                    "models": {
                        "fallback-model": {"name": "Fallback Model", "context": 262144, "pricing": "free", "workflows": ["agentic"]},
                    },
                },
            }
        }
        tmp_catalog.write_text(json.dumps(initial))
        control.CATALOG_PATH = tmp_catalog
        server.CATALOG_PATH = tmp_catalog
        server.CATALOG = initial
        server.INDEX, server.BY_MODEL = server.build_index(initial)
        self.patches = [
            patch.object(keychain, "get", side_effect=lambda p: "synthetic-key" if p in ("stub", "backup") else None),
            patch.object(keychain, "get_keys", side_effect=lambda p: ["synthetic-key", "backup-key"] if p == "stub" else (["backup-prov-key"] if p == "backup" else [])),
            patch.object(keychain, "key_hints", side_effect=lambda p: [{"index": 0, "hint": "synt…-key", "primary": True}] if p in ("stub", "backup") else []),
            patch.object(keychain, "put"),
            patch.object(keychain, "add_key", return_value=2),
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
        server.INDEX, server.BY_MODEL, server.CATALOG, control.CATALOG_PATH, server.CATALOG_PATH, health.STATE_PATH = self.saved
        self.tmp_dir.cleanup()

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
        content_type = response.getheader("Content-Type")
        selva_route = response.getheader("X-Selva-Route")
        conn.close()
        return response.status, data, content_type, selva_route

    def session_headers(self):
        self.request("GET", "/")
        return {
            "Cookie": self.cookie,
            "X-Selva-Request": "1",
            "Content-Type": "application/json",
            "Origin": f"http://{self.host}:{self.port}",
        }

    def test_panel_and_state_require_local_session(self):
        status, _, _, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertTrue(self.cookie)
        status, data, _, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertNotIn(b"synthetic-key", data)
        parsed = json.loads(data)
        self.assertEqual(parsed["providers"][0]["id"], "stub")
        self.assertEqual(len(parsed["virtual_routes"]), 7)
        self.assertTrue(len(parsed["workflow_guide"]) >= 6)
        self.assertIn("selva/auto-visual", [r["alias"] for r in parsed["virtual_routes"]])

    def test_state_without_session_is_rejected(self):
        self.cookie = None
        status, _, _, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 403)

    def test_key_save_requires_csrf_and_never_echoes_secret(self):
        body = {"provider": "stub", "key": "synthetic-key-2"}
        status, _, _, _ = self.request("POST", "/api/keys", body, {
            "Origin": f"http://{self.host}:{self.port}", "Content-Type": "application/json",
        })
        self.assertEqual(status, 403)
        headers = self.session_headers()
        status, data, _, _ = self.request("POST", "/api/keys", body, headers)
        self.assertEqual(status, 200)
        self.assertNotIn(b"synthetic-key-2", data)
        keychain.put.assert_called_with("stub", "synthetic-key-2")

    def test_backup_key_append_mode(self):
        headers = self.session_headers()
        status, data, _, _ = self.request("POST", "/api/keys", {
            "provider": "stub", "key": "second-key-abc", "mode": "append",
        }, headers)
        self.assertEqual(status, 200)
        self.assertNotIn(b"second-key-abc", data)
        keychain.add_key.assert_called_with("stub", "second-key-abc")

    def test_models_include_virtual_routes_and_require_bearer(self):
        status, _, _, _ = self.request("GET", "/v1/models")
        self.assertEqual(status, 401)
        status, data, _, _ = self.request("GET", "/v1/models", auth=True)
        self.assertEqual(status, 200)
        ids = [m["id"] for m in json.loads(data)["data"]]
        self.assertIn("selva/auto-agentic", ids)
        self.assertIn("stub/model", ids)

    def test_chatgpt_panel_needs_session_and_csrf(self):
        path = "/api/chatgpt/status"
        self.assertEqual(self.request("POST",path,{})[0],403)
        headers = self.session_headers()
        self.assertEqual(self.request("POST",path,{})[0],403)
        with patch.object(server.plan,"_load",return_value={}):
            status,data,_,_ = self.request("POST",path,{},headers)
        self.assertEqual(status,200)
        self.assertFalse(json.loads(data)["connected"])

    def test_chatgpt_completed_tool_and_no_fallback(self):
        import io
        body = {"model":"chatgpt/example","messages":[{"role":"user","content":"hi"}]}
        event = {"type":"response.completed","response":{"output":[
            {"type":"function_call","name":"read","arguments":"{}","call_id":"one"}]}}
        with patch.object(server.plan,"infer",return_value=io.BytesIO(b"data: "+json.dumps(event).encode())):
            status,data,_,route = self.request("POST","/v1/chat/completions",body,auth=True)
        self.assertEqual((status,route),(200,"chatgpt/example"))
        self.assertEqual(json.loads(data)["choices"][0]["message"]["tool_calls"][0]["id"],"one")
        with patch.object(server.plan,"infer",side_effect=PermissionError()):
            self.assertEqual(self.request("POST","/v1/chat/completions",body,auth=True)[0],401)
        self.assertFalse(StubUpstream.calls)

    def test_models_expose_provider_reasoning_metadata(self):
        server.INDEX["stub/model"]["reasoning"] = {"supported": True, "efforts": {"low": "low", "high": "high"}}
        status, data, _, _ = self.request("GET", "/v1/models", auth=True)
        model = next(item for item in json.loads(data)["data"] if item["id"] == "stub/model")
        self.assertEqual(status, 200)
        self.assertEqual(model["reasoningEfforts"], {"low": "low", "high": "high"})
        self.assertEqual(model["context_length"], 128000)

    def test_chat_proxies_and_rewrites_model(self):
        headers = self.session_headers()
        status, _, _, route = self.request("POST", "/v1/chat/completions", {
            "model": "stub/model", "messages": [{"role": "user", "content": "hi"}],
        }, headers, auth=True)
        self.assertEqual(status, 200)
        self.assertEqual(route, "stub/model")
        self.assertEqual(StubUpstream.calls[0]["auth"], "Bearer synthetic-key")
        self.assertEqual(StubUpstream.calls[0]["body"]["model"], "model")

    def test_virtual_route_and_key_failover_on_429(self):
        StubUpstream.status_sequence = [429, 200]
        status, _, _, route = self.request("POST", "/v1/chat/completions", {
            "model": "selva/auto-agentic", "messages": [{"role": "user", "content": "hello"}],
        }, auth=True)
        self.assertEqual(status, 200)
        self.assertEqual(len(StubUpstream.calls), 2)
        self.assertIn(route, ("stub/model", "backup/fallback-model"))

    def test_virtual_route_survives_provider_404(self):
        # Un proveedor puede devolver 404 para un modelo que en otra cuenta
        # existe (slug sin acceso, function no encontrada). Ese 404 no puede
        # cortar el failover: se prueba el siguiente candidato.
        StubUpstream.status_sequence = [404, 200]
        status, _, _, route = self.request("POST", "/v1/chat/completions", {
            "model": "selva/auto-agentic", "messages": [{"role": "user", "content": "hello"}],
        }, auth=True)
        self.assertEqual(status, 200)
        self.assertEqual(len(StubUpstream.calls), 2)
        self.assertIn(route, ("stub/model", "backup/fallback-model"))

    def test_anthropic_messages_endpoint_non_streaming(self):
        status, data, _, _ = self.request("POST", "/v1/messages", {
            "model": "selva/auto-agentic",
            "system": "Be terse",
            "max_tokens": 128,
            "messages": [{"role": "user", "content": [{"type": "text", "text": "ping"}]}],
        }, headers={"x-api-key": "test-token"})
        self.assertEqual(status, 200)
        parsed = json.loads(data)
        self.assertEqual(parsed["type"], "message")
        self.assertEqual(parsed["content"][0]["text"], "OK")
        self.assertEqual(StubUpstream.calls[0]["body"]["messages"][0]["role"], "system")

    def test_anthropic_messages_streaming(self):
        StubUpstream.stream_chunks = [
            'data: {"choices":[{"delta":{"content":"Hola"}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":3}}',
            'data: [DONE]',
        ]
        status, data, ctype, _ = self.request("POST", "/v1/messages", {
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 64,
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        }, headers={"x-api-key": "test-token"})
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", ctype)
        self.assertIn(b"event: message_start", data)
        self.assertIn(b"event: content_block_delta", data)
        self.assertIn(b"Hola", data)
        self.assertIn(b"event: message_stop", data)

    def test_unknown_model_is_404(self):
        headers = self.session_headers()
        status, _, _, _ = self.request("POST", "/v1/chat/completions", {
            "model": "missing", "messages": [{"role": "user", "content": "hi"}],
        }, headers, auth=True)
        self.assertEqual(status, 404)

    def test_empty_tools_are_removed(self):
        headers = self.session_headers()
        status, _, _, _ = self.request("POST", "/v1/chat/completions", {
            "model": "stub/model", "messages": [{"role": "user", "content": "hi"}],
            "tools": [], "tool_choice": "auto",
        }, headers, auth=True)
        self.assertEqual(status, 200)
        self.assertNotIn("tools", StubUpstream.calls[0]["body"])

    def test_brand_logo_serves_exact_png_mime_type(self):
        status, data, ctype, _ = self.request("GET", "/brand-logo/deepseek%2Fdeepseek-r1%3Afree")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "image/png")
        self.assertTrue(data.startswith(b"\x89PNG"))

    def test_favicon_provider_and_all_7_agent_logos_serve_valid_assets(self):
        status, data, ctype, _ = self.request("GET", "/favicon.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", ctype)
        self.assertIn(b"<svg", data)
        for agent_id in ("opencode", "kilo", "zcode", "dsh", "codex", "claude", "antigravity"):
            st, payload, actype, _ = self.request("GET", f"/agent-logo/{agent_id}.svg")
            self.assertEqual(st, 200)
            self.assertTrue(actype.startswith("image/"))
            self.assertGreater(len(payload), 80)
        for pid in ("cloudflare", "huggingface", "opencode", "cheaperinference", "runcomputer", "fortytwo", "groq", "nvidia"):
            st, payload, pctype, _ = self.request("GET", f"/logo/{pid}.svg")
            self.assertEqual(st, 200)
            self.assertTrue(pctype.startswith("image/"))
            self.assertGreater(len(payload), 80)

    def test_add_and_delete_model(self):
        headers = self.session_headers()
        status, _, _, _ = self.request("POST", "/api/models", {
            "provider": "stub",
            "model": {"id": "extra-model", "name": "Extra Model", "context": 64000},
        }, headers)
        self.assertEqual(status, 200)
        self.assertIn("stub/extra-model", server.INDEX)
        status, _, _, _ = self.request("POST", "/api/models/delete", {
            "provider": "stub",
            "id": "extra-model",
        }, headers)
        self.assertEqual(status, 200)
        self.assertNotIn("stub/extra-model", server.INDEX)

    def test_ssrf_blocks_loopback_and_metadata_urls(self):
        for bad_url in ("https://127.0.0.1/v1", "https://localhost/v1", "https://169.254.169.254/latest", "http://api.example.com/v1"):
            with self.assertRaises(ValueError):
                detect.validate_public_https(bad_url)

    def test_official_logos_covers_and_monogram_fallback(self):
        st_ag, data_ag, ctype_ag, _ = self.request("GET", "/agent-logo/antigravity.svg")
        self.assertEqual(st_ag, 200)
        self.assertEqual(ctype_ag, "image/png")
        self.assertTrue(data_ag.startswith(b"\x89PNG"))

        for pid in ("cerebras", "sambanova", "github", "cohere", "together", "ollama"):
            st, data, ctype, _ = self.request("GET", f"/logo/{pid}.svg")
            self.assertEqual(st, 200)
            self.assertTrue(ctype.startswith("image/"))
            self.assertGreater(len(data), 100)

        st2, data2, ctype2, _ = self.request("GET", "/logo/custom-unknown.svg")
        self.assertEqual(st2, 200)
        self.assertIn("image/svg+xml", ctype2)
        self.assertIn(b"<svg", data2)

        st3, data3, ctype3, _ = self.request("GET", "/brand-logo/nonexistent-model-xyz?provider=stub")
        self.assertEqual(st3, 200)
        self.assertIn("image/svg+xml", ctype3)
        self.assertIn(b"<svg", data3)

        st_cov, cov_data, cov_type, _ = self.request("GET", "/covers/open_models.jpg")
        self.assertEqual(st_cov, 200)
        self.assertEqual(cov_type, "image/jpeg")
        self.assertTrue(cov_data.startswith(b"\xff\xd8"))
        st_bad_cov, _, _, _ = self.request("GET", "/covers/missing_cover.jpg")
        self.assertEqual(st_bad_cov, 404)

    def test_paid_models_excluded_by_default_and_ranked_after_free_when_enabled(self):
        headers = self.session_headers()
        status, _, _, _ = self.request("POST", "/api/providers", {
            "id": "paidprov",
            "name": "Paid Provider",
            "base_url": "https://api.deepseek.com/v1",
            "tier": "paid",
            "models": [{"id": "pro-coder", "name": "Pro Coder", "context": 200000, "pricing": "paid", "workflows": ["agentic"]}],
        }, headers)
        self.assertEqual(status, 200)

        with patch.object(keychain, "get_keys", side_effect=lambda p: ["k1"] if p in ("stub", "backup", "paidprov") else []):
            strict_candidates = routing.rank_candidates("selva/auto-agentic", server.INDEX, health, keychain.get_keys, allow_paid_fallback=False)
            self.assertNotIn("paidprov/pro-coder", [c["alias"] for c in strict_candidates])

            fallback_candidates = routing.rank_candidates("selva/auto-agentic", server.INDEX, health, keychain.get_keys, allow_paid_fallback=True)
            aliases = [c["alias"] for c in fallback_candidates]
            self.assertIn("paidprov/pro-coder", aliases)
            self.assertEqual(aliases[-1], "paidprov/pro-coder")

        st, resp, _, _ = self.request("POST", "/api/settings", {"allow_paid_fallback": True}, headers)
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(resp)["settings"]["allow_paid_fallback"])
        # The state endpoint caches for a few seconds; a settings change must
        # invalidate it so the UI never shows a stale routing policy.
        server._STATE_CACHE[1] = None
        _, st_data, _, _ = self.request("GET", "/api/state")
        self.assertTrue(json.loads(st_data)["settings"]["allow_paid_fallback"])

    def test_detect_classify_opencode_and_openrouter_free_vs_paid(self):
        self.assertEqual(detect.classify({"id": "deepseek-v4.1-flash-free"}, provider_id="opencode"), "GRATIS")
        self.assertEqual(detect.classify({"id": "claude-opus-4-6"}, provider_id="opencode"), "PAGO")
        self.assertEqual(detect.classify({"id": "nvidia/nemotron:free"}, provider_id="openrouter"), "GRATIS")
        self.assertEqual(detect.classify({"id": "openai/gpt-4o"}, provider_id="openrouter"), "PAGO")

    def test_discover_endpoint_returns_free_providers_mistral_verify_and_models(self):
        headers = self.session_headers()
        mock_oc = ([{
            "provider": "opencode", "provider_name": "OpenCode Zen", "base_url": "https://opencode.ai/zen/v1",
            "has_logo": True, "id": "flint-v1.1-free", "name": "Flint V1.1 Free", "context": 131072,
            "supports_tools": True, "workflows": ["agentic", "vibecoding"], "pricing": "free",
            "open_source": True, "is_new": True, "released_at": "2026-04-01", "sort_ts": 100.0,
            "source_label": "OpenCode Zen", "source": "https://opencode.ai/zen/v1/models",
        }], None)
        mock_or = ([{
            "provider": "openrouter", "provider_name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
            "has_logo": True, "id": "qwen/qwen3-coder:free", "name": "Qwen3 Coder", "context": 262144,
            "supports_tools": True, "workflows": ["agentic", "vibecoding"], "pricing": "free",
            "open_source": True, "is_new": True, "released_at": "2026-04-01", "sort_ts": 90.0,
            "source_label": "OpenRouter :free", "source": "https://openrouter.ai/api/v1/models",
        }], None)
        with patch.object(discover_radar, "_fetch_opencode_zen_free", return_value=mock_oc), \
             patch.object(discover_radar, "_fetch_openrouter_free", return_value=mock_or), \
             patch.object(discover_radar, "_fetch_huggingface_trending", return_value=([], None)):
            st, body, _, _ = self.request("GET", "/api/discover", headers=headers)
        self.assertEqual(st, 200)
        payload = json.loads(body)
        by_pid = {p["id"]: p for p in payload["providers"]}
        self.assertEqual(by_pid["cerebras"]["tier"], "free")
        self.assertEqual(by_pid["sambanova"]["tier"], "free")
        self.assertEqual(by_pid["mistral"]["tier"], "verify")
        self.assertGreaterEqual(len(by_pid["cerebras"]["offered_models"]), 2)
        self.assertIn("use_case", by_pid["cerebras"]["offered_models"][0])
        self.assertIn("opencode/flint-v1.1-free", [f"{c['provider']}/{c['id']}" for c in payload["candidates"]])

    def test_news_radar_parses_atom_strips_html_and_filters_unsafe_urls(self):
        sample_atom = b"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>OpenCode 0.15 release with tool calling</title>
            <link rel="alternate" href="https://github.com/anomalyco/opencode/releases/tag/v0.15"/>
            <updated>2026-04-02T12:00:00Z</updated>
            <summary type="html">&lt;p&gt;New &lt;b&gt;agent&lt;/b&gt; mode&lt;/p&gt;</summary>
          </entry>
          <entry>
            <title>Unsafe Link Should Drop</title>
            <link rel="alternate" href="javascript:alert(1)"/>
            <summary>Bad link</summary>
          </entry>
        </feed>"""
        parsed = discover_radar.parse_feed_xml(sample_atom, "OpenCode Releases", "coding_agents", limit=5)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["category"], "coding_agents")
        self.assertEqual(parsed[0]["summary"], "New agent mode")
        self.assertEqual(parsed[0]["url"], "https://github.com/anomalyco/opencode/releases/tag/v0.15")
        self.assertTrue(parsed[0]["fallback_image"].startswith("/covers/"))

        self.session_headers()
        discover_radar._NEWS_CACHE["ts"] = 0.0
        discover_radar._NEWS_CACHE["data"] = None
        with patch.object(discover_radar, "_fetch_opencode_zen_free", return_value=([{
            "provider": "opencode", "provider_name": "OpenCode Zen", "base_url": "https://opencode.ai/zen/v1",
            "id": "mimo-v2.6-flash-free", "name": "MiMo V2.6 Flash Free", "context": 262144,
            "workflows": ["vibecoding"], "released_at": "2026-04-02", "sort_ts": 100.0,
        }], None)), \
             patch.object(discover_radar, "_fetch_openrouter_free", return_value=([], None)), \
             patch.object(discover_radar, "_fetch_xml_feed", return_value=parsed):
            st, body, _, _ = self.request("GET", "/api/news?refresh=1")
        self.assertEqual(st, 200)
        news = json.loads(body)
        self.assertTrue(any(i.get("action_model", {}).get("id") == "mimo-v2.6-flash-free" for i in news["items"]))
        self.assertTrue(any(i["category"] == "budgets" for i in news["items"]))
        self.assertTrue(any(i["category"] == "github_builds" for i in news["items"]))
        self.assertTrue(any(i["category"] == "genai_marketing" for i in news["items"]))
        self.assertTrue(all(i.get("image") and i.get("fallback_image") for i in news["items"]))

    def test_hardware_analyzer_endpoints_and_local_ollama_routing_priority(self):
        recs_8 = hardware.recommend_local_models(ram_gb=8.0, unified_memory=True, vram_gb=None)
        by_id_8 = {m["id"]: m for m in recs_8["models"]}
        self.assertEqual(by_id_8["qwen3:4b"]["fit"], "optimal")
        self.assertEqual(by_id_8["qwen2.5-coder:14b"]["fit"], "too_heavy")

        recs_16 = hardware.recommend_local_models(ram_gb=16.0, unified_memory=True, vram_gb=None)
        by_id_16 = {m["id"]: m for m in recs_16["models"]}
        self.assertEqual(by_id_16["qwen2.5-coder:7b"]["fit"], "optimal")

        headers = self.session_headers()
        st, hw_body, _, _ = self.request("GET", "/api/hardware", headers=headers)
        self.assertEqual(st, 200)
        hw_data = json.loads(hw_body)
        self.assertIn("host", hw_data)
        self.assertTrue(len(hw_data["recommendation"]["presets"]) >= 4)

        st_sim, sim_body, _, _ = self.request("POST", "/api/hardware/recommend", {"ram_gb": 8, "unified_memory": True}, headers=headers)
        self.assertEqual(st_sim, 200)
        sim_data = json.loads(sim_body)
        self.assertEqual(sim_data["recommendation"]["ram_gb"], 8.0)

        st_bad, _, _, _ = self.request("POST", "/api/hardware/recommend", {"ram_gb": -4}, headers=headers)
        self.assertEqual(st_bad, 400)

        # Local runtime URL allowed only for ollama / lmstudio, blocked for remote IDs
        self.assertEqual(detect.validate_provider_url("http://127.0.0.1:11434/v1", "ollama"), "http://127.0.0.1:11434/v1")
        with self.assertRaises(ValueError):
            detect.validate_provider_url("http://127.0.0.1:11434/v1", "groq")

        # Register keyless local ollama provider and verify cloud APIs stay ranked ahead of it via /api/state (_key_list)
        st_add, _, _, _ = self.request("POST", "/api/providers", {
            "id": "ollama",
            "name": "Ollama Local",
            "base_url": "http://127.0.0.1:11434/v1",
            "tier": "local",
            "models": [{"id": "qwen2.5-coder:7b", "name": "Qwen 2.5 Coder 7B", "context": 32768, "pricing": "free", "workflows": ["agentic"]}],
        }, headers=headers)
        self.assertEqual(st_add, 200)
        st_state, state_body, _, _ = self.request("GET", "/api/state", headers=headers)
        self.assertEqual(st_state, 200)
        state_json = json.loads(state_body)
        agentic_route = next(r for r in state_json["virtual_routes"] if r["alias"] == "selva/auto-agentic")
        state_aliases = [c["alias"] for c in agentic_route["candidates"]]
        self.assertIn("ollama/qwen2.5-coder:7b", state_aliases)
        self.assertLess(state_aliases.index("stub/model"), state_aliases.index("ollama/qwen2.5-coder:7b"))

        candidates = routing.rank_candidates(
            "selva/auto-agentic",
            server.INDEX,
            health,
            lambda p: ["local"] if p == "ollama" else keychain.get_keys(p),
            allow_paid_fallback=False,
        )
        aliases = [c["alias"] for c in candidates]
        self.assertIn("ollama/qwen2.5-coder:7b", aliases)
        self.assertLess(aliases.index("stub/model"), aliases.index("ollama/qwen2.5-coder:7b"))

    def test_news_spanish_adaptation_and_panel_defaults(self):
        self.session_headers()
        discover_radar._NEWS_CACHE["ts"] = 0.0
        discover_radar._NEWS_CACHE["data"] = None
        sample_en = [{
            "id": "en-1",
            "category": "free_models",
            "source": "Hugging Face Blog",
            "media_type": "Blog",
            "title": "New open-weight coding model released",
            "summary": "Fast inference for local coding agents.",
            "url": "https://huggingface.co/blog/example-model",
            "image": "/covers/open_models.jpg",
            "fallback_image": "/covers/open_models.jpg",
            "published_at": "2026-12-12",
            "sort_ts": 9999999999.0,
        }]
        def fake_translate(text, target_lang="es", source_lang="auto"):
            if target_lang == "es":
                return f"[ES] {text}"
            return f"[EN] {text}"

        with patch.object(discover_radar, "_fetch_opencode_zen_free", return_value=([], None)), \
             patch.object(discover_radar, "_fetch_openrouter_free", return_value=([], None)), \
             patch.object(discover_radar, "_fetch_xml_feed", return_value=sample_en), \
             patch.object(discover_radar, "_fetch_github_ai_builds", return_value=[]), \
             patch.object(discover_radar, "_translate_text", side_effect=fake_translate):
            st, body, _, _ = self.request("GET", "/api/news?refresh=1")
        self.assertEqual(st, 200)
        news = json.loads(body)
        en_item = next(i for i in news["items"] if i["id"] == "en-1")
        self.assertEqual(en_item["title"], "[ES] New open-weight coding model released")
        self.assertEqual(en_item["title_es"], "[ES] New open-weight coding model released")
        self.assertEqual(en_item["title_en"], "New open-weight coding model released")
        self.assertEqual(en_item["summary"], "[ES] Fast inference for local coding agents.")
        self.assertEqual(en_item["summary_en"], "Fast inference for local coding agents.")

        panel_html = (Path(server.__file__).resolve().parent / "panel.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="es" data-theme="light">', panel_html)
        self.assertIn('id="lang-switch"', panel_html)


class AgentConfigTests(unittest.TestCase):
    def test_codex_and_claude_and_opencode_config_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            entries = [{"id": "selva/auto-agentic", "name": "Auto Agentic", "context": 262144}]
            with patch.object(connect_agents, "HOME", fake_home):
                oc_path = Path(connect_agents.opencode(entries, "sk-selva-test"))
                codex_path = Path(connect_agents.codex(entries, "sk-selva-test"))
                claude_path = Path(connect_agents.claude(entries, "sk-selva-test"))
                self.assertIn("http://127.0.0.1:8768/v1", oc_path.read_text())
                self.assertIn("[model_providers.selva]", codex_path.read_text())
                self.assertIn('base_url = "http://127.0.0.1:8768/v1"', codex_path.read_text())
                claude_doc = json.loads(claude_path.read_text())
                self.assertEqual(claude_doc["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8768")
                self.assertEqual(claude_doc["env"]["ANTHROPIC_AUTH_TOKEN"], "sk-selva-test")


class KeychainTests(unittest.TestCase):
    def test_put_sends_secret_on_stdin_not_argv(self):
        captured = {}

        class Result:
            returncode = 0

        def fake_run(args, **kwargs):
            captured["args"] = args
            captured["input"] = kwargs.get("input")
            return Result()

        with patch.object(keychain, "_is_darwin", return_value=True):
            with patch.object(keychain.subprocess, "run", side_effect=fake_run):
                keychain.put("stub", "secret-value")
        self.assertNotIn("secret-value", " ".join(captured["args"]))
        self.assertIn("secret-value", captured["input"])

    def test_get_returns_none_when_missing(self):
        class Result:
            returncode = 44
            stdout = ""

        with patch.object(keychain, "_is_darwin", return_value=True):
            with patch.object(keychain.subprocess, "run", return_value=Result()):
                self.assertIsNone(keychain.get("stub"))

    def test_local_store_roundtrip_and_multikey_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(keychain, "_is_darwin", return_value=False):
                with patch.dict("os.environ", {"SELVA_DATA_DIR": tmp}):
                    self.assertEqual(keychain.add_key("gemini", "key-one"), 1)
                    self.assertEqual(keychain.add_key("gemini", "key-two"), 2)
                    self.assertEqual(keychain.get_keys("gemini"), ["key-one", "key-two"])
                    self.assertEqual(keychain.remove_key_at("gemini", 0), 1)
                    self.assertEqual(keychain.get("gemini"), "key-two")
                    keychain.delete("gemini")
                    self.assertIsNone(keychain.get("gemini"))


class RoutingTests(unittest.TestCase):
    def setUp(self):
        # Isolate from the live health.json: ranking must start with no health data.
        self._tmp = tempfile.TemporaryDirectory()
        self._saved_state_path = health.STATE_PATH
        health.STATE_PATH = Path(self._tmp.name) / "health.json"
        health._cooldowns.clear()
        health._last_routes.clear()

    def tearDown(self):
        health.STATE_PATH = self._saved_state_path
        health._cooldowns.clear()
        self._tmp.cleanup()

    def test_canonical_identity_across_providers(self):
        self.assertEqual(routing.canonical_model_slug("muse-ember-1.1", "cheaperinference"), "muse-ember-1.1")
        self.assertEqual(routing.canonical_model_slug("meta/muse-ember-1.1:free", "openrouter"), "muse-ember-1.1")
        self.assertEqual(routing.canonical_model_slug("muse-ember-1.1-free", "opencode"), "muse-ember-1.1")
        self.assertEqual(routing.canonical_model_slug("deepseek/deepseek-v4.1-flash-1017:free", "fortytwo"), "deepseek-v4.1-flash-1017")
        self.assertEqual(routing.canonical_model_slug("nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter"), "nemotron-3-ultra-550b-a55b")

    def test_muse_clusters_but_direct_provider_wins_by_default(self):
        index = {}
        entries = [
            ("cheaperinference", "muse-ember-1.1", {"vibecoding"}),
            ("openrouter", "meta/muse-ember-1.1:free", {"vibecoding"}),
        ]
        for pid, mid, wfs in entries:
            index[f"{pid}/{mid}"] = {
                "alias": f"{pid}/{mid}", "provider": pid, "provider_name": pid,
                "model_id": mid, "base_url": "https://example.invalid/v1",
                "name": mid, "context": 1048576, "pricing": "free", "workflows": sorted(wfs),
            }
        # Both start without health data, so quality ties and provider order decides.
        ranked = routing.rank_candidates("selva/auto-vibecoding", index, health, lambda p: ["k"])
        self.assertEqual(ranked[0]["alias"], "cheaperinference/muse-ember-1.1")
        self.assertEqual(ranked[1]["alias"], "openrouter/meta/muse-ember-1.1:free")

        # Muse is a vibecoding model, so it should outrank a generic fast model there.
        index["groq/openai/gpt-oss-120b"] = {
            "alias": "groq/openai/gpt-oss-120b", "provider": "groq", "provider_name": "Groq",
            "model_id": "openai/gpt-oss-120b", "base_url": "https://api.groq.com/openai/v1",
            "name": "GPT OSS", "context": 131072, "pricing": "free", "workflows": ["fast"],
        }
        health._cooldowns.clear()
        vibecoding = [c["alias"] for c in routing.rank_candidates("selva/auto-vibecoding", index, health, lambda p: ["k"])]
        self.assertEqual(vibecoding, ["cheaperinference/muse-ember-1.1", "openrouter/meta/muse-ember-1.1:free"])

    def test_same_model_fails_over_to_other_provider_after_429(self):
        index = {
            "cheaperinference/deepseek-v4.1-flash-1017": {
                "alias": "cheaperinference/deepseek-v4.1-flash-1017", "provider": "cheaperinference",
                "provider_name": "CheaperInference", "model_id": "deepseek-v4.1-flash-1017",
                "base_url": "https://example.invalid/v1", "name": "DeepSeek", "context": 1048576,
                "pricing": "free", "workflows": ["agentic"],
            },
            "runcomputer/deepseek-v4.1-flash-1017": {
                "alias": "runcomputer/deepseek-v4.1-flash-1017", "provider": "runcomputer",
                "provider_name": "RunComputer", "model_id": "deepseek-v4.1-flash-1017",
                "base_url": "https://example.invalid/v1", "name": "DeepSeek", "context": 1048576,
                "pricing": "free", "workflows": ["agentic"],
            },
        }
        ranked = routing.rank_candidates("selva/auto-agentic", index, health, lambda p: ["k"])
        self.assertEqual({routing.canonical_model_slug(c["model_id"], c["provider"]) for c in ranked},
                         {"deepseek-v4.1-flash-1017"})
        self.assertEqual(len(ranked), 2)

        health._cooldowns["cheaperinference/deepseek-v4.1-flash-1017"] = 10_000_000.0 + health.time.monotonic()
        ranked = routing.rank_candidates("selva/auto-agentic", index, health, lambda p: ["k"])
        self.assertEqual(ranked[0]["alias"], "runcomputer/deepseek-v4.1-flash-1017")
        health._cooldowns.clear()


if __name__ == "__main__":
    unittest.main()
