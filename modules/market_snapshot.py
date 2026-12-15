"""Market snapshot - real-time overview of global markets.

Provides:
- Major indices (S&P 500, Nasdaq, Dow, Russell 2000)
- International indices (FTSE, DAX, Nikkei, Shanghai)
- Currencies (DXY, EUR/USD, GBP/USD)
- Commodities (Gold, Oil, Natural Gas)
- Crypto (BTC, ETH)
- Volatility (VIX)
- Yields (10Y, 2Y)
- Market sentiment indicators
"""
import asyncio
import logging
import math
from html import escape
from typing import Any

from modules import charting
from modules.market_context import observations

logger = logging.getLogger(__name__)


async def _fetch_ticker_data(symbol: str) -> dict[str, Any] | None:
    """Fetch a compact daily price snapshot through the shared Yahoo guard."""
    try:
        hist = await asyncio.to_thread(
            charting._fetch_yfinance_history, symbol, "5d", "1d"
        )
        if hist is None or hist.empty or "Close" not in hist:
            return None

        closes = hist["Close"].dropna().sort_index()
        if len(closes) < 2:
            return None
        current_price = float(closes.iloc[-1])
        prev_close = float(closes.iloc[-2])
        if not all(map(math.isfinite, (current_price, prev_close))) or prev_close == 0:
            return None

        change = current_price - prev_close
        change_pct = (change / prev_close) * 100
        return {
            "previous_date": closes.index[-2].date().isoformat(),
            "symbol": symbol, "date": closes.index[-1].date().isoformat(),
            "price": current_price,
            "change": change,
            "change_pct": change_pct,
            "prev_close": prev_close,
        }
    except Exception as e:
        logger.warning("Failed to fetch %s: %s", symbol, e)
        return None


async def fetch_market_snapshot() -> dict[str, Any]:
    """Fetch complete market snapshot."""

    # Define all tickers we want to track
    tickers = {
        "indices": {
            "^GSPC": "S&P 500",
            "^IXIC": "Nasdaq",
            "^DJI": "Dow Jones",
            "^RUT": "Russell 2000",
        },
        "international": {
            "^FTSE": "FTSE 100",
            "^GDAXI": "DAX",
            "^N225": "Nikkei",
            "000001.SS": "Shanghai",
        },
        "currencies": {
            "DX-Y.NYB": "DXY",
            "EURUSD=X": "EUR/USD",
            "GBPUSD=X": "GBP/USD",
        },
        "commodities": {
            "GC=F": "Gold",
            "CL=F": "WTI Oil",
            "NG=F": "Nat Gas",
        },
        "crypto": {
            "BTC-USD": "Bitcoin",
            "ETH-USD": "Ethereum",
        },
        "volatility": {
            "^VIX": "VIX",
        },
        "yields": {
            "^TNX": "10Y Yield",
            "^IRX": "13W Yield",
        },
    }

    results = {}

    for category, symbols in tickers.items():
        results[category] = {}
        # Fetch sequentially: Yahoo's shared guard serializes requests anyway,
        # and creating a task for every symbol needlessly raises memory use.
        for symbol, name in symbols.items():
            data = await _fetch_ticker_data(symbol)
            if data:
                results[category][name] = data

    return results


def format_market_snapshot(data: dict[str, Any]) -> str:
    groups = {"indices": "США", "international": "Европа и Азия", "crypto": "Криптовалюты · USD",
              "commodities": "Фьючерсы · USD", "currencies": "Валюты", "volatility": "Волатильность",
              "yields": "Доходность госбумаг США"}
    labels = {"Gold": "Золото", "WTI Oil": "Нефть WTI", "Nat Gas": "Природный газ",
              "10Y Yield": "10 лет", "13W Yield": "13 недель"}
    blocks = []
    for key, title in groups.items():
        lines = []
        for label, row in data.get(key, {}).items():
            if not row:
                continue
            price = row["price"]
            decimals = 4 if key == "currencies" else 2
            value = f"{price:,.{decimals}f}"
            delta = f"{row['change_pct']:+.2f}%"
            if key == "yields":
                value += "%"
                delta = f"{row['change']*100:+.1f} б.п."
            lines.append(f"{escape(labels.get(label, label))}  <code>{value}  {delta}</code>  {row['date']}")
        if lines:
            blocks.append(f"<b>{title}</b>\n" + "\n".join(lines))
    if not blocks:
        return ""
    context = observations(
        dict(ticker=row.get("symbol"), observed_date=row.get("date"),
             previous_date=row.get("previous_date"), change_pct=row.get("change_pct"))
        for key in ("indices", "volatility") for row in data.get(key, {}).values() if row
    )
    if context:
        blocks.insert(0, context)
    return ("TRIADA / <b>Мировые рынки</b>\n\n" + "\n\n".join(blocks)
            + "\n\n<i>Yahoo Finance · к предыдущему дневному значению. Возможна задержка.</i>")
