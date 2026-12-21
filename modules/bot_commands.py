"""Small public menu. Personal commands run only in private chats."""
import logging

from telegram import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeDefault, BotCommandScopeChat

logger = logging.getLogger(__name__)


async def setup_bot_commands(bot, admin_id: str):
    public = [
        BotCommand("start", "Открыть TRIADA"),
        BotCommand("alert", "Оповещения по избранному"),
        BotCommand("news", "Новости моих активов"),
    ]
    private = [*public, BotCommand("watch", "Моё избранное")]
    menus = [(BotCommandScopeDefault(), public), (BotCommandScopeAllPrivateChats(), private)]
    if admin_id and str(admin_id).isdigit() and int(admin_id) > 0:
        menus.append((BotCommandScopeChat(chat_id=int(admin_id)), [
            *private, BotCommand("status", "Состояние сервисов"),
            BotCommand("tools", "Управление"),
        ]))
    for scope, commands in menus:
        try:
            await bot.set_my_commands(commands, scope=scope)
            logger.info("Command menu %s count=%d", scope.type, len(commands))
        except Exception as exc:
            logger.warning("Command menu %s unavailable (%s)", scope.type, type(exc).__name__)
