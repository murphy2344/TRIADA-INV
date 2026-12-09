import unittest

from modules.miniapp_terminal import _statement_values


class MiniAppReportsTests(unittest.TestCase):
    def test_selects_reported_quarter_and_ignores_ytd_and_comparatives(self):
        quarter = {"accn": "current", "start": "2026-07-26", "end": "2026-10-25"}
        facts = {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                {**quarter, "start": "2026-01-26", "val": 300},
                {**quarter, "accn": "different", "val": 99},
                {**quarter, "val": 135},
            ]}},
            "GrossProfit": {"units": {"USD": [{**quarter, "val": 52}]}},
            "OperatingIncomeLoss": {"units": {"USD": [{**quarter, "start": "2026-01-26", "val": 91}]}},
            "NetIncomeLoss": {"units": {"USD": [{**quarter, "val": -7}]}},
            "EarningsPerShareDiluted": {"units": {
                "USD": [{**quarter, "val": 11}],
                "USD/shares": [{**quarter, "val": 0}],
            }},
        }}
        self.assertEqual(_statement_values(facts, "current", "2026-10-25"), {
            "currency": "USD", "revenue": 135.0, "net_income": -7.0, "gross_profit": 52.0, "operating_income": None, "eps": 0.0,
        })
        self.assertIsNone(_statement_values(facts, "current", "2026-10-25", annual=True))

    def test_annual_values_are_never_returned_as_fourth_quarter(self):
        facts = {"us-gaap": {"Revenues": {"units": {"USD": [
            {"accn": "annual", "start": "2025-01-27", "end": "2026-01-25", "val": 25},
        ]}}}}
        self.assertIsNone(_statement_values(facts, "annual", "2026-01-25"))
        self.assertEqual(_statement_values(facts, "annual", "2026-01-25", annual=True), {
            "currency": "USD", "revenue": 25.0, "net_income": None, "gross_profit": None, "operating_income": None, "eps": None,
        })
