"""Latest public group editions, shared with the Mini App (no extra provider calls)."""
import json
import logging
from datetime import datetime, timezone
from modules import storage, telegram_sender

logger = logging.getLogger(__name__)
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

async def save(kind: str, body: str) -> None:
    if kind not in EDITIONS or not body:
        return
    try:
        plain = telegram_sender._plain_text(body).strip()
        if not plain:
            return
        record = {"kind": kind, "title": EDITIONS[kind], "body": plain[:30000],
                  "published_at": datetime.now(timezone.utc).isoformat()}
        await storage.set_meta("public_edition:" + kind, json.dumps(record, ensure_ascii=False))
    except Exception as exc:
        logger.warning("Public edition archive failed (%s): %s", kind, type(exc).__name__)

async def latest() -> list:
    result = []
    for kind, title in EDITIONS.items():
        raw = await storage.get_meta("public_edition:" + kind)
        if not raw:
            result.append({"kind": kind, "title": title, "body": None, "published_at": None})
            continue
        try:
            item = json.loads(raw)
            if not isinstance(item, dict) or not isinstance(item.get("body"), str) or not isinstance(item.get("published_at"), str):
                raise ValueError("invalid edition")
            result.append({"kind": kind, "title": title, "body": item["body"], "published_at": item["published_at"]})
        except (ValueError, TypeError):
            result.append({"kind": kind, "title": title, "body": None, "published_at": None})
    return result
