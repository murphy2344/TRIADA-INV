import json
import unittest
from unittest.mock import AsyncMock, patch

from modules import public_editions


class PublicEditionsTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_archive_preserves_published_legacy_edition(self):
        record = {"body": "COT", "published_at": "2026-12-11T19:00:00+00:00"}
        with patch.object(public_editions.storage, "get_news_page", new_callable=AsyncMock, return_value=([], None)), \
                patch.object(public_editions.storage, "get_meta", new_callable=AsyncMock,
                             return_value=json.dumps(record)) as load:
            rows, cursor = await public_editions.archive_page("COT_REPORT", limit=20)
        load.assert_awaited_once_with("public_edition:cot")
        self.assertEqual(rows[0]["summary"], "COT")
        self.assertEqual(rows[0]["analysis"], {"edition": "COT_REPORT"})
        self.assertIsNone(cursor)

    async def test_archive_takes_priority_over_legacy(self):
        story = {"summary": "New", "published_at": "2026-12-12T19:00:00+00:00"}
        with patch.object(public_editions.storage, "get_news_page", new_callable=AsyncMock, return_value=([story], None)), \
                patch.object(public_editions.storage, "get_meta", new_callable=AsyncMock) as load:
            rows, _ = await public_editions.archive_page("COT_REPORT", limit=1)
        self.assertEqual(rows, [story])
        load.assert_not_awaited()

    async def test_missing_and_invalid_records(self):
        with patch.object(public_editions.storage, "get_news_page", new_callable=AsyncMock, return_value=([], None)), \
                patch.object(public_editions.storage, "get_meta", new_callable=AsyncMock, return_value="{invalid"):
            result = await public_editions.latest()
        self.assertEqual(len(result), len(public_editions.EDITIONS))
        self.assertTrue(all(item["body"] is None for item in result))
