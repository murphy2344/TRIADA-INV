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
