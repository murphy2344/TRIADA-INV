"""Minimal authenticated API boundary for the Telegram Mini App."""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
import os
import re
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
from modules import miniapp_market, miniapp_terminal, news_updates, public_editions, storage
from modules.group_editions import EDITIONS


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
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
                response.headers.add("Vary", "Origin")
        return response

    @app.post("/api/miniapp/session")
    def miniapp_session():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)

        return jsonify({"ok": True, "user": public_user(user)}), 200

    @app.post("/api/miniapp/pilot")
    def miniapp_pilot_event():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        payload = request.get_json(silent=True)
        allowed = {"enrol": {""}, "visit": {""}, "leave": {""},
                   "value": {"useful", "limited", "none"}, "pay": {"yes", "depends", "no"}}
        if not isinstance(payload, dict) or set(payload) - {"event", "response"}:
            return jsonify({"ok": False, "error": "invalid_pilot_event"}), 400
        event, response = payload.get("event"), payload.get("response", "")
        if not isinstance(event, str) or not isinstance(response, str) or response not in allowed.get(event, set()):
            return jsonify({"ok": False, "error": "invalid_pilot_event"}), 400
        participant = hmac.new(bot_token().encode(), f"triada-pilot-v1:{user['id']}".encode(), "sha256").hexdigest()[:24]
        logger.info("PRODUCT_PILOT participant=%s event=%s response=%s", participant, event, response or "-")
        return jsonify({"ok": True})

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

    @app.get("/api/miniapp/ticks")
    def miniapp_ticks_snapshot():
        from modules import miniapp_ticks
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        try:
            ticks = miniapp_ticks.read(request.args.get("symbols", "").split(","))
        except ValueError:
            return jsonify(ok=False, error="invalid_symbols"), 400
        return jsonify(ok=True, ticks=ticks)

    @app.get("/api/miniapp/market")
    def miniapp_market_overview():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        requested = request.args.get("symbols", "")[:200].split(",")
        if request.args.get("view") == "catalog":
            symbols = requested
        else:
            try:
                portfolio, watchlist = asyncio.run(_load_market_symbols(user["id"]))
            except Exception:
                logger.exception("Mini App market watchlist read failed")
                portfolio, watchlist = [], []
            symbols = list(miniapp_market.MARKET_SYMBOLS)
            symbols.extend(str(item.get("ticker") or "") for item in portfolio)
            symbols.extend(watchlist)
            symbols.extend(requested)
        try:
            data = asyncio.run(miniapp_market.quotes(symbols, request.args.get("period", "5d")))
        except Exception:
            logger.exception("Mini App market quote fetch failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503
        logger.info("Mini App market response quotes=%d", len(data))
        return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "quotes": data}), 200

    @app.get("/api/miniapp/instruments")
    def miniapp_instruments():
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        query = " ".join(request.args.get("q", "")[:61].split())
        category = request.args.get("category", "")
        if not 2 <= len(query) <= 60 or category not in {"", *miniapp_terminal._KINDS.values()}:
            return jsonify({"ok": False, "error": "invalid_search"}), 400
        try:
            results = miniapp_terminal.search_symbols(query, category)
        except Exception as exc:
            logger.warning("Mini App instrument search unavailable: %s", type(exc).__name__)
            return jsonify({"ok": False, "error": "search_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "instruments": results})

    @app.get("/api/miniapp/terminal/<section>/<ticker>")
    def miniapp_terminal_section(section: str, ticker: str):
        try:
            _verified_user(bot_token)
            symbol = miniapp_market.normalize_ticker(ticker)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except ValueError:
            return jsonify({"ok": False, "error": "invalid_ticker"}), 400
        if section not in {"context", "technical", "reports", "peers", "analysts", "calendar"}:
            return jsonify({"ok": False, "error": "unknown_section"}), 404
        try:
            data = miniapp_terminal.research("MARKET" if section == "calendar" else symbol, section)
        except Exception as exc:
            logger.warning("Mini App terminal section %s unavailable: %s", section, type(exc).__name__)
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        if section in {"technical", "analysts", "calendar", "peers"}:
            values = data.get("metrics") or data.get("events") or data.get("peers") or []
            logger.info("Mini App research section=%s symbol=%s source=%s count=%d",
                        section, symbol, data.get("source") or "—", len(values))
        return jsonify({"ok": True, **data})

    @app.get("/api/miniapp/chart-history/<path:ticker>")
    def miniapp_chart_history(ticker: str):
        try:
            _verified_user(bot_token)
            interval = request.args.get("interval", "5m")
            if interval not in miniapp_market.TERMINAL_HISTORY:
                return jsonify({"ok": False, "error": "invalid_interval"}), 400
            period = request.args.get("period")
            return jsonify({"ok": True, **miniapp_market.terminal_history(ticker, interval, period)})
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except ValueError as exc:
            error = "invalid_period" if str(exc) == "invalid_period" else "invalid_ticker"
            return jsonify({"ok": False, "error": error}), 400
        except Exception:
            logger.exception("Mini App terminal history fetch failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503

    @app.get("/api/miniapp/asset/<path:ticker>")
    def miniapp_asset(ticker: str):
        try:
            _verified_user(bot_token)
            data = miniapp_market.asset(ticker, request.args.get("period", "1mo"))
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except ValueError:
            return jsonify({"ok": False, "error": "invalid_ticker"}), 400
        except Exception:
            logger.exception("Mini App asset fetch failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503
        if not data:
            return jsonify({"ok": False, "error": "quote_unavailable"}), 404
        return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "asset": data}), 200

    @app.post("/api/miniapp/watchlist")
    def miniapp_watchlist():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or type(payload.get("saved")) is not bool:
            return jsonify({"ok": False, "error": "invalid_watchlist_action"}), 400
        try:
            ticker = miniapp_market.normalize_ticker(payload.get("ticker", ""))
        except ValueError:
            return jsonify({"ok": False, "error": "invalid_ticker"}), 400
        try:
            action = storage.add_to_watchlist if payload["saved"] else storage.remove_from_watchlist
            asyncio.run(action(user["id"], ticker))
        except Exception:
            logger.exception("Mini App watchlist update failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "ticker": ticker, "saved": payload["saved"]}), 200

    @app.get("/api/miniapp/news")
    def miniapp_news():
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        try:
            before = _news_cursor(request.args.get("before", ""))
        except (ValueError, UnicodeError):
            return jsonify({"ok": False, "error": "invalid_news_cursor"}), 400
        by_delivery = request.args.get("order") == "delivered"
        feed_revision = news_updates.revision()
        if by_delivery and before:
            try:
                datetime.fromisoformat(before[0])
            except ValueError:
                return jsonify({"ok": False, "error": "invalid_news_cursor"}), 400
        try:
            stories, next_position = asyncio.run(storage.get_news_page(limit=50, before=before, by_delivery=by_delivery))
        except Exception:
            logger.exception("Mini App news archive read failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "stories": stories,
                        "next_cursor": _encode_news_cursor(next_position), "revision": feed_revision}), 200

    @app.get("/api/miniapp/news/updates")
    def miniapp_news_updates():
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        since = request.args.get("since", "")
        if since and not re.fullmatch(r"[a-f0-9]{32}:[0-9]{1,16}", since):
            return jsonify({"ok": False, "error": "invalid_news_revision"}), 400
        try:
            revision = news_updates.wait_for_update(since)
        except news_updates.NewsUpdatesBusy:
            return jsonify({"ok": False, "error": "news_updates_busy"}), 503
        return jsonify({"ok": True, "revision": revision, "changed": revision != since})

    @app.get("/api/miniapp/group-editions")
    def miniapp_group_editions():
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        edition = request.args.get("edition")
        if edition is not None and edition not in EDITIONS:
            return jsonify({"ok": False, "error": "invalid_group_edition"}), 400
        try:
            before = _news_cursor(request.args.get("before", ""))
        except (ValueError, UnicodeError):
            return jsonify({"ok": False, "error": "invalid_news_cursor"}), 400
        try:
            if edition is None:
                async def headline_editions():
                    return await asyncio.gather(
                        public_editions.archive_page("MARKET_PULSE", limit=1),
                        public_editions.archive_page("FEAR_GREED", limit=1),
                    )
                latest = asyncio.run(headline_editions())
                stories = [rows[0] for rows, _ in latest if rows]
                next_position = None
            else:
                stories, next_position = asyncio.run(public_editions.archive_page(edition, limit=20, before=before))
        except Exception:
            logger.exception("Mini App group editions unavailable")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({
            "ok": True, "stories": stories, "next_cursor": _encode_news_cursor(next_position),
            "editions": [{"id": key, "group": group, "title": title} for key, (group, title) in EDITIONS.items()],
        })

    @app.get("/api/miniapp/exchange-sessions")
    def miniapp_exchange_sessions():
        try:
            _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        try:
            from modules.exchange_sessions import exchange_windows

            return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "exchanges": exchange_windows()})
        except Exception:
            logger.exception("Mini App exchange sessions unavailable")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503

    @app.get("/api/miniapp/market-mood")
    def miniapp_market_mood():
        try:
            _verified_user(bot_token)
            mood = asyncio.run(miniapp_market.market_mood())
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception:
            logger.exception("Mini App market mood fetch failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, **mood})

    @app.get("/api/miniapp/portfolio-valuation")
    def miniapp_portfolio_valuation():
        try:
            user = _verified_user(bot_token)

            async def collect():
                positions = sorted(await storage.get_portfolio(user["id"]), key=lambda item: item["ticker"])
                offset = max(0, request.args.get("offset", default=0, type=int))
                return await miniapp_market.portfolio_valuation(positions, offset)

            result = asyncio.run(collect())
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception:
            logger.exception("Mini App portfolio valuation failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, **result})

    @app.get("/api/miniapp/public-editions")
    def miniapp_public_editions():
        try:
            _verified_user(bot_token)
            editions = asyncio.run(public_editions.latest())
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception as exc:
            logger.warning("Public editions unavailable: %s", type(exc).__name__)
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "editions": editions})

    @app.get("/api/miniapp/analytics")
    def miniapp_analytics():
        try:
            _verified_user(bot_token)
            data = asyncio.run(miniapp_market.sectors())
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception:
            logger.exception("Mini App sector analytics fetch failed")
            return jsonify({"ok": False, "error": "market_data_temporarily_unavailable"}), 503
        logger.info("Mini App analytics response sectors=%d", len(data))
        return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "sectors": data}), 200

    @app.get("/api/miniapp/track-record")
    def miniapp_track_record():
        try:
            _verified_user(bot_token)
            stats, categories, records = asyncio.run(_load_track_record())
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception:
            logger.exception("Mini App Track Record read failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({
            "ok": True, "as_of": miniapp_market.timestamp(), "stats": stats,
            "categories": categories, "records": records,
        }), 200

    @app.post("/api/miniapp/research")
    def miniapp_research():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        payload = request.get_json(silent=True) or {}
        query = str(payload.get("query") or "").strip()
        if len(query) > 500:
            return jsonify({"ok": False, "error": "invalid_research_query"}), 400
        try:
            portfolio, watchlist = asyncio.run(_load_market_symbols(user["id"]))
            result = asyncio.run(miniapp_market.research(portfolio, watchlist))
        except Exception:
            logger.exception("Mini App research failed")
            return jsonify({"ok": False, "error": "research_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "as_of": miniapp_market.timestamp(), "query": query, **result}), 200

    @app.post("/api/miniapp/alerts")
    def miniapp_create_alert():
        try:
            user = _verified_user(bot_token)
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        payload = request.get_json(silent=True) or {}
        try:
            ticker = miniapp_market.normalize_ticker(payload.get("ticker", ""))
            target = float(payload.get("target_price"))
            direction = str(payload.get("direction") or "above").lower()
            if not (0 < target < 1_000_000_000) or direction not in {"above", "below"}:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid_alert"}), 400
        try:
            asyncio.run(storage.add_alert(user["id"], ticker, target, direction))
            alerts = asyncio.run(storage.get_user_alerts(user["id"]))
        except Exception:
            logger.exception("Mini App alert create failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "alerts": _bounded(alerts, key="id")}), 201

    @app.delete("/api/miniapp/alerts/<int:alert_id>")
    def miniapp_delete_alert(alert_id: int):
        try:
            user = _verified_user(bot_token)
            asyncio.run(storage.delete_alert(user["id"], alert_id))
            alerts = asyncio.run(storage.get_user_alerts(user["id"]))
        except MiniAppAuthError as exc:
            return _auth_error(exc)
        except Exception:
            logger.exception("Mini App alert delete failed")
            return jsonify({"ok": False, "error": "data_temporarily_unavailable"}), 503
        return jsonify({"ok": True, "alerts": _bounded(alerts, key="id")}), 200


def _encode_news_cursor(position):
    if position is None:
        return None
    return base64.urlsafe_b64encode(json.dumps(position, ensure_ascii=False).encode()).decode().rstrip("=")


def _news_cursor(token):
    if not token:
        return None
    if len(token) > 1024:
        raise ValueError("cursor too long")
    value = json.loads(base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True))
    if not isinstance(value, list) or len(value) != 2 or not all(isinstance(item, str) for item in value):
        raise ValueError("invalid cursor")
    if len(value[0]) > 80 or not 1 <= len(value[1]) <= 550:
        raise ValueError("invalid cursor fields")
    return tuple(value)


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


async def _load_market_symbols(user_id: int):
    return await asyncio.gather(storage.get_portfolio(user_id), storage.get_watchlist(user_id))


async def _load_track_record():
    return await asyncio.gather(
        storage.get_accuracy_stats(days=30, fixed_horizon=True, verified_only=True),
        storage.get_track_record_by_category(days=30, fixed_horizon=True, verified_only=True),
        storage.get_recent_recommendations(days=30, limit=100, verified_only=True),
    )


def _bounded(items: list, *, key: str | None = None) -> list:
    if key is not None:
        items = sorted(items, key=lambda item: str(item.get(key, "")))
    else:
        items = sorted(items, key=str)
    return items[:PERSONAL_COLLECTION_LIMIT]
