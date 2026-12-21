import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from flask import Flask

from modules.miniapp_api import register_miniapp_routes
from modules.miniapp_auth import MiniAppAuthError, validate_telegram_init_data


TOKEN = "123456:test-token"
NOW = 1_800_000_000


def signed_init_data(*, auth_date=NOW, user=None, token=TOKEN, extra=None):
    payload = {
        "auth_date": str(auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(
            user or {"id": 42, "first_name": "Yuri", "username": "triada"},
            separators=(",", ":"),
        ),
    }
    payload.update(extra or {})
    data_check_string = "\n".join(f"{key}={payload[key]}" for key in sorted(payload))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    payload["hash"] = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()
    return urlencode(payload)


class MiniAppAuthTests(unittest.TestCase):
    def app(self, token=TOKEN):
        app = Flask(__name__)
        register_miniapp_routes(app, lambda: token)
        return app

    def assert_auth_error(self, init_data, code):
        with self.assertRaises(MiniAppAuthError) as error:
            validate_telegram_init_data(init_data, TOKEN, now=NOW)
        self.assertEqual(error.exception.code, code)

    def test_valid_init_data_returns_verified_user(self):
        user = validate_telegram_init_data(signed_init_data(), TOKEN, now=NOW)
        self.assertEqual(user["id"], 42)
        self.assertEqual(user["username"], "triada")

    def test_invalid_init_data_is_rejected(self):
        cases = [
            ("", "missing_init_data"),
            (signed_init_data(token="wrong-token"), "invalid_signature"),
            (signed_init_data(auth_date=NOW - 3601), "expired_init_data"),
            (signed_init_data(auth_date=NOW + 31), "invalid_auth_date"),
            (signed_init_data(user={"id": 0, "first_name": "Yuri"}), "invalid_user"),
            (signed_init_data(user={"id": 42, "first_name": ""}), "invalid_user"),
        ]
        for init_data, code in cases:
            with self.subTest(code=code):
                self.assert_auth_error(init_data, code)

    def test_duplicate_signed_key_is_rejected(self):
        init_data = signed_init_data() + "&user=%7B%22id%22%3A99%7D"
        self.assert_auth_error(init_data, "malformed_init_data")

    def test_session_route_returns_only_public_verified_fields(self):
        init_data = signed_init_data(
            user={
                "id": 42,
                "first_name": "Yuri",
                "username": "triada",
                "photo_url": "https://example.invalid/private-photo",
            }
        )
        with patch("modules.miniapp_auth.time.time", return_value=NOW):
            response = self.app().test_client().post(
                "/api/miniapp/session",
                headers={"X-Telegram-Init-Data": init_data},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "ok": True,
                "user": {"id": 42, "first_name": "Yuri", "username": "triada"},
            },
        )
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_session_route_rejects_missing_header_without_leaking_details(self):
        response = self.app().test_client().post("/api/miniapp/session")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.get_json(), {"ok": False, "error": "missing_init_data"}
        )

    def test_session_route_is_unavailable_without_server_token(self):
        response = self.app(token="").test_client().post(
            "/api/miniapp/session",
            headers={"X-Telegram-Init-Data": signed_init_data()},
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json(), {"ok": False, "error": "server_not_configured"}
        )

    def test_cors_allows_only_configured_miniapp_origin(self):
        allowed = "https://triada-inv-miniapp.onrender.com"
        with patch.dict(os.environ, {"MINIAPP_ORIGIN": allowed}):
            client = self.app().test_client()
            accepted = client.options(
                "/api/miniapp/session",
                headers={
                    "Origin": allowed,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "X-Telegram-Init-Data",
                },
            )
            rejected = client.options(
                "/api/miniapp/session",
                headers={"Origin": "https://attacker.example"},
            )

        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.headers["Access-Control-Allow-Origin"], allowed)
        self.assertIn("X-Telegram-Init-Data", accepted.headers["Access-Control-Allow-Headers"])
        self.assertNotIn("Access-Control-Allow-Origin", rejected.headers)

    def test_overview_reads_only_authenticated_users_data(self):
        calls = []

        async def portfolio(user_id):
            calls.append(("portfolio", user_id))
            return [{"ticker": "AAPL", "quantity": 2.0, "avg_price": 170.0}]

        async def watchlist(user_id):
            calls.append(("watchlist", user_id))
            return ["NVDA"]

        async def alerts(user_id):
            calls.append(("alerts", user_id))
            return [{"id": 7, "ticker": "AAPL", "alert_type": "price"}]

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_portfolio", portfolio),
            patch("modules.miniapp_api.storage.get_watchlist", watchlist),
            patch("modules.miniapp_api.storage.get_user_alerts", alerts),
        ):
            response = self.app().test_client().get(
                "/api/miniapp/overview",
                headers={"X-Telegram-Init-Data": signed_init_data()},
            )

        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["portfolio"][0]["ticker"], "AAPL")
        self.assertEqual(payload["watchlist"], ["NVDA"])
        self.assertEqual(payload["alerts"][0]["id"], 7)
        self.assertEqual(
            payload["truncated"],
            {"portfolio": False, "watchlist": False, "alerts": False},
        )
        self.assertEqual(
            calls, [("portfolio", 42), ("watchlist", 42), ("alerts", 42)]
        )
        self.assertNotIn("user_id", response.get_data(as_text=True))

    def test_overview_keeps_two_signed_accounts_separate(self):
        portfolios = {42: [{"ticker": "AAPL"}], 43: [{"ticker": "NVDA"}]}

        async def portfolio(user_id):
            return portfolios[user_id]

        async def empty(_user_id):
            return []

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_portfolio", portfolio),
            patch("modules.miniapp_api.storage.get_watchlist", empty),
            patch("modules.miniapp_api.storage.get_user_alerts", empty),
        ):
            client = self.app().test_client()
            for user_id, expected in ((42, "AAPL"), (43, "NVDA"), (42, "AAPL")):
                session = signed_init_data(user={"id": user_id, "first_name": "Test"})
                response = client.get(
                    "/api/miniapp/overview?user_id=999", headers={"X-Telegram-Init-Data": session}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["portfolio"], [{"ticker": expected}])
                self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_pilot_events_are_authenticated_and_whitelisted(self):
        client = self.app().test_client()
        path = "/api/miniapp/pilot"
        self.assertEqual(client.post(path, json={"event": "visit"}).status_code, 401)
        with patch("modules.miniapp_auth.time.time", return_value=NOW):
            headers = {"X-Telegram-Init-Data": signed_init_data()}
            self.assertEqual(client.post(path, headers=headers, json={"event": "visit", "position": "AAPL"}).status_code, 400)
            self.assertEqual(client.post(path, headers=headers, json={"event": "pay", "response": "yes"}).status_code, 200)

    def test_overview_is_bounded(self):
        async def many_portfolio(_user_id):
            return [
                {"ticker": f"T{i:03}", "quantity": 1.0, "avg_price": 1.0}
                for i in range(250)
            ]

        async def no_items(_user_id):
            return []

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_portfolio", many_portfolio),
            patch("modules.miniapp_api.storage.get_watchlist", no_items),
            patch("modules.miniapp_api.storage.get_user_alerts", no_items),
        ):
            response = self.app().test_client().get(
                "/api/miniapp/overview",
                headers={"X-Telegram-Init-Data": signed_init_data()},
            )

        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["portfolio"]), 200)
        self.assertIs(payload["truncated"]["portfolio"], True)

    def test_overview_fails_closed_when_storage_is_unavailable(self):
        async def unavailable(_user_id):
            raise RuntimeError("database unavailable")

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_portfolio", unavailable),
            patch("modules.miniapp_api.storage.get_watchlist", unavailable),
            patch("modules.miniapp_api.storage.get_user_alerts", unavailable),
        ):
            response = self.app().test_client().get(
                "/api/miniapp/overview",
                headers={"X-Telegram-Init-Data": signed_init_data()},
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json(),
            {"ok": False, "error": "data_temporarily_unavailable"},
        )

    def test_market_combines_defaults_with_authenticated_users_symbols(self):
        async def portfolio(user_id):
            self.assertEqual(user_id, 42)
            return [{"ticker": "AAPL", "quantity": 1, "avg_price": 100}]

        async def watchlist(user_id):
            self.assertEqual(user_id, 42)
            return ["NVDA"]

        async def quotes(symbols, period):
            self.assertEqual(period, "1mo")
            self.assertEqual(symbols[:3], ["SPY", "QQQ", "BTC-USD"])
            self.assertIn("AAPL", symbols)
            self.assertIn("NVDA", symbols)
            return [{"symbol": "AAPL", "price": 200.0, "change_pct": 1.0, "history": [198, 200]}]

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_portfolio", portfolio),
            patch("modules.miniapp_api.storage.get_watchlist", watchlist),
            patch("modules.miniapp_api.miniapp_market.quotes", quotes),
        ):
            response = self.app().test_client().get(
                "/api/miniapp/market?period=1mo&symbols=MSFT",
                headers={"X-Telegram-Init-Data": signed_init_data()},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["quotes"][0]["price"], 200.0)

    def test_market_fallback_returns_a_quote_without_inventing_history(self):
        from modules import miniapp_market

        with (
            patch.object(miniapp_market, "_CACHE", {}),
            patch.object(miniapp_market.charting, "get_sparkline_data", return_value=None),
            patch.object(miniapp_market.charting, "_fetch_finnhub_quote", return_value=(600.0, 0.75, "2026-12-09T14:00:00+00:00")),
        ):
            result = miniapp_market.quote("SPY", "5d")
            self.assertEqual(result["price"], 600.0)
            self.assertEqual(result["day_change_pct"], 0.75)
            self.assertIsNone(result["change_pct"])
            self.assertEqual(result["history"], [])

    def test_tick_snapshot_requires_authentication(self):
        client = self.app().test_client()
        path = "/api/miniapp/ticks?symbols=NVDA"
        with patch("modules.miniapp_ticks.read", return_value=[]) as read:
            self.assertEqual(client.get(path).status_code, 401)
            read.assert_not_called()
            with patch("modules.miniapp_auth.time.time", return_value=NOW):
                response = client.get(path, headers={"X-Telegram-Init-Data": signed_init_data()})
                self.assertEqual(response.get_json(), {"ok": True, "ticks": []})
                read.assert_called_once_with(["NVDA"])

    def test_terminal_and_discovery_require_telegram_auth(self):
        client = self.app().test_client()
        search = "/api/miniapp/instruments?q=ASML&category=stocks"
        terminal = "/api/miniapp/terminal/reports/ASML"
        self.assertEqual(client.get(search).status_code, 401)
        self.assertEqual(client.get(terminal).status_code, 401)
        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_terminal.search_symbols", return_value=[{"symbol": "ASML"}]) as find,
            patch("modules.miniapp_terminal.research", return_value={"earnings": []}) as report,
        ):
            headers = {"X-Telegram-Init-Data": signed_init_data()}
            self.assertEqual(client.get(search, headers=headers).get_json()["instruments"], [{"symbol": "ASML"}])
            self.assertEqual(client.get(terminal, headers=headers).get_json()["earnings"], [])
            self.assertEqual(client.get("/api/miniapp/terminal/invalid/ASML", headers=headers).status_code, 404)
            self.assertEqual(client.get("/api/miniapp/instruments?q=X", headers=headers).status_code, 400)
            find.assert_called_once_with("ASML", "stocks")
            report.assert_called_once_with("ASML", "reports")

    def test_watchlist_update_uses_signed_user(self):
        from unittest.mock import AsyncMock

        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.add_to_watchlist", new_callable=AsyncMock) as add,
            patch("modules.miniapp_api.storage.remove_from_watchlist", new_callable=AsyncMock) as remove,
        ):
            client = self.app().test_client()
            body = {"ticker": "aapl", "saved": True, "user_id": 99}
            self.assertEqual(client.post("/api/miniapp/watchlist", json=body).status_code, 401)
            headers = {"X-Telegram-Init-Data": signed_init_data()}
            self.assertEqual(client.post("/api/miniapp/watchlist", json=body, headers=headers).status_code, 200)
            body["saved"] = False
            self.assertEqual(client.post("/api/miniapp/watchlist", json=body, headers=headers).status_code, 200)
            add.assert_awaited_once_with(42, "AAPL")
            remove.assert_awaited_once_with(42, "AAPL")

    def test_news_and_track_record_use_persisted_storage(self):
        async def news(**_kwargs):
            return [{"id": "n1", "title": "Saved news", "analysis": {"impact_level": "high"}}], ("2026-12-09", "n1")

        async def stats(**_kwargs):
            return {"total": 2, "correct": 1, "accuracy_pct": 50, "avg_pnl": 0, "recorded": 3, "pending": 1}

        async def categories(**_kwargs):
            return [{"category": "macro", "count": 2, "correct": 1, "accuracy_pct": 50, "avg_pnl": 0}]

        async def records(**_kwargs):
            return [{"id": 7, "ticker": "SPY", "checked": True, "correct": True}]

        headers = {"X-Telegram-Init-Data": signed_init_data()}
        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.get_news_page", news),
            patch("modules.miniapp_api.storage.get_accuracy_stats", stats),
            patch("modules.miniapp_api.storage.get_track_record_by_category", categories),
            patch("modules.miniapp_api.storage.get_recent_recommendations", records),
        ):
            client = self.app().test_client()
            news_response = client.get("/api/miniapp/news", headers=headers)
            track_response = client.get("/api/miniapp/track-record", headers=headers)

        self.assertEqual(news_response.status_code, 200)
        self.assertEqual(news_response.get_json()["stories"][0]["title"], "Saved news")
        self.assertEqual(track_response.status_code, 200)
        self.assertEqual(track_response.get_json()["records"][0]["id"], 7)

    def test_live_news_reconnect_and_revision_validation(self):
        from modules import news_updates
        headers = {"X-Telegram-Init-Data": signed_init_data()}
        client = self.app().test_client()
        path = "/api/miniapp/news/updates"
        with patch("modules.miniapp_auth.time.time", return_value=NOW):
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(f"{path}?since=invalid", headers=headers).status_code, 400)
            initial = client.get(path, headers=headers).get_json()["revision"]
            news_updates.published()
            result = client.get(path, headers=headers, query_string={"since": initial}).get_json()
        self.assertTrue(result["changed"])
        self.assertNotEqual(result["revision"], initial)

    def test_group_editions_require_auth_and_only_return_allowed_editions(self):
        async def news(**kwargs):
            edition = kwargs["edition"]
            return [{"id": edition}], None

        headers = {"X-Telegram-Init-Data": signed_init_data()}
        with patch("modules.miniapp_auth.time.time", return_value=NOW), \
             patch("modules.miniapp_api.storage.get_news_page", news):
            client = self.app().test_client()
            path = "/api/miniapp/group-editions"
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(f"{path}?edition=PRIVATE_ALERT", headers=headers).status_code, 400)
            response = client.get(path, headers=headers).get_json()
            self.assertEqual([row["id"] for row in response["stories"]], ["MARKET_PULSE", "FEAR_GREED"])
            response = client.get(f"{path}?edition=COT_REPORT", headers=headers).get_json()
            self.assertEqual(response["stories"], [{"id": "COT_REPORT"}])
            self.assertIn("FILINGS_13F", {edition["id"] for edition in response["editions"]})

    def test_alert_create_and_delete_are_scoped_to_verified_user(self):
        calls = []

        async def add(user_id, ticker, target, direction):
            calls.append(("add", user_id, ticker, target, direction))

        async def delete(user_id, alert_id):
            calls.append(("delete", user_id, alert_id))

        async def alerts(user_id):
            return [{"id": 9, "ticker": "AAPL", "alert_type": "price", "target_price": 250, "direction": "above", "params": {}}] if len(calls) == 1 else []

        headers = {"X-Telegram-Init-Data": signed_init_data()}
        with (
            patch("modules.miniapp_auth.time.time", return_value=NOW),
            patch("modules.miniapp_api.storage.add_alert", add),
            patch("modules.miniapp_api.storage.delete_alert", delete),
            patch("modules.miniapp_api.storage.get_user_alerts", alerts),
        ):
            client = self.app().test_client()
            created = client.post("/api/miniapp/alerts", headers=headers, json={"ticker": "aapl", "target_price": 250, "direction": "above"})
            deleted = client.delete("/api/miniapp/alerts/9", headers=headers)

        self.assertEqual(created.status_code, 201)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(calls, [("add", 42, "AAPL", 250.0, "above"), ("delete", 42, 9)])


if __name__ == "__main__":
    unittest.main()
