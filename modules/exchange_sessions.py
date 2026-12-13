"""Regular cash-equity sessions for the Mini App, represented in UTC."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache

_EXCHANGES = (
    ("XTKS", "Токио", "^N225"),
    ("XLON", "Лондон", "^FTSE"),
    ("XNYS", "Нью-Йорк", "^GSPC"),
)


def _timestamp(value):
    return value.isoformat() if value is not None and value == value else None


@lru_cache(maxsize=3)
def _calendar(code):
    import exchange_calendars

    return exchange_calendars.get_calendar(code)


def last_completed_session(code, now=None):
    now = now or datetime.now(timezone.utc)
    calendar = _calendar(code)
    today = now.date()
    schedule = calendar.schedule.loc[(today - timedelta(days=14)).isoformat():today.isoformat()]
    completed = schedule[schedule["close"] <= now]
    return completed.index[-1].date().isoformat() if not completed.empty else None


def exchange_windows(now=None):
    today = (now or datetime.now(timezone.utc)).date()
    result = []
    for code, name, symbol in _EXCHANGES:
        calendar = _calendar(code)
        schedule = calendar.schedule.loc[today.isoformat():(today + timedelta(days=14)).isoformat()]
        result.append({
            "code": code, "name": name, "symbol": symbol,
            "sessions": [{
                "open": _timestamp(row.open), "close": _timestamp(row.close),
                "break_start": _timestamp(row.break_start), "break_end": _timestamp(row.break_end),
            } for row in schedule.itertuples()],
        })
    return result
