"""Sector performance tracker - which sectors are leading today.

Tracks major US sector ETFs:
- XLK (Technology)
- XLF (Financials)
- XLE (Energy)
- XLV (Healthcare)
- XLI (Industrials)
- XLP (Consumer Staples)
- XLY (Consumer Discretionary)
- XLU (Utilities)
- XLRE (Real Estate)
- XLC (Communication Services)
- XLB (Materials)
"""
import asyncio
import logging
from typing import Any

from modules import charting

logger = logging.getLogger(__name__)

SECTOR_ETFS = {
    "XLK": "Technology",
    "XLF": "Financials",
    "XLE": "Energy",
    "XLV": "Healthcare",
    "XLI": "Industrials",
    "XLP": "Consumer Staples",
    "XLY": "Consumer Discretionary",
    "XLU": "Utilities",
    "XLRE": "Real Estate",
    "XLC": "Communication Services",
    "XLB": "Materials",
}


async def _fetch_sector_performance(symbol: str) -> dict[str, Any] | None:
    """Fetch performance for a sector ETF."""
    try:
        hist = await asyncio.to_thread(charting._fetch_yfinance_history, symbol, "1mo")

        if hist is None or hist.empty or len(hist) < 2:
            return None

        current_price = hist["Close"].iloc[-1]
        prev_close = hist["Close"].iloc[-2]
        change_pct = ((current_price - prev_close) / prev_close) * 100

        # Five complete intervals require six closes.
        if len(hist) >= 6:
            week_ago_price = hist["Close"].iloc[-6]
            week_change_pct = ((current_price - week_ago_price) / week_ago_price) * 100
        else:
            week_change_pct = None

        return {
            "symbol": symbol,
            "name": SECTOR_ETFS.get(symbol, symbol),
            "price": current_price,
            "change_pct": change_pct,
            "observed_at": hist.index[-1].date().isoformat(),
            "source": "Yahoo Finance",
            "observation_kind": "daily_bar",
            "week_change_pct": week_change_pct,
        }
    except Exception as e:
        logger.error(f"Failed to fetch sector performance for {symbol}: {e}")
        return None


async def fetch_all_sectors() -> list[dict[str, Any]]:
    """Fetch performance for all sector ETFs."""
    # The shared Yahoo guard serializes provider requests; keep memory bounded.
    results = [await _fetch_sector_performance(symbol) for symbol in SECTOR_ETFS.keys()]

    # Filter out None results and sort by daily performance
    valid_results = [r for r in results if r]
    valid_results.sort(key=lambda x: x["change_pct"], reverse=True)

    return valid_results


def format_sector_performance(sectors: list[dict[str, Any]]) -> str:
    from math import isfinite

    labels = dict(zip(("XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLY", "XLU", "XLRE", "XLC", "XLB"),
                      ("Технологии", "Финансы", "Энергетика", "Здравоохранение", "Промышленность",
                       "Товары первой необходимости", "Потребительский сектор", "Коммунальные услуги",
                       "Недвижимость", "Связь", "Материалы")))
    rows = [s for s in sectors if s.get("symbol") in labels and s.get("observed_at")
            and isinstance(s.get("change_pct"), (int, float)) and isfinite(s["change_pct"])]
    if not rows:
        return ""
    day = max(s["observed_at"] for s in rows)
    current = {s["symbol"]: s for s in rows if s["observed_at"] == day}
    lines = [f"<b>СЕКТОРЫ США</b> · {day}", "ETF · за день / за пять сессий"]
    for symbol, row in sorted(current.items(), key=lambda pair: -pair[1]["change_pct"]):
        week = row.get("week_change_pct")
        weekly = f" / {week:+.2f}%" if week is not None and isfinite(week) else " / н.д."
        lines.append(f"{labels[symbol]} ({symbol})  {row['change_pct']:+.2f}%{weekly}")
    cyclical = ("XLY", "XLF", "XLI", "XLK", "XLE")
    defensive = ("XLP", "XLU", "XLV")
    if all(t in current for t in cyclical + defensive):
        def mean(group):
            return sum(current[t]["change_pct"] for t in group) / len(group)
        lines.append(f"\nСреднее за день · циклические {mean(cyclical):+.2f}% · защитные {mean(defensive):+.2f}%")
    lines.append(f"\nYahoo Finance · доступно {len(current)} из {len(labels)} ETF")
    return "\n".join(lines)
