import unittest
from modules.news_evidence import screen


class EvidenceTests(unittest.TestCase):
    def test_conflicting_risk_appetite(self):
        story = {"impact_text": "Напряжённость повышает риск‑аппетит инвесторов, что может вызвать отток капитала из акций."}
        self.assertFalse(screen(story, "G20", None))
        story["impact_text"] = "Рост неприятия риска может вызвать отток капитала из акций."
        self.assertTrue(screen(story, "G20", None))

    def test_unsupported_proxy(self):
        a = dict(ai_category="geopolitics", ticker="SPY", affected_assets=["XOM", "SPY"], needs_chart=True)
        self.assertFalse(screen(a, "European rebuke at G20", "Diplomatic statement"))
        self.assertTrue(screen(a, "Trade restrictions", "New tariffs on imports"))
        self.assertIsNone(a["ticker"])
        self.assertFalse(a["needs_chart"])
        self.assertFalse(a["affected_assets"])

    def test_named_contract_survives(self):
        a = dict(ai_category="geopolitics", ticker="BZ=F", affected_assets=["BZ=F", "CL=F"], needs_chart=True)
        self.assertTrue(screen(a, "Supply shock", "Brent crude oil exports suspended"))
        self.assertEqual(a["ticker"], "BZ=F")
        self.assertEqual(a["affected_assets"], ["BZ=F"])
