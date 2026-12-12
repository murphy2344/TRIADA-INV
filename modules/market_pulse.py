"""Compact global market pulse for the pinned Telegram message."""
import datetime
import logging
import math

logger = logging.getLogger(__name__)


def _download_quote(ticker: str) -> dict | None:
    try:
        from modules import charting

        data = charting._fetch_yfinance_history(ticker, "5d", "1d")
        if data is None or data.empty or "Close" not in data.columns:
            return None
        closes = data["Close"].dropna()
        if len(closes) < 1:
            return None
        current = float(closes.iloc[-1])
        previous = float(closes.iloc[-2]) if len(closes) > 1 else None
        if not math.isfinite(current):
            return None
        change = (current / previous - 1) * 100 if previous and math.isfinite(previous) else None
        return {"value": current, "change_pct": change, "observed_date": closes.index[-1].date().isoformat()}
    except Exception as exc:
        logger.warning("Global quote %s failed: %s", ticker, exc)
        return None


def _emoji(change: float | None) -> str:
    if change is None:
        return "🟡"
    if change > 0.5:
        return "🟢"
    if change < -0.5:
        return "🔴"
    return "🟡"


def _format_quote(label: str, quote: dict | None, decimals: int = 2) -> str:
    if not quote:
        return f"🟡<b>{label}</b> n/d"
    change = quote.get("change_pct")
    change_text = "n/d" if change is None else f"{change:+.2f}%"
    return (
        f"{_emoji(change)}<b>{label}</b> "
        f"<code>{quote['value']:,.{decimals}f}{'%' if label == '10Y' else ''}</code> "
        f"<code>{change_text}</code>"
    )


def collect_pulse() -> dict:
    tickers = {
        "SPX": "^GSPC", "Nasdaq Composite": "^IXIC", "VIX": "^VIX",
        "DXY": "DX-Y.NYB", "10Y": "^TNX", "WTI": "CL=F", "Золото": "GC=F",
    }
    quotes = []
    for label, ticker in tickers.items():
        quote = _download_quote(ticker) or {"value": None, "change_pct": None, "observed_date": None}
        quotes.append({"label": label, "ticker": ticker, **quote})
    return {"as_of": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "quotes": quotes, "source": "Yahoo Finance"}


def build_pulse_text(snapshot=None) -> str:
    """Format the same market snapshot used by the Mini App."""
    snapshot = snapshot if snapshot is not None else collect_pulse()
    now = datetime.datetime.fromisoformat(snapshot["as_of"]).astimezone(
        datetime.timezone(datetime.timedelta(hours=3))
    )
    lines = [_format_quote(row["label"], row if row["value"] is not None else None) for row in snapshot["quotes"]]
    return (f"<b>📊 ПУЛЬС РЫНКА</b> <code>{now:%H:%M} МСК</code>\n\n"
            + "\n".join(" | ".join(lines[start:end]) for start, end in [(0, 2), (2, 5), (5, 7)]))
