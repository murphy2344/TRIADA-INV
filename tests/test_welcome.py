from io import BytesIO
from PIL import Image
import os
from telegram.error import BadRequest
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

import main
from modules import welcome, miniapp_menu


class WelcomeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, MINIAPP_URL="https://example.org/app", TRIADA_GROUP_URL=""))
        self.enterContext(patch.object(main, "ADMIN_ID", "45"))
        self.enterContext(patch.object(welcome.forum_topics, "target_chat_id", return_value="-100123"))
        self.enterContext(patch.object(welcome, "_group_cache", {}))
        self.archive = self.enterContext(patch.object(welcome.storage, "get_recent_news", AsyncMock(return_value=[])))
        self.bot = Obj(username="test_bot", get_chat=AsyncMock(return_value=Obj(username="test_group")))
        self.context = Obj(args=[], bot=self.bot)
        self.message = Obj(reply_photo=AsyncMock(), reply_text=AsyncMock(), chat=Obj(type="private"), photo=True, reply_markup=None)
        self.user = Obj(id=15, username=None)
        self.update = Obj(message=self.message, effective_user=self.user, effective_chat=self.message.chat)

    async def test_private(self):
        await main.cmd_start(self.update, self.context)
        self.message.reply_photo.assert_awaited_once()
        self.message.reply_text.assert_not_awaited()
        self.archive.assert_not_called()
        call = self.message.reply_photo.await_args
        self.assertTrue(call.kwargs["photo"].startswith(b"\xff\xd8"))
        self.assertLess(len(call.kwargs["caption"]), 180)
        terminal, actions = call.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(terminal[0].web_app.url, "https://example.org/app")
        self.assertNotIn("style", terminal[0].to_dict())
        self.assertEqual(actions[1].text, "ТГ-группа")
        self.assertEqual(actions[1].url, "https://t.me/test_group")
        self.assertEqual(actions[0].callback_data, "user_pulse_0")

    def test_monochrome_banner(self):
        with Image.open(BytesIO(welcome.welcome_cover.render())) as banner:
            self.assertEqual(banner.mode, "L")
            self.assertGreaterEqual(banner.width, 1280)
            self.assertAlmostEqual(banner.width / banner.height, 2.65, delta=0.02)
            self.assertLessEqual(banner.getpixel((0, 0)), 2)
            self.assertGreater(banner.getextrema()[1], 245)

    async def test_missing_artwork(self):
        with patch.object(welcome.welcome_cover, "render", side_effect=FileNotFoundError):
            await main.cmd_start(self.update, self.context)
        self.message.reply_photo.assert_not_awaited()
        self.message.reply_text.assert_awaited_once()
        self.assertIn("test_group", str(self.message.reply_text.await_args))

    async def test_photo_rejected(self):
        self.message.reply_photo.side_effect = BadRequest("invalid photo")
        await main.cmd_start(self.update, self.context)
        self.message.reply_text.assert_awaited_once()
        self.assertIn("user_pulse_0", str(self.message.reply_text.await_args))

    async def test_private_forum_offline_archive(self):
        self.bot.get_chat.return_value = Obj(username=None, invite_link="https://t.me/+sensitive")
        self.archive.side_effect = TimeoutError
        self.assertEqual(await welcome.preview(), welcome.EXAMPLE)
        menu = await welcome.home(self.bot)
        self.assertIn("target=news_latest", menu.inline_keyboard[1][1].web_app.url)
        self.assertNotIn("sensitive", str(menu))
        self.assertNotIn("ТГ-группа", str(menu))
        self.assertNotIn("user_admin", str(menu))
        self.assertNotIn("user_admin", str(welcome.tools()))
        self.assertIn("user_admin", str(welcome.tools(True)))
        os.environ["TRIADA_GROUP_URL"] = "https://t.me/+explicit_link"
        self.assertEqual(await welcome.group_url(self.bot), os.environ["TRIADA_GROUP_URL"])

    async def test_navigation(self):
        query = Obj(message=self.message, data="user_tools", from_user=self.user,
                    answer=AsyncMock(), edit_message_caption=AsyncMock())
        self.update.callback_query = query
        await main.handle_callback(self.update, self.context)
        self.assertIn("user_home", str(query.edit_message_caption.await_args))
        query.data = "user_home"
        await main.handle_callback(self.update, self.context)
        self.assertIn("test_group", str(query.edit_message_caption.await_args))
        query.data = "user_admin"
        await main.handle_callback(self.update, self.context)
        self.message.reply_text.assert_not_awaited()
        self.user.id = 45
        await main.handle_callback(self.update, self.context)
        self.assertIn("admin_status", str(self.message.reply_text.await_args))

    def story(self, title="Новости & рынок", level="high"):
        return dict(status="published", title=title, source="Источник", url="https://example.org/a",
                    published_at=datetime.now(timezone.utc).isoformat(),
                    analysis=dict(source_reliability="confirmed", impact_level=level,
                                  ticker="AAPL", impact_text="Влияние на спрос < 10%"))

    async def test_pulse(self):
        self.archive.return_value = [self.story("Среднее", "medium"), self.story(), self.story()]
        query = Obj(message=self.message, data="user_pulse_0", from_user=self.user,
                    answer=AsyncMock(), edit_message_caption=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        await main.handle_callback(self.update, self.context)
        result = query.edit_message_caption.await_args.kwargs
        group = result["reply_markup"].inline_keyboard[-1][-1]
        self.assertEqual((group.text, group.url), ("ТГ-группа", "https://t.me/test_group"))
        self.assertIn("1 из 2", result["caption"])
        self.assertIn("Новости &amp; рынок", result["caption"])
        self.assertIn("&lt; 10%", result["caption"])
        self.assertIn("МСК", result["caption"])
        self.assertIn("target=asset_AAPL", str(result["reply_markup"]))
        self.assertIn("user_pulse_1", str(result["reply_markup"]))
        query.data = "user_pulse_1"
        self.message.photo = False
        await main.handle_callback(self.update, self.context)
        self.assertIn("Среднее", query.edit_message_text.await_args.args[0])
        self.message.reply_text.assert_not_awaited()
        query.message.chat.type = "group"
        await main.handle_callback(self.update, self.context)
        self.assertEqual(self.archive.await_count, 2)

    async def test_empty_pulse(self):
        for error in (None, TimeoutError):
            self.archive.side_effect = error
            text, menu = await welcome.pulse(4)
            self.assertIn("Пример", text)
            self.assertIn("user_tools", str(menu))
            self.assertIn("user_home", str(menu))
            self.assertIn("Обновить", str(menu))

    def test_pulse_filters(self):
        now = datetime.now(timezone.utc)
        row = self.story()
        cases = [row | dict(status="draft"), row | dict(url="bad"),
                 row | dict(published_at=(now-timedelta(hours=25)).isoformat()),
                 row | dict(published_at=(now+timedelta(hours=1)).isoformat())]
        for change in (dict(source_reliability="rumor"), dict(source_reliability="partial"),
                       dict(impact_level="low"), dict(impact_text="")):
            cases.append(row | dict(analysis=row["analysis"] | change))
        self.assertEqual(welcome.pulse_cards(cases, now), [])

    async def test_group_and_asset(self):
        self.message.chat.type = "supergroup"
        await main.cmd_start(self.update, self.context)
        self.assertIn("test_bot?start=home", str(self.message.reply_text.await_args))
        self.message.chat.type = "private"
        self.context.args = [miniapp_menu.asset_link("test_bot", "NVDA").split("=")[1]]
        with patch.object(main, "show_asset_summary") as show:
            await main.cmd_start(self.update, self.context)
            show.assert_awaited_once_with(self.update, "NVDA")
        self.archive.assert_not_called()

    def test_source_age_and_escaping(self):
        now = datetime.now(timezone.utc)
        row = dict(status="published", title="Нефть & газ", source="А & Б", url="https://example.org/a",
                   published_at=now.isoformat(), analysis={"impact_text": "Цены могут быть < 10"})
        text = welcome.highlight([row])
        self.assertIn("Нефть &amp; газ", text)
        self.assertIn("&lt; 10", text)
        self.assertIn("МСК", text)
        for override in (dict(status="draft"), dict(url="bad"), dict(analysis={}),
                         dict(published_at=(now - timedelta(days=2)).isoformat()),
                         dict(published_at=(now + timedelta(days=1)).isoformat())):
            self.assertEqual(welcome.highlight([row | override]), welcome.EXAMPLE)


class AvatarTests(unittest.IsolatedAsyncioTestCase):
    async def test_set_once(self):
        bot = Obj(id=15, set_my_profile_photo=AsyncMock(return_value=True))
        with patch("modules.failover.modes", {"bot_meta": "primary"}), \
                patch.object(welcome.storage, "get_meta", side_effect=[None, "installed"]), \
                patch.object(welcome.storage, "set_meta") as save:
            await welcome.install_avatar(bot)
            await welcome.install_avatar(bot)
            bot.set_my_profile_photo.assert_awaited_once()
            save.assert_awaited_once_with("white_avatar_v1_15", "installed")

    async def test_no_upload_in_reserve(self):
        bot = Obj(id=15, set_my_profile_photo=AsyncMock())
        with patch("modules.failover.modes", {"bot_meta": "reserve"}), \
                patch.object(welcome.storage, "get_meta", return_value=None):
            await welcome.install_avatar(bot)
        bot.set_my_profile_photo.assert_not_awaited()
