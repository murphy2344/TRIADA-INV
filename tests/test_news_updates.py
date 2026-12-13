import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from modules import news_updates, pipeline


class NewsUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_publication_signal_wakes_long_poll_before_heartbeat(self):
        revision = news_updates.revision()
        listener = asyncio.create_task(asyncio.to_thread(news_updates.wait_for_update, revision))
        await asyncio.sleep(.025)
        self.assertFalse(listener.done())
        news_updates.published()
        updated = await asyncio.wait_for(listener, timeout=.5)
        self.assertNotEqual(updated, revision)
        self.assertEqual(news_updates.wait_for_update(updated, timeout=0), updated)

    async def test_prepare_does_not_notify_before_confirmed_archive(self):
        with patch.object(pipeline.storage, "update_news_processing", new_callable=AsyncMock) as store:
            initial = news_updates.revision()
            await pipeline._set_news_state("story", "ready_to_publish", post_type="BREAKING")
            self.assertEqual(news_updates.revision(), initial)
            await pipeline._set_news_state("story", "published", post_type="BREAKING")
            self.assertNotEqual(news_updates.revision(), initial)
            store.assert_awaited_with("story", "published", analysis=None, post_type="BREAKING")

    async def test_missing_archive_row_does_not_notify(self):
        with patch.object(pipeline.storage, "update_news_processing", return_value=False):
            initial = news_updates.revision()
            archived = await pipeline._set_news_state("missing", "published", post_type="BREAKING")
            self.assertFalse(archived)
            self.assertEqual(news_updates.revision(), initial)

    def test_capacity_rejects_excess_waiters_then_recovers(self):
        import concurrent.futures
        import threading

        entered = threading.Event()
        real_condition = news_updates._changed
        arrivals = 0

        def wait(predicate, timeout):
            nonlocal arrivals
            arrivals += 1
            if arrivals == 16:
                entered.set()
            return real_wait(predicate, timeout)

        old_revision = news_updates.revision()
        real_wait = real_condition.wait_for
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as workers, patch.object(real_condition, "wait_for", side_effect=wait):
            listeners = [workers.submit(news_updates.wait_for_update, old_revision, 3) for _ in range(16)]
            self.assertTrue(entered.wait(2))
            with self.assertRaises(news_updates.NewsUpdatesBusy):
                news_updates.wait_for_update(old_revision, .1)
            news_updates.published()
            self.assertTrue(all(future.result(timeout=2) != old_revision for future in listeners))
        current = news_updates.revision()
        self.assertEqual(news_updates.wait_for_update(current, 0), current)
