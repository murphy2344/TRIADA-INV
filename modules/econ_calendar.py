"""
Экономический календарь — через официальный бесплатный API FRED (Федеральный
резервный банк Сент-Луиса). Нужен FRED_API_KEY (бесплатно, без карты).

Curated список ключевых релизов — их release_id проверены напрямую на
сайте fred.stlouisfed.org (не выдуманы):
10  = Consumer Price Index (инфляция США)
50  = Employment Situation (рынок труда США, NFP)
53  = Gross Domestic Product (ВВП США)
101 = FOMC Press Release (решение ФРС по ставке)
"""
import logging
import datetime
import re
import requests
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from config.config import FRED_API_KEY

logger = logging.getLogger(__name__)

FRED_URL = "https://api.stlouisfed.org/fred/release/dates"
TIMEOUT = 10

CURATED_RELEASES = {
    10: "Индекс потребительских цен США (CPI)",
    50: "Рынок труда США (Employment Situation, NFP)",
    53: "ВВП США (GDP)",
    101: "Решение ФРС по ставке (FOMC)",
}


def fetch_upcoming(days_ahead: int = 14) -> list[dict]:
    """Ближайшая дата по каждому curated-релизу в пределах days_ahead дней.
    Если FRED_API_KEY не задан — возвращает пустой список (бот работает
    без календаря, не падает)."""
    if not FRED_API_KEY:
        return []

    today = datetime.datetime.now(ZoneInfo("America/New_York")).date()
    horizon = today + datetime.timedelta(days=days_ahead)
    results = []

    for release_id, name in CURATED_RELEASES.items():
        try:
            resp = requests.get(
                FRED_URL,
                params={
                    "release_id": release_id,
                    "api_key": FRED_API_KEY,
                    "file_type": "json",
                    "sort_order": "asc",
                    "realtime_start": today.isoformat(),
                    "include_release_dates_with_no_data": "true",
                },
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            dates = resp.json().get("release_dates", [])
            from modules import ops_events
            ops_events.provider("FRED", True)
            for d in dates:
                date_str = d.get("date")
                if not date_str:
                    continue
                date_obj = datetime.date.fromisoformat(date_str)
                if today <= date_obj <= horizon:
                    results.append({"name": name, "date": date_obj})
                    break  # только ближайшая дата по этому релизу
        except Exception as e:
            from modules import ops_events
            ops_events.provider("FRED", False)
            logger.warning("FRED fetch error (release_id=%s): %s", release_id, type(e).__name__)
            continue

    results.sort(key=lambda x: x["date"])
    return results


_BLS_RELEASES = {
    "Consumer Price Index": CURATED_RELEASES[10],
    "Employment Situation": CURATED_RELEASES[50],
    "Producer Price Index": "Индекс цен производителей США (PPI)",
    "U.S. Import and Export Price Indexes": "Индексы цен импорта и экспорта США",
}


def upcoming_macro_events(days_ahead: int = 14) -> list[dict]:
    today = datetime.datetime.now(ZoneInfo("America/New_York")).date()
    horizon = today + datetime.timedelta(days=days_ahead)
    events = {(item["name"], item["date"]): {**item, "source": "FRED"}
              for item in fetch_upcoming(days_ahead)}
    for year, month in sorted({(today.year, today.month), (horizon.year, horizon.month)}):
        url = f"https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
        try:
            response = requests.get(url, timeout=5)
            response.raise_for_status()
        except requests.RequestException as exc:
            logger.warning("BLS calendar unavailable: %s", type(exc).__name__)
            continue
        for row in BeautifulSoup(response.text, "html.parser").select("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
            if len(cells) < 3:
                continue
            name = next((name for pattern, name in _BLS_RELEASES.items()
                         if cells[-1] == pattern or cells[-1].startswith(pattern + " for ")), None)
            stamp = re.search(r"[A-Za-z]+ \d{1,2}, \d{4}", cells[0])
            if not name or not stamp:
                continue
            try:
                day = datetime.datetime.strptime(stamp[0], "%B %d, %Y").date()
            except ValueError:
                continue
            if today <= day <= horizon:
                events[(name, day)] = {"name": name, "date": day, "source": "BLS"}
    # Prefer the publishing agency when it supplies an updated date for the same release.
    official = {name for (name, _), event in events.items() if event["source"] == "BLS"}
    return sorted(
        (event for event in events.values() if event["source"] == "BLS" or event["name"] not in official),
        key=lambda event: (event["date"], event["name"]),
    )


def get_today_releases() -> list[dict]:
    """FRED releases plus ForexFactory events for today."""
    today = datetime.date.today()
    upcoming = fetch_upcoming(days_ahead=1)
    fred_today = [r for r in upcoming if r["date"] == today]
    return fred_today + fetch_forexfactory_today()


def fetch_forexfactory_today() -> list[dict]:
    """Best-effort parser for the public ForexFactory calendar.

    ForexFactory can change markup or rate-limit automated clients, so failure
    returns an empty list and never stops the bot.
    """
    try:
        response = requests.get(
            "https://www.forexfactory.com/calendar?day=today",
            headers={"User-Agent": "TRIADA-INVESTING/1.0"},
            timeout=15,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        results = []
        for row in soup.select("tr.calendar__row"):
            time_node = row.select_one(".calendar__time")
            currency_node = row.select_one(".calendar__currency")
            event_node = row.select_one(".calendar__event")
            if not event_node:
                continue
            impact_node = row.select_one(
                ".calendar__impact span, .calendar__impact"
            )
            actual_node = row.select_one(".calendar__actual")
            forecast_node = row.select_one(".calendar__forecast")
            previous_node = row.select_one(".calendar__previous")
            impact = "low"
            impact_class = " ".join(impact_node.get("class", [])) if impact_node else ""
            if "high" in impact_class:
                impact = "high"
            elif "medium" in impact_class:
                impact = "medium"
            results.append({
                "name": event_node.get_text(" ", strip=True),
                "date": datetime.date.today(),
                "time": time_node.get_text(" ", strip=True) if time_node else "",
                "currency": currency_node.get_text(" ", strip=True) if currency_node else "",
                "impact": impact,
                "actual": actual_node.get_text(" ", strip=True) if actual_node else "",
                "forecast": forecast_node.get_text(" ", strip=True) if forecast_node else "",
                "previous": previous_node.get_text(" ", strip=True) if previous_node else "",
            })
        return results
    except Exception as exc:
        logger.warning("ForexFactory calendar unavailable: %s", exc)
        return []
