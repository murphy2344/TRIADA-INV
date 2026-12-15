import unittest
from unittest.mock import AsyncMock, patch
from modules import editorial, pipeline, telegram_sender


class CompactPosts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.items = [dict(title=f"Событие {i}", summary="Суть материала", impact_text="Влияние на спрос",
                           _source=f"Издание {i}", _url=f"https://example.org/{i}?a=1&b=2",
                           affected_assets=["TEST"], impact_level="medium") for i in range(1, 6)]

    def test_breaking_folds_all_details_even_without_scenario(self):
        for scenario in ("", "Возможный сценарий"):
            story = dict(self.items[0], scenario=scenario, source_reliability="partial", watch="Динамика спроса")
            text = editorial.breaking(story, "Издание", "https://example.org")
            head, rest = text.split("<blockquote expandable>")
            quote, footer = rest.split("</blockquote>")
            self.assertIn("Событие 1", head)
            self.assertIn("частично", head)
            for value in ("Суть материала", "Влияние на спрос", "Динамика спроса", "TEST", scenario):
                self.assertIn(value, quote)
            self.assertIn(">Издание</a>", footer)

    async def test_all_editions_fold_once_keep_links_and_archive(self):
        for kind in ("HOURLY", "MORNING", "EVENING", "WEEKLY", "MONTHLY"):
            count = 5 if kind in ("WEEKLY", "MONTHLY") else 4
            bot = AsyncMock()
            with patch.object(pipeline.edition_selection, "select", AsyncMock(return_value=self.items[:count])), \
                 patch.object(pipeline.news_sources, "fetch_news", return_value=[]), \
                 patch.object(pipeline.storage, "get_pending_news", AsyncMock(return_value=[])), \
                 patch.object(pipeline.storage, "get_accuracy_stats", AsyncMock(return_value={})), \
                 patch.object(pipeline.storage, "increment_stats", AsyncMock()), \
                 patch.object(pipeline, "_get_fear_greed", AsyncMock(return_value="")), \
                 patch.object(pipeline, "_edition_media", AsyncMock(return_value=(b"photo", "Обзор"))), \
                 patch.object(pipeline, "_topic_kwargs_for_analyses", return_value={"chat_id":"1"}), \
                 patch.object(pipeline, "_archive_digest", AsyncMock()) as archive, \
                 patch.object(pipeline, "_persist_analysis_results", AsyncMock()), \
                 patch.object(pipeline, "_mark_digest_items", AsyncMock()), \
                 patch.object(pipeline.dedup, "is_duplicate", AsyncMock(return_value=False)), \
                 patch.object(pipeline.dedup, "is_duplicate_event", AsyncMock(return_value=False)), \
                 patch.object(pipeline.dedup, "mark_event_published", AsyncMock()), \
                 patch("modules.market_snapshot.fetch_market_snapshot", AsyncMock(return_value={})), \
                 patch("modules.market_screener.scan_top_movers", AsyncMock(return_value={})):
                for item in self.items:
                    item.update(_news_id=item["title"], _raw_title=item["title"])
                self.assertEqual(await pipeline._run_edition(bot, kind), 1)
            bot.send_message.assert_awaited_once()
            text = bot.send_message.await_args.kwargs["text"]
            self.assertEqual(text.count("<blockquote expandable>"), 1)
            quote, footer = text.split("</blockquote>")
            self.assertEqual(quote.count("Суть материала"), count)
            self.assertNotIn("<a ", quote)
            self.assertEqual(footer.count("<a "), count)
            self.assertIn("?a=1&amp;b=2", footer)
            self.assertNotIn("<blockquote", archive.await_args.args[2])

    async def test_large_edition_closes_each_message(self):
        bot = AsyncMock()
        text = "\n\n".join(f"<b>{i:02} / Заголовок</b>\n" + "🟠"*1200 for i in range(1, 3))
        await telegram_sender.send_two_messages(bot, b"photo", "Обзор", text, "1", compact=True)
        self.assertEqual(bot.send_message.await_count, 2)
        for call in bot.send_message.await_args_list:
            chunk = call.kwargs["text"]
            self.assertTrue(chunk.startswith("<blockquote expandable>"))
            self.assertTrue(chunk.endswith("</blockquote>"))

    def test_long_report_and_existing_quote(self):
        text = "<b>Отчёт</b>\n" + "<code>ABC</code>\n"*8
        compact = editorial.compact_report(text)
        self.assertTrue(compact.startswith("<b>Отчёт</b>\n<blockquote expandable>"))
        self.assertNotIn("<code>", compact)
        self.assertEqual(editorial.compact_report(compact), compact)
