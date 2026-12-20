"""Private, single-instrument questions using published evidence and terminal data."""
import asyncio
import html
import logging
import math
import re
from datetime import datetime, timezone

from telegram import InlineKeyboardMarkup

from modules import charting, miniapp_market, miniapp_menu, welcome

logger = logging.getLogger(__name__)
ALIASES = {**charting.TICKER_ALIASES, "биткоин": "BTC-USD", "биткоином": "BTC-USD",
           "эфир": "ETH-USD", "нвидиа": "NVDA", "нвидия": "NVDA", "тесла": "TSLA",
           "эппл": "AAPL", "сбер": "SBER.ME", "газпром": "GAZP.ME"}
INTENT = re.compile(r"^(?:почему|что (?:происходит с|с|по)|новости|как дела у|разбери|разбор|как изменил\w*|что влияет на)\s", re.I)


def requested_symbol(text):
    text = text.strip()
    if len(text) > 180 or not INTENT.match(text):
        return ""
    found = set()
    for word in re.findall(r"\$?[\w^][\w.^=-]*", text.rstrip(".?! ")):
        token = word.lstrip("$").rstrip(".")
        symbol = ALIASES.get(token.casefold())
        if not symbol and (word.startswith("$") or token.isupper() or token.upper() in charting.CHART_IMG_SYMBOL_MAP
                           or token.upper() in ALIASES.values()):
            symbol = miniapp_menu.valid_symbol(token)
        if symbol:
            found.add(symbol)
    return found.pop() if len(found) == 1 else ""


async def movement(symbol):
    # Compare only the two latest dated daily bars from a single provider.
    unavailable = "Изменение цены сейчас недоступно."
    try:
        series = await asyncio.wait_for(
            asyncio.to_thread(miniapp_market.terminal_history, symbol, "1d", "1mo"), timeout=4)
        if series["interval"] != "1d" or not series["source"] or len(series["bars"]) < 2:
            return unavailable
        prior, latest = series["bars"][-2:]
        start, end = [datetime.strptime(b["session_date"], "%Y-%m-%d").date() for b in (prior, latest)]
        today = datetime.now(timezone.utc).date()
        if not start < end <= today or (today - end).days > 5 or (end - start).days > 7:
            return unavailable
        a, b = float(prior["close"]), float(latest["close"])
        if not all(math.isfinite(v) and v > 0 for v in (a, b)):
            return unavailable
        delta = f"{(b / a - 1) * 100:+.2f}".replace(".", ",")
        return (f"<b>{delta}%</b> · {start:%d.%m} — {end:%d.%m.%Y}\n"
                f"Дневные данные · {html.escape(series['source'])}")
    except Exception as exc:
        logger.warning("Market question data unavailable (%s)", type(exc).__name__)
        return unavailable


async def context(symbol):
    try:
        cards = await welcome.load_cards(only=symbol)
    except Exception as exc:
        logger.warning("Question archive unavailable (%s)", type(exc).__name__)
        return "Архив разборов временно недоступен."
    if not cards:
        return "В «Пульсе» за сутки нет подтверждённых разборов по этому активу."
    return cards[0].body + "\n\n<i>Связь события с движением цены не установлена.</i>"


async def answer(message, text):
    symbol = requested_symbol(text)
    if not symbol:
        if INTENT.match(text.strip()):
            await message.reply_text("Уточните один тикер, например «Что с NVDA?»")
            return True
        return False
    change, story = await asyncio.gather(movement(symbol), context(symbol))
    button = miniapp_menu.launch_button(f"График {symbol}", f"asset_{symbol}")
    await message.reply_text(
        f"<b>{symbol}</b> · {change}\n\n{story}", parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([[button]]) if button else None,
    )
    return True
