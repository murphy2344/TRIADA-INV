from datetime import datetime
import unittest
from unittest.mock import Mock, patch

from modules import econ_calendar, miniapp_terminal


class ResearchAvailabilityTests(unittest.TestCase):
    def test_technical_uses_fallback_daily_history_and_requires_enough_bars(self):
        bars = [{"close": float(i), "volume": None, "session_date": "2026-12-11"}
                for i in range(1, 101)]
        with (
            patch.object(miniapp_terminal.miniapp_chart, "history", return_value=[]),
            patch.object(miniapp_terminal.miniapp_history, "fallback",
                         return_value=(bars, bars, "Alpha Vantage", "1d")),
        ):
            result = miniapp_terminal._daily_research("NVDA")
        self.assertEqual(result["source"], "Alpha Vantage")
        self.assertEqual(result["observed_at"], "2026-12-11")
        self.assertEqual(result["metrics"], {"rsi": 100, "sma_20": 90.5, "sma_50": 75.5})

    def test_analyst_fallback_uses_latest_observed_ratings_for_requested_symbol(self):
        row = dict(symbol="NVDA", period="2026-12-01", strongBuy=12, buy=5, hold=2, sell=0, strongSell=0)
        with (
            patch.object(miniapp_terminal.miniapp_market, "_cached", return_value=None),
            patch.object(miniapp_terminal, "_finnhub_research", return_value=[
                row, {**row, "period": "2026-11-01", "buy": 3},
                {**row, "symbol": "AAPL", "period": "2027-01-01"},
            ]),
        ):
            result = miniapp_terminal._analyst_research("NVDA")
        self.assertEqual(result["source"], "Finnhub")
        self.assertEqual(result["observed_at"], "2026-12-01")
        self.assertEqual(result["metrics"]["buy"], 5)
        self.assertNotIn("target_mean", result["metrics"])

    def test_calendar_requests_unpublished_release_dates_from_fred(self):
        response = Mock()
        response.json.return_value = {"release_dates": [{"date": "2026-12-23"}]}
        with (
            patch.object(econ_calendar, "FRED_API_KEY", "test"),
            patch.object(econ_calendar.datetime, "datetime", wraps=datetime) as clock,
            patch.object(econ_calendar.requests, "get", return_value=response) as get,
        ):
            clock.now.return_value = datetime(2026, 12, 13)
            results = econ_calendar.fetch_upcoming()
        self.assertTrue(results)
        self.assertTrue(all(call.kwargs["params"]["include_release_dates_with_no_data"] == "true"
                            for call in get.call_args_list))

    def test_bls_schedule_fills_calendar_without_fred(self):
        response = Mock(text="""
        <table>
          <tr><th>Tuesday, December 15, 2026</th><td>08:30 AM</td>
          <td><a>Producer Price Index for November 2026</a></td></tr>
          <tr><th>Friday, December 04, 2026</th><td>08:30 AM</td>
          <td>Employment Situation for November 2026</td></tr>
        </table>
        """)
        with (
            patch.object(econ_calendar, "FRED_API_KEY", ""),
            patch.object(econ_calendar.datetime, "datetime", wraps=datetime) as clock,
            patch.object(econ_calendar.requests, "get", return_value=response),
        ):
            clock.now.return_value = datetime(2026, 12, 13)
            results = econ_calendar.upcoming_macro_events()
        self.assertEqual([(event["date"].isoformat(), event["source"]) for event in results],
                         [("2026-12-15", "BLS")])
