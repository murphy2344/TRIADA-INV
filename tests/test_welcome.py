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
        self.positions = self.enterContext(patch.object(welcome.storage, "get_portfolio", AsyncMock(return_value=[])))
        self.watching = self.enterContext(patch.object(welcome.storage, "get_watchlist", AsyncMock(return_value=[])))
        self.bot = Obj(username="test_bot", get_chat=AsyncMock(return_value=Obj(username="test_group")))
        self.context = Obj(args=[], bot=self.bot)
        self.message = Obj(reply_photo=AsyncMock(), reply_text=AsyncMock(), chat=Obj(type="private"), photo=True, reply_markup=None)
        self.user = Obj(id=15, username=None)
        self.update = Obj(message=self.message, effective_user=self.user, effective_chat=self.message.chat)

    async def test_private(self):
        await main.cmd_start(self.update, self.context)
        self.message.reply_photo.assert_awaited_once()
        self.message.reply_text.assert_not_awaited()
        self.archive.assert_awaited_once()
        call = self.message.reply_photo.await_args
        self.assertTrue(call.kwargs["photo"].startswith(b"\xff\xd8"))
        self.assertLess(len(call.kwargs["caption"]), 180)
        terminal, actions, guide = call.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(guide[0].text, "Что умеет TRIADA?")
        self.assertEqual(guide[0].callback_data, "user_guide")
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
        menu = welcome.home_menu(await welcome.group_url(self.bot))
        self.assertIn("target=news_latest", menu.inline_keyboard[1][1].web_app.url)
        self.assertNotIn("sensitive", str(menu))
        self.assertNotIn("ТГ-группа", str(menu))
        self.assertNotIn("user_admin", str(menu))
        self.assertNotIn("user_admin", str(welcome.tools()))
        self.assertIn("user_admin", str(welcome.tools(True)))
        os.environ["TRIADA_GROUP_URL"] = "https://t.me/+explicit_link"
        self.assertEqual(await welcome.group_url(self.bot), os.environ["TRIADA_GROUP_URL"])

    async def test_guide_roundtrip(self):
        query = Obj(message=self.message, data="user_guide", from_user=self.user,
                    answer=AsyncMock(), edit_message_caption=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        await main.handle_callback(self.update, self.context)
        result = query.edit_message_caption.await_args.kwargs
        self.assertLess(len(result["caption"]), 500)
        for label in ("Бот", "ТГ-группа", "Терминал", "Что с NVDA?"):
            self.assertIn(label, result["caption"])
        terminal, actions, back = result["reply_markup"].inline_keyboard
        self.assertEqual(terminal[0].web_app.url, "https://example.org/app")
        self.assertEqual(actions[0].callback_data, "user_pulse_0")
        self.assertEqual(actions[1].url, "https://t.me/test_group")
        self.archive.assert_not_called()
        query.data = back[0].callback_data
        await main.handle_callback(self.update, self.context)
        self.assertIn("user_guide", str(query.edit_message_caption.await_args))
        self.message.reply_text.assert_not_awaited()

    async def test_guide_text_fallback(self):
        self.message.photo = False
        self.bot.get_chat.side_effect = TimeoutError
        self.update.callback_query = Obj(message=self.message, data="user_guide", from_user=self.user,
                                         answer=AsyncMock(), edit_message_text=AsyncMock())
        await main.handle_callback(self.update, self.context)
        call = self.update.callback_query.edit_message_text.await_args
        self.assertEqual(call.args[0], welcome.GUIDE)
        self.assertNotIn("t.me/", str(call.kwargs["reply_markup"]))
        self.assertIn("user_home", str(call.kwargs["reply_markup"]))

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

    async def test_personal_brief_and_pulse(self):
        rows = [self.story("Рынок"), self.story("Избранное"), self.story("Позиция", "medium")]
        rows[1]["analysis"]["ticker"] = "MSFT"
        rows[1]["published_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        rows[2]["analysis"]["ticker"] = "NVDA"
        self.positions.return_value = [{"ticker": "NVDA", "quantity": 98765}]
        self.watching.return_value = ["MSFT"]
        self.archive.return_value = rows
        await main.cmd_start(self.update, self.context)
        caption = self.message.reply_photo.await_args.kwargs["caption"]
        keyboard = self.message.reply_photo.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([len(row) for row in keyboard], [1, 2, 1])
        self.assertEqual(keyboard[0][0].text, "NVDA в терминале")
        self.assertIn("target=asset_NVDA", keyboard[0][0].web_app.url)
        self.assertEqual(keyboard[1][1].url, "https://t.me/test_group")
        self.assertIn("Позиция", caption)
        self.assertIn("Что с NVDA?", caption)
        self.assertNotIn("98765", caption)
        self.positions.assert_awaited_once_with(self.user.id)
        self.assertIn("Позиция", (await welcome.pulse(0, user_id=self.user.id))[0])
        self.positions.side_effect = TimeoutError
        self.assertIn("Избранное", (await welcome.landing(self.bot, 20))[0])
        self.watching.return_value = []
        self.assertIn("Рынок", (await welcome.landing(self.bot, 21))[0])
        self.archive.side_effect = TimeoutError
        self.assertEqual((await welcome.landing(self.bot, 21))[0], welcome.INTRO)

    async def test_contextual_buttons(self):
        story = self.story()
        story["analysis"].pop("ticker")
        self.archive.return_value = [story]
        text, menu = await welcome.landing(self.bot, self.user.id)
        self.assertNotIn("NVDA", text)
        self.assertEqual(menu.inline_keyboard[0][0].text, "Открыть терминал")
        self.assertEqual(welcome.terminal_button("EURUSD=X").text, "EUR/USD в терминале")
        self.assertIn("asset_EURUSD%3DX", welcome.terminal_button("EURUSD=X").web_app.url)
        self.archive.return_value = [self.story(str(i)) for i in range(5)]
        for index in (0, 2, 4):
            _, menu = await welcome.pulse(index, "https://t.me/test_group")
            prev, nxt = menu.inline_keyboard[-2]
            self.assertEqual(prev.callback_data, f"user_pulse_{(index-1)%5}")
            self.assertEqual(nxt.callback_data, f"user_pulse_{(index+1)%5}")
            self.assertEqual(menu.inline_keyboard[-1][-1].url, "https://t.me/test_group")

    async def test_question(self):
        from modules import market_questions as q
        self.assertEqual(q.requested_symbol("Почему сегодня падает NVIDIA?"), "NVDA")
        self.assertEqual(q.requested_symbol("Что с NVDA и AAPL?"), "")
        self.assertEqual(q.requested_symbol("AAPL"), "")
        now = datetime.now(timezone.utc)
        bars = [{"session_date": (now - timedelta(days=1)).date().isoformat(), "close": 100},
                {"session_date": now.date().isoformat(), "close": 101}]
        data = {"source": "A&B", "interval": "1d", "bars": bars}
        self.archive.return_value = [self.story()]
        with patch.object(q.miniapp_market, "terminal_history", return_value=data):
            self.assertTrue(await q.answer(self.message, "Что с NVIDIA?"))
            text = self.message.reply_text.await_args.args[0]
            self.assertIn("+1,00%", text)
            self.assertIn("A&amp;B", text)
            self.assertNotIn("Новости", text)
            self.assertNotIn(r"\n", text)
            self.assertIn("asset_NVDA", str(self.message.reply_text.await_args))
            await q.answer(self.message, "Что с Apple?")
            self.assertIn("не установлена", self.message.reply_text.await_args.args[0])
            bars[-1]["session_date"] = "2001-01-01"
            self.assertIn("недоступно", await q.movement("NVDA"))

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
