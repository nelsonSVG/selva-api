import unittest
from unittest.mock import patch
import auto_sync as sync
import detect


class Cycle(unittest.TestCase):
    def test_custom_provider_needs_no_seed_or_price_guess(self):
        import control
        _,provider = control.validate_provider(dict(id="custom", name="Custom",base_url="https://example.org/v1",models=[]))
        self.assertEqual(provider["models"],{})
        self.assertEqual(detect.classify({"id":"new-free"},"custom"),"VERIFICAR")

    def test_confirm_empty_and_restore_without_enabling_paid(self):
        p = {"base_url":"https://example.org/v1","models":{"a":{"pricing":"free"}}}
        with patch.object(detect,"discover",return_value={"total":0}) as discover:
            for expected in ("free","retired"):
                sync.reconcile_provider("custom",p,lambda _:["synthetic"])
                self.assertEqual(p["models"]["a"]["pricing"],expected)
            discover.return_value = {"paid":[{"id":"a"}]}
            sync.reconcile_provider("custom",p,lambda _:["synthetic"])
            self.assertEqual(p["models"]["a"]["pricing"],"retired")
            discover.return_value = {"free":[{"id":"a","context":32000}]}
            sync.reconcile_provider("custom",p,lambda _:["synthetic"])
            self.assertEqual(p["models"]["a"]["pricing"],"free")
            self.assertEqual(p["models"]["a"]["context"],32000)

    def test_promo_cannot_join_paid_fallback(self):
        import routing,health
        entry=dict(provider="apinex",model_id="free/x",alias="apinex/free/x",pricing="promo")
        self.assertFalse(routing.rank_candidates("auto",{"a":entry},health,lambda _:["fixture"],True))
        self.assertIsNone(sync.effective_model("apinex","free/x",entry,{}))

    def test_new_provider_small_catalog_returns(self):
        provider = {"base_url":"https://example.org/v1", "models":{}}
        with patch.object(sync, "_save_state"), patch.object(sync, "_audit"), \
             patch.object(sync.probe_models,"probe_model",return_value={"verdict":"free","error":None}), \
             patch.object(detect, "discover") as get:
            for name in ("first", "second", "first"):
                get.return_value = {"free":[{"id":name}], "total":1}
                sync.reconcile_all({"providers":{"custom":provider}}, lambda _: "synthetic")
                self.assertEqual(get.call_args.args[1], "synthetic")
                self.assertEqual([k for k,v in provider["models"].items() if v["pricing"]=="free"],[name])
            get.side_effect = ValueError("offline")
            sync.reconcile_provider("custom",provider,lambda _:["synthetic"])
            self.assertEqual(provider["models"]["first"]["pricing"],"free")

    def test_promo_intersection(self):
        row = dict(id="free/x",provider="Free",allowFree=True,health="live",status="active",
                   dollarsPer1M=0,outputDollarsPer1M=0,contextWindow="1M",supportsVision=True,supportsTools=True)
        for change in ({'allowFree':False},{'health':'down'},{'outputDollarsPer1M':1},{'provider':'Other'}):
            self.assertFalse(sync.promo_candidates([dict(row,**change)],{"free/x"}))
        self.assertFalse(sync.promo_candidates([row],{"free/y"}))
        provider = {"base_url":sync.APINEX,"models":{}}
        with patch.object(sync,"promo_candidates",return_value=sync.promo_candidates([row],{"free/x"})), \
             patch.object(sync,"_promo_rows",return_value=[]), \
             patch.object(sync.probe_models,"probe_model",return_value={"chat":True,"tools":True,"error":None}):
            sync.reconcile_provider("apinex",provider,lambda _:["synthetic"])
        entry = provider["models"]["free/x"]
        self.assertEqual(entry["pricing"],"promo")
        self.assertEqual(entry["context"],1000000)
        self.assertIn("image",entry["capabilities"]["modalities"])

    def test_disabled_stays_disabled(self):
        p = {"base_url":"https://example.org/v1","models":{"a":{"pricing":"free","enabled":False}}}
        with patch.object(detect,"discover") as discover:
            for name in ("b","a"):
                discover.return_value = {"free":[{"id":name}]}
                sync.reconcile_provider("custom",p,lambda _:["synthetic"])
        self.assertFalse(p["models"]["a"]["enabled"])


class PendingProbe(unittest.TestCase):
    ROW = dict(id="free/x", provider="Free", allowFree=True, health="live", status="active",
               dollarsPer1M=0, outputDollarsPer1M=0, contextWindow="1M", supportsVision=False)

    def test_promo_recovers_runtime_retired(self):
        import time
        eligible = sync.promo_candidates([self.ROW], {"free/x"})
        provider = {"base_url": sync.APINEX, "models": {
            "free/x": {"pricing": "retired", "enabled": False,
                       "runtime_retired": True, "checked": int(time.time())}}}
        with patch.object(sync, "promo_candidates", return_value=eligible), \
             patch.object(sync, "_promo_rows", return_value=[]), \
             patch.object(sync.probe_models, "probe_model",
                          return_value={"chat": True, "tools": True, "error": None, "verdict": "free"}):
            sync.reconcile_provider("apinex", provider, lambda _: ["synthetic"])
        entry = provider["models"]["free/x"]
        self.assertEqual(entry["pricing"], "promo")
        self.assertTrue(entry["enabled"])
        self.assertNotIn("runtime_retired", entry)
        self.assertNotIn("retired_reason", entry)

    def test_transient_failure_sets_short_retry(self):
        eligible = sync.promo_candidates([self.ROW], {"free/x"})
        provider = {"base_url": sync.APINEX, "models": {"free/x": {"pricing": "verify"}}}
        with patch.object(sync, "promo_candidates", return_value=eligible), \
             patch.object(sync, "_promo_rows", return_value=[]), \
             patch.object(sync.probe_models, "probe_model",
                          return_value={"chat": False, "tools": False,
                                        "error": "rate_limited", "verdict": "verify"}):
            sync.reconcile_provider("apinex", provider, lambda _: ["synthetic"])
        entry = provider["models"]["free/x"]
        self.assertEqual(entry["pricing"], "verify")
        self.assertEqual(entry["probe_wait"], 120)
        catalog = {"providers": {"apinex": provider}}
        self.assertFalse(sync.pending_probe_ready(catalog, lambda _: ["k"], now=entry["checked"] + 60))
        self.assertTrue(sync.pending_probe_ready(catalog, lambda _: ["k"], now=entry["checked"] + 121))

    def test_fast_probe_pending_promotes_verify(self):
        eligible = sync.promo_candidates([self.ROW], {"free/x"})
        provider = {"base_url": sync.APINEX, "models": {"free/x": {"pricing": "verify"}}}
        catalog = {"providers": {"apinex": provider}}
        with patch.object(sync, "promo_candidates", return_value=eligible), \
             patch.object(sync, "_promo_rows", return_value=[]), \
             patch.object(sync, "_audit"), \
             patch.object(sync.probe_models, "probe_model",
                          return_value={"chat": True, "tools": True, "error": None, "verdict": "free"}):
            summary = sync.probe_pending(catalog, lambda _: ["synthetic"])
        self.assertEqual(provider["models"]["free/x"]["pricing"], "promo")
        self.assertIn("free/x", summary["providers"]["apinex"]["added"])
