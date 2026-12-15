import unittest
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, patch

from modules import ai_analyzer, editorial, news_sources, news_visual, pipeline, telegram_sender


class NewsroomTests(unittest.IsolatedAsyncioTestCase):
    def test_selects_largest_still(self):
        media = [{"url": "https://example.org/a", "width": 1},
                 {"url": "https://example.org/b", "medium": "video", "width": 1920},
                 {"url": "https://example.org/c", "width": "800"}]
        self.assertEqual(news_sources._extract_rss_image({"media_content": media}), media[2]["url"])

    def test_watch_is_optional_and_not_a_target(self):
        analysis = ai_analyzer._normalize_result({
            "watch_ru": "Снижение маржи покажет, удалось ли переложить расходы на покупателей.",
            "assets": ["ABC", "ABC"], "chart_ticker": "ABC", "chart_needed": False,
        }, "BREAKING")
        text = editorial.breaking(analysis, "Биржа", None)
        self.assertIn("За чем следить", text)
        self.assertEqual(text.count("ABC"), 1)
        self.assertFalse(analysis["needs_chart"])
        self.assertNotIn("За чем следить", editorial.digest([{**analysis, "watch": "Цель 120 USD"}]))

    def test_chart_rejects_stale_and_future_data(self):
        for day in ("2026-12-01", "2026-12-16"):
            quote = {"ticker": "ABC", "observed_at": day, "values": [30, 31]}
            with patch.object(news_visual.charting, "get_sparkline_data", return_value=quote):
                self.assertIsNone(news_visual.chart("ABC", date(2026, 12, 15)))

    def test_crypto_fallback_keeps_provider_and_dates(self):
        bars = [{"session_date": "2026-12-14", "close": 80}, {"session_date": "2026-12-15", "close": 75}]
        with patch.object(news_visual.charting, "get_sparkline_data", return_value=None), \
                patch.object(news_visual.miniapp_market, "_cached", return_value=bars):
            data = news_visual.daily_series("btc")
        self.assertEqual((data["ticker"], data["source"]), ("BTC-USD", "Coinbase Exchange"))
        self.assertEqual(data["started_at"], "2026-12-14")
        self.assertEqual(data["values"], [80, 75])

    async def test_lead_uses_source_picture_after_chart_failure(self):
        lead = dict(needs_chart=True, ticker="ABC", _rss_image="https://example.org/article.png", _source="A&B")
        with patch.object(news_visual, "chart", return_value=None), \
                patch.object(telegram_sender, "_download_remote_image", AsyncMock(return_value=b"image")) as download:
            media, text = await pipeline._edition_media("HOURLY", datetime.now(timezone.utc), [lead], "Обзор")
        self.assertEqual(media, b"image")
        self.assertIn("Фото к новости 01 · A&amp;B", text)
        download.assert_awaited_once_with(lead["_rss_image"])
        self.assertNotIn("_visual", lead)

    async def test_recap_does_not_attribute_current_chart_to_old_news(self):
        with patch.object(pipeline, "_get_media", AsyncMock()) as fetch, \
                patch.object(pipeline, "_edition_cover", AsyncMock(return_value=b"cover")):
            media, _ = await pipeline._edition_media("MONTHLY", datetime.now(timezone.utc), [{"ticker": "ABC"}], "Итоги")
        self.assertEqual(media, b"cover")
        fetch.assert_not_awaited()

    async def test_failed_attachment_preserves_source_and_controls(self):
        bot = AsyncMock()
        bot.send_photo.side_effect = TimeoutError()
        caption = '<a href="https://example.org">Биржа</a>\n\n<i>Иллюстрация из ленты источника.</i>'
        ok, _ = await telegram_sender.send_photo_text_detailed(bot, b"image", caption, "1", reply_markup="menu")
        self.assertTrue(ok)
        message = bot.send_message.await_args.kwargs
        self.assertEqual(message["reply_markup"], "menu")
        self.assertEqual(message["text"], caption.split("\n")[0])
