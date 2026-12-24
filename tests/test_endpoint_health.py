import unittest
import auto_sync


class EndpointHealth(unittest.TestCase):
    def test_agentic_long_window(self):
        import routing, health
        index = {k: dict(provider="stub", model_id=k, alias="stub/"+k, pricing="free", context=n,
                         capabilities={"tools":tools}, workflows=["agentic"])
                 for k,n,tools in (("small",262144,True), ("large",1000000,True), ("unknown",2000000,False))}
        def ranked(route):
            return [m["model_id"] for m in routing.rank_candidates(route,index,health,lambda _:["stub"])]
        self.assertEqual(ranked("auto-agentic-1m"), ["large"])
        self.assertEqual(ranked("auto-agentic")[0], "large")
        del index["large"]
        self.assertEqual(ranked("auto-agentic-1m"), [])

    def test_down_recovery_and_partial_outage(self):
        down = dict(status=-5, uptime_last_30m=0, uptime_last_5m=0)
        up = dict(status=-2, uptime_last_30m=93, uptime_last_5m=80,
                  supported_parameters=["tools"], context_length=1000000)
        meta = {"pricing":"free", "enabled":True}
        data = {"architecture":{"input_modalities":["text","video"]}, "endpoints":[down]}
        state = auto_sync.endpoint_info(data)
        self.assertTrue(state["down"])
        self.assertIsNone(auto_sync.effective_model("openrouter", "m", meta, {"m":state}))
        self.assertEqual(auto_sync.effective_model("nvidia", "m", meta, {"m":state}), meta)
        data["endpoints"].append(up)
        active = auto_sync.effective_model("openrouter", "m", meta, {"m":auto_sync.endpoint_info(data)})
        self.assertEqual(active["context"], 1000000)
        self.assertTrue(active["capabilities"]["tools"])
        self.assertIn("video", active["capabilities"]["modalities"])
        self.assertEqual(meta, {"pricing":"free", "enabled":True})

    def test_unknown_is_not_an_outage(self):
        for data in ({}, {"endpoints":[]}, {"endpoints":[{"status":-2}]}):
            self.assertIsNone(auto_sync.endpoint_info(data))

    def test_agentic_excludes_confirmed_no_tools_and_ranks_known_quality(self):
        import routing, health
        def entry(k,ctx,tools,alias=None):
            return dict(provider="stub",model_id=k,alias=alias or ("stub/"+k),pricing="free",
                        context=ctx,capabilities={} if tools is None else {"tools":tools},
                        workflows=["agentic"])
        index={
            "sin-tools":entry("sin-tools",2000000,False),      # contexto enorme pero sin tools
            "desconocido":entry("desconocido",262144,None),
            "deepseek":entry("deepseek-v4.1-flash",262144,True),
        }
        ranked=[m["model_id"] for m in routing.rank_candidates("auto-agentic",index,health,lambda _:["stub"])]
        self.assertNotIn("sin-tools",ranked)
        self.assertEqual(ranked[0],"deepseek-v4.1-flash")   # calidad 90 definida vs genérico 55
        vib=[m["model_id"] for m in routing.rank_candidates("auto-vibecoding",index,health,lambda _:["stub"])]
        self.assertIn("sin-tools",vib)           # vibecoding sí conserva sin-tools
