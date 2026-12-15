import tempfile
from datetime import timezone
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

from modules import edition_selection, market_pulse, market_snapshot, market_screener, pipeline, storage, telegram_sender


class EditionTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_archive_boundaries_and_daily_diversity(self):
        now = datetime.fromisoformat("2026-12-15T08:01:00+03:00")
        with tempfile.TemporaryDirectory() as directory, patch.object(storage, "DB_PATH", directory+"/test.db"), \
                patch.object(storage.db_compat, "DATABASE_URL", ""), patch.object(storage.failover, "enabled", return_value=False):
            async with storage.db_compat.connect(storage.DB_PATH) as db:
                await storage.init_sqlite_schema(db)
            for i, stamp in enumerate(["11-30T20:59", "11-30T21:00", "12-13T21:00", "12-15T04:05",
                                       "12-15T04:15", "12-15T05:00", "12-15T05:02", "12-15T04:45"]):
                await storage.archive_news_items([dict(id=str(i), source="Биржа", title="Тест", url=f"https://example.org/{i}",
                                                       published_at=f"2026-{stamp}:00+00:00")])
                await storage.update_news_processing(str(i), "analyzed" if i >= 3 else "published",
                    analysis=dict(title=f"Заголовок {i}", summary="Событие", impact_level="medium",
                                  source_reliability="rumor" if i == 7 else "confirmed"))
            async def ids(kind):
                return [a["_news_id"] for a in await edition_selection.select(kind, now)]
            self.assertEqual(await ids("HOURLY"), ["4", "3"])
            self.assertEqual(await ids("WEEKLY"), ["5", "2", "4", "3"])
            self.assertEqual(await ids("MONTHLY"), ["5", "2", "1", "4", "3"])

    async def test_moderate_and_rumors_wait_without_alert(self):
        with patch.object(pipeline, "_archive_news_items", AsyncMock()), \
                patch.object(pipeline.dedup, "is_duplicate", AsyncMock(return_value=False)), \
                patch.object(pipeline, "_set_news_state", AsyncMock()) as state, \
                patch.object(telegram_sender, "send_photo_text_detailed", AsyncMock()) as send:
            for impact, reliability in [("low", "confirmed"), ("medium", "partial"), ("high", "rumor")]:
                a = dict(impact_level=impact, source_reliability=reliability)
                self.assertFalse(await pipeline._publish_breaking_item(None, dict(id="1", title="Тест", analysis=a)))
                self.assertEqual(state.await_args.args[1], "analyzed")
            send.assert_not_awaited()

    async def test_media_rejoins_exact_rss_and_chart_alias(self):
        from modules import news_sources
        item = dict(id="id", title="Заголовок", published_at=datetime.now(pipeline.MSK).isoformat())
        with patch.object(news_sources, "fetch_news", return_value=[dict(item, rss_image="https://example.org/p.png")]), \
                patch.object(storage, "get_pending_news", AsyncMock(return_value=[item.copy()])), \
                patch.object(pipeline, "_archive_news_items", AsyncMock(return_value=True)), \
                patch.object(pipeline, "_publish_breaking_item", AsyncMock(return_value=True)) as post:
            await pipeline.run_breaking(None)
            self.assertEqual(post.await_args.args[1]["rss_image"], "https://example.org/p.png")
        with patch.object(pipeline.charting, "get_sparkline_data", return_value={
                "ticker": "BTC-USD", "values": [50, 51], "observed_at": datetime.now(timezone.utc).date().isoformat()}):
            self.assertTrue((await pipeline._get_media(dict(ticker="BTC", needs_chart=True))).startswith(b"\xff\xd8"))
            self.assertIsNone(await pipeline._get_media(dict(ticker="AAPL", needs_chart=True)))

    async def test_long_edition_preserves_html(self):
        bot = AsyncMock()
        story = "<b>" + "Я"*2400 + "</b>"
        self.assertTrue(await telegram_sender.send_two_messages(bot, None, "Обзор", story+"\n\n"+story, "1"))
        self.assertEqual([x.kwargs["text"] for x in bot.send_message.await_args_list], ["Обзор", story, story])

    async def test_empty_snapshot_and_signed_leaders(self):
        self.assertEqual(market_snapshot.format_market_snapshot({"indices": {}}), "")
        with patch.object(market_screener, "SCAN_UNIVERSE", ["ABC"]), \
                patch.object(market_screener, "_fetch_ticker_technical", AsyncMock(return_value=dict(symbol="ABC", price=10, change_pct=1))):
            result = await market_screener.scan_top_movers()
            self.assertFalse(result["losers"])
            self.assertEqual(len(result["gainers"]), 1)

    def test_pulse_uses_basis_points_and_observation_date(self):
        text = market_pulse.build_pulse_text(dict(as_of="2026-12-15T04:00:00Z", quotes=[
            dict(label="10Y", value=4.2, previous=4.1, observed_date="2026-12-14")]))
        for fragment in ("+10.0 б.п.", "4.20%", "2026-12-14", "07:00 МСК", "Yahoo Finance"):
            self.assertIn(fragment, text)
