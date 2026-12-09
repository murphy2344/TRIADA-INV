import unittest

from modules.miniapp_chart import session_summary


def bar(day, opening, close, volume):
    return {
        "session_date": day, "open": opening, "close": close,
        "high": max(opening, close), "low": min(opening, close),
        "volume": volume,
    }


class ChartSummaryTests(unittest.TestCase):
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
