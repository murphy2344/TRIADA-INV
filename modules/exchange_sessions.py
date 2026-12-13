"""Regular cash-equity sessions for the Mini App, represented in UTC."""

from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

BOT_OPENING_EXCHANGES = frozenset({"XTKS", "XLON", "XNYS"})

_EXCHANGES = (
    ("XNZE", "Новая Зеландия", "^NZ50"),
    ("XTKS", "Токио", "^N225"),
    ("XSES", "Сингапур", "^STI"),
    ("XLON", "Лондон", "^FTSE"),
    ("XNYS", "Нью-Йорк", "^GSPC"),
)


# SGX continuous securities hours including the midday break. The installed
# XSES calendar omits the break and early closes and ends in 2026.
_SGX_CLOSED = {
    2026: frozenset({"01-01", "02-17", "02-18", "04-03", "05-01", "05-27",
                     "06-01", "08-10", "11-09", "12-25"}),
    2027: frozenset({"01-01", "02-08", "03-10", "03-26", "05-17", "05-20",
                     "08-09", "10-28"}),
}
_SGX_HALF_DAYS = {2026: {"02-16", "12-24", "12-31"}, 2027: {"02-05", "12-24", "12-31"}}


def _sgx_sessions(start, days):
    local_zone = ZoneInfo("Asia/Singapore")
    sessions = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        holidays = _SGX_CLOSED.get(day.year)
        if holidays is None or day.weekday() >= 5:
            continue
        key = day.strftime("%m-%d")
        if key in holidays:
            continue
        half_day = key in _SGX_HALF_DAYS[day.year]

        def at(hour):
            return datetime.combine(day, time(hour), local_zone).astimezone(timezone.utc).isoformat()

        sessions.append({
            "open": at(9), "close": at(12 if half_day else 17),
            "break_start": None if half_day else at(12),
            "break_end": None if half_day else at(13),
        })
    return sessions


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
    start = today - timedelta(days=1)
    end = today + timedelta(days=14)
    result = []
    for code, name, symbol in _EXCHANGES:
        if code == "XSES":
            sessions = _sgx_sessions(start, (end - start).days + 1)
        else:
            calendar = _calendar(code)
            schedule = calendar.schedule.loc[start.isoformat():end.isoformat()]
            sessions = [{
                "open": _timestamp(row.open), "close": _timestamp(row.close),
                "break_start": _timestamp(row.break_start), "break_end": _timestamp(row.break_end),
            } for row in schedule.itertuples()]
        result.append({"code": code, "name": name, "symbol": symbol, "sessions": sessions})
    return result
