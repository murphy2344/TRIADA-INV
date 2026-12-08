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


if __name__ == "__main__":
    unittest.main()
