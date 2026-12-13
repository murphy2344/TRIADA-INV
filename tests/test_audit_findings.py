import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pandas as pd

from modules import alert_checker, charting, pipeline


class AuditFindingsTests(unittest.IsolatedAsyncioTestCase):
    def test_evaluation_excludes_bars_crossing_start_or_deadline(self):
        bars = pd.DataFrame(
            {"Close": [500, 101, 102, 250], "Low": [1, 97, 99, 1], "High": [500, 105, 106, 250]},
            index=pd.date_range("2025-01-02T10:00:00Z", periods=4, freq="h"),
        )
        with patch.object(charting, "_fetch_yfinance_history", return_value=bars):
            result = charting.get_price_metrics("NVDA", 100, "2025-01-02T10:30:00Z", "long", 3)
        self.assertEqual(result["evaluated_at"], "2025-01-02T13:00:00+00:00")
        self.assertEqual(result["price_after"], 102)
        self.assertEqual(result["pnl_percent"], 2)
        self.assertEqual(result["max_drawdown_percent"], -3)

    def test_benchmark_uses_matching_bar_times_and_direction(self):
        times = pd.date_range("2025-01-02T10:00:00Z", periods=4, freq="h")
        asset = pd.DataFrame({"Open": [500, 100, 104, 120], "Close": [500, 104, 110, 125]}, index=times)
        reference = pd.DataFrame({"Open": [12, 200, 202, 260], "Close": [12, 204, 206, 270]}, index=times)
        for ref, available in ((reference, True), (reference.drop(times[2]), False)):
            with self.subTest(available=available), patch.object(
                charting, "_fetch_yfinance_history", side_effect=[asset, ref],
            ):
                result = charting.get_price_metrics("NVDA", 100, "2025-01-02T10:30:00Z", "short", 3, benchmark="SPY")
                self.assertEqual(result["evaluated_at"], "2025-01-02T13:00:00+00:00")
                if available:
                    self.assertAlmostEqual(result["benchmark_pnl_percent"], -3)
                    self.assertAlmostEqual(result["matched_excess_percent"], -7)
                    self.assertEqual(result["benchmark_start"], "2025-01-02T11:00:00+00:00")
                else:
                    self.assertNotIn("benchmark_pnl_percent", result)
                    self.assertAlmostEqual(result["pnl_percent"], 10)

    def test_price_alert_requires_recent_timestamped_observation(self):
        now = datetime.now(timezone.utc)
        valid = {"price": 101, "source": "Finnhub", "observed_at": now.isoformat()}
        quotes = [valid, {**valid, "observed_at": now.date().isoformat()},
                  {**valid, "observed_at": (now - timedelta(hours=2)).isoformat()}]
        with patch.object(alert_checker.miniapp_market, "quote", side_effect=quotes):
            observed = alert_checker._fetch_prices(["NVDA", "SPY", "AAPL"])
        self.assertEqual(observed, {"NVDA": valid, "SPY": None, "AAPL": None})

    async def test_digest_archives_delivered_edition_and_links(self):
        now = datetime(2025, 1, 2, tzinfo=timezone.utc)
        with patch.object(pipeline, "_archive_news_items", new_callable=AsyncMock) as archive:
            await pipeline._archive_digest(
                "HOURLY", now, '<b>Рынок сегодня</b> <a href="https://example.com/">Источник</a>',
                [{"ticker": "NVDA", "affected_assets": ["NVDA", "SPY"]}],
            )
        edition = archive.await_args.args[0][0]["publication"]
        self.assertEqual(edition["summary_ru"], "Рынок сегодня Источник")
        self.assertEqual(edition["affected_assets"], ["NVDA", "SPY"])
        self.assertEqual(edition["edition_links"], ["https://example.com/"])

    async def test_exchange_opening_retries_failed_send_and_skips_delivered_session(self):
        now = datetime(2025, 1, 2, 14, 31, tzinfo=timezone.utc)
        opening = (now - timedelta(minutes=1)).isoformat()
        exchange = {"code": "XNYS", "name": "Нью-Йорк", "symbol": "^GSPC", "sessions": [{"open": opening}]}
        with patch("modules.exchange_sessions.exchange_windows", return_value=[exchange]), \
             patch.object(pipeline.storage, "get_meta", new_callable=AsyncMock, side_effect=[None, None, opening]), \
             patch.object(pipeline.storage, "set_meta", new_callable=AsyncMock) as save, \
             patch.object(pipeline.telegram_sender, "send_photo_text", new_callable=AsyncMock,
                          side_effect=[False, True]) as send, \
             patch.object(pipeline, "_archive_news_items", new_callable=AsyncMock), \
             patch.object(pipeline, "_topic_kwargs_for_key", return_value={}):
            for _ in range(3):
                await pipeline.run_exchange_openings(object(), now)
        self.assertEqual(send.await_count, 2)
        save.assert_awaited_once_with("exchange-open:XNYS", opening)

    async def test_group_edition_only_archives_after_delivery(self):
        with patch.object(pipeline.telegram_sender, "send_text", new_callable=AsyncMock,
                          side_effect=[False, True]) as send, \
             patch.object(pipeline, "_archive_news_items", new_callable=AsyncMock) as archive:
            text = "<b>Отчёт</b> &lt; 10"
            for delivered in [False, True]:
                returned = await pipeline._publish_group_edition(None, "COT_REPORT", text, {"chat_id": "test"})
                self.assertEqual(returned, delivered)
            self.assertEqual(send.await_count, 2)
            archive.assert_awaited_once()
            self.assertEqual(archive.await_args.args[0][0]["summary"], "Отчёт < 10")

    async def test_pulse_uses_same_readings_for_telegram_and_archive(self):
        with patch.object(pipeline.market_pulse, "_download_quote", return_value={
            "value": 4.2, "change_pct": None, "observed_date": "2026-12-08",
        }), patch.object(pipeline.storage, "get_meta", new_callable=AsyncMock, return_value="1"), \
             patch.object(pipeline.telegram_sender, "update_pinned_message", new_callable=AsyncMock,
                          return_value="1") as pin, \
             patch.object(pipeline, "_archive_news_items", new_callable=AsyncMock) as archive:
            self.assertTrue(await pipeline.update_market_pulse(None))
            self.assertIn("4.20%", pin.await_args.args[1])
            row = archive.await_args.args[0][0]
            self.assertEqual(row["id"], "digest:MARKET_PULSE")
            self.assertEqual(row["publication"]["edition_details"]["quotes"][4]["value"], 4.2)
