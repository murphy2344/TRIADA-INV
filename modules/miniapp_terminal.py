"""Asset discovery and read-only research using the bot's market adapters."""

import asyncio
import logging
import re
import threading
from datetime import date, datetime, timezone

import requests

from modules import miniapp_market

logger = logging.getLogger(__name__)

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


def search_symbols(query, category):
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


async def _research(ticker, section):
    if section == "technical":
        from modules import market_screener

        metrics = await market_screener._fetch_ticker_technical(ticker, "2y")
        fields = ["rsi", "sma_20", "sma_50", "sma_200", "distance_from_high"]
        if not ticker.startswith("^"):
            fields.append("volume_ratio")
        return {"metrics": {key: miniapp_market._finite(metrics.get(key)) for key in fields} if metrics else {}}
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

        events = await asyncio.to_thread(econ_calendar.fetch_upcoming, 14)
        return {"events": [{"name": event["name"], "date": event["date"].isoformat()} for event in events[:20]]}
    from modules import fundamentals

    if section == "peers":
        peers = await fundamentals.fetch_peers(ticker)
        return {"peers": [{
            "symbol": item["symbol"], "name": item["name"],
            "pe_ratio": miniapp_market._finite(item.get("pe_ratio")),
        } for item in (peers or {}).get("peers", [])]}
    if section == "analysts":
        data = await fundamentals.fetch_analysts(ticker) or {}
        return {"metrics": {key: miniapp_market._finite(data.get(key))
                            for key in ("target_mean", "target_low", "target_high", "number_of_analysts")}}

    reports, earnings = await asyncio.gather(
        asyncio.to_thread(_sec_reports, ticker),
        asyncio.to_thread(_earnings, ticker),
    )
    return {**reports, "earnings": earnings}


def research(ticker, section):
    return miniapp_market._cached(
        f"terminal:{ticker}:{section}", 900, lambda: asyncio.run(_research(ticker, section)),
    )
