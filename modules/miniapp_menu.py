import os
from urllib.parse import urlsplit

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


def launch_button(text: str = "Открыть TRIADA") -> InlineKeyboardButton | None:
    url = miniapp_url()
    if not url:
        return None
    return InlineKeyboardButton(text, web_app=WebAppInfo(url=url))


async def configure_menu_button(bot) -> bool:
    """Configure the default private-chat menu button for all bot users."""
    url = miniapp_url()
    if not url:
        return False
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(
            text="Открыть TRIADA",
            web_app=WebAppInfo(url=url),
        )
    )
    return True
