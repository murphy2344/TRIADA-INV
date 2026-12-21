import os
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

import main
from modules import bot_commands, storage, welcome


class EssentialCommands(unittest.IsolatedAsyncioTestCase):
    async def test_scopes(self):
        bot = AsyncMock()
        await bot_commands.setup_bot_commands(bot, "42")
        menus = [[c.command for c in call.args[0]] for call in bot.set_my_commands.await_args_list]
        self.assertEqual(menus[0], ["start", "alert", "news"])
        self.assertEqual(menus[1], menus[0] + ["watch"])
        self.assertEqual(menus[2], menus[1] + ["status", "tools"])
        self.assertNotIn("user_admin", str(welcome.tools()))
        self.assertIn("user_admin", str(welcome.tools(True)))

    async def test_group_only_redirects(self):
        message = Obj(reply_text=AsyncMock())
        update = Obj(effective_chat=Obj(type="supergroup"), message=message, effective_message=message)
        ctx = Obj(bot=Obj(username="testbot"), args=["NVDA", "150"])
        for action in ("news", "alert", "watch"):
            message.text = "/" + action + "@testbot NVDA 150"
            await main.cmd_personal(update, ctx)
            self.assertIn("?start=" + action, str(message.reply_text.await_args))
            self.assertNotIn("NVDA", str(message.reply_text.await_args))

    async def test_alert_link_uses_private_favorites(self):
        message = Obj(reply_text=AsyncMock())
        update = Obj(effective_chat=Obj(type="private"), effective_message=message, effective_user=Obj(id=17))
        with patch.dict(os.environ, MINIAPP_URL="https://example.org/app"), \
                patch.object(storage, "get_watchlist", return_value=["NVDA"]) as read, \
                patch.object(storage, "get_user_alerts", return_value=[
                    dict(id=14, ticker="NVDA", target_price=125.0, direction="above"),
                    dict(id=15, ticker="NVDA", target_price=None)]):
            await main.cmd_start(update, Obj(args=["alert"]))
            read.assert_awaited_once_with(17)
        call = message.reply_text.await_args
        self.assertIn("target=alert_NVDA", str(call.kwargs["reply_markup"]))
        self.assertIn("№15", call.args[0])
        self.assertIn("125", call.args[0])
