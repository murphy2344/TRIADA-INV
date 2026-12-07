import unittest
from unittest.mock import AsyncMock
from modules.redis_backup import RedisBackup, BackupUnavailable


class BackupTests(unittest.IsolatedAsyncioTestCase):
    async def test_append(self):
        command = AsyncMock(return_value=1)
        backup = RedisBackup(command)
        self.assertEqual(await backup.append("watchlist.add", {"ticker": "AAPL"}, "abc"), "abc")
        self.assertEqual(command.call_args.args[0][0], "EVAL")

    async def test_retry(self):
        backup = RedisBackup(AsyncMock(return_value=0))
        self.assertEqual(await backup.append("watchlist.add", {}, "abc"), "abc")

    async def test_conflict(self):
        backup = RedisBackup(AsyncMock(return_value=-1))
        with self.assertRaises(BackupUnavailable):
            await backup.append("watchlist.add", {}, "abc")

    async def test_transport_failure(self):
        backup = RedisBackup(AsyncMock(side_effect=BackupUnavailable("offline")))
        with self.assertRaises(BackupUnavailable):
            await backup.append("watchlist.add", {}, "abc")
