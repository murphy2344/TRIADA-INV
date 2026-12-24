"""Bounded, cached market-data adapters for the Telegram Mini App."""

from __future__ import annotations

import asyncio
import math
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from modules import charting, miniapp_chart, miniapp_history


_CACHE: dict[str, tuple[float, Any, int]] = {}
_CACHE_BUDGET = 12 * 1024 * 1024


def _payload_bytes(value, seen):
    """Approximate resident size of the JSON-like history objects we retain."""
    key = id(value)
    if key in seen:
        return 0
    seen.add(key)
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        return size + sum(_payload_bytes(k, seen) + _payload_bytes(v, seen) for k, v in value.items())
    if isinstance(value, (tuple, list)):
        return size + sum(_payload_bytes(v, seen) for v in value)
    return size



_CACHE_LOCK = threading.Lock()


def shrink_cache():
    """Only evict rebuildable market responses, oldest first."""
    with _CACHE_LOCK:
        used = sum(entry[2] for entry in _CACHE.values())
        while _CACHE and used > _CACHE_BUDGET // 4:
            used -= _CACHE.pop(next(iter(_CACHE)))[2]


_TICKER_RE = re.compile(r"^[A-Z0-9.^=-]{1,15}$")
_PERIODS = set(miniapp_chart.INTERVALS)
FUTURES_METADATA = {
    "HG=F": ("Фьючерс на медь", "COMEX", "USD", "фунт"),
    "ALI=F": ("Фьючерс на алюминий", "COMEX", "USD", "метрическая тонна"),
}
MARKET_SYMBOLS = ("SPY", "QQQ", "BTC-USD")


def normalize_ticker(value: str) -> str:
    ticker = charting.resolve_ticker(str(value or "").strip())
    if not ticker or not _TICKER_RE.fullmatch(ticker):
        raise ValueError("invalid_ticker")
    return ticker


def normalize_period(value: str) -> str:
    value = str(value or "5d").strip().lower()
    return value if value in _PERIODS else "5d"


