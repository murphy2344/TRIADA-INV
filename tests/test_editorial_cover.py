import io
import unittest
from datetime import datetime, timezone

from modules.editorial_cover import LIMITS, cover_context, render_cover


class EditorialCoverTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 15, 4, 30, tzinfo=timezone.utc)

    def test_context_limits_match_digest_and_remove_duplicate_assets(self):
        stories = [
            {"ticker": "SPY", "affected_assets": ["SPY", "QQQ", "<bad>"]},
            {"affected_assets": ["QQQ", "GC=F"]},
            {}, {}, {"ticker": "TLT"}, {"ticker": "EXCLUDED"},
        ]
        for kind, limit in LIMITS.items():
            context = cover_context(kind, self.now, stories)
            self.assertEqual(context["count"], limit)
            self.assertEqual(context["date"], "15.12.2026  ·  07:30 МСК")
            self.assertEqual(context["tickers"], ["SPY", "QQQ"] + (["GC=F"] if limit >= 2 else []) + (["TLT"] if limit == 5 else []))

    def test_empty_edition_has_no_invented_tickers(self):
        context = cover_context("MORNING", self.now, [])
        self.assertEqual(context["count"], 0)
        self.assertEqual(context["tickers"], [])

    def test_rejects_unknown_kind_and_naive_time(self):
        with self.assertRaises(ValueError):
            cover_context("UNKNOWN", self.now, [])
        with self.assertRaises(ValueError):
            cover_context("MORNING", self.now.replace(tzinfo=None), [])

    def test_all_covers_are_valid_jpeg_and_change_with_content(self):
        from PIL import Image
        for kind in LIMITS:
            empty = render_cover(kind, self.now, [])
            populated = render_cover(kind, self.now, [{"ticker": "SPY"}])
            self.assertNotEqual(empty, populated)
            with Image.open(io.BytesIO(populated)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (1200, 675))
                image.verify()


if __name__ == "__main__":
    unittest.main()
