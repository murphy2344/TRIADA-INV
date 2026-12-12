"""Public editorial editions shared by Telegram and the Mini App."""

EDITIONS = {
    "MARKET_PULSE": ("Рынок", "Глобальный пульс рынка"),
    "MARKET_SNAPSHOT": ("Рынок", "Глобальная рыночная сводка"),
    "FEAR_GREED": ("Рынок", "Индекс страха и жадности"),
    "GLOBAL_LEADERS": ("Рынок", "Глобальные лидеры"),
    "SCREENER_TOP_MOVERS": ("Рынок", "Лидеры роста и падения"),
    "SECTOR_HEATMAP": ("Рынок", "Тепловая карта секторов"),
    "SECTOR_PERFORMANCE": ("Рынок", "Динамика секторов"),
    "EXCHANGE_OPEN": ("Рынок", "Открытия бирж"),
    "SCREENER_BREAKOUTS": ("Сигналы", "Пробои"),
    "TECHNICAL_ALERT": ("Сигналы", "Технические сигналы"),
    "TRACK_RECORD": ("Сигналы", "Итоги торговых сигналов"),
    "ECON_TODAY": ("Календарь", "Макрокалендарь на сегодня"),
    "ECON_WEEK": ("Календарь", "Макрокалендарь на неделю"),
    "EARNINGS_UPCOMING": ("Отчётность", "Ближайшие отчёты компаний"),
    "EARNINGS_RECENT": ("Отчётность", "Результаты компаний"),
    "EARNINGS_TODAY": ("Отчётность", "Отчёты компаний сегодня"),
    "EARNINGS_WEEK": ("Отчётность", "Отчёты компаний на неделе"),
    "FILINGS_13F": ("Позиции", "Позиции фондов · 13F"),
    "COT_REPORT": ("Позиции", "Позиции участников фьючерсного рынка · COT"),
    "BREAKING": ("Новости", "Срочные новости"),
    "HOURLY": ("Новости", "Новости за час"),
    "MORNING": ("Новости", "Утренний обзор"),
    "EVENING": ("Новости", "Вечерний обзор"),
    "WEEKLY": ("Новости", "Итоги недели"),
    "MONTHLY": ("Новости", "Итоги месяца"),
}

# Keys used by releases that stored the latest public edition in bot_meta.
LEGACY_KINDS = dict(zip(
    ("MARKET_PULSE", "FEAR_GREED", "MARKET_SNAPSHOT", "GLOBAL_LEADERS",
     "SECTOR_HEATMAP", "SECTOR_PERFORMANCE", "EARNINGS_UPCOMING", "EARNINGS_RECENT",
     "EARNINGS_TODAY", "EARNINGS_WEEK", "ECON_TODAY", "ECON_WEEK", "COT_REPORT",
     "FILINGS_13F", "SCREENER_BREAKOUTS", "SCREENER_TOP_MOVERS", "TECHNICAL_ALERT"),
    ("pulse", "sentiment", "snapshot", "leaders", "heatmap", "sector_performance",
     "earnings_upcoming", "earnings_recent", "earnings_today", "earnings_week",
     "calendar_today", "calendar_week", "cot", "filings_13f", "breakouts", "top_movers", "technical"),
    strict=True,
))
