"""No external calls. Synthetic bars, clock and temporary database only."""
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

import pandas as pd
from modules import ai_analyzer as ai, charting, miniapp_market as market, miniapp_menu
from modules import pipeline, storage, track_record, ops_resources

IDENTITY = "NVDA/NMS/USD/EQUITY"


class Quality(unittest.TestCase):
    def test_reference_requires_compatible_listing(self):
        for ticker, identity, expected in [
            ("CRM", "CRM/NYQ/USD/EQUITY", "SPY"),
            ("SHOP.TO", "SHOP.TO/TOR/CAD/EQUITY", None),
            ("BTC-USD", "BTC-USD/CCC/USD/CRYPTOCURRENCY", None),
            ("SOL-USD", "SOL-USD/CCC/USD/CRYPTOCURRENCY", "BTC-USD"),
            ("AAPL", IDENTITY, None),
        ]:
            self.assertEqual(track_record.benchmark_for(ticker, identity), expected)

    def test_holiday_and_continuous_market(self):
        day = datetime(2025, 12, 25, tzinfo=timezone.utc)
        self.assertEqual(track_record.expected_hours(IDENTITY, day, day + timedelta(days=1)), [])
        crypto = "ETH-USD/CCC/USD/CRYPTOCURRENCY"
        self.assertEqual(len(track_record.expected_hours(crypto, day, day + timedelta(days=1))), 24)

    def test_completed_minute_only(self):
        now = datetime(2026, 12, 21, 13, tzinfo=timezone.utc)
        data = pd.DataFrame({"Close": [100, 800]}, index=pd.date_range(now, periods=2, freq="min") - timedelta(minutes=1))
        data.attrs["quote_identity"] = IDENTITY
        with patch.object(charting, "_fetch_yfinance_history", return_value=data) as feed:
            self.assertIsNone(charting.signal_entry("CL=F", now=now))
            feed.assert_not_called()
            self.assertEqual(charting.signal_entry("NVDA", now=now), (100, now.isoformat(), IDENTITY))
            self.assertIsNone(charting.signal_entry("AMD", now=now))
            self.assertIsNone(charting.signal_entry("NVDA", now=now + timedelta(minutes=10)))
            self.assertIsNone(charting.get_price_metrics("NVDA", 100, now.isoformat(), identity="NVDA/NMS/EUR/EQUITY"))

    def test_no_futures_proxy(self):
        with patch.object(charting, "TWELVE_DATA_API_KEY", "fixture"), patch.object(charting.requests, "get") as call:
            self.assertIsNone(charting._fetch_twelve_data_quote("CL=F"))
            call.assert_not_called()

    def test_cooldown_without_spending_story_retry(self):
        def throttle(*args):
            ai._set_provider_cooldown("Groq", "test", Exception("rate limit"), "429")
        with patch.dict(ai._PROVIDER_COOLDOWNS, {}, clear=True), patch.object(ai, "GROQ_API_KEY", "fixture"), \
                patch.object(ai, "_providers", return_value=(("Groq", "test"),)), \
                patch.object(ai, "_analyze_groq", side_effect=throttle) as call:
            for _ in range(2):
                with self.assertRaises(ai.AnalysisDeferred):
                    ai.analyze("Central bank rate decision", queued=True)
            self.assertEqual(call.call_count, 1)
            ai._PROVIDER_COOLDOWNS.clear()
            call.side_effect = None
            call.return_value = {"title": "test"}
            self.assertEqual(ai.analyze("Central bank decision", queued=True)["_analysis_model"], "test")

    def test_cache_budget_and_expiry(self):
        with patch.object(market, "_CACHE", {}), patch.object(market, "_CACHE_BUDGET", 1024):
            for i in range(200):
                market._cached(str(i), 50, lambda: "x" * 256)
            self.assertLessEqual(sum(r[2] for r in market._CACHE.values()), 1024)
            self.assertEqual(market._cached("big", 60, lambda: "a"*2048), "a"*2048)
            self.assertNotIn("big", market._CACHE)
            market._cached("old", -1, lambda: 1)
            market._cached("new", 1, lambda: 2)
            self.assertNotIn("old", market._CACHE)

    def test_mapping(self):
        for pair in [("btc", "BTC-USD"), ("BRK.B", "BRK-B")]:
            self.assertEqual(len(set(map(miniapp_menu.news_key, pair))), 1)
        self.assertNotEqual(miniapp_menu.news_key("SPY"), miniapp_menu.news_key("^GSPC"))
        self.assertNotEqual(miniapp_menu.news_key("BRK.A"), miniapp_menu.news_key("BRK.B"))
        self.assertFalse(miniapp_menu.news_key("NULL"))

    def test_cost_stress_and_missing_values(self):
        report = track_record.evidence([("short", 24, 1, 0.4), ("long", 48, 0, None)])
        self.assertEqual((report["n"], report["positive"], report["stress"]), (1, 1, 0.2))
        self.assertIsNone(track_record.evidence([])["median_net"])

    def test_cgroup(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root, patch.object(ops_resources, "CG", Path(root)):
            events = Path(root) / "memory.events"
            events.write_text("oom_kill 1")
            previous = {}
            ops_resources.local([], {}, {}, 0, previous)
            events.write_text("oom_kill 2")
            issues = {}
            ops_resources.local([], issues, {}, 1, previous)
            self.assertEqual(issues["Память контейнера"][0], 2)


class StorageQuality(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DB_PATH", root + "/db"))
        self.enterContext(patch.object(storage.db_compat, "DATABASE_URL", ""))
        self.enterContext(patch.object(storage.failover, "enabled", return_value=False))
        await storage.init_db()

    async def test_history_preserved_and_quarantined(self):
        now = datetime.now(timezone.utc).isoformat()
        await storage.save_recommendation("CL=F", "old", "short", 2.55)
        await storage.update_recommendation_result(1, 80.39, False, -3052.55, evaluated_at=now)
        for i in (2, 3, 4):
            await storage.save_recommendation("NVDA", "test", "long", 100, confidence=.8,
                                              quote_end=now, quote_identity=IDENTITY)
        await storage.update_recommendation_result(2, 102, True, 2, evaluated_at=now,
                                                   evaluation={"net_pnl_percent":1.8, "round_trip_cost_bps":20})
        await storage.update_recommendation_result(3, 201, True, 101, evaluated_at=now)
        with patch.object(charting, "signal_entry", return_value=None):
            await pipeline._track_recommendation({"ticker":"CL=F", "recommendation":"long"})
        stats = await storage.get_accuracy_stats(verified_only=True, fixed_horizon=True)
        self.assertEqual((stats["recorded"], stats["total"], stats["pending"], stats["excluded"]), (5, 1, 1, 3))
        self.assertEqual(stats["calibration"][0]["count"], 1)
        self.assertEqual(stats["evidence"]["median_net"], 1.8)
        self.assertEqual((await storage.get_track_record_by_category(verified_only=True))[0]["count"], 1)
        rows = {r["id"]:r for r in await storage.get_recent_recommendations(verified_only=True)}
        self.assertIsNone(rows[1]["pnl_percent"])
        self.assertEqual(rows[3]["quality"], "review")
        self.assertEqual(rows[2]["quote_identity"], IDENTITY)
        self.assertEqual(len(await storage.get_recent_recommendations()), 5)
        async with storage.db_compat.connect(storage.DB_PATH) as db:
            await db.execute("UPDATE recommendations SET entry_time=datetime('now','-2 days') WHERE id=4")
            await db.commit()
        self.assertEqual([x["id"] for x in await storage.get_unchecked_recommendations()], [4])
        async with storage.db_compat.connect(storage.DB_PATH) as db:
            await db.execute("UPDATE recommendations SET posted_at=datetime('now','-14 days') WHERE id=4")
            await db.commit()
        self.assertEqual(await storage.get_unchecked_recommendations(), [])
        self.assertEqual((await storage.get_recent_recommendations())[-1]["quality"], "expired")

    async def test_lifecycle_and_retry_are_idempotent(self):
        # Monday 10:00 New York to Tuesday 10:00. Last half-hour is not a full bar.
        start = datetime(2025, 1, 6, 15, tzinfo=timezone.utc)
        await storage.save_recommendation("NVDA", "test", "short", 100, quote_end=start.isoformat(),
                                          quote_identity=IDENTITY)
        async with storage.db_compat.connect(storage.DB_PATH) as db:
            await db.execute("UPDATE recommendations SET entry_time=?", (start.isoformat(),))
            await db.commit()
        bars = pd.DataFrame({"Open":[100]*5, "Close":[98, 98, 98, 98, 97]},
                            index=pd.date_range(start + timedelta(minutes=30), periods=5, freq="h"))
        bars.attrs["quote_identity"] = IDENTITY
        with patch.object(charting, "_fetch_yfinance_history", return_value=None):
            await pipeline.check_recommendations()
        self.assertEqual(len(await storage.get_unchecked_recommendations()), 1)
        with patch.object(charting, "_fetch_yfinance_history", return_value=bars.iloc[:-1]):
            await pipeline.check_recommendations()
        self.assertEqual(len(await storage.get_unchecked_recommendations()), 1)
        with patch.object(charting, "_fetch_yfinance_history", side_effect=[bars, None]):
            await pipeline.check_recommendations()
            await pipeline.check_recommendations()
        stats = await storage.get_accuracy_stats(verified_only=True, fixed_horizon=True)
        self.assertEqual((stats["total"], stats["correct"], stats["avg_net_pct"]), (1, 1, 2.8))

    async def test_future_story_waits_for_source(self):
        now = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=3)))
        item = {"id":"future", "title":"Oil", "published_at": (now + timedelta(minutes=10)).isoformat()}
        with patch.object(ai, "analyze") as analyze:
            self.assertFalse(await pipeline._publish_breaking_item(None, item))
            analyze.assert_not_called()
        self.assertEqual(await storage.get_pending_news(), [])
        item["published_at"] = (now - timedelta(minutes=10)).isoformat()
        await storage.archive_news_items([item])
        self.assertTrue((await storage.get_pending_news())[0]["published_at"].endswith("+00:00"))
