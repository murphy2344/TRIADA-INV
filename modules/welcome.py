"""Private Telegram entry point. Keep the first screen usable without the archive."""
import asyncio
from dataclasses import dataclass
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
    "В «Пульсе» ИИ объясняет, как события могут повлиять на акции, валюты и сырьё.\n\n"
    "Для быстрого поиска отправьте тикер, например <code>AAPL</code>."
)
GUIDE = (
    "<b>От новости до графика</b>\n\n"
    "<b>ТГ-группа</b> · Здесь ИИ объясняет, "
    "как новости могут повлиять на акции, валюты и сырьё.\n\n"
    "<b>Бот</b> · Спросите «<code>Что с NVDA?</code>». Бот покажет изменение цены "
    "и свежий разбор, если он есть.\n\n"
    "<b>Терминал</b> · Откройте график, изучите отчётность компании "
    "и добавьте акцию в избранное. Новости по ней получат приоритет в «Пульсе»."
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


@dataclass(frozen=True)
class Card:
    body: str
    symbols: tuple[str, ...]
    brief: str


def pulse_cards(rows, now, holdings=(), watching=(), *, only=None):
    """Select up to five distinct published stories. Never infer a price move."""
    candidates = []
    for row in rows:
        analysis = row.get("analysis")
        if not isinstance(analysis, dict) or analysis.get("source_reliability") != "confirmed":
            continue
        level = analysis.get("impact_level")
        if level not in ("high", "medium") or row.get("status") != "published":
            continue
        stamp = row.get("published_at")
        try:
            age = now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (ValueError, TypeError, OverflowError):
            continue
        if not timedelta() <= age <= timedelta(days=1):
            continue
        title = editorial._text(row.get("title"), 125)
        impact = editorial._text(analysis.get("impact_text"), 290)
        source = editorial._text(row.get("source"), 48)
        link = editorial.source_link(source, row.get("url"))
        if (not title or not source or not link.startswith("<a ") or not re.search("[А-Яа-яЁё]{3,}", impact)
                or title == impact or title.endswith("…") or impact.endswith("…")):
            continue
        symbols = []
        affected = analysis.get("affected_assets")
        for value in [analysis.get("ticker"), *(affected if isinstance(affected, list) else [])]:
            symbol = miniapp_menu.valid_symbol(value) if isinstance(value, str) else ""
            if symbol and symbol not in ("NONE", "NULL", "NAN") and symbol not in symbols:
                symbols.append(symbol)
        if only and only not in symbols:
            continue
        def priority(symbol):
            if symbol == only or symbol in holdings:
                return 0
            return 1 if symbol in watching else 2

        symbols.sort(key=priority)
        rank = priority(symbols[0]) if symbols else 2
        lines = [f"<b>{html.escape(title)}</b>"]
        if symbols:
            lines.append(" · ".join(editorial.asset_label(s) for s in symbols[:3]))
        lines.append(f"\n<b>Оценка ИИ</b>\n{html.escape(impact)}")
        watch = editorial._watch(analysis)
        if watch and not watch.endswith("…"):
            lines.append(f"\n<b>Дальше</b> · {watch}")
        # Keep the first view short. The same item opens first in Pulse.
        label = editorial.section_name(analysis).capitalize()
        if symbols:
            label += " · " + editorial.asset_label(symbols[0])
        local_time = editorial.source_time(stamp)
        brief_time = local_time[:5] + local_time[10:]
        short_link = link if len(source) <= 10 else editorial.source_link("Источник", row["url"])
        brief = f"{label}\n<b>{html.escape(title)}</b>"
        if len(title) + len(impact) <= 165:
            brief += f"\n\n<i>Оценка ИИ</i> · {html.escape(impact)}"
        attribution = f"{short_link} · {brief_time}"
        lines.append(f"\n{attribution}")
        brief += f"\n\n{attribution}"
        card = Card("\n".join(lines), tuple(symbols), brief)
        candidates.append((rank, level != "high", age, title.casefold(), card))
    cards = {}
    for _, _, _, key, card in sorted(candidates, key=lambda x: x[:3]):
        cards.setdefault(key, card)
    return list(cards.values())[:5]


async def interests(user_id):
    if not user_id:
        return (), ()

    async def read(fetch):
        try:
            return await asyncio.wait_for(fetch(user_id), timeout=0.85)
        except Exception as exc:
            logger.warning("Welcome preferences unavailable (%s)", type(exc).__name__)
            return []

    positions, watched = await asyncio.gather(read(storage.get_portfolio), read(storage.get_watchlist))
    holdings = {miniapp_menu.valid_symbol(p.get("ticker")) for p in positions if isinstance(p, dict)}
    return holdings, {miniapp_menu.valid_symbol(t) for t in watched}


async def load_cards(user_id=None, *, only=None):
    rows, (holdings, watched) = await asyncio.gather(
        asyncio.wait_for(storage.get_recent_news(limit=50, hours=24), timeout=2),
        interests(user_id),
    )
    return pulse_cards(rows, datetime.now(timezone.utc), holdings, watched, only=only)


async def landing(bot, user_id):
    async def lead():
        try:
            cards = await load_cards(user_id)
            return cards[0] if cards else None
        except Exception as exc:
            logger.warning("Welcome brief unavailable (%s)", type(exc).__name__)
            return None

    card, group = await asyncio.gather(lead(), group_url(bot))
    symbol = card.symbols[0] if card and card.symbols else ""
    caption = card.brief if card else INTRO
    if symbol:
        caption += f"\n<i>Спросите</i> «<code>Что с {symbol}?</code>»"
    return caption, home_menu(group, symbol)


def terminal_button(symbol=""):
    if not symbol:
        return miniapp_menu.launch_button("Открыть терминал")
    label = editorial.asset_label(symbol)
    title = f"{label} в терминале" if len(label) <= 10 else "Актив в терминале"
    return miniapp_menu.launch_button(title, f"asset_{symbol}")


def group_button(url):
    return Button("ТГ-группа", url=url)


async def pulse(index, group="", user_id=None):
    try:
        cards = await load_cards(user_id)
    except Exception as exc:
        logger.warning("Pulse archive unavailable (%s)", type(exc).__name__)
        cards = []
        text = "Не удалось загрузить разборы. Попробуйте ещё раз."
    else:
        text = "За последние 24 часа нет подтверждённых разборов высокой или средней значимости."
    keyboard = []
    if cards:
        index %= len(cards)
        story, symbols = cards[index].body, cards[index].symbols
        text = f"<b>Пульс рынка</b>  ·  {index + 1} из {len(cards)}\n\n{story}"
        asset = terminal_button(symbols[0] if symbols else "")
        if asset:
            keyboard.append([asset])
    else:
        text = "<b>Пульс рынка</b>\n\n" + text + "\n\n" + EXAMPLE
    if len(cards) > 1:
        keyboard.append([
            Button("Назад", callback_data=f"user_pulse_{(index - 1) % len(cards)}"),
            Button("Далее", callback_data=f"user_pulse_{(index + 1) % len(cards)}"),
        ])
    else:
        keyboard.append([Button("Обновить", callback_data="user_pulse_0")])
    navigation = [Button("Главная", callback_data="user_home"), Button("Меню", callback_data="user_tools")]
    if group:
        navigation.append(group_button(group))
    keyboard.append(navigation)
    return text, InlineKeyboardMarkup(keyboard)


async def navigate(query, bot, admin):
    if query.data == "user_tools":
        text, menu = "<b>Мои инструменты</b>\n\nВыберите действие или отправьте тикер.", tools(admin)
    elif query.data == "user_guide":
        text, menu = GUIDE, guide_menu(await group_url(bot))
    elif query.data == "user_home":
        text, menu = await landing(bot, query.from_user.id)
    else:
        text, menu = await pulse(int(query.data[-1]), await group_url(bot), query.from_user.id)
    try:
        if query.message.photo:
            await query.edit_message_caption(caption=text, parse_mode="HTML", reply_markup=menu)
        else:
            await query.edit_message_text(text, parse_mode="HTML", reply_markup=menu,
                                          disable_web_page_preview=True)
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


def home_menu(group, symbol=""):
    terminal = terminal_button(symbol)
    news = (group_button(group) if group
            else miniapp_menu.launch_button("Новости", "news_latest"))
    rows = [[terminal]] if terminal else []
    rows.append([Button("Пульс рынка", callback_data="user_pulse_0"),
                 news or Button("Инструменты", callback_data="user_tools")])
    rows.append([Button("Что умеет TRIADA?", callback_data="user_guide")])
    return InlineKeyboardMarkup(rows)


def guide_menu(group):
    terminal = terminal_button()
    rows = [[terminal]] if terminal else []
    actions = [Button("Пульс рынка", callback_data="user_pulse_0")]
    if group:
        actions.append(group_button(group))
    rows.append(actions)
    rows.append([Button("На главную", callback_data="user_home")])
    return InlineKeyboardMarkup(rows)


async def send(message, bot, user_id):
    caption, menu = await landing(bot, user_id)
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

    key = f"white_avatar_v1_{bot.id}"
    if await storage.get_meta(key) or failover.modes.get("bot_meta") != "primary":
        return
    logo = Path(__file__).resolve().parents[1] / "artifacts/miniapp/src/triada-logo.jpeg"
    photo = InputProfilePhotoStatic(logo.read_bytes())
    if await bot.set_my_profile_photo(photo=photo):
        await storage.set_meta(key, "installed")
        logger.info("WELCOME white avatar installed")
