import base64
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from telegram import InlineKeyboardButton, MenuButtonWebApp, WebAppInfo


def miniapp_url() -> str:
    """Return the configured public Mini App URL when it is safe to use."""
    value = os.getenv("MINIAPP_URL", "").strip().rstrip("/")
    if not value:
        return ""

    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        return ""
    return value


def valid_symbol(value: str) -> str:
    ticker = str(value or "").strip().upper()
    if ticker in {"NONE", "NULL", "NAN", "UNDEFINED"}:
        return ""
    return ticker if re.fullmatch(r"(?=.*[A-Z0-9])[A-Z0-9.^=-]{1,15}", ticker) else ""


# News matching only. Do not silently convert prices, funds or share classes.
_NEWS_KEYS = {"BTC": "BTC-USD", "ETH": "ETH-USD", "BRK.B": "BRK-B", "BRK.A": "BRK-A"}


def news_key(value) -> str:
    symbol = valid_symbol(value) if isinstance(value, str) else ""
    return _NEWS_KEYS.get(symbol, symbol)


def asset_link(bot_username: str, ticker: str) -> str:
    ticker = valid_symbol(ticker)
    if not ticker or not miniapp_url() or not isinstance(bot_username, str) or not re.fullmatch(r"[A-Za-z0-9_]{5,32}", bot_username):
        return ""
    encoded = base64.urlsafe_b64encode(ticker.encode("ascii")).decode("ascii").rstrip("=")
    return f"https://t.me/{bot_username}?start=asset-{encoded}"


def start_asset(parameter: str) -> str:
    if not re.fullmatch(r"asset-[A-Za-z0-9_-]{1,20}", parameter or ""):
        return ""
    encoded = parameter[6:]
    try:
        return valid_symbol(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("ascii"))
    except (ValueError, UnicodeError):
        return ""


def launch_button(text: str = "Открыть TRIADA", target: str = "") -> InlineKeyboardButton | None:
    url = miniapp_url()
    if not url:
        return None
    if target:
        parts = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "target"]
        query.append(("target", target))
        url = urlunsplit(parts._replace(query=urlencode(query)))
    return InlineKeyboardButton(text, web_app=WebAppInfo(url=url))


async def configure_menu_button(bot) -> bool:
    """Configure the default private-chat menu button for all bot users."""
    url = miniapp_url()
    if not url:
        return False
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(
            text="Терминал",
            web_app=WebAppInfo(url=url),
        )
    )
    return True
