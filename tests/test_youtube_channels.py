"""Canales de YouTube: resolucion de @handle, alta, baja y lectura publica."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discover_radar
import youtube_channels


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


class YoutubeChannelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "youtube-channels.json"
        self.patch = patch.object(youtube_channels, "STORE_PATH", self.store)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_defaults_include_requested_channels(self):
        handles = {c.get("handle") for c in youtube_channels.all_channels()}
        self.assertIn("@alejavirivera", handles)
        self.assertIn("@la_inteligencia_artificial", handles)

    def test_rejects_non_youtube_url(self):
        with self.assertRaises(ValueError):
            youtube_channels.resolve("https://example.com/@canal")
        with self.assertRaises(ValueError):
            youtube_channels.resolve("")

    def test_resolve_handle_from_public_page(self):
        page = ('<html><meta property="og:title" content="Canal de Prueba">'
                '<script>var x={"externalId":"UC1234567890abcdefghijkl"};</script></html>')
        with patch.object(youtube_channels, "urlopen", return_value=FakeResponse(page.encode())):
            info = youtube_channels.resolve("https://youtube.com/@canalprueba?si=abc")
        self.assertEqual(info["channel_id"], "UC1234567890abcdefghijkl")
        self.assertEqual(info["name"], "Canal de Prueba")
        self.assertEqual(info["handle"], "@canalprueba")

    def test_add_dedupes_and_remove(self):
        info = {"channel_id": "UC1234567890abcdefghijkl", "name": "Canal",
                "handle": "@canal", "url": "https://youtube.com/@canal",
                "category": "genai_marketing"}
        with patch.object(youtube_channels, "resolve", return_value=dict(info)):
            first, added = youtube_channels.add("@canal")
            second, added_again = youtube_channels.add("@canal")
        self.assertTrue(added)
        self.assertFalse(added_again)
        self.assertEqual(first["channel_id"], second["channel_id"])
        self.assertEqual(len(youtube_channels.custom_channels()), 1)
        removed = youtube_channels.remove("@canal")
        self.assertEqual(removed["name"], "Canal")
        self.assertEqual(youtube_channels.custom_channels(), [])

    def test_page_fallback_reads_lockup_view_model(self):
        lockup = {
            "contentId": "cpeh17qLWWA",
            "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
            "metadata": {"lockupMetadataViewModel": {
                "title": {"content": "Nuevo agente gratis"},
                "metadata": {"contentMetadataViewModel": {"metadataRows": [
                    {"metadataParts": [{"text": {"content": "210 k"}},
                                       {"text": {"content": "hace 3 dias"}}]}]}},
            }},
        }
        payload = {"contents": {"grid": {"items": [
            {"richItemRenderer": {"content": {"lockupViewModel": lockup}}}
        ]}}}
        html = "<script>var ytInitialData = " + json.dumps(payload) + ";</script>"
        with patch.object(discover_radar, "_fetch_bytes", return_value=html.encode()):
            items = discover_radar._youtube_page_items("UC1234567890abcdefghijkl", "YouTube · Canal", "genai_marketing", limit=2)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Nuevo agente gratis")
        self.assertIn("hace 3 dias", items[0]["summary"])
        self.assertEqual(items[0]["url"], "https://www.youtube.com/watch?v=cpeh17qLWWA")

if __name__ == "__main__":
    unittest.main()
