import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

from modules import ai_analyzer as ai, pipeline, market_context, news_sources, critic


class NewsRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(ai._PROVIDER_COOLDOWNS, {}, clear=True))
        self.enterContext(patch.object(ai, 'GROQ_API_KEY', 'fixture'))
        self.enterContext(patch.object(ai, 'GEMINI_API_KEY', 'fixture'))
        self.enterContext(patch.object(pipeline, '_archive_news_items', AsyncMock(return_value=True)))
        self.state = self.enterContext(patch.object(pipeline, '_set_news_state', AsyncMock(return_value=True)))
        self.enterContext(patch.object(pipeline.dedup, 'is_duplicate', AsyncMock(return_value=False)))

    def test_quota_hints_and_earliest_recovery(self):
        with patch.object(ai.time, "monotonic", return_value=100):
            for provider, model in ai._providers():
                ai._set_provider_cooldown(provider, model, Exception("Please try again in 14m2.5s."), "429")
            self.assertEqual(ai.pause_seconds(), 843)
            with self.assertRaises(ai.AnalysisDeferred):
                ai.analyze("Central bank update", queued=True)
        with patch.object(ai.time, "monotonic", return_value=944):
            self.assertEqual(ai.pause_seconds(), 0)
        err = Exception()
        err.response = SimpleNamespace(headers={"Retry-After": "42"})
        self.assertEqual(ai._retry_delay(err), 42)
        err.response = SimpleNamespace(headers={}, json=lambda: {"error":{"details":[{"retryDelay":"4.2s"}]}})
        self.assertEqual(ai._retry_delay(err), 5)

    def test_critic_obeys_shared_pause(self):
        with patch.object(critic, 'GEMINI_API_KEY', 'fixture'), patch.object(critic, 'GROQ_API_KEY', 'fixture'), \
             patch.object(ai, '_provider_is_cooling_down', return_value=True), \
             patch.object(critic, 'Groq') as groq, patch.object(critic, '_review_with_gemini') as gemini:
            self.assertIsNone(critic.review('test', 'neutral', 'test'))
            groq.assert_not_called()
            gemini.assert_not_called()

    async def test_paused_queue_does_not_spend_retries(self):
        with patch.object(ai, 'pause_seconds', return_value=300), patch.object(ai, 'analyze') as analyze:
            await asyncio.gather(*(pipeline._publish_breaking_item(None, {"id":str(i), "title":"Market news"})
                                   for i in range(100)))
            analyze.assert_not_called()
            self.state.assert_not_called()
            self.assertFalse(pipeline._active_stories)

    async def test_recovered_older_story_never_triggers_fresh_alert(self):
        stamp = (datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()
        items = [dict(id=str(i), title="Fed decision", published_at=stamp, retry_count=1) for i in range(4)]
        with patch.object(news_sources, "fetch_news", return_value=[]), \
             patch.object(pipeline.storage, "get_pending_news", AsyncMock(return_value=items)), \
             patch.object(ai, "analyze", return_value=dict(impact_level="high", title="Решение ФРС")) as analyze, \
             patch.object(pipeline.telegram_sender, "send_photo_text_detailed", AsyncMock()) as send:
            self.assertEqual(await pipeline.run_breaking(None), 0)
            send.assert_not_awaited()
            analyze.assert_called_once()
            self.assertEqual(self.state.await_args.args[1], "analyzed")
            self.assertEqual(self.state.await_args.args[2]["_source_at"], stamp)

    async def test_concurrent_same_story_charged_once(self):
        with patch.object(ai, "analyze", return_value=None) as analyze:
            await asyncio.gather(*(pipeline._publish_breaking_item(None, dict(id="story", title="Oil"))
                                   for _ in range(100)))
            analyze.assert_called_once()
            self.state.assert_awaited_once_with("story", "failed")

    def test_ranking(self):
        items = [dict(title=x) for x in ("Forward looking statements", "Quarterly earnings", "ECB rate cut")]
        result = news_sources.fetch_breaking_news(3, items)
        self.assertEqual(result, items[::-1])
        self.assertTrue(ai.routine_roundup("Acme Q3 earnings call transcript"))
        self.assertFalse(ai.routine_roundup("Acme withdraws earnings guidance"))

    def test_same_sessions_only(self):
        def row(symbol, delta, start="2026-12-11"):
            return dict(ticker=symbol, change_pct=delta, previous_date=start, observed_date="2026-12-14")
        sp = row("^GSPC", -1.0)
        self.assertFalse(market_context.observations([sp, row("^IXIC", 1, "2026-12-10")]))
        text = market_context.observations([sp, row("^IXIC", -1.4), row("^VIX", 2)])
        self.assertIn("отстал", text)
        self.assertIn("0.40 п.п.", text)
        self.assertIn("повысилась", text)
        self.assertNotIn("VIX", market_context.observations([sp, row("^VIX", float("nan"))]))
