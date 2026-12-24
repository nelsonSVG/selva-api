import unittest
import json
from unittest.mock import patch

import detect
import server


class ReasoningMetadataTests(unittest.TestCase):
    def test_explicit_efforts_are_preserved(self):
        result = detect.reasoning_metadata({"reasoningEfforts": {"low": "low", "high": "high"}})
        self.assertEqual(result, {"supported": True, "efforts": {"low": "low", "high": "high"}})

    def test_generic_reasoning_does_not_invent_efforts(self):
        result = detect.reasoning_metadata({"supported_parameters": ["reasoning"]})
        self.assertEqual(result, {"supported": True, "efforts": {}})
        self.assertIsNone(detect.reasoning_metadata({"id": "reasoning-model"}))

    def test_index_keeps_capabilities_per_provider(self):
        metadata = {"supported": True, "efforts": {"high": "high"}}
        catalog = {"providers": {"first": {"name": "First", "base_url": "https://example.org/v1", "models": {"test": {"reasoning": metadata}}}, "second": {"name": "Second", "base_url": "https://example.net/v1", "models": {"test": {}}}}}
        index, _ = server.build_index(catalog)
        self.assertEqual(index["first/test"]["reasoning"], metadata)
        self.assertIsNone(index["second/test"]["reasoning"])

    def test_discovery_updates_existing_and_new_models(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit):
                return json.dumps({"data": [
                    {"id": "existing", "reasoning_efforts": ["low", "high"]},
                    {"id": "new-free", "is_free": True, "supported_parameters": ["reasoning"]},
                ]}).encode()
        with patch.object(detect, "urlopen", return_value=Response()):
            result = detect.discover("https://example.com/v1", existing=["existing"], provider_id="groq")
        self.assertEqual(result["updates"][0]["reasoning"]["efforts"], {"low": "low", "high": "high"})
        self.assertEqual(result["free"][0]["reasoning"], {"supported": True, "efforts": {}})
