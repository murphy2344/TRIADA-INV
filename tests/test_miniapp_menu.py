import os
import unittest
from unittest.mock import AsyncMock, patch

from telegram import MenuButtonWebApp

from modules import miniapp_menu


class MiniAppMenuTests(unittest.IsolatedAsyncioTestCase):
    def test_requires_https_url_without_credentials(self):
        invalid = (
            "http://triada.example",
            "javascript:alert(1)",
            "https://user:password@triada.example",
            "",
        )
        for value in invalid:
            with self.subTest(value=value), patch.dict(os.environ, {"MINIAPP_URL": value}):
                self.assertEqual(miniapp_menu.miniapp_url(), "")
                self.assertIsNone(miniapp_menu.launch_button())

    def test_launch_button_uses_configured_url(self):
        with patch.dict(
            os.environ,
            {"MINIAPP_URL": "https://triada-miniapp.onrender.com/"},
        ):
            button = miniapp_menu.launch_button()

        self.assertEqual(button.text, "Открыть TRIADA")
        self.assertEqual(button.web_app.url, "https://triada-miniapp.onrender.com")

    async def test_configures_default_telegram_menu_button(self):
        bot = AsyncMock()
        with patch.dict(
            os.environ,
            {"MINIAPP_URL": "https://triada-miniapp.onrender.com"},
        ):
            configured = await miniapp_menu.configure_menu_button(bot)

        self.assertTrue(configured)
        bot.set_chat_menu_button.assert_awaited_once()
        menu_button = bot.set_chat_menu_button.await_args.kwargs["menu_button"]
        self.assertIsInstance(menu_button, MenuButtonWebApp)
        self.assertEqual(menu_button.web_app.url, "https://triada-miniapp.onrender.com")

    async def test_skips_menu_configuration_without_valid_url(self):
        bot = AsyncMock()
        with patch.dict(os.environ, {"MINIAPP_URL": "http://not-secure.example"}):
            configured = await miniapp_menu.configure_menu_button(bot)

        self.assertFalse(configured)
        bot.set_chat_menu_button.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
