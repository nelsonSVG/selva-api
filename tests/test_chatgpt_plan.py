import json
import unittest
from unittest.mock import patch
import chatgpt_plan as plan


class PlanTests(unittest.TestCase):
    def test_explicit_selection_only(self):
        models = plan.catalog({"models": [{"slug":"test","visibility":"list","display_name":"Sample"},
                                          {"slug":"hidden","visibility":"hide"}]})
        self.assertEqual([m["id"] for m in models], ["chatgpt/test"])
        with patch.object(plan, "available", return_value=models):
            with self.assertRaises(ValueError):
                plan.request_body({"model":"chatgpt/hidden","messages":[]})
            body = plan.request_body({"model":"chatgpt/test", "temperature":1,"max_tokens":10,
                "messages":[{"role":"system","content":"rules"},{"role":"user","content":"hi"}]})
        self.assertEqual(body, {"model":"test","stream":True,"store":False,
            "input":[{"role":"developer","content":"rules"},{"role":"user","content":"hi"}]})

    def test_tools_and_history(self):
        with patch.object(plan, "available", return_value=[{"id":"chatgpt/test"}]):
            body = plan.request_body({"model":"chatgpt/test",
                "tools":[{"type":"function","function":{"name":"read","parameters":{"type":"object"}}}],
                "messages":[{"role":"assistant","tool_calls":[{"id":"call1","function":{"name":"read","arguments":"{}"}}]},
                            {"role":"tool","tool_call_id":"call1","content":"done"}]})
        self.assertEqual(body["tools"][0]["type"], "namespace")
        self.assertEqual(body["input"][-1]["type"], "function_call_output")
        self.assertEqual(body["input"][-1]["call_id"], "call1")

    def test_completed_required(self):
        with self.assertRaises(ValueError):
            list(plan.chunks([], "chatgpt/test"))
        event = {"type":"response.completed","response":{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}}
        chunks = list(plan.chunks([b"data: "+json.dumps(event).encode()], "chatgpt/test"))
        self.assertEqual(chunks[0]["choices"][0]["delta"]["content"],"ok")

    def test_callback_rejects_wrong_state(self):
        with patch.object(plan, "_pending", {"state":"expected"}), patch.object(plan, "_http") as http:
            with self.assertRaises(ValueError):
                plan.callback("state=wrong&code=unused&client_id=bad")
            http.assert_not_called()

    def test_no_consent_no_models(self):
        with patch.object(plan,"_load",return_value={"models":[{"id":"chatgpt/test"}],"scope":"openid"}):
            self.assertEqual(plan.available(),[])

    def test_authorization_and_revocation(self):
        state = {}
        def save(d):
            nonlocal state
            state = dict(d)
        def http(url, **kw):
            if url.endswith("/models"):
                return {"models":[{"slug":"example","visibility":"list"}]}
            if url.endswith("/revoke"):
                return {}
            return dict(access_token="synthetic",refresh_token="synthetic",token_type="Bearer",
                        id_token="synthetic",expires_in=3600,scope=plan.USE)
        with patch.object(plan,"_pending",None), patch.object(plan,"_load",side_effect=lambda:dict(state)), \
             patch.object(plan,"_save",side_effect=save), patch.object(plan,"_http",side_effect=http), \
             patch.object(plan,"_identity",return_value="sample"), patch.object(plan.subprocess,"run"):
            plan.start(8768)
            attempt = plan._pending
            query = "state="+attempt["state"]+"&code=sample&client_id=demo"
            self.assertTrue(plan.callback(query))
            self.assertEqual(plan.available()[0]["id"],"chatgpt/example")
            with self.assertRaises(ValueError):
                plan.callback(query)
            self.assertTrue(plan.disconnect())
            self.assertEqual(set(state),{"host","client_id","sub"})
            plan.start(8768)
            self.assertEqual(plan._pending["client"],"demo")