def _cached(key: str, ttl: int, loader: Callable[[], Any]) -> Any:
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = loader()
    size = _payload_bytes(value, set())
    with _CACHE_LOCK:
        now = time.monotonic()
        for old in [k for k, entry in _CACHE.items() if entry[0] <= now]:
            del _CACHE[old]
        if size <= _CACHE_BUDGET:
            _CACHE.pop(key, None)
            used = sum(entry[2] for entry in _CACHE.values())
            while _CACHE and (len(_CACHE) >= 512 or used + size > _CACHE_BUDGET):
                used -= _CACHE.pop(next(iter(_CACHE)))[2]
            _CACHE[key] = (now + ttl, value, size)
    return value


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def quote(ticker_raw: str, period: str = "5d") -> dict[str, Any] | None:
    ticker = normalize_ticker(ticker_raw)
    period = normalize_period(period)

    def load():
        interval = {"1d": "15m", "5d": "1h", "5y": "1wk"}.get(period, "1d")
        data = charting.get_sparkline_data(ticker, period=period, interval=interval)
        values = [_finite(value) for value in (data or {}).get("values", [])]
        values = [value for value in values if value is not None]
        if not values:
            latest = _latest_quote(ticker)
            if latest is None:
                return None
            price, day_change, observed_at, provider = latest
            return {
                "symbol": ticker, "price": price,
                "change_pct": day_change if period == "1d" else None,
                "day_change_pct": day_change, "history": [],
                "source": provider, "observed_at": observed_at,
            }
        if len(values) > 240:
            values = [values[index * (len(values) - 1) // 239] for index in range(240)]
        return {
            "symbol": ticker,
            "price": values[-1],
            "change_pct": _finite(data.get("change_pct")),
            "history": values,
            "observed_at": data.get("observed_at"),
            "source": "Yahoo Finance",
        }

    return _cached(f"quote:{ticker}:{period}", 180, load)


def _latest_quote(ticker: str):
    def load():
        for provider, fetch in (
            ("Finnhub", charting._fetch_finnhub_quote),
            ("Twelve Data", charting._fetch_twelve_data_quote),
        ):
            quote = fetch(ticker)
            if quote:
                return (*quote, provider)
        return None

    return _cached(f"latest:{ticker}", 180, load)


async def quotes(symbols: list[str], period: str = "5d") -> list[dict[str, Any]]:
    unique = []
    for raw in symbols:
        try:
            ticker = normalize_ticker(raw)
        except ValueError:
            continue
        if ticker not in unique:
            unique.append(ticker)
        if len(unique) >= 10:
            break
    results = []
    # The shared Yahoo guard already serializes calls. Explicit sequencing keeps
    # provider pressure and memory bounded on Render's free instance.
    for ticker in unique:
        item = await asyncio.to_thread(quote, ticker, period)
        if item:
            results.append(item)
    return results


TERMINAL_HISTORY = {"1m": "5d", "5m": "5d", "15m": "5d", "30m": "1mo",
                    "1h": "1mo", "1d": "1y", "1wk": "5y"}


def _recent_daily(ticker: str):
    return _cached(f"daily-month:{ticker}", 180, lambda: miniapp_chart.history(ticker, "1mo", "1d"))


def terminal_history(ticker_raw: str, interval: str, period: str | None = None) -> dict[str, Any]:
    ticker = normalize_ticker(ticker_raw)
    if interval not in TERMINAL_HISTORY:
        raise ValueError("invalid_interval")
    if period is None:
        period = TERMINAL_HISTORY[interval]
    if period != TERMINAL_HISTORY[interval] and miniapp_chart.INTERVALS.get(period) != interval:
        raise ValueError("invalid_period")

    def load():
        bars = miniapp_chart.history(ticker, period, "60m" if interval == "1h" else interval)
        source, resolution = "Yahoo Finance", interval

        def coverage(batch, resolution):
            return len({bar["session_date"] for bar in batch}) if resolution == interval else 0

        if len(bars) < 20 or coverage(bars, interval) < 2:
            fallback, _, fallback_source, effective = miniapp_history.fallback(ticker, period, interval, _cached)
            if fallback and (
                not bars
                or (effective == interval and (coverage(fallback, effective), len(fallback))
                    > (coverage(bars, resolution), len(bars)))
                or (len(bars) < 2 and len(fallback) >= 2)
            ):
                bars, source, resolution = fallback, fallback_source, effective
        if len(bars) < 2 and interval.endswith(("m", "h")):
            daily = _recent_daily(ticker)
            if len(daily) >= 2:
                bars, source, resolution = miniapp_history.window(daily, period, "1d"), "Yahoo Finance", "1d"
        return {"bars": bars[-550:], "interval": resolution, "source": source if bars else None}

    return _cached(f"terminal-history:{ticker}:{interval}:{period}", 30, load)


def asset(ticker_raw: str, period: str = "1mo") -> dict[str, Any] | None:
    ticker = normalize_ticker(ticker_raw)
    period = normalize_period(period)

    def load():
        interval = miniapp_chart.INTERVALS[period]
        source = "Yahoo Finance"
        bars = miniapp_chart.history(ticker, period, interval)
        daily = _cached(f"daily:{ticker}", 180, lambda: miniapp_chart.history(ticker, "5d", "1d"))
        if len(bars) < 2:
            fallback_bars, fallback_daily, fallback_source, fallback_interval = miniapp_history.fallback(ticker, period, interval, _cached)
            if fallback_bars or fallback_daily:
                bars, daily, source, interval = fallback_bars, fallback_daily, fallback_source, fallback_interval
            elif interval.endswith(("m", "h")):
                daily = _recent_daily(ticker) if len(daily) < 2 else daily
                if len(daily) >= 2:
                    bars, interval = miniapp_history.window(daily, period, "1d"), "1d"
        if not daily and interval == "1d":
            daily = bars
        session = miniapp_chart.session_summary(daily, bars if interval.endswith(("m", "h")) else [])
        latest = bars[-1] if bars else None
        if latest or session:
            price = session["close"] if session else latest["close"]
            previous = session["previous_close"] if session else None
            day_change = (price / previous - 1) * 100 if previous is not None and previous > 0 else None
            range_start = previous if period == "1d" and interval != "1d" else (bars[0]["close"] if len(bars) > 1 else None)
            range_change = (latest["close"] / range_start - 1) * 100 if latest and range_start and range_start > 0 else None
            current = {
                "symbol": ticker, "price": price, "change_pct": range_change,
                "day_change_pct": day_change, "history": [bar["close"] for bar in bars],
                "observed_at": latest["time"] if latest and (not session or latest["session_date"] == session["date"])
                else (session["date"] if session else None),
                "source": source,
            }
        else:
            fallback = _latest_quote(ticker)
            if not fallback:
                return None
            price, change, observed_at, provider = fallback
            current = {"symbol": ticker, "price": price, "change_pct": None,
                       "day_change_pct": change, "history": [], "source": provider, "observed_at": observed_at}
        info = _cached(f"asset-info:{ticker}", 900, lambda: charting._fetch_yfinance_info(ticker)) or {}
        average_volume = _finite(info.get("averageVolume"))
        if average_volume is None and len(daily) >= 20 and not ticker.startswith("^"):
            volumes = [bar.get("volume") for bar in daily[-20:]]
            if all(volume is not None for volume in volumes) and sum(volumes) > 0:
                average_volume = sum(volumes) / len(volumes)
        name, exchange, currency, unit = FUTURES_METADATA.get(ticker, (ticker, "", "", ""))
        return {
            **current,
            "bars": bars, "interval": interval, "session": session,
            "chart_note": (
                "Внутридневная история недоступна. Показаны последние дневные бары."
                if period == "1d" and interval == "1d" and bars else
                "Доступная часть периода у резервного источника." if source != "Yahoo Finance" and bars else
                "Доступна только недавняя дневная история."
                if period not in {"1d", "5d"} and bars is daily and len(bars) <= 5 else ""
            ),
            "name": str(info.get("longName") or info.get("shortName") or name)[:120],
            "exchange": str(info.get("exchange") or info.get("fullExchangeName") or exchange)[:60],
            "currency": str(info.get("currency") or currency)[:10],
            "instrument_type": str(info.get("quoteType") or ("FUTURE" if ticker.endswith("=F") else ""))[:25],
            "quote_unit": unit,
            "market_cap": _finite(info.get("marketCap")),
            "trailing_pe": _finite(info.get("trailingPE")),
            "forward_pe": _finite(info.get("forwardPE")),
            "fifty_two_week_low": _finite(info.get("fiftyTwoWeekLow")),
            "fifty_two_week_high": _finite(info.get("fiftyTwoWeekHigh")),
            "volume": _finite(info.get("volume")),
            "average_volume": average_volume,
            "eps": _finite(info.get("trailingEps")),
            "sector": str(info.get("sector") or "")[:80],
            "industry": str(info.get("industry") or "")[:100],
            "beta": _finite(info.get("beta")),
            "recommendation": str(info.get("recommendationKey") or "")[:30],
            "target_mean_price": _finite(info.get("targetMeanPrice")),
        }

    return _cached(f"asset:{ticker}:{period}", 60, load)


async def sectors() -> list[dict[str, Any]]:
    async def collect():
        from modules import sector_performance

        results = await sector_performance.fetch_all_sectors()
        available = {item["symbol"] for item in results}
        for ticker, name in sector_performance.SECTOR_ETFS.items():
            if ticker in available:
                continue
            latest = await asyncio.to_thread(_latest_quote, ticker)
            if latest and latest[1] is not None:
                price, daily_change, observed_at, provider = latest
                results.append({
                    "symbol": ticker, "name": name, "price": price,
                    "change_pct": daily_change, "week_change_pct": None, "observed_at": observed_at,
                    "source": provider, "observation_kind": "fallback_quote",
                })
        return sorted(results, key=lambda item: item["change_pct"], reverse=True)

    results = await asyncio.to_thread(_cached, "sectors", 300, lambda: asyncio.run(collect()))
    from modules.exchange_sessions import last_completed_session

    try:
        completed = last_completed_session("XNYS")
    except Exception as exc:
        logger.warning("Sector session calendar unavailable: %s", type(exc).__name__)
        completed = None

    labelled = []
    for item in results:
        try:
            observed = datetime.fromisoformat(str(item.get("observed_at") or "")).date().isoformat()
        except ValueError:
            observed = None
        status = "unknown" if not observed or not completed else "stale" if observed < completed else "available"
        labelled.append({**item, "observation_status": status, "last_completed_session": completed})
    return labelled


def _fresh_market_date(value):
    if not value:
        return None
    try:
        date_value = datetime.fromisoformat(value).date()
    except (TypeError, ValueError):
        return None
    age = datetime.now(timezone.utc).date() - date_value
    return date_value.isoformat() if timedelta(0) <= age <= timedelta(days=4) else None


def _daily_move(ticker):
    bars = _cached(f"daily:{ticker}", 180, lambda: miniapp_chart.history(ticker, "5d", "1d"))
    if len(bars) < 2:
        return None
    day = _fresh_market_date(bars[-1]["time"])
    previous = bars[-2]["close"]
    if not day or previous <= 0:
        return None
    return {"symbol": ticker, "change_pct": (bars[-1]["close"] / previous - 1) * 100, "date": day}


async def market_mood():
    async def collect():
        benchmark = await asyncio.to_thread(_daily_move, "SPY")
        volatility = await asyncio.to_thread(_daily_move, "^VIX")
        groups = await sectors()
        day = benchmark["date"] if benchmark else (volatility or {}).get("date")
        comparable = [item for item in groups if day and _fresh_market_date(item.get("observed_at")) == day]
        rising = sum(1 for item in comparable if item["change_pct"] > 0)
        falling = sum(1 for item in comparable if item["change_pct"] < 0)
        signals = []
        if benchmark:
            change = benchmark["change_pct"]
            signals.append((change > 0) - (change < 0))
        if volatility and volatility["date"] == day:
            change = volatility["change_pct"]
            signals.append((change < 0) - (change > 0))
        else:
            volatility = None
        if len(comparable) >= 6:
            signals.append((rising > falling) - (rising < falling))
        score = sum(signals)
        label = "Данных мало" if len(signals) < 2 else "Оптимизм" if score >= 2 else "Осторожность" if score <= -2 else "Нейтрально"
        return {"label": label, "date": day, "spy": benchmark, "vix": volatility,
                "sectors": {"rising": rising, "falling": falling, "total": len(comparable)}}

    return await asyncio.to_thread(_cached, "overview-mood", 300, lambda: asyncio.run(collect()))


def _holding_currency(ticker):
    if ticker.startswith("^") or ticker.endswith(("=X", "=F")):
        return None
    crypto = re.fullmatch(r"[A-Z0-9]{2,12}-(USD|EUR|GBP|JPY|CAD|CHF|AUD|BRL|RUB)", ticker)
    if crypto:
        return crypto[1], 1
    info = _cached(f"asset-info:{ticker}", 900, lambda: charting._fetch_yfinance_info(ticker)) or {}
    currency = info.get("currency")
    if currency == "GBp":
        return "GBP", .01
    if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency):
        return currency, 1
    return None


async def portfolio_valuation(portfolio, offset=0):
    positions = []
    rates = {"USD": {"rate": 1, "date": None}}
    for row in portfolio[offset:offset + 10]:
        try:
            ticker = normalize_ticker(row["ticker"])
        except ValueError:
            ticker = row["ticker"]
            positions.append({"ticker": ticker, "quantity": row["quantity"], "average": row["avg_price"],
                              "currency": None, "price": None, "fx": None, "value_usd": None})
            continue
        currency = await asyncio.to_thread(_holding_currency, ticker)
        current = await asyncio.to_thread(quote, ticker, "1d")
        if currency and currency[0] not in rates:
            code = currency[0]
            direct = await asyncio.to_thread(quote, f"{code}USD=X", "1d")
            day = _fresh_market_date((direct or {}).get("observed_at"))
            amount = _finite((direct or {}).get("price"))
            if not day or amount is None or amount <= 0:
                inverse = await asyncio.to_thread(quote, f"USD{code}=X", "1d")
                day = _fresh_market_date((inverse or {}).get("observed_at"))
                inverse_amount = _finite((inverse or {}).get("price"))
                amount = 1 / inverse_amount if inverse_amount and inverse_amount > 0 else None
            rates[code] = {"rate": amount, "date": day} if day and amount and amount > 0 else None
        amount = _finite((current or {}).get("price"))
        quote_day = _fresh_market_date((current or {}).get("observed_at"))
        unit, multiplier = currency or (None, 1)
        rate = rates.get(unit)
        positions.append({
            "ticker": ticker, "quantity": row["quantity"], "average": row["avg_price"] * multiplier,
            "currency": unit, "price": amount * multiplier if amount is not None and unit else None,
            "observed_at": (current or {}).get("observed_at"), "fx": rate,
            "value_usd": amount * multiplier * row["quantity"] * rate["rate"]
            if amount is not None and rate and quote_day else None,
        })
    return {"base": "USD", "positions": positions, "total_positions": len(portfolio), "offset": offset}


async def research(portfolio: list[dict], watchlist: list[str]) -> dict[str, Any]:
    tickers = [str(item.get("ticker") or "") for item in portfolio]
    # Keep portfolio and watchlist roles, order and tail symbols distinct.
    cache_key = "research:" + repr((tickers, list(watchlist)))
    def load():
        # trade_ideas pulls in the heavier numerical stack. Loading it on
        # demand saves startup memory on Render and avoids coupling auth-only
        # API tests to optional market-analysis packages.
        from modules import trade_ideas

        return asyncio.run(trade_ideas.generate_trade_ideas(tickers, watchlist))
    return await asyncio.to_thread(_cached, cache_key, 600, load)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()
