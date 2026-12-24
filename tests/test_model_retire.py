"""Retiro de modelos: deteccion del aviso del proveedor y marca en catalogo."""
import unittest

import health
import server

OPENROUTER_FREE_GONE = (
    b'{"error": {"message": "This model is unavailable for free. The paid version '
    b'is available now - use this slug instead: meta/muse-ember-1.1", "code": 404}}'
)
PROVIDER_HTML_404 = b"<html><body>404 page not found</body></html>"
BAD_KEY = b'{"error": {"code": 401, "message": "invalid api key"}}'


class ModelGoneDetectionTests(unittest.TestCase):
    def test_openrouter_free_gone(self):
        self.assertTrue(health.looks_like_model_gone(OPENROUTER_FREE_GONE))

    def test_other_model_gone_phrasings(self):
        self.assertTrue(health.looks_like_model_gone(b'{"error":{"message":"model not found"}}'))
        self.assertTrue(health.looks_like_model_gone(b'{"error":"no such model: foo"}'))
        self.assertTrue(health.looks_like_model_gone(b'{"detail":"unknown model"}'))

    def test_not_confused_with_auth_or_html(self):
        self.assertFalse(health.looks_like_model_gone(BAD_KEY))
        self.assertFalse(health.looks_like_model_gone(PROVIDER_HTML_404))
        self.assertFalse(health.looks_like_model_gone(b""))
        self.assertFalse(health.looks_like_model_gone(None))


class MarkRetiredTests(unittest.TestCase):
    def _catalog(self, pricing="free"):
        return {"providers": {"openrouter": {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "models": {
            "meta/muse-ember-1.1:free": {"pricing": pricing, "name": "Muse Ember", "enabled": True},
        }}}}

    def test_retires_and_explains(self):
        catalog = self._catalog()
        changed = server._mark_retired(catalog, "openrouter", "meta/muse-ember-1.1:free", "paso a pago")
        meta = catalog["providers"]["openrouter"]["models"]["meta/muse-ember-1.1:free"]
        self.assertTrue(changed)
        self.assertEqual(meta["pricing"], "retired")
        self.assertFalse(meta["enabled"])
        self.assertEqual(meta["retired_reason"], "paso a pago")
        self.assertIn("retired_at", meta)
        # El nombre visible se conserva para que el panel siga siendo legible.
        self.assertEqual(meta["name"], "Muse Ember")

    def test_second_retire_is_a_noop(self):
        catalog = self._catalog()
        self.assertTrue(server._mark_retired(catalog, "openrouter", "meta/muse-ember-1.1:free", "x"))
        self.assertFalse(server._mark_retired(catalog, "openrouter", "meta/muse-ember-1.1:free", "x"))

    def test_unknown_model_or_provider_is_a_noop(self):
        catalog = self._catalog()
        self.assertFalse(server._mark_retired(catalog, "openrouter", "nope", "x"))
        self.assertFalse(server._mark_retired(catalog, "nope", "meta/muse-ember-1.1:free", "x"))

    def test_retired_models_disappear_from_the_index(self):
        catalog = self._catalog()
        before = server.build_index(catalog)[0]
        self.assertIn("openrouter/meta/muse-ember-1.1:free", before)
        server._mark_retired(catalog, "openrouter", "meta/muse-ember-1.1:free", "paso a pago")
        after = server.build_index(catalog)[0]
        self.assertNotIn("openrouter/meta/muse-ember-1.1:free", after)


if __name__ == "__main__":
    unittest.main()
