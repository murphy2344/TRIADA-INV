"""Compact global market pulse for the pinned Telegram message."""
import datetime
import logging
import math
from html import escape
from modules.market_context import observations

logger = logging.getLogger(__name__)


def _download_quote(ticker: str) -> dict | None:
    try:
        from modules import charting

        data = charting._fetch_yfinance_history(ticker, "5d", "1d")
        if data is None or data.empty or "Close" not in data.columns:
            return None
        closes = data["Close"].dropna().sort_index()
        if len(closes) < 1:
            return None
        current = float(closes.iloc[-1])
        previous = float(closes.iloc[-2]) if len(closes) > 1 else None
        if not math.isfinite(current):
            return None
        change = (current / previous - 1) * 100 if previous and math.isfinite(previous) else None
        return {
            "value": current, "change_pct": change,
            "previous": previous if previous is not None and math.isfinite(previous) else None,
            "previous_date": closes.index[-2].date().isoformat() if previous is not None else None,
            "observed_date": closes.index[-1].date().isoformat(),
        }
    except Exception as exc:
        logger.warning("Global quote %s failed: %s", ticker, exc)
        return None


def _format_quote(row):
    label = row["label"]
    name = {"SPX": "S&P 500", "10Y": "США · 10 лет", "WTI": "WTI, фьючерс",
            "Золото": "Золото, фьючерс"}.get(label, label)
    value = row.get("value")
    if value is None or not math.isfinite(value):
        return f"{escape(name)}  ·  нет данных"
    change = row.get("change_pct")
    delta = f"{change:+.2f}%" if change is not None and math.isfinite(change) else ""
    unit = {"10Y": "%", "WTI": " $/барр.", "Золото": " $/унц."}.get(label, "")
    if label == "10Y":
        prev = row.get("previous")
        delta = f"{(value - prev) * 100:+.1f} б.п." if prev is not None else ""
    date = escape(row.get("observed_date") or "дата неизвестна")
    return f"<b>{escape(name)}</b>  {date}\n<code>{value:,.2f}{unit}   {delta}</code>"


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
    lines = [_format_quote(row) for row in snapshot["quotes"]]
    context = observations(snapshot["quotes"])
    if context:
        lines.insert(0, context)
    return (f"TRIADA / <b>Пульс рынка</b>\nСбор данных · {now:%d.%m %H:%M} МСК\n\n"
            + "\n\n".join(lines)
            + "\n\n<i>Yahoo Finance · изменение к предыдущему дневному значению. Возможна задержка.</i>")
