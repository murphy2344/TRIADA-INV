"""Asset discovery and read-only research using the bot's market adapters."""

import asyncio
import logging
import re
import threading
import time
from datetime import date, datetime, timezone

import requests

from config.config import FINNHUB_API_KEY
from modules import miniapp_chart, miniapp_history, miniapp_market

logger = logging.getLogger(__name__)

_DIRECTORY_LOCK = threading.Lock()
_directory = []
_refresh_after = 0.0
_SEARCH_LOCK = threading.Lock()
_SEC_LOCK = threading.Lock()
_KINDS = {
    "EQUITY": "stocks", "ETF": "funds", "MUTUALFUND": "funds",
    "CRYPTOCURRENCY": "crypto", "INDEX": "indices", "CURRENCY": "forex",
    "FUTURE": "futures",
}
_INDEX_CONTEXT = {
    "^GSPC": ("S&P 500", ["SPY", "IVV", "VOO"], ["^VIX", "^TNX", "^IXIC"]),
    "^IXIC": ("Nasdaq Composite", [], ["^GSPC", "^VIX", "^TNX"]),
    "^NDX": ("Nasdaq-100", ["QQQ"], ["^GSPC", "^VIX", "^TNX"]),
}


# Phonetic match is for discovery only. Always return the issuer's actual symbol.
def _sound(text):
    letters = dict(zip("абвгдежзийклмнопрстуфхцчшщыэюяё", (
        "a","b","v","g","d","e","zh","z","i","i","k","l","m","n","o","p","r","s","t","u",
        "f","h","ts","ch","sh","sh","i","e","yu","ya","e")))
    value = "".join(letters.get(c, c) for c in text.lower()).replace("ph", "f").replace("th", "t")
    value = re.sub("c(?=[eiy])", "s", value).replace("c", "k").replace("x", "ks").replace("w", "v")
    value = re.sub("[^a-z0-9]", "", value)
    return re.sub(r"(.)\1+", r"\1", value)


def _issuers():
    from modules.filings_13f import SEC_HEADERS

    response = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS, timeout=5)
    response.raise_for_status()
    rows = []
    for item in response.json().values():
        symbol = item["ticker"]
        name = item["title"]
        if re.fullmatch("[A-Z][A-Z0-9-]{0,14}", symbol):
            rows.append((symbol, name, _sound(name)))
    return rows


def _issuer_matches(query):
    key = _sound(query)
    if len(key) < 2:
        return []
    global _directory, _refresh_after
    if time.monotonic() >= _refresh_after and _DIRECTORY_LOCK.acquire(blocking=False):
        try:
            _refresh_after = time.monotonic() + 180
            fresh = _issuers()
            if fresh:
                _directory = fresh
                _refresh_after = time.monotonic() + 21600
        except Exception as exc:
            logger.info("Issuer directory unavailable: %s", type(exc).__name__)
        finally:
            _DIRECTORY_LOCK.release()
    rows = _directory
    matches = [(symbol, name) for symbol, name, sound in rows
               if symbol == query.upper() or sound.startswith(key) or (len(key) >= 5 and key in sound)]
    matches.sort(key=lambda row: row[0] != query.upper())
    return [dict(symbol=symbol, name=name[:140], category="stocks", exchange="")
            for symbol, name in matches[:24]]


def search_symbols(query, category):
    local = _issuer_matches(query) if category in ("", "stocks") else []
    if local and re.search("[а-яё]", query, re.I):
        return local
    try:
        remote = _provider_search(query, category)
    except Exception:
        if local:
            return local
        raise
    results = {row["symbol"]: row for row in remote}
    for row in local:
        results.setdefault(row["symbol"], row)
    return sorted(results.values(), key=lambda row: row["symbol"] != query.upper())[:24]


def _provider_search(query, category):
    def load():
        if not _SEARCH_LOCK.acquire(blocking=False):
            raise RuntimeError("symbol_search_busy")
        try:
            import yfinance as yf

            quotes = yf.Search(
                query, max_results=30, news_count=0, lists_count=0,
                recommended=0, include_cb=False, timeout=5,
            ).quotes
        finally:
            _SEARCH_LOCK.release()
        results = []
        seen = set()
        for item in quotes:
            kind = _KINDS.get(item.get("quoteType"))
            if not kind or (category and category != kind):
                continue
            try:
                ticker = miniapp_market.normalize_ticker(item.get("symbol", ""))
            except ValueError:
                continue
            if ticker in seen:
                continue
            seen.add(ticker)
            results.append({
                "symbol": ticker, "category": kind,
                "name": str(item.get("longname") or item.get("shortname") or ticker)[:140],
                "exchange": str(item.get("exchDisp") or item.get("exchange") or "")[:45],
            })
        return results[:24]

    return miniapp_market._cached(f"search:{category}:{query.casefold()}", 900, load)


def _earnings(ticker):
    return miniapp_market._cached(f"earnings-dates:{ticker}", 900, lambda: _load_earnings(ticker))


def upcoming_earnings(ticker):
    today = datetime.now(timezone.utc).date()
    dates = [date.fromisoformat(item["date"][:10]) for item in _earnings(ticker) if item["actual"] is None]
    return min((day for day in dates if day >= today), default=None)


