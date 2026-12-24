import io
from modules import ops_events
import logging
import math
import os
import re
import time
import requests
import threading
from config.config import CHART_IMG_API_KEY, FINNHUB_API_KEY, TWELVE_DATA_API_KEY

logger = logging.getLogger(__name__)

FINVIZ_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://finviz.com/",
    "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
}

TICKER_ALIASES = {
    "bitcoin": "BTC-USD", "btc": "BTC-USD",
    "ethereum": "ETH-USD", "eth": "ETH-USD",
    "gold": "GC=F", "золото": "GC=F",
    "oil": "CL=F", "нефть": "CL=F", "brent": "BZ=F",
    "sp500": "^GSPC", "s&p": "^GSPC", "spx": "^GSPC",
    "nasdaq": "^IXIC", "dow": "^DJI",
    "apple": "AAPL", "tesla": "TSLA", "nvidia": "NVDA",
    "microsoft": "MSFT", "amazon": "AMZN", "google": "GOOGL",
    "meta": "META", "eurusd": "EURUSD=X", "usd": "DX-Y.NYB",
    "серебро": "SI=F", "silver": "SI=F",
    "jpmorgan": "JPM", "goldman": "GS", "exxon": "XOM",
}

# Finviz uses different ticker format for some instruments

# TradingView symbols differ from Yahoo Finance symbols. Explicit mappings avoid
# sending Yahoo-only suffixes (for example "=F" and "=X") to Chart-IMG.
CHART_IMG_SYMBOL_MAP = {
    "GC=F": "COMEX:GC1!",
    "CL=F": "NYMEX:CL1!",
    "BZ=F": "ICEEUR:BRN1!",
    "SI=F": "COMEX:SI1!",
    "EURUSD=X": "FX:EURUSD",
    "GBPUSD=X": "FX:GBPUSD",
    "JPY=X": "FX:USDJPY",
    "DX-Y.NYB": "TVC:DXY",
    "BTC-USD": "BINANCE:BTCUSDT",
    "ETH-USD": "BINANCE:ETHUSDT",
    "^GSPC": "SP:SPX",
    "^IXIC": "NASDAQ:IXIC",
    "^DJI": "DJ:DJI",
    "^RUT": "RUSSELL:RUT",
    "^VIX": "CBOE:VIX",
    "^TNX": "TVC:US10Y",
    "^IRX": "TVC:US13W",
    "^FTSE": "CAPITALCOM:UK100",
    "^GDAXI": "XETR:DAX",
    "^N225": "TVC:NI225",
    "000001.SS": "SSE:000001",
    "AAPL": "NASDAQ:AAPL",
    "MSFT": "NASDAQ:MSFT",
    "NVDA": "NASDAQ:NVDA",
    "GOOGL": "NASDAQ:GOOGL",
    "AMZN": "NASDAQ:AMZN",
    "META": "NASDAQ:META",
    "TSLA": "NASDAQ:TSLA",
    "JPM": "NYSE:JPM",
    "GS": "NYSE:GS",
    "XOM": "NYSE:XOM",
    "BRK.B": "NYSE:BRK.B",
}


def chart_img_symbol(ticker: str) -> str:
    """Translate a Yahoo symbol to a TradingView exchange-qualified symbol."""
    return CHART_IMG_SYMBOL_MAP.get(ticker, ticker)


FINVIZ_TICKER_MAP = {
    "GC=F": "GC",   # Gold futures
    "CL=F": "CL",   # Oil futures
    "BZ=F": "BZ",   # Brent futures
    "SI=F": "SI",   # Silver futures
    "EURUSD=X": "EURUSD",
    "DX-Y.NYB": "DX",
    "BTC-USD": "BTCUSD",
    "ETH-USD": "ETHUSD",
}

# Минимальный размер реального графика Finviz в байтах.
# "Chart not available" — это маленький GIF/PNG (~2-4 KB).
# Реальный дневной график — обычно 30–80 KB.
_FINVIZ_MIN_VALID_BYTES = 8_000


def resolve_ticker(raw: str) -> str | None:
    if not raw:
        return None
    lower = raw.lower().strip()
    if lower in TICKER_ALIASES:
        return TICKER_ALIASES[lower]
    return raw.upper()


def _finviz_chart(ticker: str) -> bytes | None:
    """Fetch chart from Finviz. Возвращает None если Finviz вернул
    заглушку 'Chart not available' (детектируем по размеру < 8 KB)."""
    finviz_ticker = FINVIZ_TICKER_MAP.get(ticker, ticker)
    if finviz_ticker is None:
        return None

    url = f"https://finviz.com/chart.ashx?t={finviz_ticker}&ty=c&ta=1&p=d&s=l"
    for attempt in range(2):
        try:
            r = requests.get(url, headers=FINVIZ_HEADERS, timeout=10)
            ct = r.headers.get("Content-Type", "")
            if r.status_code == 200 and ct.startswith("image/"):
                # Проверяем размер: заглушка "Chart not available" очень маленькая
                if len(r.content) < _FINVIZ_MIN_VALID_BYTES:
                    logger.warning(
                        f"Finviz returned placeholder for {finviz_ticker} "
                        f"({len(r.content)} bytes < {_FINVIZ_MIN_VALID_BYTES}), using fallback"
                    )
                    return None
                logger.info(f"Finviz chart OK for {finviz_ticker} ({len(r.content)} bytes)")
                return r.content
            else:
                logger.warning(f"Finviz attempt {attempt+1}: status={r.status_code}, ct={ct}")
                if attempt == 0:
                    time.sleep(1.5)
        except Exception as e:
            logger.warning(f"Finviz attempt {attempt+1} error: {e}")
            if attempt == 0:
                time.sleep(1.5)
    return None


