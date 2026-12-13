import unittest
from datetime import datetime, timezone

from modules.exchange_sessions import exchange_windows, last_completed_session


class ExchangeSessionsTests(unittest.TestCase):
    def schedule(self, month, day):
        now = datetime(2026, month, day, tzinfo=timezone.utc)
        return {entry["code"]: next((session for session in entry["sessions"]
                                     if datetime.fromisoformat(session["close"]) > now), None)
                for entry in exchange_windows(now)}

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

    def test_singapore_break_holidays_and_half_day(self):
        december = self.schedule(12, 14)["XSES"]
        self.assertIn("T01:00:00", december["open"])
        self.assertIn("T04:00:00", december["break_start"])
        self.assertIn("T05:00:00", december["break_end"])
        self.assertIn("T09:00:00", december["close"])
        half_day = self.schedule(12, 24)["XSES"]
        self.assertEqual(half_day["close"], "2026-12-24T04:00:00+00:00")
        self.assertIsNone(half_day["break_start"])
        records = exchange_windows(datetime(2027, 2, 5, tzinfo=timezone.utc))
        sgx = next(record["sessions"] for record in records if record["code"] == "XSES")
        self.assertTrue(any(row["open"].startswith("2027-02-09") for row in sgx))
        self.assertFalse(any(row["open"].startswith("2027-02-08") for row in sgx))

    def test_new_zealand_is_included_across_utc_dates(self):
        nzx = next(item for item in exchange_windows(datetime(2026, 12, 13, 23, tzinfo=timezone.utc))
                   if item["code"] == "XNZE")
        self.assertTrue(any(row["open"] == "2026-12-13T21:00:00+00:00" and
                            row["close"] == "2026-12-14T03:45:00+00:00" for row in nzx["sessions"]))