def _load_earnings(ticker):
    from modules import earnings

    frame = earnings._get_earnings_df(ticker)
    if frame is None:
        return []
    return [{
        "date": date.isoformat(),
        "estimate": miniapp_market._finite(row.get("EPS Estimate")),
        "actual": miniapp_market._finite(row.get("Reported EPS")),
        "surprise_pct": miniapp_market._finite(row.get("Surprise(%)")),
    } for date, row in frame.iterrows()][:8]


_REPORT_TAGS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet", "Revenue"),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss", "ProfitLossFromOperatingActivities"),
    "eps": ("EarningsPerShareDiluted", "DilutedEarningsLossPerShare"),
}


def _statement_values(facts, accession, period, annual=False):
    """Select entity-wide facts filed for this exact period and accession."""
    end = date.fromisoformat(period)
    values = {}
    currency = None
    for metric, tags in _REPORT_TAGS.items():
        candidates = []
        for taxonomy in ("us-gaap", "ifrs-full"):
            for tag in tags:
                units = facts.get(taxonomy, {}).get(tag, {}).get("units", {})
                for unit, entries in units.items():
                    code, sep, denominator = unit.replace("-per-", "/").partition("/")
                    if not re.fullmatch(r"[A-Z]{3}", code):
                        continue
                    if (metric == "eps" and denominator != "shares") or (metric != "eps" and sep):
                        continue
                    for entry in entries:
                        if entry.get("accn") != accession or entry.get("end") != period or not entry.get("start"):
                            continue
                        value = miniapp_market._finite(entry.get("val"))
                        duration = (end - date.fromisoformat(entry["start"])).days
                        if value is not None and (330 <= duration <= 400 if annual else 70 <= duration <= 110):
                            candidates.append((code, value))
        codes = {code for code, _ in candidates}
        if currency is None and len(codes) == 1:
            currency = codes.pop()
        values[metric] = next((value for code, value in candidates if code == currency), None)
    if currency is None:
        return None
    return {"currency": currency, **values}


def _sec_reports(ticker):
    from modules.filings_13f import SEC_HEADERS

    def fetch_tickers():
        response = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS, timeout=5)
        response.raise_for_status()
        return {value["ticker"]: int(value["cik_str"]) for value in response.json().values()}

    if not _SEC_LOCK.acquire(blocking=False):
        raise RuntimeError("sec_reports_busy")
    try:
        tickers = miniapp_market._cached("sec:company-tickers", 86400, fetch_tickers)
        cik = tickers.get(ticker.replace(".", "-"))
        if not cik:
            return {"filings": [], "statements": []}
        response = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=SEC_HEADERS, timeout=5)
        response.raise_for_status()
        recent = response.json().get("filings", {}).get("recent", {})
        filings = []
        statements = []
        facts = {}
        try:
            response = requests.get(
                f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",
                headers=SEC_HEADERS, timeout=(3, 12),
            )
            response.raise_for_status()
            facts = response.json().get("facts", {})
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Mini App SEC statements unavailable for %s: %s", ticker, type(exc).__name__)
        for form, filed, period, accession in zip(
            recent.get("form", []), recent.get("filingDate", []),
            recent.get("reportDate", []), recent.get("accessionNumber", []),
        ):
            if form not in {"10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F"}:
                continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                continue
            directory = accession.replace("-", "")
            filings.append({
                "form": form, "filed": filed, "period": period,
                "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{directory}/{accession}-index.htm",
            })
            if facts and re.fullmatch(r"\d{4}-\d{2}-\d{2}", period or ""):
                if form in {"10-K", "10-K/A", "20-F", "40-F"}:
                    values = _statement_values(facts, accession, period, annual=True)
                    if values:
                        statements.append({**filings[-1], **values, "annual": True})
                values = _statement_values(facts, accession, period)
                if values:
                    statements.append({**filings[-1], **values, "annual": False})
            if len(filings) == 8:
                break
        # The SEC list is newest first, so a newer amended statement takes precedence.
        unique = {}
        for statement in statements:
            unique.setdefault((statement["annual"], statement["period"]), statement)
        return {"filings": filings, "statements": list(unique.values())}
    except (requests.RequestException, ValueError, TypeError, KeyError):
        logger.warning("Mini App SEC filings unavailable for %s", ticker)
        return {"filings": [], "statements": []}
    finally:
        _SEC_LOCK.release()


