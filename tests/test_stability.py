import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from modules import runtime_budget as budget, ops_events, ops_resources
from modules import miniapp_market as market, news_sources as rss, storage
from modules import ai_analyzer as ai, critic


class Stability(unittest.IsolatedAsyncioTestCase):
    async def test_batch_isolation_and_cancel(self):
        entered, release = asyncio.Event(), asyncio.Event()
        order = []

        async def hold():
            entered.set()
            await release.wait()

        async def append(name):
            order.append(name)

        with patch.object(budget, "cleanup"), patch.object(ops_events, "record"):
            first = asyncio.create_task(ops_events.run_job("morning", hold))
            await asyncio.wait_for(entered.wait(), 1)
            second = asyncio.create_task(ops_events.run_job("market_snapshot", append, "snapshot"))
            await asyncio.sleep(0)
            await asyncio.wait_for(ops_events.run_job("breaking", append, "breaking"), 1)
            self.assertEqual(order, ["breaking"])
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            await asyncio.wait_for(second, 1)
            self.assertEqual(order, ["breaking", "snapshot"])

    def test_limit_and_cache(self):
        with tempfile.TemporaryDirectory() as root, patch.object(budget, "CG", Path(root)):
            cap = Path(root) / "memory.max"
            cap.write_text("max")
            self.assertFalse(budget.under_pressure(500))
            cap.write_text(str(512 * budget.MIB))
            self.assertFalse(budget.under_pressure(409))
            self.assertTrue(budget.under_pressure(410))
        cache = {i: (0, None, budget.MIB) for i in range(10)}
        with patch.object(market, "_CACHE", cache):
            market.shrink_cache()
            self.assertEqual(list(cache), [7, 8, 9])

    async def test_cleanup_failure_does_not_change_result(self):
        with patch.object(budget, "reclaim", side_effect=OSError), patch.object(ops_events, "record"):
            self.assertEqual(await ops_events.run_job("morning", asyncio.sleep, 0, result=42), 42)

    def test_stream_overflow_stops_and_closes(self):
        class Stream:
            status_code = 200
            close = Mock()
            raise_for_status = Mock()

            def iter_content(self, size):
                yield b"1234"
                yield b"5"
                raise AssertionError("read beyond limit")

        key = "test oversized"
        with patch.object(rss.requests, "get", return_value=Stream()), patch.object(rss, "RSS_MAX_BYTES", 4), \
                patch.dict(rss._feed_items_cache, {key: [{"title": "cached"}]}), \
                patch.object(rss.feedparser, "parse") as parse:
            self.assertEqual(rss._fetch_one(key, "https://example.test", 1), [{"title": "cached"}])
            parse.assert_not_called()
            Stream.close.assert_called_once()

    def test_settings_names_only(self):
        with patch.dict(os.environ, {"NEON_API_KEY": "hidden"}, clear=True):
            keys = ops_resources.missing_settings()
            self.assertNotIn("NEON_API_KEY", keys)
            self.assertNotIn("hidden", keys)
            self.assertIn("UPSTASH_DATABASE_ID", keys)

    def test_review_exception_releases_slot(self):
        with patch.object(critic, "_review", side_effect=ValueError):
            with self.assertRaises(ValueError):
                critic.review("", "", "")
        self.assertTrue(ai._QUEUE_SLOTS.acquire(False))
        try:
            self.assertFalse(ai._QUEUE_SLOTS.acquire(False))
        finally:
            ai._QUEUE_SLOTS.release()

    async def test_summary_excludes_missing_prices(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DB_PATH", root + "/db"))
        self.enterContext(patch.object(storage.db_compat, "DATABASE_URL", ""))
        self.enterContext(patch.object(storage.failover, "enabled", return_value=False))
        await storage.init_db()
        await storage.save_recommendation("NVDA", "test", "long", None)
        with patch("modules.track_record.evidence", side_effect=AssertionError):
            stats = await storage.get_accuracy_stats(verified_only=True, fixed_horizon=True, details=False)
        self.assertEqual(stats["missing_entry"], 1)
        self.assertEqual(stats["total"], 0)
        self.assertIsNone(stats["accuracy_pct"])
