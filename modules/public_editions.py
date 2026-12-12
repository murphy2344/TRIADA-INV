"""Latest public group editions, shared with the Mini App (no extra provider calls)."""
import json
from modules import storage
from modules.group_editions import EDITIONS as GROUP_EDITIONS, LEGACY_KINDS

EDITIONS = {
    "pulse": "Пульс рынка",
    "sentiment": "Fear & Greed",
    "snapshot": "Обзор мировых рынков",
    "leaders": "Лидеры рынка",
    "heatmap": "Тепловая карта",
    "sector_performance": "Динамика секторов",
    "earnings_upcoming": "Предстоящие отчётности",
    "earnings_recent": "Результаты отчётностей",
    "earnings_today": "Отчётности сегодня",
    "earnings_week": "Отчётности недели",
    "calendar_today": "Экономический календарь · сегодня",
    "calendar_week": "Экономический календарь · неделя",
    "cot": "COT · позиции трейдеров",
    "filings_13f": "SEC 13F · отчёты фондов",
    "breakouts": "Скринер · пробои",
    "top_movers": "Скринер · лидеры",
    "technical": "Технические сигналы"
}

async def archive_page(edition: str, *, limit: int, before=None):
    rows, cursor = await storage.get_news_page(limit=limit, before=before, edition=edition)
    if rows or before or edition not in LEGACY_KINDS:
        return rows, cursor
    record = await _legacy_record(LEGACY_KINDS[edition])
    if not record:
        return [], None
    return [{
        "id": f"legacy-edition:{edition}", "title": GROUP_EDITIONS[edition][1], "source": "TRIADA",
        "url": "", "summary": record["body"], "published_at": record["published_at"],
        "source_count": 1, "status": "published", "analysis": {"edition": edition},
    }], None


async def _legacy_record(kind: str) -> dict | None:
    raw = await storage.get_meta("public_edition:" + kind)
    try:
        record = json.loads(raw) if raw else None
        if isinstance(record, dict) and isinstance(record.get("body"), str) and isinstance(record.get("published_at"), str):
            return record
    except (ValueError, TypeError):
        pass
    return None


async def latest() -> list:
    """Compatibility response for clients using the original latest-editions API."""
    result = []
    for edition, kind in LEGACY_KINDS.items():
        rows, _ = await archive_page(edition, limit=1)
        story = rows[0] if rows else None
        result.append({"kind": kind, "title": EDITIONS[kind], "body": story["summary"] if story else None,
                       "published_at": story["published_at"] if story else None})
    return result
