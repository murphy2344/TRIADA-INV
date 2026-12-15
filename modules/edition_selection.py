"""Rank archived reporting without turning an old scenario into a new signal."""
import json
import re
from datetime import datetime, timedelta

from modules import storage, news_evidence
from modules.editorial import source_link

LEVEL = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def window(kind, now):
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "HOURLY":
        end = now.replace(minute=0, second=0, microsecond=0)
        return end - timedelta(hours=1), end
    if kind == "WEEKLY":
        return midnight - timedelta(days=now.weekday()), now
    if kind == "MONTHLY":
        return midnight.replace(day=1), now
    if kind in ("MORNING", "EVENING"):
        return now - timedelta(hours=12), now
    raise ValueError(kind)


def eligible(stamp, start, end):
    try:
        return start <= datetime.fromisoformat(stamp.replace("Z", "+00:00")) < end
    except (AttributeError, TypeError, ValueError):
        return False


async def select(kind, now):
    start, end = window(kind, now)
    hourly = kind == "HOURLY"
    recap = kind in ("WEEKLY", "MONTHLY")
    candidates = []
    async for uid, raw, source, url, stamp, payload, excerpt in storage.editorial_rows(start, end, pending_only=hourly):
        try:
            a = json.loads(payload)
        except (ValueError, TypeError):
            continue
        if not isinstance(a, dict) or a.get("relevant") is False or not eligible(stamp, start, end):
            continue
        if not news_evidence.screen(a, raw, excerpt):
            continue
        title = a.get("headline_ru") or a.get("title")
        if not isinstance(title, str) or not re.search("[а-яА-ЯёЁ]{3}", title):
            continue
        if not source or not source_link(source, url).startswith("<a ") or a.get("source_reliability") == "rumor":
            continue
        summary = a.get("summary_ru") or a.get("summary")
        if not isinstance(summary, str) or not re.search("[а-яА-ЯёЁ]{3}", summary):
            continue
        a.update(_news_id=uid, _raw_title=raw, _source=source, _url=url, _source_at=stamp)
        day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(now.tzinfo).date()
        rank = LEVEL.get(str(a.get("impact_level")), 0)
        candidates.append((rank, bool(a.get("impact_text")), stamp, day, a))
    candidates.sort(key=lambda c: c[:3], reverse=True)
    chosen, days, urls, titles = set(), set(), set(), set()

    def ranked():
        seen_days, lead, rest = set(), [], []
        for _, _, _, day, a in candidates:
            if a["_news_id"] in chosen:
                (rest if day in seen_days else lead).append(a)
                seen_days.add(day)
        return lead + rest

    # For equal materiality spread the selection across the period, so the
    # last five busy trading days cannot crowd out earlier weeks.
    spans = set()
    length = max(1, (end.date() - start.date()).days + 1)
    for mode in (("span", "day", "fill") if recap else ("fill",)):
        for rank, _, _, day, a in candidates:
            span = (day - start.date()).days * 5 // length
            if mode == "span" and (span in spans or rank < candidates[0][0]):
                continue
            title = re.sub(r"\W+", "", a.get("headline_ru") or a["title"]).casefold()
            url = a["_url"].split("#")[0]
            if (mode != "fill" and day in days) or url in urls or title in titles:
                continue
            if any(len(title) >= 30 and len(old) >= 30 and
                   (title.startswith(old) or old.startswith(title)) for old in titles):
                continue
            chosen.add(a["_news_id"])
            spans.add(span)
            days.add(day)
            urls.add(url)
            titles.add(title)
            if len(chosen) == (5 if recap else 4):
                return ranked()
    return ranked()
