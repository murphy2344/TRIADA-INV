import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from modules import alert_checker, miniapp_market, miniapp_menu


class MiniAppJourneyTests(unittest.IsolatedAsyncioTestCase):
    def test_group_link_preserves_symbol_and_bot_button_keeps_query(self):
        with patch.dict(os.environ, {"MINIAPP_URL": "https://triada.example/?lang=ru&target=old"}):
            url = miniapp_menu.asset_link("triada_bot", "^GSPC")
            symbol = miniapp_menu.start_asset(parse_qs(urlsplit(url).query)["start"][0])
            self.assertEqual(symbol, "^GSPC")
            button = miniapp_menu.launch_button("Открыть", f"asset_{symbol}")
            params = parse_qs(urlsplit(button.web_app.url).query)
            self.assertEqual(params, {"lang": ["ru"], "target": ["asset_^GSPC"]})
        self.assertEqual(miniapp_menu.start_asset("asset-!!!!"), "")
        self.assertEqual(miniapp_menu.valid_symbol("https://example.com"), "")

    async def test_value_uses_inverse_fx_when_direct_quote_unverified(self):
        today = datetime.now(timezone.utc).date().isoformat()
        quotes = {
            "VOD.L": {"price": 80, "observed_at": today},
            "GBPUSD=X": {"price": 2, "observed_at": None},
            "USDGBP=X": {"price": .8, "observed_at": today},
        }
        with patch.object(miniapp_market, "_holding_currency", return_value=("GBP", .01)), \
                patch.object(miniapp_market, "quote", side_effect=lambda ticker, period: quotes[ticker]):
            response = await miniapp_market.portfolio_valuation(
                [{"ticker": "VOD.L", "avg_price": 50, "quantity": 10}],
            )
        row = response["positions"][0]
        self.assertEqual(row["value_usd"], 10)
        self.assertEqual(row["average"], .5)
        self.assertEqual(row["fx"], {"rate": 1.25, "date": today})

    async def test_mood_counts_only_matching_session(self):
        today = datetime.now(timezone.utc).date().isoformat()
        moves = [{"date": today, "change_pct": -.5}, {"date": today, "change_pct": 1.2}]
        sectors = [{"observed_at": today, "change_pct": -.2}] * 6
        sectors.append({"observed_at": "2020-01-01", "change_pct": 1})
        with patch.object(miniapp_market, "_daily_move", side_effect=moves), \
                patch.object(miniapp_market, "sectors", new_callable=AsyncMock, return_value=sectors), \
                patch.object(miniapp_market, "_cached", side_effect=lambda key, ttl, loader: loader()):
            mood = await miniapp_market.market_mood()
        self.assertEqual(mood["sectors"], {"rising": 0, "falling": 6, "total": 6})
        self.assertEqual(mood["label"], "Осторожность")

    async def test_alert_failure_keeps_rule_active(self):
        bot = AsyncMock()
        bot.send_message.side_effect = TimeoutError
        alert = {"id": 7, "user_id": 42, "ticker": "NVDA", "target_price": 10, "direction": "above"}
        with patch.object(alert_checker, "_fetch_prices", return_value={"NVDA": {"price": 11,"source": "Yahoo Finance","observed_at": "2026-12-09T14:30:00+00:00"}}), \
                patch.object(alert_checker.storage, "mark_alert_triggered", new_callable=AsyncMock) as mark:
            result = await alert_checker._check_price_alerts(bot, [alert])
            self.assertEqual(result, 0)
            mark.assert_not_awaited()
            bot.send_message.side_effect = None
            self.assertEqual(await alert_checker._check_price_alerts(bot, [alert]), 1)
            mark.assert_awaited_once_with(7)
