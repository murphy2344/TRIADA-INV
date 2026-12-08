"""Telegram Mini App authentication helpers.

The client-provided user object is untrusted until the complete Telegram
WebApp initData query string has passed the server-side HMAC verification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl


MAX_INIT_DATA_BYTES = 8192
DEFAULT_MAX_AGE_SECONDS = 3600
FUTURE_CLOCK_SKEW_SECONDS = 30


@dataclass(frozen=True)
class MiniAppAuthError(ValueError):
    code: str
    message: str

    def __str__(self) -> str:
        return self.message


def _single_value_params(init_data: str) -> dict[str, str]:
    if not init_data:
        raise MiniAppAuthError("missing_init_data", "Telegram initData is required")
    if len(init_data.encode("utf-8")) > MAX_INIT_DATA_BYTES:
        raise MiniAppAuthError("init_data_too_large", "Telegram initData is too large")

    try:
        pairs = parse_qsl(
            init_data,
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
        )
    except (UnicodeError, ValueError) as exc:
        raise MiniAppAuthError("malformed_init_data", "Malformed Telegram initData") from exc

    params: dict[str, str] = {}
    for key, value in pairs:
        if not key or key in params:
            raise MiniAppAuthError(
                "malformed_init_data", "Telegram initData contains duplicate or empty keys"
            )
        params[key] = value
    return params


def validate_telegram_init_data(
    init_data: str,
    bot_token: str,
    *,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
    now: int | None = None,
) -> dict[str, Any]:
    """Validate Telegram WebApp initData and return its verified user object.

    The implementation follows Telegram's HMAC-SHA256 validation algorithm.
    No user identifier supplied outside the signed initData is trusted.
    """

    token = bot_token.strip()
    if not token:
        raise MiniAppAuthError("server_not_configured", "Mini App authentication is unavailable")
    if max_age_seconds <= 0:
        raise ValueError("max_age_seconds must be positive")

    params = _single_value_params(init_data)
    received_hash = params.pop("hash", "")
    if len(received_hash) != 64:
        raise MiniAppAuthError("invalid_signature", "Invalid Telegram signature")

    data_check_string = "\n".join(f"{key}={params[key]}" for key in sorted(params))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash.lower()):
        raise MiniAppAuthError("invalid_signature", "Invalid Telegram signature")

    try:
        auth_date = int(params["auth_date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MiniAppAuthError("invalid_auth_date", "Invalid Telegram auth_date") from exc

    current_time = int(time.time()) if now is None else int(now)
    if auth_date > current_time + FUTURE_CLOCK_SKEW_SECONDS:
        raise MiniAppAuthError("invalid_auth_date", "Telegram auth_date is in the future")
    if current_time - auth_date > max_age_seconds:
        raise MiniAppAuthError("expired_init_data", "Telegram initData has expired")

    try:
        user = json.loads(params["user"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise MiniAppAuthError("invalid_user", "Invalid Telegram user payload") from exc
    if not isinstance(user, dict):
        raise MiniAppAuthError("invalid_user", "Invalid Telegram user payload")

    user_id = user.get("id")
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise MiniAppAuthError("invalid_user", "Invalid Telegram user identifier")
    if not isinstance(user.get("first_name"), str) or not user["first_name"].strip():
        raise MiniAppAuthError("invalid_user", "Telegram first_name is required")

    return user


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    """Return only fields required by the Mini App session response."""

    allowed = (
        "id",
        "first_name",
        "last_name",
        "username",
        "language_code",
        "is_premium",
        "allows_write_to_pm",
    )
    return {key: user[key] for key in allowed if key in user}
