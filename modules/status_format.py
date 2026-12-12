"""Presentation only: compact and truthful administrator status messages."""
from html import escape

TABLE_LABELS = {
    "user_portfolios": "Портфели",
    "user_watchlists": "Избранное",
    "user_alerts": "Уведомления",
    "bot_meta": "Настройки",
    "published_news": "Публикации",
    "bot_stats": "Статистика",
    "recommendations": "Рекомендации",
    "news_items": "Новости",
    "postgres": "PostgreSQL",
}

def storage_changes(previous, observed, labels):
    groups = {}
    for key, mode in observed.items():
        if previous.get(key) != mode:
            groups.setdefault(mode, []).append(TABLE_LABELS.get(key, key))
    lines = ["TRIADA  /  STORAGE"]
    for mode, names in groups.items():
        label = labels.get(mode, mode)
        lines.append("")
        count = len(names)
        noun = "компонент" if count % 10 == 1 and count % 100 != 11 else ("компонента" if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14 else "компонентов")
        mark = "✓" if mode == "primary" else "!"
        lines.append(f"{mark} {label} · {count} {noun}")
        if mode != "primary" or previous:
            lines.append(" · ".join(names))
    return "\n".join(lines)

def startup_status(*, timestamp, db_label, db_ok, redis_ok, redis_configured,
                   topics, topics_total, jobs, scheduler_ok, ai_models):
    starting = scheduler_ok is None
    healthy = db_ok and (redis_ok or not redis_configured) and topics == topics_total
    if not healthy or scheduler_ok is False:
        state = "Запуск с предупреждениями" if starting else "Требуется внимание"
    else:
        state = "Система запускается" if starting else "Система готова"

    def check(label, value, ok):
        mark = "✓" if ok is True else "!" if ok is False else "–"
        return f"{mark} {escape(label)} · <b>{escape(value)}</b>"

    details = [
        "<b>Расписание и интеграции</b>",
        "RSI / SMA и Track Record · каждый час",
        "Мониторинг Telegram · каждые 5 мин, если настроен",
        "COT / CFTC · пятница, 23:00 МСК",
        "13F / SEC · понедельник, 10:00 МСК",
        "",
        "Модели AI · " + " → ".join(escape(model) for model in ai_models),
        "Новости · RSS / Google CSE / Wikimedia",
        "Медиа · Pexels / Pixabay",
        "Графики · Finviz / yfinance",
        "",
        "<i>Статус внешних API при запуске неизвестен.</i>",
    ]
    return "\n".join([
        "◢ <b>TRIADA INVESTING</b>",
        f"<i>{escape(timestamp)} МСК</i>",
        "",
        f"<b>{state}</b>",
        "<blockquote>" + "\n".join([
            check(db_label, "На связи" if db_ok else "Ошибка проверки", db_ok),
            check("Upstash Redis", "На связи" if redis_ok else ("Ошибка проверки" if redis_configured else "Не настроен"),
                  redis_ok if redis_configured or redis_ok else None),
            check("Темы форума", f"{topics} из {topics_total}", topics == topics_total),
            check("Планировщик", "Проверка" if starting else (f"{jobs} активных" if scheduler_ok else "Не запущен"), scheduler_ok),
        ]) + "</blockquote>",
        "",
        "<blockquote expandable>" + "\n".join(details) + "</blockquote>",
    ])
