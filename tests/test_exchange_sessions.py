import unittest
from datetime import datetime, timezone

from modules.exchange_sessions import exchange_windows, last_completed_session


class ExchangeSessionsTests(unittest.TestCase):
    def schedule(self, month, day):
        now = datetime(2026, month, day, tzinfo=timezone.utc)
        return {entry["code"]: entry["sessions"][0] for entry in exchange_windows(now)}

    def test_tokyo_lunch_and_local_summer_time(self):
        winter = self.schedule(12, 9)
        summer = self.schedule(7, 6)
        self.assertIn("T02:30:00", winter["XTKS"]["break_start"])
        self.assertIn("T03:30:00", winter["XTKS"]["break_end"])
        self.assertIn("T06:30:00", winter["XTKS"]["close"])
        self.assertIn("T08:00:00", winter["XLON"]["open"])
        self.assertIn("T07:00:00", summer["XLON"]["open"])
        self.assertIn("T14:30:00", winter["XNYS"]["open"])
        self.assertIn("T13:30:00", summer["XNYS"]["open"])

    def test_holiday_skips_and_early_close(self):
        christmas = self.schedule(12, 25)
        self.assertTrue(christmas["XLON"]["open"].startswith("2026-12-29"))
        self.assertTrue(christmas["XNYS"]["open"].startswith("2026-12-28"))
        self.assertIn("T18:00:00", self.schedule(11, 27)["XNYS"]["close"])

    def test_last_completed_session_handles_holidays_and_intraday(self):
        self.assertEqual(last_completed_session("XNYS", datetime(2026, 12, 25, 16, tzinfo=timezone.utc)), "2026-12-24")
        self.assertEqual(last_completed_session("XNYS", datetime(2026, 12, 28, 19, tzinfo=timezone.utc)), "2026-12-24")
        self.assertEqual(last_completed_session("XNYS", datetime(2026, 12, 28, 21, 1, tzinfo=timezone.utc)), "2026-12-28")
