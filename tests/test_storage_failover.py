"""Integration suite using local PostgreSQL and Redis over Unix sockets."""
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

try:
    import pgserver
    import psycopg
    import redislite
except ImportError:
    raise unittest.SkipTest("Install pgserver and redislite to run local failover integration tests")

from modules import db_compat, failover, storage
from modules.redis_backup import BackupUnavailable


class StorageFailoverTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.server = pgserver.get_server(cls.root / "pg")
        cls.redis = redislite.Redis(str(cls.root / "redis.db"), decode_responses=True)

    @classmethod
    def tearDownClass(cls):
        cls.redis.shutdown()
        cls.server.cleanup()
        cls.temp.cleanup()

    async def asyncSetUp(self):
        # A fresh database for every scenario, never use a supplied production DSN.
        import uuid
        name = "test_" + uuid.uuid4().hex
        with psycopg.connect(self.server.get_uri(), autocommit=True) as pg:
            pg.execute("CREATE DATABASE " + name)
        self.dsn = self.server.get_uri(name)
        self.enterContext(patch.object(db_compat, "DATABASE_URL", self.dsn))
        self.enterContext(patch.dict("os.environ", UPSTASH_REDIS_REST_URL="https://unused.invalid",
                                     UPSTASH_REDIS_REST_TOKEN="local-test"))
        async def command(args):
            return self.redis.execute_command(*args)
        self.enterContext(patch.object(failover, "redis_command", command))
        self.reset_worker()
        await storage.init_db()

    def reset_worker(self):
        failover.primary_down_until = 0
        failover.initialized = False
        failover.modes = {}
        failover.fenced.clear()
        failover.pending_refresh.clear()
        failover.unconfirmed.clear()

    @contextmanager
    def outage(self, error=None):
        with patch.object(db_compat._PostgresConnection, "__aenter__",
                          side_effect=error or psycopg.OperationalError("isolated outage")):
            yield

    async def test_cold_start_runtime_outage_restart_and_replay(self):
        await storage.add_to_portfolio(1, "ABC", 2, 3, operation_id="first")
        await storage.add_to_portfolio(1, "ABC", 2, 3, operation_id="first")
        await storage.add_to_watchlist(2, "XYZ")
        with self.outage(psycopg.errors.InsufficientResources("quota")):
            await storage.add_to_portfolio(1, "ABC", 4, 6, operation_id="second")
            self.reset_worker()
            await storage.init_db()
            await storage.add_to_portfolio(1, "ABC", 4, 6, operation_id="second")
            await storage.add_alert(2, "XYZ", 9, "above", operation_id="alert")
            self.assertEqual(await storage.get_portfolio(2), [])
            self.assertEqual(await storage.get_watchlist(1), [])
            self.assertEqual(await storage.get_watchlist(2), ["XYZ"])
            self.assertEqual((await storage.get_portfolio(1))[0]["quantity"], 6)
            ident = (await storage.get_user_alerts(2))[0]["id"]
            await storage.delete_alert(1, ident)
            self.assertEqual(await storage.get_user_alerts(1), [])
            await storage.archive_news_items([{"id":"local", "title":"Test item"}])
            self.assertEqual((await storage.get_pending_news())[0]["id"], "local")
        await storage.init_db()
        await storage.add_to_portfolio(1, "ABC", 4, 6, operation_id="second")
        self.assertEqual(await storage.get_portfolio(1),
                         [{"ticker":"ABC", "quantity":6, "avg_price":5}])
        self.assertEqual((await storage.get_user_alerts(2))[0]["id"], ident)
        self.assertEqual((await storage.get_pending_news())[0]["id"], "local")

    async def test_interrupted_after_pg_commit_before_redis_ack(self):
        with self.outage():
            await storage.add_alert(2, "XYZ", 9, "above")
        change = failover.change
        async def interrupt(table, token, **values):
            if values["phase"] == "clean":
                raise BackupUnavailable("lost reply")
            return await change(table, token, **values)
        with patch.object(failover, "change", interrupt), self.assertRaises(BackupUnavailable):
            await failover.sync("user_alerts")
        self.reset_worker()
        await storage.init_db()
        self.assertEqual(len(await storage.get_user_alerts(2)), 1)

    async def test_redis_outage_both_unavailable_then_primary_recovered(self):
        with patch.object(failover, "redis_command", side_effect=BackupUnavailable("quota")):
            await storage.add_to_portfolio(1, "ABC", 3, 5)
            self.assertEqual((await storage.get_portfolio(1))[0]["quantity"], 3)
            with self.outage(), self.assertRaises(BackupUnavailable):
                await storage.add_to_portfolio(1, "ABC", 1, 7)
        await storage.init_db()
        self.assertEqual((await storage.get_portfolio(1))[0]["quantity"], 3)

    async def test_conflict_retains_offline_image(self):
        await storage.add_to_portfolio(1, "ABC", 3, 5)
        with self.outage():
            await storage.remove_from_portfolio(1, "ABC")
        with psycopg.connect(self.dsn) as pg:
            pg.execute("UPDATE user_portfolios SET quantity=7")
        await storage.init_db()
        self.assertEqual(failover.modes["user_portfolios"], "conflict")
        phase, work = await failover.fields("user_portfolios", "phase", "work")
        self.assertEqual(phase, "recovering")
        self.assertEqual(failover.unpack(work)["rows"], [])
        with psycopg.connect(self.dsn) as pg:
            self.assertEqual(pg.execute("SELECT quantity FROM user_portfolios").fetchone()[0], 7)

    async def test_no_checkpoint_and_bounded_capacity(self):
        self.redis.delete(failover.key("user_alerts"))
        with self.outage(), self.assertRaises(BackupUnavailable):
            await storage.get_user_alerts(1)
        await storage.init_db()
        with patch.object(failover, "MAX_ROWS", 1), self.outage():
            await storage.add_alert(1, "ABC", 3, "above")
            with self.assertRaises(BackupUnavailable):
                await storage.add_alert(1, "DEF", 3, "above")
            self.assertEqual(len(await storage.get_user_alerts(1)), 1)

    async def test_report_and_analytics_during_outage(self):
        with self.outage():
            self.assertFalse(await storage.is_published("abc"))
            await storage.mark_published("abc", "headline", "source", "", "test")
            await storage.mark_published("abc", "headline", "source", "", "test")
            self.assertEqual(await storage.get_recent_titles(), ["headline"])
            await storage.increment_stats()
            await storage.set_meta("marker", "one")
            await storage.save_recommendation("ABC", "example", "buy", 10)
            rows = await storage.get_unchecked_recommendations(older_than_hours=0)
            self.assertEqual(len(rows), 1)
            await storage.update_recommendation_result(rows[0]["id"], 11, True, 10)
            self.assertEqual((await storage.get_accuracy_stats())["correct"], 1)
        await storage.init_db()
        self.assertEqual(await storage.get_today_stats(), {"posts":1, "errors":0})
        self.assertEqual(await storage.get_meta("marker"), "one")
        self.assertEqual(await storage.get_recent_titles(), ["headline"])
        self.assertEqual((await storage.get_accuracy_stats())["correct"], 1)

    async def test_concurrent_offline_updates_preserve_both_users(self):
        import asyncio
        with self.outage():
            await storage.get_watchlist(100)
            await asyncio.gather(storage.add_to_watchlist(100, "AAA"),
                                 storage.add_to_watchlist(200, "BBB"))
        await storage.init_db()
        self.assertEqual(await storage.get_watchlist(100), ["AAA"])
        self.assertEqual(await storage.get_watchlist(200), ["BBB"])

    async def test_real_postgres_connection_refusal_and_monitor_notification(self):
        import asyncio
        # The database URL retains its namespace. Point libpq at an empty local
        # Unix socket directory for a real connection failure rather than a mock.
        broken = self.dsn.split("?")[0] + "?host=" + str(self.root)
        with patch.object(db_compat, "DATABASE_URL", broken):
            self.reset_worker()
            await storage.init_db()
            await storage.add_to_watchlist(9, "ABC")
        notices = []
        async def notify(message):
            notices.append(message)
        with patch.object(failover, "PROBE_SECONDS", 0):
            failover.primary_down_until = 1
            task = asyncio.create_task(failover.monitor(storage.initialize_primary, notify))
            try:
                async with asyncio.timeout(15):
                    while not (failover.initialized and failover.modes.get("postgres") == "primary"):
                        await asyncio.sleep(.1)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertTrue(any("нет связи" in event for event in notices))
        self.assertEqual(await storage.get_watchlist(9), ["ABC"])

    async def test_lost_primary_commit_reply_fences_offline_retry_until_reconciled(self):
        commit = psycopg.AsyncConnection.commit
        async def lose_reply(pg):
            await commit(pg)
            raise psycopg.OperationalError("lost commit response")
        with patch.object(psycopg.AsyncConnection, "commit", lose_reply):
            with self.assertRaises(BackupUnavailable):
                await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="same")
        self.reset_worker()
        with self.outage():
            await storage.init_db()
            with self.assertRaises(BackupUnavailable):
                await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="same")
        await storage.init_db()
        await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="same")
        self.assertEqual((await storage.get_portfolio(1))[0]["quantity"], 2)

    async def test_observed_capacity_and_warning(self):
        with patch.dict("os.environ", TRIADA_PG_STORAGE_BUDGET_BYTES="1",
                        TRIADA_REDIS_STORAGE_BUDGET_BYTES="1"):
            await failover.measure_capacity()
        for store in ("postgres", "redis"):
            self.assertGreater(failover.usage[store]["used_bytes"], 1)
            self.assertEqual(failover.modes[store + " capacity"], "capacity warning")
        self.assertIn("МиБ", failover.admin_summary())

    async def test_delete_and_recreate_same_unique_key(self):
        await storage.add_to_portfolio(1, "ABC", 2, 5)
        with self.outage():
            await storage.remove_from_portfolio(1, "ABC")
            await storage.add_to_portfolio(1, "ABC", 1, 7)
        await storage.init_db()
        self.assertEqual(await storage.get_portfolio(1),
                         [{"ticker": "ABC", "quantity": 1, "avg_price": 7}])

    async def test_upstash_rest_contract_over_local_tls(self):
        import ssl
        import subprocess
        import aiohttp
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from modules.redis_backup import BackupLimit, redis_command

        cert, key = self.root / "test.pem", self.root / "test.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        client_tls = ssl.create_default_context(cafile=str(cert))
        limit = False

        async def handler(request):
            if request.headers.get("Authorization") != "Bearer local-test":
                return web.Response(status=401)
            if limit:
                return web.json_response({"error": "quota exceeded"}, status=429)
            command = await request.json()
            return web.json_response({"result": self.redis.execute_command(*command)})

        app = web.Application()
        app.router.add_post("/", handler)
        server = TestServer(app)
        await server.start_server(ssl=tls)
        self.addAsyncCleanup(server.close)
        session = aiohttp.ClientSession
        def local_session(**kwargs):
            return session(connector=aiohttp.TCPConnector(ssl=client_tls), **kwargs)
        with patch.dict("os.environ", UPSTASH_REDIS_REST_URL=str(server.make_url("/"))), \
             patch.object(aiohttp, "ClientSession", local_session), \
             patch.object(failover, "redis_command", redis_command):
            await storage.add_to_portfolio(77, "ABC", 1, 4)
            with self.outage():
                await storage.add_to_portfolio(77, "ABC", 2, 4)
                limit = True
                with self.assertRaises(BackupLimit):
                    await storage.add_to_portfolio(77, "ABC", 1, 4)
                limit = False
            await storage.init_db()
            self.assertEqual((await storage.get_portfolio(77))[0]["quantity"], 3)
