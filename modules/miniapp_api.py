"""Minimal authenticated API boundary for the Telegram Mini App."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from flask import Flask, jsonify, request

from modules.miniapp_auth import (
    DEFAULT_MAX_AGE_SECONDS,
    MiniAppAuthError,
    public_user,
    validate_telegram_init_data,
)
from modules import storage


logger = logging.getLogger(__name__)
PERSONAL_COLLECTION_LIMIT = 200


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
            allowed_origin = os.getenv("MINIAPP_ORIGIN", "").strip().rstrip("/")
            request_origin = request.headers.get("Origin", "").strip().rstrip("/")
            if allowed_origin and request_origin == allowed_origin:
                response.headers["Access-Control-Allow-Origin"] = allowed_origin
                response.headers["Access-Control-Allow-Headers"] = (
                    "X-Telegram-Init-Data, Content-Type"
                )
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                response.headers.add("Vary", "Origin")
        return response

    @app.post("/api/miniapp/session")
    def miniapp_session():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)

        return jsonify({"ok": True, "user": public_user(user)}), 200

    @app.get("/api/miniapp/overview")
    def miniapp_overview():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)

        try:
            portfolio, watchlist, alerts = asyncio.run(_load_personal_data(user["id"]))
        except Exception:
            logger.exception("Mini App personal overview read failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503

        return jsonify(
            {
                "ok": True,
                "as_of": datetime.now(timezone.utc).isoformat(),
                "portfolio": _bounded(portfolio, key="ticker"),
                "watchlist": _bounded(watchlist),
                "alerts": _bounded(alerts, key="id"),
                "truncated": {
                    "portfolio": len(portfolio) > PERSONAL_COLLECTION_LIMIT,
                    "watchlist": len(watchlist) > PERSONAL_COLLECTION_LIMIT,
                    "alerts": len(alerts) > PERSONAL_COLLECTION_LIMIT,
                },
            }
        ), 200


def _verified_user(bot_token: Callable[[], str]) -> dict[str, Any]:
    return validate_telegram_init_data(
        request.headers.get("X-Telegram-Init-Data", ""),
        bot_token(),
        max_age_seconds=_auth_max_age(),
    )


def _auth_error(exc: MiniAppAuthError):
    status = 503 if exc.code == "server_not_configured" else 401
    return jsonify({"ok": False, "error": exc.code}), status


async def _load_personal_data(user_id: int):
    return await asyncio.gather(
        storage.get_portfolio(user_id),
        storage.get_watchlist(user_id),
        storage.get_user_alerts(user_id),
    )


def _bounded(items: list, *, key: str | None = None) -> list:
    if key is not None:
        items = sorted(items, key=lambda item: str(item.get(key, "")))
    else:
        items = sorted(items, key=str)
    return items[:PERSONAL_COLLECTION_LIMIT]
