import unittest
from unittest.mock import patch

from modules.miniapp_chart import session_summary
from modules import miniapp_market


def bar(day, opening, close, volume):
    return {
        "session_date": day, "open": opening, "close": close,
        "high": max(opening, close), "low": min(opening, close),
        "volume": volume,
    }


class ChartSummaryTests(unittest.TestCase):
    def test_terminal_uses_previous_session_at_requested_resolution(self):
        opening = [{**bar("2026-12-14", 128, 129, 200), "time": f"2026-12-14T14:{minute}:00Z"}
                   for minute in (30, 35)]
        previous = {**bar("2026-12-11", 127, 128, 250), "time": "2026-12-11T20:55:00Z"}
        with (
            patch.object(miniapp_market, "_CACHE", {}),
            patch.object(miniapp_market.miniapp_chart, "history", return_value=opening) as history,
            patch.object(miniapp_market.miniapp_history, "fallback",
                         return_value=([previous, *opening], [], "Twelve Data", "5m")),
        ):
            result = miniapp_market.terminal_history("NVDA", "5m")
        history.assert_called_once_with("NVDA", "5d", "5m")
        self.assertEqual(result["source"], "Twelve Data")
        self.assertEqual(result["interval"], "5m")
        self.assertEqual(result["bars"], [previous, *opening])

    def test_terminal_reports_fallback_resolution_and_rejects_unknown_interval(self):
        daily = [{**bar(day, 127, 128, 250), "time": day} for day in ("2026-12-10", "2026-12-11")]
        with (
            patch.object(miniapp_market, "_CACHE", {}),
            patch.object(miniapp_market.miniapp_chart, "history", return_value=[]),
            patch.object(miniapp_market.miniapp_history, "fallback",
                         return_value=(daily, daily, "Alpha Vantage", "1d")),
        ):
            self.assertEqual(miniapp_market.terminal_history("NVDA", "1m"),
                             {"source": "Alpha Vantage", "interval": "1d", "bars": daily})
            with self.assertRaises(ValueError):
                miniapp_market.terminal_history("NVDA", "2s")

    def test_terminal_presets_load_and_cache_each_period_separately(self):
        monthly = [bar(f"2026-12-{day:02}", 127, 128, 250) for day in range(1, 21)]
        quarterly = [bar("2026-10-01", 120, 122, 200), *monthly]
        with (
            patch.object(miniapp_market, "_CACHE", {}),
            patch.object(miniapp_market.miniapp_chart, "history", side_effect=[monthly, quarterly]) as history,
        ):
            self.assertEqual(miniapp_market.terminal_history("NVDA", "1d", "1mo")["bars"], monthly)
            self.assertEqual(miniapp_market.terminal_history("NVDA", "1d", "3mo")["bars"], quarterly)
            self.assertEqual(miniapp_market.terminal_history("NVDA", "1d", "1mo")["bars"], monthly)
            self.assertEqual([call.args for call in history.call_args_list],
                             [("NVDA", "1mo", "1d"), ("NVDA", "3mo", "1d")])
            with self.assertRaisesRegex(ValueError, "invalid_period"):
                miniapp_market.terminal_history("NVDA", "5m", "10y")

    def test_asset_keeps_daily_fallback_resolution_and_source(self):
        daily = [
            {**bar("2026-12-07", 100, 103, 200), "time": "2026-12-07"},
            {**bar("2026-12-08", 103, 105, 250), "time": "2026-12-08"},
        ]
        with (
            patch.object(miniapp_market, "_CACHE", {}),
            patch.object(miniapp_market.miniapp_chart, "history", return_value=[]),
            patch.object(miniapp_market.miniapp_history, "fallback", return_value=(daily, daily, "Alpha Vantage", "1d")),
            patch.object(miniapp_market.charting, "_fetch_yfinance_info", return_value=None),
        ):
            result = miniapp_market.asset("SPY", "1d")
        self.assertEqual(result["source"], "Alpha Vantage")
        self.assertEqual(result["interval"], "1d")
        self.assertEqual(result["session"]["previous_close"], 103)
        self.assertIn("дневные", result["chart_note"])

    def test_news_futures_card_and_terminal_use_same_symbol_daily_fallback(self):
        daily = [{**bar(day, 5, 5.2, 250), "time": day}
                 for day in ("2026-12-10", "2026-12-11")]
        for ticker, unit in (("HG=F", "фунт"), ("ALI=F", "метрическая тонна")):
            with (
                self.subTest(ticker=ticker),
                patch.object(miniapp_market, "_CACHE", {}),
                patch.object(miniapp_market.miniapp_chart, "history",
                             side_effect=lambda symbol, period, resolution:
                             daily if (symbol, period, resolution) == (ticker, "1mo", "1d") else []),
                patch.object(miniapp_market.miniapp_history, "fallback",
                             return_value=([], [], "", "5m")),
                patch.object(miniapp_market.charting, "_fetch_yfinance_info", return_value=None),
            ):
                card = miniapp_market.asset(ticker, "1d")
                self.assertEqual(card["symbol"], ticker)
                self.assertEqual(card["exchange"], "COMEX")
                self.assertEqual(card["quote_unit"], unit)
                self.assertEqual(card["currency"], "USD")
                self.assertEqual(card["bars"], daily)
                self.assertEqual(card["observed_at"], "2026-12-11")
                self.assertEqual(card["interval"], "1d")
                self.assertEqual(miniapp_market.terminal_history(ticker, "5m"),
                                 {"bars": daily, "interval": "1d", "source": "Yahoo Finance"})

    def test_intraday_uses_previous_session_even_when_daily_already_has_today(self):
        then = bar("2026-12-07", 100, 103, 200)
        today = bar("2026-12-08", 102, 110, 50)
        latest = bar("2026-12-08", 110, 108, 25)
        result = session_summary([then, today], [then, today, latest])
        self.assertEqual(result["previous_close"], 103)
        self.assertEqual(result["close"], 110)
        self.assertEqual(result["volume"], 50)
        self.assertEqual((result["open"], result["high"], result["low"]), (102, 110, 102))

    def test_stale_intraday_does_not_override_newer_daily_session(self):
        old = bar("2026-12-07", 100, 101, 200)
        current = bar("2026-12-08", 101, 103, None)
        result = session_summary([old, current], [old])
        self.assertEqual(result["date"], "2026-12-08")
        self.assertEqual(result["close"], 103)
        self.assertIsNone(result["volume"])

    def test_no_history_never_creates_a_session(self):
        self.assertIsNone(session_summary([]))

    def test_intraday_fills_a_session_not_yet_present_in_daily_data(self):
        then = bar("2026-12-07", 100, 103, 200)
        today = bar("2026-12-08", 102, 110, 50)
        latest = bar("2026-12-08", 110, 108, 25)
        result = session_summary([then], [today, latest])
        self.assertEqual(result["previous_close"], 103)
        self.assertEqual(result["close"], 108)
        self.assertEqual(result["volume"], 75)
