import unittest
from modules import editorial


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.story = {
            "title": "Ставка < прогноз",
            "summary": "Регулятор сообщил решение.",
            "impact_level": "high",
            "impact_text": "Стоимость финансирования может измениться.",
            "affected_assets": ["SPY", "TLT"],
            "scenario": "Если доходности снизятся, облигации могут вырасти.",
            "risk": "Инфляция может оказаться выше ожиданий.",
            "timeframe": "short",
            "confidence": 0.99,
            "recommendation": "long",
            "_source": "Регулятор",
            "_url": "https://example.org/release?a=1&b=2",
            "_source_at": "2026-12-14T16:00:00Z",
        }

    def test_public_news_separates_interpretation_and_risk(self):
        text = editorial.breaking(self.story, self.story["_source"], self.story["_url"])
        for expected in ("Ставка &lt; прогноз", "Почему важно", "Сценарий · оценка модели",
                         "Риск", "SPY · TLT", "14.12.2026 · 19:00 МСК", "&amp;b=2"):
            self.assertIn(expected, text)
        self.assertNotIn("99%", text)
        self.assertNotIn("Лонг", text)

    def test_rumor_and_critic_disagreement_are_visible(self):
        text = editorial.breaking({**self.story, "source_reliability": "rumor",
                                  "_critic": {"agree": False, "critic_note": "Нет подтверждения"}},
                                 "Источник", None)
        self.assertIn("не подтверждено", text)
        self.assertIn("Альтернативная оценка", text)
        self.assertIn("Нет подтверждения", text)

    def test_missing_and_invalid_source_does_not_invent_date_or_link(self):
        text = editorial.breaking({}, "", "javascript:alert(1)")
        self.assertNotIn("href", text)
        self.assertNotIn("Активы", text)
        self.assertIn("Источник не указан", text)
        self.assertEqual(editorial.source_time("2026-12-14"), "")

    def test_each_digest_story_has_own_source(self):
        other = {**self.story, "_source": "Биржа", "_url": "https://example.org/market"}
        text = editorial.digest([self.story, other])
        self.assertIn("01 /", text)
        self.assertIn("02 /", text)
        self.assertIn(">Регулятор</a>", text)
        self.assertIn(">Биржа</a>", text)
        self.assertNotIn("Идея:", text)

    def test_chart_requires_identity_timestamp_and_real_values(self):
        data = {"ticker": "SPY", "observed_at": "2026-12-14", "values": [100, 110, 105]}
        points = editorial.chart_points(data, "SPY")
        self.assertAlmostEqual(points[-1], 5)
        self.assertIsNone(editorial.chart_points(data, "QQQ"))
        self.assertIsNone(editorial.chart_points({**data, "values": [1, float("nan")]}, "SPY"))
        self.assertIsNone(editorial.chart_points({**data, "values": [100]}, "SPY"))
        self.assertIsNone(editorial.chart_points({**data, "observed_at": ""}, "SPY"))


if __name__ == "__main__":
    unittest.main()
