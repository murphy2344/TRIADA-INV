import json
import unittest
from unittest.mock import AsyncMock, patch

from modules import public_editions


class PublicEditionsTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_uses_plain_text(self):
        with patch.object(public_editions.storage, "set_meta", new_callable=AsyncMock) as store:
            await public_editions.save("pulse", "<b>SPX</b> 100")
            key, raw = store.await_args.args
            self.assertEqual(key, "public_edition:pulse")
            self.assertEqual(json.loads(raw)["body"], "SPX 100")

    async def test_unknown_kind_not_written(self):
        with patch.object(public_editions.storage, "set_meta", new_callable=AsyncMock) as store:
            await public_editions.save("private", "secret")
            store.assert_not_awaited()

    async def test_missing_and_invalid_records(self):
        with patch.object(public_editions.storage, "get_meta", new_callable=AsyncMock, return_value="{invalid"):
            result = await public_editions.latest()
            self.assertEqual(len(result), len(public_editions.EDITIONS))
            self.assertTrue(all(item["body"] is None for item in result))

    async def test_archive_failure_does_not_break_publication(self):
        with patch.object(public_editions.storage, "set_meta", new_callable=AsyncMock, side_effect=RuntimeError):
            await public_editions.save("cot", "Report")
