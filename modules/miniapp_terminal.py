"""Asset discovery and read-only research using the bot's market adapters."""

import asyncio
import re
import threading

import requests

from modules import miniapp_market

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


def _sec_filings(ticker):
    from modules.filings_13f import SEC_HEADERS

    def fetch_tickers():
        response = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS, timeout=5)
        response.raise_for_status()
        return {value["ticker"]: int(value["cik_str"]) for value in response.json().values()}

    if not _SEC_LOCK.acquire(blocking=False):
        return []
    try:
        tickers = miniapp_market._cached("sec:company-tickers", 86400, fetch_tickers)
        cik = tickers.get(ticker.replace(".", "-"))
        if not cik:
            return []
        response = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=SEC_HEADERS, timeout=5)
        response.raise_for_status()
        recent = response.json().get("filings", {}).get("recent", {})
        filings = []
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
            if len(filings) == 6:
                break
        return filings
    except (requests.RequestException, ValueError, TypeError, KeyError):
        return []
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

    data, earnings, filings = await asyncio.gather(
        fundamentals.fetch_fundamentals(ticker),
        asyncio.to_thread(_earnings, ticker),
        asyncio.to_thread(_sec_filings, ticker),
    )
    data = data or {}
    fields = ("revenue", "revenue_growth", "profit_margin", "total_cash", "total_debt",
              "operating_cash_flow", "free_cash_flow", "pe_ratio", "forward_pe")
    return {
        "metrics": {key: miniapp_market._finite(data.get(key)) for key in fields},
        "earnings": earnings, "filings": filings,
    }


def research(ticker, section):
    return miniapp_market._cached(
        f"terminal:{ticker}:{section}", 900, lambda: asyncio.run(_research(ticker, section)),
    )
