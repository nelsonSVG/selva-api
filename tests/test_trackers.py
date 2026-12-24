"""Trackers de proveedores: directorio, fichas, modelos y metadatos."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trackers

SAMPLE = """## 2 Free Provider Directory
| Provider | Models | Access | Max Ctx | Modalities | API Key |
| :--- | :---: | :--- | :---: | :--- | :---: |
| [NVIDIA NIM](#nvidia-nim) | 83 | Phone verify | 1M | Text, Img, Aud, Vid, Embed | <a href="https://build.nvidia.com/settings/api-keys" target="_blank">Get Key</a> |
| [Google Gemini](#google-gemini) | 15 | No card | 1M | Text, Img, Aud, Vid, PDF | <a href="https://aistudio.google.com/app/apikey">Get Key</a> |

## Top Free Models
| Model | Provider | Context | Weekly Usage |
|---|---|---|---|
| <a href="https://freellm.net/models/openrouter/alpha/">Crouton Alpha</a> | OpenRouter | 1M | 4265B tokens |

### Inference Providers
#### <a href="https://freellm.net/providers/google-gemini">Google Gemini</a>

Google AI Studio free tier, 1M context, no credit card.

Base URL: `https://generativelanguage.googleapis.com/v1beta` · <strong><a href="https://aistudio.google.com/app/apikey">Get API Key</a></strong>

| Model ID | Context | Max Output | Modality | Rate Limit |
| :--- | :---: | :---: | :--- | :--- |
| <a href="https://freellm.net/models/google-gemini/gemini-helium/"><code>gemini-helium</code></a> | 1M | 65K | Text, Img, Aud, Vid, PDF | Varies by model |
| <a href="https://freellm.net/models/google-gemini/gemini-4-hydrogen/"><code>gemini-4-hydrogen</code></a> | 1M | 65K | Text, Img, Aud | Varies by model |

<sub>+ 10 more models → <a href="https://freellm.net/providers/google-gemini">Browse all</a></sub>

#### <img src="assets/logos/nvidia-nim.png" width="24" height="24" align="absmiddle" alt="" /> <a href="https://freellm.net/providers/nvidia-nim">NVIDIA NIM</a>

100+ open models from NVIDIA, no credit card, 40 RPM.

Base URL: `https://integrate.api.nvidia.com/v1` · <a href="https://build.nvidia.com/settings/api-keys">Get API Key</a>

| Model ID | Context | Max Output | Modality | Rate Limit |
| :--- | :---: | :---: | :--- | :--- |
| <a href="https://freellm.net/models/nvidia-nim/glm/"><code>z-ai/glm-5.3-flash</code></a> | 1M | 943K | Text, Img, Vid, PDF | Up to 40 RPM |
| <a href="https://freellm.net/models/nvidia-nim/laguna/"><code>poolside/laguna-xs-2.1</code></a> | 262K | 32K | Text, Reason | Up to 40 RPM |

<sub>+ 81 more models → <a href="https://freellm.net/providers/nvidia-nim">Browse all</a></sub>
"""


class TrackerParsingTests(unittest.TestCase):
    def test_directory_parses_counts_access_and_modalities(self):
        directory = trackers.parse_directory(SAMPLE)
        nvidia = directory["nvidia nim"]
        self.assertEqual(nvidia["models_total"], 83)
        self.assertEqual(nvidia["access"], "Phone verify")
        self.assertEqual(nvidia["max_context"], "1M")
        self.assertEqual(nvidia["max_context_tokens"], 1000000)
        self.assertEqual(nvidia["modalities"], ["Text", "Img", "Aud", "Vid", "Embed"])
        self.assertEqual(nvidia["key_url"], "https://build.nvidia.com/settings/api-keys")
        self.assertNotIn("openrouter", directory)

    def test_provider_details_parses_models_and_limits(self):
        details = trackers.parse_provider_details(SAMPLE)
        gemini = details["google gemini"]
        self.assertEqual(gemini["base_url"], "https://generativelanguage.googleapis.com/v1beta")
        self.assertEqual(gemini["key_url"], "https://aistudio.google.com/app/apikey")
        self.assertEqual(gemini["extra_models"], 10)
        self.assertEqual(gemini["reference_url"], "https://freellm.net/providers/google-gemini")
        self.assertIn("Google AI Studio", gemini["description"])
        self.assertEqual([m["id"] for m in gemini["models"]], ["gemini-helium", "gemini-4-hydrogen"])
        first = gemini["models"][0]
        self.assertEqual(first["context_tokens"], 1000000)
        self.assertEqual(first["max_output"], "65K")
        self.assertEqual(first["modalities"], ["Text", "Img", "Aud", "Vid", "PDF"])
        self.assertEqual(first["rate_limit"], "Varies by model")

    def test_base_urls_tolerate_logo_images_and_links(self):
        rows = trackers.parse_base_urls(SAMPLE)
        by_name = {r["name"]: r for r in rows}
        self.assertIn("NVIDIA NIM", by_name)
        self.assertEqual(by_name["NVIDIA NIM"]["base_url"], "https://integrate.api.nvidia.com/v1")
        self.assertEqual(by_name["Google Gemini"]["base_url"], "https://generativelanguage.googleapis.com/v1beta")

    def test_top_models_table(self):
        top = trackers.parse_top_models(SAMPLE)
        self.assertEqual(len(top), 1)
        self.assertEqual(top[0]["name"], "Crouton Alpha")
        self.assertEqual(top[0]["provider"], "OpenRouter")
        self.assertEqual(top[0]["weekly_usage"], "4265B tokens")
        self.assertEqual(top[0]["url"], "https://freellm.net/models/openrouter/alpha/")

    def test_merge_prefers_source_with_reference_url(self):
        low = {"models_total": 5, "max_context": "262K", "description": "old note", "models": [{"id": "a"}]}
        rich = {"models_total": 26, "max_context": "1M", "reference_url": "https://freellm.net/providers/openrouter",
                "description": "OpenRouter directory entry", "models": [{"id": "b"}, {"id": "c"}]}
        merged = trackers._merge_meta_dicts(low, rich)
        self.assertEqual(merged["models_total"], 26)
        self.assertEqual(merged["max_context"], "1M")
        self.assertEqual(merged["description"], "OpenRouter directory entry")
        self.assertEqual([m["id"] for m in merged["models"]], ["b", "c"])

    def test_merge_meta_by_base_url_and_name(self):
        directory = trackers.parse_directory(SAMPLE)
        details = trackers.parse_provider_details(SAMPLE)
        by_base = {d["base_url"]: d for d in details.values()}
        meta = trackers._merge_meta("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/",
                                    details, by_base, directory)
        self.assertEqual(meta["models_total"], 15)
        self.assertEqual(meta["extra_models"], 10)
        self.assertEqual(len(meta["models"]), 2)
        self.assertEqual(meta["modalities"][-1], "PDF")


    def test_strip_md_normalizes_dashes(self):
        self.assertEqual(trackers._strip_md("free tier \u2014 1M context"), "free tier - 1M context")
        self.assertEqual(trackers._strip_md("100+ models \u2013 no card"), "100+ models - no card")


class TrackerDedupeTests(unittest.TestCase):
    def test_api_like_rejects_docs_pages(self):
        self.assertTrue(trackers._api_like("https://api.cohere.com/v2"))
        self.assertTrue(trackers._api_like("https://integrate.api.nvidia.com/v1"))
        self.assertFalse(trackers._api_like("https://docs.cohere.com/docs/rate-limits"))
        self.assertFalse(trackers._api_like("https://console.groq.com/docs/rate-limits"))

    def test_dedupe_keeps_catalog_candidate_and_merges_sources(self):
        candidates = [
            {"name": "Cohere", "base_url": "https://docs.cohere.com/docs/rate-limits",
             "sources": ["AILookup/free-llm-resources"], "status": "sin API en esa ruta"},
            {"name": "Cohere", "base_url": "https://api.cohere.com/v2",
             "sources": ["open-free-llm-api/awesome-freellm-apis"], "status": "requiere clave",
             "meta": {"models_total": 10, "max_context": "256K"}},
            {"name": "Cohere", "base_url": "https://api.cohere.ai/compatibility/v1",
             "sources": ["aditya1271/free-llm-list"], "status": "en el catalogo", "already_added": True},
        ]
        out = trackers._dedupe_candidates(candidates)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["base_url"], "https://api.cohere.ai/compatibility/v1")
        self.assertEqual(len(out[0]["sources"]), 3)
        self.assertEqual(out[0]["meta"]["models_total"], 10)
        self.assertTrue(out[0]["already_added"])

    def test_dedupe_prefers_api_base_when_not_added(self):
        candidates = [
            {"name": "Groq", "base_url": "https://console.groq.com/docs/rate-limits",
             "sources": ["AILookup/free-llm-resources"], "status": "sin API en esa ruta"},
            {"name": "Groq", "base_url": "https://api.groq.com/openai/v1",
             "sources": ["mnfst/awesome-free-llm-apis"], "status": "requiere clave"},
        ]
        out = trackers._dedupe_candidates(candidates)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["base_url"], "https://api.groq.com/openai/v1")
        self.assertEqual(out[0]["sources"], ["mnfst/awesome-free-llm-apis", "AILookup/free-llm-resources"])


class TrackerCacheTests(unittest.TestCase):
    def test_cached_meta_index_and_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "trackers-cache.json"
            payload = {"candidates": [{
                "name": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
                "meta": {"models_total": 15, "max_context": "1M"},
            }]}
            cache.write_text(json.dumps(payload))
            with patch.object(trackers, "CACHE_PATH", cache):
                index = trackers.cached_meta_index()
                meta = trackers.meta_for(index, "gemini", "Google AI Studio",
                                         "https://generativelanguage.googleapis.com/v1beta/openai")
            self.assertEqual(meta["models_total"], 15)
            self.assertEqual(meta["max_context"], "1M")


if __name__ == "__main__":
    unittest.main()