def _daily_research(ticker):
    bars = miniapp_chart.history(ticker, "2y", "1d")
    source = "Yahoo Finance"
    if len(bars) < 20:
        _, fallback, fallback_source, _ = miniapp_history.fallback(
            ticker, "2y", "1d", miniapp_market._cached,
        )
        if len(fallback) > len(bars):
            bars, source = fallback, fallback_source
    closes = [bar["close"] for bar in bars]
    if not closes:
        return {"metrics": {}}

    metrics = {f"sma_{window}": sum(closes[-window:]) / window
               for window in (20, 50, 200) if len(closes) >= window}
    if len(closes) >= 15:
        changes = [right - left for left, right in zip(closes[-15:-1], closes[-14:])]
        gains = sum(max(change, 0) for change in changes)
        losses = sum(max(-change, 0) for change in changes)
        if gains + losses:
            metrics["rsi"] = 100 * gains / (gains + losses)
    if len(closes) >= 252 and (high := max(closes[-252:])) > 0:
        metrics["distance_from_high"] = (closes[-1] / high - 1) * 100
    volumes = [bar.get("volume") for bar in bars[-20:]]
    if not ticker.startswith("^") and len(volumes) == 20 and all(value is not None for value in volumes):
        average = sum(volumes) / 20
        if average > 0:
            metrics["volume_ratio"] = volumes[-1] / average
    return {"metrics": metrics, "source": source, "observed_at": bars[-1]["session_date"]}


def _finnhub_research(ticker, endpoint):
    if not FINNHUB_API_KEY or not re.fullmatch(r"[A-Z]{1,6}", ticker):
        return []
    try:
        response = requests.get(
            f"https://finnhub.io/api/v1/stock/{endpoint}",
            params={"symbol": ticker}, headers={"X-Finnhub-Token": FINNHUB_API_KEY}, timeout=5,
        )
        response.raise_for_status()
        payload = response.json()
        return payload if isinstance(payload, list) else []
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Finnhub %s unavailable for %s: %s", endpoint, ticker, type(exc).__name__)
        return []


def _analyst_research(ticker):
    info = miniapp_market._cached(
        f"asset-info:{ticker}", 900, lambda: miniapp_market.charting._fetch_yfinance_info(ticker),
    ) or {}
    fields = {
        "target_mean": "targetMeanPrice", "target_low": "targetLowPrice", "target_high": "targetHighPrice",
        "number_of_analysts": "numberOfAnalystOpinions",
    }
    metrics = {key: value for key, field in fields.items()
               if (value := miniapp_market._finite(info.get(field))) is not None and value > 0}
    if any(key.startswith("target_") for key in metrics):
        return {"metrics": metrics, "source": "Yahoo Finance", "currency": info.get("currency")}

    ratings = []
    fields = {
        "strong_buy": "strongBuy", "buy": "buy", "hold": "hold", "sell": "sell",
        "strong_sell": "strongSell",
    }
    for row in _finnhub_research(ticker, "recommendation"):
        if not isinstance(row, dict) or row.get("symbol") != ticker:
            continue
        period = str(row.get("period", ""))
        try:
            date.fromisoformat(period)
        except ValueError:
            continue
        counts = {key: miniapp_market._finite(row.get(field)) for key, field in fields.items()}
        if any(value is None or value < 0 or not value.is_integer() for value in counts.values()):
            continue
        if sum(counts.values()) > 0:
            ratings.append((period, counts))
    if ratings:
        period, counts = max(ratings, key=lambda rating: rating[0])
        return {"metrics": counts, "source": "Finnhub", "observed_at": period, "ratings": True}
    return {"metrics": metrics, "source": "Yahoo Finance" if metrics else None}


async def _research(ticker, section):
    if section == "technical":
        return await asyncio.to_thread(_daily_research, ticker)
    if section == "context":
        if ticker == "SPY":
            return {"benchmark": "^GSPC"}
        if ticker not in _INDEX_CONTEXT:
            return {}
        name, funds, gauges = _INDEX_CONTEXT[ticker]
        quotes = await miniapp_market.quotes(gauges + funds, "1d")
        return {"name": name, "funds": funds, "gauges": gauges, "quotes": quotes}
    if section == "calendar":
        from modules import econ_calendar

        events = await asyncio.to_thread(econ_calendar.upcoming_macro_events, 14)
        return {"events": [{**event, "date": event["date"].isoformat()} for event in events[:20]]}
    if section == "analysts":
        return await asyncio.to_thread(_analyst_research, ticker)
    if section == "peers":
        peers = await asyncio.to_thread(_finnhub_research, ticker, "peers")
        symbols = list(dict.fromkeys(symbol for symbol in peers
                                    if isinstance(symbol, str) and symbol != ticker
                                    and re.fullmatch(r"[A-Z0-9.-]{1,15}", symbol)))[:6]
        if symbols:
            return {"peers": [{"symbol": symbol, "name": symbol, "pe_ratio": None} for symbol in symbols],
                    "source": "Finnhub"}
        from modules import fundamentals

        comparison = await fundamentals.fetch_peers(ticker)
        return {"peers": [{
            "symbol": item["symbol"], "name": item["name"],
            "pe_ratio": miniapp_market._finite(item.get("pe_ratio")),
        } for item in (comparison or {}).get("peers", [])], "source": "Yahoo Finance" if comparison else None}

    reports, earnings = await asyncio.gather(
        asyncio.to_thread(_sec_reports, ticker),
        asyncio.to_thread(_earnings, ticker),
    )
    return {**reports, "earnings": earnings}


def research(ticker, section):
    return miniapp_market._cached(
        f"terminal:{ticker}:{section}", 900, lambda: asyncio.run(_research(ticker, section)),
    )
