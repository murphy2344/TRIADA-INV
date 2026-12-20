"""Private Telegram entry point. Keep the first screen usable without the archive."""
import asyncio
import html
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup

from telegram.error import BadRequest

from modules import welcome_cover, editorial, forum_topics, miniapp_menu, storage

logger = logging.getLogger(__name__)
INTRO = (
    "<b>Что движет рынками?</b>\n\n"
    "В группе ИИ объясняет, как новости могут повлиять на акции, валюты и сырьё.\n\n"
    "В терминале — графики, отчётность компаний и ваш портфель."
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


async def home(bot):
    group = await group_url(bot)
    terminal = miniapp_menu.launch_button("Открыть терминал")
    news = (Button("Новости и аналитика", url=group) if group
            else miniapp_menu.launch_button("Новости в терминале", "news_latest"))
    rows = [[button] for button in (terminal, news) if button]
    rows.append([Button("Мои инструменты", callback_data="user_tools")])

    return InlineKeyboardMarkup(rows)


async def send(message, bot):
    menu = await home(bot)
    caption = INTRO if any(b.url for row in menu.inline_keyboard for b in row) else INTRO.replace("В группе ИИ", "ИИ")
    try:
        cover = await asyncio.to_thread(welcome_cover.render)
    except Exception as exc:
        logger.warning("Welcome cover unavailable (%s)", type(exc).__name__)
    else:
        try:
            await message.reply_photo(photo=cover, caption=caption, parse_mode="HTML", reply_markup=menu)
            logger.info("WELCOME start cover=sent")
            return
        except BadRequest:
            # Retry only on explicit rejection. A timeout may already have delivered the photo.
            logger.warning("Telegram rejected welcome photo")
    await message.reply_text(caption, parse_mode="HTML", reply_markup=menu)


def tools(admin=False):
    pairs = (
        (("Найти актив", "find"), ("Графики", "charts")),
        (("Портфель", "portfolio"), ("Наблюдение", "watchlist")),
        (("Алерты", "alerts"), ("Мои новости", "news")),
        (("Сравнение", "compare"), ("Отчётность", "fundamentals")),
        (("Все команды", "help"), ("Обратная связь", "feedback")),
        (("Разбор новости", "preview"),),
    )
    if admin:
        pairs += ((("Управление", "admin"),),)
    pairs += ((("Назад", "home"),),)
    return InlineKeyboardMarkup([[Button(label, callback_data="user_" + action)
                                  for label, action in pair] for pair in pairs])


async def install_avatar(bot):
    """Apply this edition once per bot. Preserve later manual profile changes."""
    from pathlib import Path
    from telegram import InputProfilePhotoStatic
    from modules import failover

    key = f"platinum_avatar_v1_{bot.id}"
    if await storage.get_meta(key) or failover.modes.get("bot_meta") != "primary":
        return
    logo = Path(__file__).resolve().parents[1] / "artifacts/miniapp/src/triada-logo.jpeg"
    photo = InputProfilePhotoStatic(logo.read_bytes())
    if await bot.set_my_profile_photo(photo=photo):
        await storage.set_meta(key, "installed")
        logger.info("WELCOME platinum avatar installed")
