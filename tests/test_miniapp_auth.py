import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest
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


def test_valid_init_data_returns_verified_user():
    user = validate_telegram_init_data(signed_init_data(), TOKEN, now=NOW)
    assert user["id"] == 42
    assert user["username"] == "triada"


@pytest.mark.parametrize(
    ("init_data", "code"),
    [
        ("", "missing_init_data"),
        (signed_init_data(token="wrong-token"), "invalid_signature"),
        (signed_init_data(auth_date=NOW - 3601), "expired_init_data"),
        (signed_init_data(auth_date=NOW + 31), "invalid_auth_date"),
        (signed_init_data(user={"id": 0, "first_name": "Yuri"}), "invalid_user"),
        (signed_init_data(user={"id": 42, "first_name": ""}), "invalid_user"),
    ],
)
def test_invalid_init_data_is_rejected(init_data, code):
    with pytest.raises(MiniAppAuthError) as error:
        validate_telegram_init_data(init_data, TOKEN, now=NOW)
    assert error.value.code == code


def test_duplicate_signed_key_is_rejected():
    init_data = signed_init_data() + "&user=%7B%22id%22%3A99%7D"
    with pytest.raises(MiniAppAuthError) as error:
        validate_telegram_init_data(init_data, TOKEN, now=NOW)
    assert error.value.code == "malformed_init_data"


def test_session_route_returns_only_public_verified_fields(monkeypatch):
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: TOKEN)
    monkeypatch.setattr("modules.miniapp_auth.time.time", lambda: NOW)
    init_data = signed_init_data(
        user={
            "id": 42,
            "first_name": "Yuri",
            "username": "triada",
            "photo_url": "https://example.invalid/private-photo",
        }
    )

    response = app.test_client().post(
        "/api/miniapp/session", headers={"X-Telegram-Init-Data": init_data}
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "user": {"id": 42, "first_name": "Yuri", "username": "triada"},
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_session_route_rejects_missing_header_without_leaking_details():
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: TOKEN)

    response = app.test_client().post("/api/miniapp/session")

    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "missing_init_data"}


def test_session_route_is_unavailable_without_server_token():
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: "")

    response = app.test_client().post(
        "/api/miniapp/session", headers={"X-Telegram-Init-Data": signed_init_data()}
    )

    assert response.status_code == 503
    assert response.get_json() == {"ok": False, "error": "server_not_configured"}


def test_overview_reads_only_authenticated_users_data(monkeypatch):
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: TOKEN)
    monkeypatch.setattr("modules.miniapp_auth.time.time", lambda: NOW)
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

    monkeypatch.setattr("modules.miniapp_api.storage.get_portfolio", portfolio)
    monkeypatch.setattr("modules.miniapp_api.storage.get_watchlist", watchlist)
    monkeypatch.setattr("modules.miniapp_api.storage.get_user_alerts", alerts)

    response = app.test_client().get(
        "/api/miniapp/overview",
        headers={"X-Telegram-Init-Data": signed_init_data()},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["portfolio"][0]["ticker"] == "AAPL"
    assert payload["watchlist"] == ["NVDA"]
    assert payload["alerts"][0]["id"] == 7
    assert payload["truncated"] == {
        "portfolio": False,
        "watchlist": False,
        "alerts": False,
    }
    assert calls == [("portfolio", 42), ("watchlist", 42), ("alerts", 42)]
    assert "user_id" not in response.get_data(as_text=True)


def test_overview_is_bounded(monkeypatch):
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: TOKEN)
    monkeypatch.setattr("modules.miniapp_auth.time.time", lambda: NOW)

    async def many_portfolio(_user_id):
        return [
            {"ticker": f"T{i:03}", "quantity": 1.0, "avg_price": 1.0}
            for i in range(250)
        ]

    async def no_items(_user_id):
        return []

    monkeypatch.setattr("modules.miniapp_api.storage.get_portfolio", many_portfolio)
    monkeypatch.setattr("modules.miniapp_api.storage.get_watchlist", no_items)
    monkeypatch.setattr("modules.miniapp_api.storage.get_user_alerts", no_items)

    response = app.test_client().get(
        "/api/miniapp/overview",
        headers={"X-Telegram-Init-Data": signed_init_data()},
    )

    payload = response.get_json()
    assert response.status_code == 200
    assert len(payload["portfolio"]) == 200
    assert payload["truncated"]["portfolio"] is True


def test_overview_fails_closed_when_storage_is_unavailable(monkeypatch):
    app = Flask(__name__)
    register_miniapp_routes(app, lambda: TOKEN)
    monkeypatch.setattr("modules.miniapp_auth.time.time", lambda: NOW)

    async def unavailable(_user_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("modules.miniapp_api.storage.get_portfolio", unavailable)
    monkeypatch.setattr("modules.miniapp_api.storage.get_watchlist", unavailable)
    monkeypatch.setattr("modules.miniapp_api.storage.get_user_alerts", unavailable)

    response = app.test_client().get(
        "/api/miniapp/overview",
        headers={"X-Telegram-Init-Data": signed_init_data()},
    )

    assert response.status_code == 503
    assert response.get_json() == {
        "ok": False,
        "error": "data_temporarily_unavailable",
    }
