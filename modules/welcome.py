"""Private Telegram entry point. Keep the first screen usable without the archive."""
import asyncio
import html
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup

from modules import editorial, forum_topics, miniapp_menu, storage

logger = logging.getLogger(__name__)
INTRO = (
    "<b>TRIADA INVESTING</b>\n\n"
    "ИИ разбирает финансовые новости и объясняет, как они могут повлиять "
    "на акции, валюты и сырьё. Решения принимаете вы."
)
EXAMPLE = (
    "<b>Пример разбора</b>\n"
    "Если нефть дорожает, авиакеросин тоже может подорожать. "
    "У авиакомпаний, которые не зафиксировали цену топлива заранее, "
    "это может снизить прибыль."
)
_group_cache = {}


async def group_url(bot):
    explicit = os.getenv("TRIADA_GROUP_URL", "").strip()
    if re.fullmatch(r"https://t\.me/(?:[A-Za-z][A-Za-z0-9_]{3,31}|\+[\w-]{8,})/?", explicit, re.ASCII):
        return explicit
    chat_id = forum_topics.target_chat_id()
    if not chat_id:
        return ""
    expiry, url = _group_cache.get(chat_id, (0, ""))
    if expiry > time.monotonic():
        return url
    # Never expose a private invite returned by getChat.
    try:
        chat = await asyncio.wait_for(bot.get_chat(chat_id), timeout=2)
        name = chat.username or ""
        url = f"https://t.me/{name}" if re.fullmatch("[a-zA-Z0-9_]{4,32}", name) else ""
    except Exception as exc:
        logger.warning("Welcome group lookup unavailable (%s)", type(exc).__name__)
        url = ""
    _group_cache[chat_id] = (time.monotonic() + (600 if url else 60), url)
    return url


def highlight(rows):
    now = datetime.now(timezone.utc)
    for row in rows:
        if row.get("status") != "published" or not row.get("source"):
            continue
        stamp = row.get("published_at")
        try:
            age = now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (ValueError, TypeError, OverflowError):
            continue
        if not timedelta() <= age <= timedelta(days=1):
            continue
        title = editorial._text(row.get("title"), 110)
        impact = editorial._text((row.get("analysis") or {}).get("impact_text"), 175)
        link = editorial.source_link(row["source"], row.get("url"))
        if (not title or not re.search("[А-Яа-яЁё]{3,}", impact) or impact == title
                or title.endswith("…") or impact.endswith("…") or not link.startswith("<a ")):
            continue
        return (f"<b>{html.escape(title)}</b>\n"
                f"<i>Возможное влияние</i> · {html.escape(impact)}\n"
                f"{link} · {editorial.source_time(stamp)}")
    return EXAMPLE


async def preview():
    try:
        return highlight(await asyncio.wait_for(storage.get_recent_news(limit=12, hours=24), timeout=2))
    except Exception as exc:
        logger.warning("Welcome preview unavailable (%s)", type(exc).__name__)
        return EXAMPLE


async def home(bot, admin):
    group = await group_url(bot)
    terminal = miniapp_menu.launch_button("Открыть терминал")
    news = (Button("Новости и аналитика · Группа", url=group) if group
            else miniapp_menu.launch_button("Новости и аналитика", "news_latest"))
    rows = [[button] for button in (terminal, news) if button]
    rows.append([Button("Личные инструменты", callback_data="user_tools")])
    if admin:
        rows.append([Button("Управление", callback_data="user_admin")])
    return InlineKeyboardMarkup(rows)


def tools():
    pairs = (
        (("Найти актив", "find"), ("Графики", "charts")),
        (("Портфель", "portfolio"), ("Наблюдение", "watchlist")),
        (("Алерты", "alerts"), ("Мои новости", "news")),
        (("Сравнение", "compare"), ("Отчётность", "fundamentals")),
        (("Все команды", "help"), ("Обратная связь", "feedback")),
        (("Назад", "home"),),
    )
    return InlineKeyboardMarkup([[Button(label, callback_data="user_" + action)
                                  for label, action in pair] for pair in pairs])
