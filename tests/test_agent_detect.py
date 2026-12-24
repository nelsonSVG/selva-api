"""Solo se configura el agente que existe en la maquina."""
import unittest
from unittest import mock

import connect_agents


class AgentDetectionTests(unittest.TestCase):
    def test_labels_require_price_evidence(self):
        import detect
        import auto_sync
        self.assertEqual(detect.classify({"id": "nemotron"}, "nvidia"), "VERIFICAR")
        label = auto_sync.agent_label({"pricing":"verify","name":"[GRATIS] M | P | 1M",
            "context":131072,"capabilities":{"modalities":["pdf","image"]}}, "m", "P")
        self.assertEqual(label, "[VERIFICAR] M | P | Ctx 131.072 | IMG | PDF")

    def test_unknown_agent_is_never_present(self):
        self.assertFalse(connect_agents.agent_present("no-existe"))

    def test_zcode_writes_registry_and_orders_selva_first(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".zcode/v2").mkdir(parents=True)
            existing = {
                "schemaVersion": 1,
                "config": {
                    "providerConfigRules": {"providerRules": [
                        {"providerId": "otro", "config": {"group": "standard-personal"}},
                    ]},
                    "modelConfigRules": {"providerModelRules": [], "manualProviderModelRules": []},
                    "providerOrder": ["otro"],
                    "defaultModelSelection": {"providerId": "selva", "modelId": "viejo"},
                },
            }
            (home / ".zcode/v2/provider_config.json").write_text(json.dumps(existing))
            registry = {"provider": {"otro": {"name": "Otro", "kind": "openai-compatible"}}}
            (home / ".zcode/v2/config.json").write_text(json.dumps(registry))

            entries = [
                {"id": "auto", "name": "Auto", "context": 262144},
                {"id": "proveedor/modelo", "name": "M", "context": 131072,
                 "capabilities": {"modalities": ["image","pdf","audio","video"], "tools": True, "output_limit": 8192}},
            ]
            with mock.patch.object(connect_agents, "HOME", home):
                connect_agents.zcode(entries, "tok-t")

            doc = json.loads((home / ".zcode/v2/provider_config.json").read_text())
            cfg = doc["config"]
            self.assertEqual(cfg["providerOrder"][0], "selva")
            self.assertIn("otro", cfg["providerOrder"])
            self.assertEqual(cfg["defaultModelSelection"], {"providerId": "selva", "modelId": "auto"})
            rules = [r for r in cfg["providerConfigRules"]["providerRules"] if r["providerId"] == "selva"]
            self.assertEqual(len(rules), 1)
            self.assertEqual(rules[0]["config"]["personalModelIds"], ["auto", "proveedor/modelo"])

            reg = json.loads((home / ".zcode/v2/config.json").read_text())
            entry = reg["provider"]["selva"]
            self.assertEqual(entry["options"]["baseURL"], connect_agents.BASE)
            self.assertEqual(entry["options"]["apiKey"], "tok-t")
            self.assertIn("auto", entry["models"])
            model = entry["models"]["proveedor/modelo"]
            self.assertEqual(model["limit"]["output"], 8192)
            self.assertEqual(set(model["modalities"]["input"]), {"text","image","pdf","audio","video"})
            props = cfg["modelConfigRules"]["providerModelRules"][1]["config"]["properties"]
            self.assertTrue(props["supportsToolCall"])
            self.assertTrue(all(props["inputFormat"]["supports"+k] for k in ("Pdf","Image","Audio","Video")))
            self.assertNotIn("supportsToolCall", cfg["modelConfigRules"]["providerModelRules"][0]["config"]["properties"])
            self.assertIn("otro", reg["provider"])
            self.assertEqual((home / ".zcode/v2/config.json").stat().st_mode & 0o777, 0o600)

    def test_detected_is_a_subset_of_markers(self):
        detected = connect_agents.detected_agents()
        self.assertTrue(set(detected).issubset(set(connect_agents.AGENT_MARKERS)))
        self.assertNotIn("no-existe", detected)

    def test_connect_all_skips_absent_agents(self):
        calls = []

        def writer(entries, token):
            calls.append(token)
            return "/tmp/fake"

        with mock.patch.object(connect_agents, "models", return_value=[]), \
             mock.patch.object(connect_agents.keychain, "ensure_gateway_token", return_value="tok-t"), \
             mock.patch.object(connect_agents, "agent_present", side_effect=lambda n: n == "zcode"), \
             mock.patch.object(connect_agents, "opencode", writer), \
             mock.patch.object(connect_agents, "kilo", writer), \
             mock.patch.object(connect_agents, "zcode", writer), \
             mock.patch.object(connect_agents, "dsh", writer), \
             mock.patch.object(connect_agents, "codex", writer), \
             mock.patch.object(connect_agents, "claude", writer):
            result = connect_agents.connect_all()

        self.assertEqual(len(calls), 1)
        self.assertEqual(result["zcode"], "/tmp/fake")
        self.assertIsNone(result["opencode"])
        self.assertEqual(
            sorted(result["not_installed"]),
            ["claude", "codex", "dsh", "kilo", "opencode"],
        )

    def test_connect_all_without_present_only_writes_everyone(self):
        calls = []

        def writer(entries, token):
            calls.append(1)
            return "/tmp/fake"

        with mock.patch.object(connect_agents, "models", return_value=[]), \
             mock.patch.object(connect_agents.keychain, "ensure_gateway_token", return_value="tok-t"), \
             mock.patch.object(connect_agents, "agent_present", return_value=False):
            for name in ("opencode", "kilo", "zcode", "dsh", "codex", "claude"):
                patch = mock.patch.object(connect_agents, name, writer)
                patch.start()
                self.addCleanup(patch.stop)
            result = connect_agents.connect_all(present_only=False)
        self.assertEqual(result["not_installed"], [])
        self.assertEqual(len(calls), 6)


if __name__ == "__main__":
    unittest.main()
