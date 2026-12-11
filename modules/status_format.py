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
    warning = not healthy or scheduler_ok is False
    state = ("Запуск с предупреждениями" if warning else "Идёт запуск") if starting else (
        "Есть предупреждения" if warning else "Инфраструктура готова")
    def row(label, value, mark):
        return f"{mark} {escape(label)} · <b>{escape(value)}</b>"
    return "\n".join([
        "◢ <b>TRIADA INVESTING</b>",
        f"<i>System status · {escape(timestamp)} МСК</i>",
        "",
        f"<b>{state}</b>",
        "",
        "<b>Инфраструктура</b>",
        row(db_label, "OK" if db_ok else "Ошибка проверки", "✓" if db_ok else "!"),
        row("Upstash Redis", "OK" if redis_ok else ("Не настроен" if not redis_configured else "Ошибка проверки"),
            "✓" if redis_ok else ("—" if not redis_configured else "!")),
        row("Темы форума", f"{topics}/{topics_total}", "✓" if topics == topics_total else "!"),
        row("Планировщик", "Проверка" if starting else (f"{jobs} задач" if scheduler_ok else "Не запущен"),
            "—" if starting else ("✓" if scheduler_ok else "!")),
        "",
        "<b>Автоматизация</b>",
        "RSI / SMA · каждый час",
        "Track Record · каждый час",
        "Telegram · 5 мин, если настроен",
        "",
        "<b>Расписание</b>",
        "COT / CFTC · Пт 23:00 МСК",
        "13F / SEC · Пн 10:00 МСК",
        "",
        "<b>Интеграции</b>",
        "AI (конфигурация) · " + " → ".join(escape(model) for model in ai_models),
        "Новости · RSS / Google CSE / Wikimedia",
        "Медиа · Pexels / Pixabay; графики · Finviz / yfinance",
        "<i>Внешние API не проверялись при запуске.</i>",
    ])
