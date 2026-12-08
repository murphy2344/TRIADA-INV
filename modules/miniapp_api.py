"""Minimal authenticated API boundary for the Telegram Mini App."""

from __future__ import annotations

import os
from collections.abc import Callable

from flask import Flask, jsonify, request

from modules.miniapp_auth import (
    DEFAULT_MAX_AGE_SECONDS,
    MiniAppAuthError,
    public_user,
    validate_telegram_init_data,
)


def _auth_max_age() -> int:
    raw = os.getenv("MINIAPP_AUTH_MAX_AGE_SECONDS", str(DEFAULT_MAX_AGE_SECONDS))
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_AGE_SECONDS
    return min(max(value, 60), 86400)


def register_miniapp_routes(app: Flask, bot_token: Callable[[], str]) -> None:
    """Register routes without copying the bot token into module globals."""

    @app.after_request
    def miniapp_security_headers(response):
        if request.path.startswith("/api/miniapp/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.post("/api/miniapp/session")
    def miniapp_session():
        init_data = request.headers.get("X-Telegram-Init-Data", "")
        try:
            user = validate_telegram_init_data(
                init_data,
                bot_token(),
                max_age_seconds=_auth_max_age(),
            )
        except MiniAppAuthError as exc:
            status = 503 if exc.code == "server_not_configured" else 401
            return jsonify({"ok": False, "error": exc.code}), status

        return jsonify({"ok": True, "user": public_user(user)}), 200
