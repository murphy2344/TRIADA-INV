import unittest
from datetime import datetime, timezone
from unittest.mock import patch, AsyncMock

from modules import editorial, pipeline, telegram_sender, formatter, fear_greed, sector_performance


class PublicDesign(unittest.IsolatedAsyncioTestCase):
    async def test_source_photo_and_no_proxy_for_policy(self):
        story = dict(ai_category="central_bank", needs_chart=True, ticker="ABC", title="Решение по ставке")
        with patch("modules.news_visual.chart") as chart, patch.object(
                telegram_sender, "_download_remote_image", AsyncMock(return_value=b"source")):
            self.assertEqual(await pipeline._get_media(story, "https://example.com/image", "urgent"), b"source")
            self.assertEqual(story["_visual"], "photo")
            image = await pipeline._get_media(story, post_category="urgent")
            self.assertTrue(image.startswith(b"\xff\xd8"))
            self.assertEqual(story["_visual"], "cover")
            chart.assert_not_called()

    async def test_no_recent_quote_in_place_of_previous_close(self):
        opening = datetime(2026, 12, 16, tzinfo=timezone.utc)
        ex = dict(code="XNYS", symbol="^GSPC")
        row = dict(symbol="^GSPC", previous_date="2026-12-15", date="2026-12-16", price=55, prev_close=52)
        with patch("modules.exchange_sessions.last_completed_session", return_value="2026-12-15"), patch(
                "modules.market_snapshot._fetch_ticker_data", AsyncMock(return_value=row)):
            self.assertIn("52.00", await pipeline._previous_close(ex, opening))
            row["previous_date"] = "2026-12-10"
            self.assertFalse(await pipeline._previous_close(ex, opening))

    def test_links_survive_text_and_photo_fallback(self):
        link = '<a href="https://example.org/a?x=3&amp;y=4">Источник</a>'
        self.assertIn("https://example.org/a?x=3&y=4", telegram_sender._fallback_text(link))
        source = link + " · 16.12.2026 · 14:31 МСК"
        message = editorial.compact_digest("<b>01 / Отчёт</b>\nФакт\n" + source)
        self.assertTrue(message.endswith("</blockquote>\n" + source))

    def test_balanced_public_report(self):
        report = "📊 <b>Рынки</b>\n" + "<b>Цена</b> &amp; <code>123</code>\n"*650 + "#Рынки #Тест"
        parts = telegram_sender.report_parts(editorial.report_text(report))
        self.assertGreater(len(parts), 1)
        self.assertEqual(sum(p.count("123") for p in parts), 650)
        for part in parts:
            self.assertNotIn("#", part)
            self.assertNotIn("📊", part)
            self.assertEqual(part.count("<b>"), part.count("</b>"))
            self.assertLessEqual(len(telegram_sender._plain_text(part).encode("utf-16-le")), 8192)

    def test_no_synthetic_sentiment_or_unmatched_sector_average(self):
        output = fear_greed.format_dashboard({"indices": [("Dow Jones", -1, "2026-12-15")],
                                               "put_call": {"value": 55}})
        self.assertIn("Dow Jones  -1.00%", output)
        self.assertNotIn("Put/Call", output)
        sectors = [dict(symbol="XLK", observed_at="2026-12-15", change_pct=-1),
                   dict(symbol="XLP", observed_at="2026-12-14", change_pct=8)]
        summary = sector_performance.format_sector_performance(sectors)
        self.assertNotIn("XLP", summary)
        self.assertNotIn("Среднее", summary)
        self.assertIn("1 из 11", summary)

    def test_zero_estimate_is_real_missing_is_not(self):
        output = formatter.fmt_earnings_recent([dict(ticker="ABC", reported=0, estimate=float("nan")),
                                                dict(ticker="DEF", reported=1.2, estimate=0)])
        self.assertNotIn("прогноз nan", output)
        self.assertIn("факт 0.00", output)
        self.assertIn("прогноз 0.00", output)
