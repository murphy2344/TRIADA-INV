"""Observed sentiment indicators for public Telegram reports."""
import math
from modules import charting
import asyncio
from modules import ops_events
import logging
from datetime import datetime, timezone
from typing import Any

import aiohttp


logger = logging.getLogger(__name__)


async def get_fear_greed_crypto() -> dict[str, Any] | None:
    """Get crypto Fear & Greed Index from alternative.me API."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://api.alternative.me/fng/",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                data = await response.json()
                reading = data["data"][0]
                value = int(reading["value"])
                if not 0 <= value <= 100:
                    return None
                ops_events.provider("Alternative.me", True)
                return {
                    "value": value,
                    "classification": reading["value_classification"],
                    "observed_at": datetime.fromtimestamp(int(reading["timestamp"]), timezone.utc).isoformat(),
                    "source": "Alternative.me",
                    "emoji": _get_fng_emoji(value),
                }
    except Exception as e:
        ops_events.provider("Alternative.me", False)
        logger.error(f"Failed to fetch Fear & Greed Index: {e}")
        return None


def _get_fng_emoji(value: int) -> str:
    """Return emoji based on Fear & Greed value."""
    if value <= 25:
        return "😱"  # Extreme Fear
    elif value <= 45:
        return "😰"  # Fear
    elif value <= 55:
        return "😐"  # Neutral
    elif value <= 75:
        return "😃"  # Greed
    else:
        return "🤑"  # Extreme Greed


async def get_vix_level() -> dict[str, Any] | None:
    """Get VIX (volatility index) level."""
    try:
        hist = await asyncio.to_thread(charting._fetch_yfinance_history, "^VIX", "1mo")
        if hist is None or hist.empty:
            return None
        current = float(hist["Close"].iloc[-1])
        if not math.isfinite(current) or current <= 0:
            return None
        change = None
        if len(hist) >= 2:
            prev = float(hist["Close"].iloc[-2])
            if math.isfinite(prev) and prev > 0:
                change = current - prev

        # VIX interpretation
        if current < 12:
            level = "Очень низкая волатильность"
            emoji = "😴"
        elif current < 20:
            level = "Низкая волатильность"
            emoji = "😌"
        elif current < 30:
            level = "Умеренная волатильность"
            emoji = "😐"
        elif current < 40:
            level = "Высокая волатильность"
            emoji = "😰"
        else:
            level = "Экстремальная волатильность"
            emoji = "😱"

        return {
            "value": current,
            "change": change,
            "level": level,
            "observed_date": hist.index[-1].date().isoformat(),
            "source": "Yahoo Finance",
            "emoji": emoji,
        }
    except Exception as e:
        logger.error(f"Failed to fetch VIX: {e}")
        return None


async def fetch_all_indicators() -> dict[str, Any]:
    crypto, vix = await asyncio.gather(get_fear_greed_crypto(), get_vix_level())
    indices = []
    for ticker, name in (("^GSPC", "S&amp;P 500"), ("^IXIC", "Nasdaq Composite"), ("^DJI", "Dow Jones")):
        try:
            hist = await asyncio.to_thread(charting._fetch_yfinance_history, ticker, "1mo")
            if hist is None or len(hist) < 2:
                continue
            prev, last = map(float, hist["Close"].iloc[-2:])
            if all(math.isfinite(x) and x > 0 for x in (prev, last)):
                indices.append((name, (last / prev - 1) * 100, hist.index[-1].date().isoformat()))
        except Exception as exc:
            logger.info("Index unavailable %s %s", ticker, type(exc).__name__)
    return {"fear_greed": crypto, "vix": vix, "indices": indices}


def format_dashboard(indicators: dict[str, Any]) -> str:
    lines = ["<b>НАСТРОЕНИЯ НА РЫНКАХ</b>"]
    crypto = indicators.get("fear_greed")
    if crypto:
        date = datetime.fromisoformat(crypto["observed_at"]).astimezone(timezone.utc)
        labels = {"Extreme Fear": "крайний страх", "Fear": "страх", "Neutral": "нейтрально",
                  "Greed": "жадность", "Extreme Greed": "крайняя жадность"}
        label = labels.get(crypto.get("classification"))
        lines.append(f"<b>Крипторынок · страх и жадность</b>\n{crypto['value']}/100"
                     + (f" · {label}" if label else "") + f"\nAlternative.me · {date:%d.%m.%Y %H:%M} UTC")
    vix = indicators.get("vix")
    if vix:
        delta = f" · {vix['change']:+.2f} п." if vix.get("change") is not None else ""
        lines.append(f"<b>VIX · ожидаемая волатильность S&amp;P 500</b>\n{vix['value']:.2f} п.{delta} · {vix['observed_date']}")
    indices = indicators.get("indices")
    if indices:
        lines.append("<b>Индексы США</b>\n" + "\n".join(
            f"{name}  {change:+.2f}% · {day}" for name, change, day in indices))
    if vix or indices:
        lines.append("<i>Yahoo Finance · изменение к предыдущему дневному значению</i>")
    return "\n\n".join(lines)