def _yfinance_chart(ticker: str, period: str = "5d") -> bytes | None:
    # Heavy optional libraries are imported only when a chart is actually needed.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    """Fallback: свой график в стиле Apple Stocks —
    тёмный фон, крупная цена/% сверху, тонкая area-заливка под линией."""
    sparkline = get_sparkline_data(ticker, period)
    if not sparkline:
        return None
    fig = None
    try:
        values = sparkline["values"]
        last = sparkline["last"]
        pct = sparkline["change_pct"]
        is_up = pct >= 0
        color = "#30D158" if is_up else "#FF453A"  # Apple Stocks green/red

        fig, ax = plt.subplots(figsize=(10, 5.6), dpi=150)
        fig.patch.set_facecolor("#000000")
        ax.set_facecolor("#000000")

        x = range(len(values))
        ax.plot(x, values, color=color, linewidth=2.2, solid_capstyle="round")
        ax.fill_between(x, values, min(values), alpha=0.15, color=color)

        ax.axis("off")

        sign = "+" if pct >= 0 else ""
        fig.text(0.04, 0.92, ticker, color="#ffffff", fontsize=26, fontweight="bold", va="top")
        fig.text(0.04, 0.78, f"{last:,.2f}", color="#ffffff", fontsize=34, fontweight="bold", va="top")
        fig.text(0.04, 0.66, f"{sign}{pct:.2f}%", color=color, fontsize=20, fontweight="bold", va="top")
        fig.text(0.97, 0.04, "TRIADA INVESTING", ha="right", va="bottom",
                 fontsize=10, color="#555555")

        plt.tight_layout(rect=[0, 0.02, 1, 0.98])

        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=150, facecolor=fig.get_facecolor())
        buf.seek(0)
        plt.close(fig)
        return buf.getvalue()
    except Exception as e:
        if fig is not None:
            plt.close(fig)
        logger.error(f"yfinance Apple-style chart error ({ticker}): {e}")
        return None


def _chart_img_error_detail(response, api_key: str) -> str:
    """Return a short, secret-safe diagnostic from a Chart-IMG error response."""
    content_type = response.headers.get("Content-Type", "unknown").split(";", 1)[0]
    detail = ""
    if "json" in content_type.lower():
        try:
            payload = response.json()
            if isinstance(payload, dict):
                for field in ("message", "error", "detail", "code"):
                    value = payload.get(field)
                    if isinstance(value, (str, int, float)):
                        detail = str(value)
                        break
        except (ValueError, TypeError):
            pass
    if api_key:
        detail = detail.replace(api_key, "[REDACTED]")
    detail = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", detail)
    detail = re.sub(r"(?i)(api[_ -]?key\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", detail)
    detail = re.sub(r"[\r\n\t]+", " ", detail).strip()[:180]
    return f"content_type={content_type}, detail={detail or 'no safe error message provided'}"


# Chart-IMG free-tier protection: serialize requests and back off globally after 429.
_CHART_IMG_LOCK = threading.Lock()
_CHART_IMG_LAST_REQUEST_AT = 0.0
_CHART_IMG_COOLDOWN_UNTIL = 0.0
_CHART_IMG_MIN_INTERVAL_SECONDS = 10.0
_CHART_IMG_RATE_LIMIT_COOLDOWN_SECONDS = 900.0


def _chart_img(ticker: str) -> bytes | None:
    """Fetch a Chart-IMG chart with a process-wide rate limit and 429 cooldown."""
    global _CHART_IMG_LAST_REQUEST_AT, _CHART_IMG_COOLDOWN_UNTIL
    if not CHART_IMG_API_KEY:
        logger.debug("Chart-IMG skipped: CHART_IMG_API_KEY is not configured")
        return None

    # The lock covers the request so concurrent chart commands cannot burst the
    # free-tier endpoint. A 429 pauses all symbols, not just the current ticker.
    with _CHART_IMG_LOCK:
        now = time.monotonic()
        if now < _CHART_IMG_COOLDOWN_UNTIL:
            logger.info("Chart-IMG skipped for %s: global rate-limit cooldown (%ds left)",
                        ticker, int(_CHART_IMG_COOLDOWN_UNTIL - now))
            return None

        wait = _CHART_IMG_MIN_INTERVAL_SECONDS - (now - _CHART_IMG_LAST_REQUEST_AT)
        if _CHART_IMG_LAST_REQUEST_AT and wait > 0:
            time.sleep(wait)

        _CHART_IMG_LAST_REQUEST_AT = time.monotonic()
        try:
            response = requests.get(
                "https://api.chart-img.com/v1/tradingview/advanced-chart",
                params={"symbol": chart_img_symbol(ticker), "interval": "1d"},
                headers={
                    "Authorization": f"Bearer {CHART_IMG_API_KEY}",
                    "Accept": "image/png",
                },
                timeout=20,
            )
            content_type = response.headers.get("Content-Type", "")
            if response.ok and content_type.lower().startswith("image/") and (
                response.content.startswith(b"\x89PNG\r\n\x1a\n")
                or response.content.startswith(b"\xff\xd8\xff")
            ):
                ops_events.provider("Chart-IMG", True)
                logger.info("Chart-IMG chart OK for %s (%s)", ticker, content_type.split(";", 1)[0])
                return response.content

            if response.status_code == 429:
                _CHART_IMG_COOLDOWN_UNTIL = (
                    time.monotonic() + _CHART_IMG_RATE_LIMIT_COOLDOWN_SECONDS
                )
                logger.warning("Chart-IMG rate limited (HTTP 429); pausing requests for %d seconds",
                               int(_CHART_IMG_RATE_LIMIT_COOLDOWN_SECONDS))

            ops_events.provider("Chart-IMG", False)
            diagnostic = _chart_img_error_detail(response, CHART_IMG_API_KEY)
            logger.warning(
                "Chart-IMG failed for %s: HTTP %s; %s",
                ticker, response.status_code, diagnostic,
            )
        except Exception as exc:
            ops_events.provider("Chart-IMG", False)
            logger.warning("Chart-IMG request error for %s: %s", ticker, type(exc).__name__)
    return None

# Yahoo Finance sometimes rate-limits or returns empty history while its crumb
# endpoint is unavailable. A short process-wide cooldown prevents every scheduled
# signal from repeating the same failing request. It never fabricates prices.
_YFINANCE_COOLDOWN_UNTIL = 0.0
_YFINANCE_COOLDOWN_REASON = ""
_YFINANCE_COOLDOWN_LOGGED = False
_YFINANCE_COOLDOWN_SECONDS = 120
_YFINANCE_RATE_LIMIT_SECONDS = 600
_YFINANCE_LOCK = threading.Lock()
# Empty history is usually symbol-specific (market closed / unsupported ticker),
# so it must not pause every other instrument. Keep this cache bounded.
_YFINANCE_SYMBOL_COOLDOWNS: dict[str, float] = {}
_YFINANCE_SYMBOL_COOLDOWN_SECONDS = 300
_YFINANCE_SYMBOL_COOLDOWN_MAX_ENTRIES = 256


def _set_yfinance_symbol_cooldown(ticker: str, now: float | None = None) -> None:
    """Store a symbol-specific failure cooldown in a bounded cache.

    Expired entries are pruned on writes; if the cache is still full, evict
    the entry that expires first before adding another ticker.
    Caller holds _YFINANCE_LOCK.
    """
    if now is None:
        now = time.monotonic()
    expired = [
        symbol for symbol, expires_at in _YFINANCE_SYMBOL_COOLDOWNS.items()
        if expires_at <= now
    ]
    for symbol in expired:
        _YFINANCE_SYMBOL_COOLDOWNS.pop(symbol, None)

    if ticker not in _YFINANCE_SYMBOL_COOLDOWNS and (
        len(_YFINANCE_SYMBOL_COOLDOWNS) >= _YFINANCE_SYMBOL_COOLDOWN_MAX_ENTRIES
    ):
        oldest = min(_YFINANCE_SYMBOL_COOLDOWNS, key=_YFINANCE_SYMBOL_COOLDOWNS.get)
        _YFINANCE_SYMBOL_COOLDOWNS.pop(oldest, None)

    _YFINANCE_SYMBOL_COOLDOWNS[ticker] = now + _YFINANCE_SYMBOL_COOLDOWN_SECONDS


def _fetch_yfinance_history(
    ticker: str,
    period: str | None = "1d",
    interval: str | None = None,
    *,
    start=None,
    end=None,
    auto_adjust: bool | None = None,
    require_identity: bool = False,
):
    """Fetch Yahoo history through one process-wide lock and shared cooldown.

    Use either a period or an explicit start/end range. All automated Yahoo
    history requests should use this helper so provider failures are shared.
    """
    global _YFINANCE_COOLDOWN_UNTIL, _YFINANCE_COOLDOWN_REASON
    global _YFINANCE_COOLDOWN_LOGGED

    import yfinance as yf

    # An empty short window can be normal for thinly traded instruments.
    # Keep it from locking out daily history or a wider intraday window.
    history_key = f"{ticker}:{interval}:{period}" if interval and start is None else ticker
    with _YFINANCE_LOCK:
        now = time.monotonic()
        symbol_cooldown = max(_YFINANCE_SYMBOL_COOLDOWNS.get(ticker, 0.0),
                              _YFINANCE_SYMBOL_COOLDOWNS.get(history_key, 0.0))
        if now < symbol_cooldown:
            return None
        if symbol_cooldown:
            _YFINANCE_SYMBOL_COOLDOWNS.pop(history_key, None)
        if now < _YFINANCE_COOLDOWN_UNTIL:
            if not _YFINANCE_COOLDOWN_LOGGED:
                logger.warning(
                    "Yahoo Finance requests paused for %.0fs after provider failure (%s)",
                    _YFINANCE_COOLDOWN_UNTIL - now,
                    _YFINANCE_COOLDOWN_REASON or "unavailable data",
                )
                _YFINANCE_COOLDOWN_LOGGED = True
            return None

        # yfinance may log a crumb 429 and still return partial data instead
        # of raising. Capture that warning so every caller shares the cooldown.
        class _CrumbRateLimitCapture(logging.Handler):
            rate_limited = False

            def emit(self, record):
                message = record.getMessage().lower()
                # yfinance can emit auth failures at ERROR level without the
                # word "rate limit" (for example "HTTP Error 401: Invalid Crumb").
                # Treat these as provider-wide failures too, or each caller retries.
                if any(
                    token in message
                    for token in (
                        "429", "401", "403", "rate-limit", "rate limit",
                        "rate limited", "too many requests", "unauthorized",
                        "invalid crumb", "unable to access this feature",
                    )
                ):
                    self.rate_limited = True

        yfinance_logger = logging.getLogger("yfinance")
        crumb_capture = _CrumbRateLimitCapture(level=logging.WARNING)
        yfinance_logger.addHandler(crumb_capture)
        try:
            history_kwargs = {}
            if start is not None:
                history_kwargs["start"] = start
                if end is not None:
                    history_kwargs["end"] = end
            elif period:
                history_kwargs["period"] = period
            if interval:
                history_kwargs["interval"] = interval
            if auto_adjust is not None:
                history_kwargs["auto_adjust"] = auto_adjust
            instrument = yf.Ticker(ticker)
            data = instrument.history(**history_kwargs)
            if require_identity and data is not None and not data.empty:
                meta = instrument.history_metadata or {}
                identity = [meta.get(k) for k in ("symbol", "exchangeName", "currency", "instrumentType")]
                if not all(isinstance(v, str) and v and "|" not in v for v in identity):
                    return None
                if identity[0].upper() != ticker or identity[3] == "FUTURE":
                    return None
                data.attrs["quote_identity"] = "/".join(identity)
        except Exception as exc:
            message = str(exc).lower()
            rate_limited = any(
                token in message
                for token in ("429", "401", "403", "crumb", "rate limit", "too many requests")
            )
            if rate_limited:
                ops_events.provider("Yahoo Finance", False)
                _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + _YFINANCE_RATE_LIMIT_SECONDS
                _YFINANCE_COOLDOWN_REASON = "rate/auth limit"
                _YFINANCE_COOLDOWN_LOGGED = False
                logger.warning(
                    "Yahoo Finance history rate/auth failure for %s; cooling down globally for %ss",
                    ticker, _YFINANCE_RATE_LIMIT_SECONDS,
                )
            else:
                _set_yfinance_symbol_cooldown(history_key)
                logger.warning(
                    "Yahoo Finance history failed for %s (%s); cooling down this symbol for %ss",
                    ticker, type(exc).__name__, _YFINANCE_SYMBOL_COOLDOWN_SECONDS,
                )
            return None
        finally:
            yfinance_logger.removeHandler(crumb_capture)

        if crumb_capture.rate_limited:
            ops_events.provider("Yahoo Finance", False)
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + _YFINANCE_RATE_LIMIT_SECONDS
            _YFINANCE_COOLDOWN_REASON = "crumb rate limit"
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance crumb rate limit detected for %s; cooling down for %ss",
                ticker, _YFINANCE_RATE_LIMIT_SECONDS,
            )
            return None

        if data is None or data.empty:
            _set_yfinance_symbol_cooldown(history_key)
            logger.warning(
                "Yahoo Finance returned empty history for %s; cooling down this symbol for %ss",
                ticker, _YFINANCE_SYMBOL_COOLDOWN_SECONDS,
            )
            return None

        ops_events.provider("Yahoo Finance", True)
        _YFINANCE_SYMBOL_COOLDOWNS.pop(history_key, None)
        _YFINANCE_COOLDOWN_UNTIL = 0.0
        _YFINANCE_COOLDOWN_REASON = ""
        _YFINANCE_COOLDOWN_LOGGED = False
        return data


def _fetch_yfinance_info(ticker: str) -> dict | None:
    """Fetch Yahoo metadata under the same process-wide lock and cooldown."""
    global _YFINANCE_COOLDOWN_UNTIL, _YFINANCE_COOLDOWN_REASON
    global _YFINANCE_COOLDOWN_LOGGED

    import yfinance as yf

    with _YFINANCE_LOCK:
        now = time.monotonic()
        if now < _YFINANCE_COOLDOWN_UNTIL:
            if not _YFINANCE_COOLDOWN_LOGGED:
                logger.warning(
                    "Yahoo Finance requests paused for %.0fs after provider failure (%s)",
                    _YFINANCE_COOLDOWN_UNTIL - now,
                    _YFINANCE_COOLDOWN_REASON or "unavailable data",
                )
                _YFINANCE_COOLDOWN_LOGGED = True
            return None

        class _AuthFailureCapture(logging.Handler):
            failed = False

            def emit(self, record):
                message = record.getMessage().lower()
                if any(token in message for token in (
                    "429", "401", "403", "rate-limit", "rate limit",
                    "rate limited", "too many requests", "unauthorized",
                    "invalid crumb", "unable to access this feature",
                )):
                    self.failed = True

        yfinance_logger = logging.getLogger("yfinance")
        capture = _AuthFailureCapture(level=logging.WARNING)
        yfinance_logger.addHandler(capture)
        try:
            info = yf.Ticker(ticker).info
        except Exception as exc:
            message = str(exc).lower()
            rate_limited = any(token in message for token in (
                "429", "401", "403", "crumb", "rate limit", "too many requests"
            ))
            cooldown = _YFINANCE_RATE_LIMIT_SECONDS if rate_limited else _YFINANCE_COOLDOWN_SECONDS
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + cooldown
            _YFINANCE_COOLDOWN_REASON = "rate/auth limit" if rate_limited else type(exc).__name__
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance metadata failed for %s (%s); cooling down for %ss",
                ticker, _YFINANCE_COOLDOWN_REASON, cooldown,
            )
            return None
        finally:
            yfinance_logger.removeHandler(capture)

        if capture.failed:
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + _YFINANCE_RATE_LIMIT_SECONDS
            _YFINANCE_COOLDOWN_REASON = "metadata auth/rate limit"
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance metadata rate/auth failure for %s; cooling down for %ss",
                ticker, _YFINANCE_RATE_LIMIT_SECONDS,
            )
            return None

        if not isinstance(info, dict) or not info:
            return None
        _YFINANCE_COOLDOWN_UNTIL = 0.0
        _YFINANCE_COOLDOWN_REASON = ""
        _YFINANCE_COOLDOWN_LOGGED = False
        return info


def _fetch_yfinance_earnings_dates(ticker: str, limit: int = 8):
    """Fetch earnings dates under the same Yahoo lock and provider cooldown."""
    global _YFINANCE_COOLDOWN_UNTIL, _YFINANCE_COOLDOWN_REASON
    global _YFINANCE_COOLDOWN_LOGGED

    import yfinance as yf

    with _YFINANCE_LOCK:
        now = time.monotonic()
        if now < _YFINANCE_COOLDOWN_UNTIL:
            if not _YFINANCE_COOLDOWN_LOGGED:
                logger.warning(
                    "Yahoo Finance requests paused for %.0fs after provider failure (%s)",
                    _YFINANCE_COOLDOWN_UNTIL - now,
                    _YFINANCE_COOLDOWN_REASON or "unavailable data",
                )
                _YFINANCE_COOLDOWN_LOGGED = True
            return None

        class _AuthFailureCapture(logging.Handler):
            failed = False

            def emit(self, record):
                message = record.getMessage().lower()
                if any(token in message for token in (
                    "429", "401", "403", "rate-limit", "rate limit",
                    "rate limited", "too many requests", "unauthorized",
                    "invalid crumb", "unable to access this feature",
                )):
                    self.failed = True

        yfinance_logger = logging.getLogger("yfinance")
        capture = _AuthFailureCapture(level=logging.WARNING)
        yfinance_logger.addHandler(capture)
        try:
            data = yf.Ticker(ticker).get_earnings_dates(limit=limit)
        except Exception as exc:
            message = str(exc).lower()
            rate_limited = any(token in message for token in (
                "429", "401", "403", "crumb", "rate limit", "too many requests"
            ))
            cooldown = _YFINANCE_RATE_LIMIT_SECONDS if rate_limited else _YFINANCE_COOLDOWN_SECONDS
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + cooldown
            _YFINANCE_COOLDOWN_REASON = "rate/auth limit" if rate_limited else type(exc).__name__
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance earnings dates failed for %s (%s); cooling down for %ss",
                ticker, _YFINANCE_COOLDOWN_REASON, cooldown,
            )
            return None
        finally:
            yfinance_logger.removeHandler(capture)

        if capture.failed:
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + _YFINANCE_RATE_LIMIT_SECONDS
            _YFINANCE_COOLDOWN_REASON = "earnings metadata auth/rate limit"
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance earnings auth/rate failure for %s; cooling down for %ss",
                ticker, _YFINANCE_RATE_LIMIT_SECONDS,
            )
            return None

        _YFINANCE_COOLDOWN_UNTIL = 0.0
        _YFINANCE_COOLDOWN_REASON = ""
        _YFINANCE_COOLDOWN_LOGGED = False
        return data


def _fetch_yfinance_news(ticker: str):
    """Fetch ticker news under the shared Yahoo lock and cooldown."""
    global _YFINANCE_COOLDOWN_UNTIL, _YFINANCE_COOLDOWN_REASON
    global _YFINANCE_COOLDOWN_LOGGED

    import yfinance as yf

    with _YFINANCE_LOCK:
        now = time.monotonic()
        if now < _YFINANCE_COOLDOWN_UNTIL:
            if not _YFINANCE_COOLDOWN_LOGGED:
                logger.warning(
                    "Yahoo Finance requests paused for %.0fs after provider failure (%s)",
                    _YFINANCE_COOLDOWN_UNTIL - now,
                    _YFINANCE_COOLDOWN_REASON or "unavailable data",
                )
                _YFINANCE_COOLDOWN_LOGGED = True
            return None

        class _AuthFailureCapture(logging.Handler):
            failed = False

            def emit(self, record):
                message = record.getMessage().lower()
                if any(token in message for token in (
                    "429", "401", "403", "rate-limit", "rate limit",
                    "rate limited", "too many requests", "unauthorized",
                    "invalid crumb", "unable to access this feature",
                )):
                    self.failed = True

        yfinance_logger = logging.getLogger("yfinance")
        capture = _AuthFailureCapture(level=logging.WARNING)
        yfinance_logger.addHandler(capture)
        try:
            news = yf.Ticker(ticker).news
        except Exception as exc:
            message = str(exc).lower()
            rate_limited = any(token in message for token in (
                "429", "401", "403", "crumb", "rate limit", "too many requests"
            ))
            cooldown = _YFINANCE_RATE_LIMIT_SECONDS if rate_limited else _YFINANCE_COOLDOWN_SECONDS
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + cooldown
            _YFINANCE_COOLDOWN_REASON = "rate/auth limit" if rate_limited else type(exc).__name__
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance news failed for %s (%s); cooling down for %ss",
                ticker, _YFINANCE_COOLDOWN_REASON, cooldown,
            )
            return None
        finally:
            yfinance_logger.removeHandler(capture)

        if capture.failed:
            _YFINANCE_COOLDOWN_UNTIL = time.monotonic() + _YFINANCE_RATE_LIMIT_SECONDS
            _YFINANCE_COOLDOWN_REASON = "news auth/rate limit"
            _YFINANCE_COOLDOWN_LOGGED = False
            logger.warning(
                "Yahoo Finance news auth/rate failure for %s; cooling down for %ss",
                ticker, _YFINANCE_RATE_LIMIT_SECONDS,
            )
            return None

        _YFINANCE_COOLDOWN_UNTIL = 0.0
        _YFINANCE_COOLDOWN_REASON = ""
        _YFINANCE_COOLDOWN_LOGGED = False
        return news

_FINNHUB_SYMBOL_MAP = {
    "EURUSD=X": "OANDA:EUR_USD",
    "GBPUSD=X": "OANDA:GBP_USD",
    "JPY=X": "OANDA:USD_JPY",
    "BTC-USD": "BINANCE:BTCUSDT",
    "ETH-USD": "BINANCE:ETHUSDT",
}
_TWELVE_DATA_SYMBOL_MAP = {
    "EURUSD=X": "EUR/USD",
    "GBPUSD=X": "GBP/USD",
    "JPY=X": "USD/JPY",
    "GC=F": "XAU/USD",
    "SI=F": "XAG/USD",
    # WTI may resolve to an equity. Never substitute it for NYMEX CL.
    "BZ=F": "BRENT",
    "BTC-USD": "BTC/USD",
    "ETH-USD": "ETH/USD",
}


def _valid_quote_price(value) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if math.isfinite(price) and price > 0 else None


def _quote_timestamp(raw):
    from datetime import datetime, timezone

    try:
        stamp = datetime.fromtimestamp(float(raw), timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return stamp.isoformat() if 2000 <= stamp.year and stamp <= datetime.now(timezone.utc) else None


def _fetch_finnhub_quote(ticker: str):
    if not FINNHUB_API_KEY:
        return None
    try:
        response = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": _FINNHUB_SYMBOL_MAP.get(ticker, ticker), "token": FINNHUB_API_KEY},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        # Finnhub's c is the latest price; pc is the previous close and is
        # intentionally not used as an entry price when the live quote is absent.
        price = _valid_quote_price(payload.get("c"))
        previous = _valid_quote_price(payload.get("pc"))
        if price is None:
            return None
        return price, ((price / previous - 1) * 100 if previous is not None else None), _quote_timestamp(payload.get("t"))
    except Exception as exc:
        logger.warning("Finnhub quote fallback failed for %s: %s", ticker, type(exc).__name__)
        return None


def _fetch_finnhub_price(ticker: str) -> float | None:
    quote = _fetch_finnhub_quote(ticker)
    return quote[0] if quote else None


def _fetch_twelve_data_quote(ticker: str):
    if not TWELVE_DATA_API_KEY or ticker == "CL=F":
        return None
    try:
        response = requests.get(
            "https://api.twelvedata.com/quote",
            params={
                "symbol": _TWELVE_DATA_SYMBOL_MAP.get(ticker, ticker),
                "apikey": TWELVE_DATA_API_KEY,
            },
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("status") == "error":
            ops_events.provider("Twelve Data", False)
            return None
        ops_events.provider("Twelve Data", True)
        # Do not substitute previous_close: Track Record needs an actual
        # latest/last price, not a stale value from a prior session.
        price = _valid_quote_price(payload.get("close") or payload.get("price"))
        previous = _valid_quote_price(payload.get("previous_close"))
        if price is None:
            return None
        return price, ((price / previous - 1) * 100 if previous is not None else None), _quote_timestamp(payload.get("timestamp"))
    except Exception as exc:
        ops_events.provider("Twelve Data", False)
        logger.warning("Twelve Data quote fallback failed for %s: %s", ticker, type(exc).__name__)
        return None


def _fetch_twelve_data_price(ticker: str) -> float | None:
    quote = _fetch_twelve_data_quote(ticker)
    return quote[0] if quote else None


def _fetch_fallback_price(ticker: str) -> float | None:
    """Try independent quote APIs after Yahoo fails; never synthesize a price."""
    return _fetch_finnhub_price(ticker) or _fetch_twelve_data_price(ticker)


def signal_entry(symbol, *, now=None):
    """Last completed raw minute on the same feed used by get_price_metrics."""
    from datetime import datetime, timedelta, timezone

    now = now or datetime.now(timezone.utc)
    if not symbol or symbol.endswith("=F"):
        # Continuous futures can change contracts between entry and exit.
        logger.info("SIGNAL_ENTRY symbol=%s reason=unsupported", symbol)
        return None
    try:
        bars = _fetch_yfinance_history(symbol, period="1d", interval="1m", auto_adjust=False, require_identity=True)
        if bars is None or bars.empty or bars.index.tz is None:
            logger.info("SIGNAL_ENTRY symbol=%s reason=missing_bars", symbol)
            return None
        closes = bars["Close"].dropna().sort_index()
        closes = closes[closes.index <= now - timedelta(minutes=1)]
        if closes.empty:
            logger.info("SIGNAL_ENTRY symbol=%s reason=no_closed_bar", symbol)
            return None
        end = closes.index[-1].to_pydatetime().astimezone(timezone.utc) + timedelta(minutes=1)
        price = _valid_quote_price(closes.iloc[-1])
        if price is None or now - end > timedelta(minutes=5):
            logger.info("SIGNAL_ENTRY symbol=%s reason=invalid_or_stale", symbol)
            return None
        identity = bars.attrs.get("quote_identity")
        if not identity or identity.split("/")[0].upper() != symbol:
            logger.info("SIGNAL_ENTRY symbol=%s reason=identity_mismatch", symbol)
            return None
        return price, end.isoformat(), identity
    except Exception as exc:
        logger.warning("Signal entry unavailable for %s (%s)", symbol, type(exc).__name__)
        return None


def get_current_price(ticker_raw: str) -> float | None:
    """Текущая цена актива — для трек-рекорда рекомендаций."""
    ticker = resolve_ticker(ticker_raw)
    if not ticker:
        return None
    try:
        data = _fetch_yfinance_history(ticker, period="1d")
        if data is not None and "Close" in data.columns and not data["Close"].dropna().empty:
            price = _valid_quote_price(data["Close"].dropna().iloc[-1])
            if price is not None:
                return price
    except Exception as e:
        logger.warning("get_current_price Yahoo failed (%s): %s", ticker, type(e).__name__)

    # Independent providers keep Track Record operational during Yahoo crumb
    # outages. If none supplies a valid live/last quote, skip the signal.
    return _fetch_fallback_price(ticker)


def get_price_metrics(
    ticker_raw: str,
    entry_price: float,
    entry_time: str | None = None,
    recommendation: str = "long",
    horizon_hours: int = 24,
    *,
    benchmark: str | None = None,
    benchmark_cache: dict | None = None,
    identity: str | None = None,
) -> dict | None:
    """Return PnL and adverse price movement only since a signal was posted."""
    from datetime import datetime, timedelta, timezone

    ticker = resolve_ticker(ticker_raw)
    if not ticker or not entry_price or not entry_time or horizon_hours <= 0:
        return None
    try:
        # Signals are checked after horizons of at most several days. One month
        # of hourly candles covers the period while avoiding a year of unrelated
        # price history in the drawdown calculation.
        data = _fetch_yfinance_history(ticker, period="1mo", interval="1h", auto_adjust=False,
                                       require_identity=bool(identity))
        if identity and (data is None or data.attrs.get("quote_identity") != identity):
            return None
        if data is None or data.empty or "Close" not in data.columns:
            return None

        start = datetime.fromisoformat(str(entry_time).replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        deadline = start + timedelta(hours=horizon_hours)
        if deadline > datetime.now(timezone.utc):
            return None
        if data.index.tz is None:
            if identity:
                return None
            data.index = data.index.tz_localize("UTC")
        else:
            data.index = data.index.tz_convert("UTC")
        # Yahoo intraday indexes label bar starts. A full hourly bar must end
        # on or before the deadline. Exclude bars that started before entry.
        bar_length = timedelta(hours=1)
        data = data.sort_index()
        # A later split can restate all historical Yahoo bars, including the
        # exit, while the entry already recorded in storage stays unadjusted.
        if identity and "Stock Splits" in data:
            if data.loc[data.index >= start - bar_length, "Stock Splits"].fillna(0).ne(0).any():
                return None
        data = data[(data.index >= start) & (data.index + bar_length <= deadline)]
        if identity:
            from modules.track_record import expected_hours
            expected = expected_hours(identity, start, deadline)
            if data.index.has_duplicates:
                return None
            if expected is not None:
                if not expected or not all(stamp in data.index for stamp in expected):
                    return None
                data = data.loc[expected]
            elif data.empty or deadline - (data.index[-1] + bar_length) >= bar_length:
                # Unknown calendar: never silently carry a stale close forward.
                return None
            if any(_valid_quote_price(price) is None for price in data["Close"]):
                return None
        if data.empty:
            logger.warning("get_price_metrics: no candles since signal entry for %s", ticker)
            return None

        closes = data["Close"].dropna()
        if closes.empty:
            return None
        current = _valid_quote_price(closes.iloc[-1])
        if current is None:
            return None
        lows = data["Low"] if "Low" in data.columns else data["Close"]
        highs = data["High"] if "High" in data.columns else data["Close"]
        if str(recommendation).lower() == "short":
            # Negative values represent adverse movement for either direction.
            adverse_moves = [(entry_price - float(value)) / entry_price * 100
                             for value in highs.dropna().tolist()]
        else:
            adverse_moves = [(float(value) - entry_price) / entry_price * 100
                             for value in lows.dropna().tolist()]
        max_adverse = min([0.0, *adverse_moves])
        result = {
            "price_after": current,
            "evaluated_at": (closes.index[-1] + bar_length).isoformat(),
            "pnl_percent": (current - entry_price) / entry_price * 100,
            "max_drawdown_percent": max_adverse,
        }
        if benchmark:
            try:
                result.update(_benchmark_comparison(
                    benchmark, data, closes, current, str(recommendation).lower() == "short", benchmark_cache,
                ))
            except Exception as exc:
                logger.warning("Track Record benchmark unavailable (%s): %s", benchmark, type(exc).__name__)
        return result
    except Exception as exc:
        logger.error("get_price_metrics error (%s): %s", ticker, exc)
        return None


def _benchmark_comparison(symbol, asset_bars, asset_closes, asset_exit, short, cache=None):
    # Compare identical clock times. A previous close, adjacent session or
    # nearest available bar would silently change the comparison horizon.
    start, end = asset_closes.index[0], asset_closes.index[-1]
    if cache is not None and symbol in cache:
        reference = cache[symbol]
    else:
        reference = _fetch_yfinance_history(symbol, period="1mo", interval="1h", auto_adjust=False)
        if cache is not None:
            cache[symbol] = reference
    if reference is None or reference.empty or "Open" not in reference or "Close" not in reference:
        return {}
    reference = reference.copy(deep=False)
    reference.index = reference.index.tz_localize("UTC") if reference.index.tz is None else reference.index.tz_convert("UTC")
    if start not in reference.index or end not in reference.index or "Open" not in asset_bars:
        return {}
    asset_open = _valid_quote_price(asset_bars.at[start, "Open"])
    ref_open = _valid_quote_price(reference.at[start, "Open"])
    ref_close = _valid_quote_price(reference.at[end, "Close"])
    if asset_open is None or ref_open is None or ref_close is None:
        return {}
    direction = -1 if short else 1
    asset_pct = direction * (asset_exit / asset_open - 1) * 100
    benchmark_pct = direction * (ref_close / ref_open - 1) * 100
    return {
        "benchmark_symbol": symbol, "benchmark_pnl_percent": benchmark_pct,
        "matched_excess_percent": asset_pct - benchmark_pct,
        "benchmark_start": start.isoformat(),
    }


def get_sparkline_data(ticker_raw: str, period: str = "5d", *, interval: str = "1h") -> dict | None:
    """Данные для мини-графика (sparkline) через общий Yahoo cooldown."""
    ticker = resolve_ticker(ticker_raw)
    if not ticker:
        return None
    try:
        # Route this request through the same cooldown used by price tracking.
        # yf.download() bypasses the shared guard and can keep hitting Yahoo
        # while its crumb endpoint is rate-limited.
        data = _fetch_yfinance_history(ticker, period=period, interval=interval)
        if data is None or data.empty:
            return None
        if interval == "1d":
            if "Close" not in data:
                return None
            data = data.sort_index()
        close = data["Close"] if "Close" in data.columns else data.iloc[:, 0]
        if hasattr(close, "columns"):
            close = close.iloc[:, 0]
        close = close.dropna()
        if len(close) < 2:
            return None
        values = [float(v) for v in close.values]
        pct = (values[-1] - values[0]) / values[0] * 100
        last_bar = close.index[-1]
        observed_at = last_bar.date().isoformat() if interval in {"1d", "1wk"} else last_bar.isoformat()
        return {
            "ticker": ticker, "values": values, "last": values[-1], "change_pct": pct,
            **({"started_at": close.index[0].date().isoformat()} if interval == "1d" else {}),
            "observed_at": observed_at,
        }
    except Exception as e:
        logger.error(f"get_sparkline_data error ({ticker}): {e}")
        return None

def build_chart(ticker_raw: str) -> bytes | None:
    ticker = resolve_ticker(ticker_raw)
    if not ticker:
        return None

    # 1. Chart-IMG API, if its optional key is already configured.
    result = _chart_img(ticker)
    if result:
        return result

    # 2. Finviz — validates image size and rejects placeholder charts.
    result = _finviz_chart(ticker)
    if result:
        return result

    # 3. yfinance + matplotlib can push Render's 512 MiB free instance over
    # its memory limit. In production, let the caller use its photo fallback
    # instead of risking an OOM restart; retain chart generation for local use.
    if os.getenv("RENDER_SERVICE_ID"):
        logger.warning(
            "Skipping matplotlib chart fallback for %s on Render to protect memory",
            ticker,
        )
        return None

    logger.info("Finviz failed or returned placeholder for %s; using yfinance fallback", ticker)
    return _yfinance_chart(ticker)
