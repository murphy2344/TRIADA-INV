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
        # Match the Upstash REST response ("OK" or null). redis-py normally
        # converts successful SET replies into Python booleans.
        cls.redis.set_response_callback("SET", lambda reply, **options: reply)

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
        await storage.add_to_portfolio(1, "ABC", 3, 5)
        with patch.object(failover, "redis_command", side_effect=BackupUnavailable("quota")):
            with self.assertRaises(BackupUnavailable):
                await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="retry")
            with self.outage(), self.assertRaises(BackupUnavailable):
                await storage.add_to_portfolio(1, "ABC", 1, 7)
        with psycopg.connect(self.dsn) as pg:
            self.assertEqual(pg.execute("SELECT quantity FROM user_portfolios").fetchone()[0], 3)
            self.assertEqual(pg.execute("SELECT count(*) FROM triada_storage_receipts").fetchone()[0], 0)
        self.reset_worker()
        with self.outage():
            await storage.init_db()
            await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="retry")
        await storage.init_db()
        await storage.add_to_portfolio(1, "ABC", 2, 5, operation_id="retry")
        self.assertEqual((await storage.get_portfolio(1))[0]["quantity"], 5)

    async def test_second_worker_observes_acknowledged_offline_state(self):
        with self.outage():
            await storage.set_meta("item", "offline")
        # An independently running worker has no local outage/fence flags.
        self.reset_worker()
        failover.initialized = True
        self.assertEqual(await storage.get_meta("item"), "offline")
        with self.outage():
            await storage.set_meta("item", "offline again")
        self.reset_worker()
        failover.initialized = True
        await storage.set_meta("item", "online")
        self.assertEqual(await storage.get_meta("item"), "online")
        await failover.sync("bot_meta")
        self.assertEqual(await failover.fields("bot_meta", "phase"), ["clean"])

    async def test_older_refresh_cannot_publish_after_later_commit(self):
        import asyncio
        await storage.set_meta("item", "first")
        paused = asyncio.Event()
        resume = asyncio.Event()
        change = failover.change

        async def pause_before_publish(table, token, **values):
            if values["phase"] == "clean":
                paused.set()
                await resume.wait()
            return await change(table, token, **values)

        with patch.object(failover, "change", pause_before_publish):
            async with asyncio.timeout(10):
                async with asyncio.TaskGroup() as group:
                    task = group.create_task(failover.refresh("bot_meta"))
                    await paused.wait()
                    try:
                        await storage.set_meta("item", "second")
                    finally:
                        resume.set()
                await task
        with self.outage(), self.assertRaises(BackupUnavailable):
            await storage.get_meta("item")
        await storage.init_db()
        with self.outage():
            self.assertEqual(await storage.get_meta("item"), "second")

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

    async def test_recommendation_backup_counts_values_and_preserves_every_row(self):
        async with await psycopg.AsyncConnection.connect(self.dsn) as pg:
            await pg.execute("""INSERT INTO recommendations(ticker, subject)
                                SELECT 'ABC', 'Проверка ' || n FROM generate_series(1, 200) AS n""")
            cur = await pg.execute("SELECT sum(octet_length(row_to_json(t)::text)) FROM recommendations t")
            object_bytes = (await cur.fetchone())[0]
            with patch.object(failover, "MAX_BYTES", int(object_bytes) - 1):
                image = await failover.checkpoint(pg, "recommendations")
                restored = failover.unpack(failover.pack(image))
                self.assertEqual(len(restored["rows"]), 200)
                offset = restored["columns"].index("subject")
                self.assertEqual({row[offset] for row in restored["rows"]},
                                 {f"Проверка {n}" for n in range(1, 201)})
            with patch.object(failover, "MAX_BYTES", 128), self.assertRaises(BackupUnavailable):
                await failover.checkpoint(pg, "recommendations")

    async def test_public_scoring_survives_failover(self):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        await storage.save_recommendation("NVDA", "priced", "long", 100, confidence=.8,
                                          quote_end=stamp, quote_identity="NVDA/NMS/USD/EQUITY")
        rec, = await storage.get_recent_recommendations(verified_only=True)
        self.assertEqual(rec["quality"], "pending")
        self.assertEqual(await storage.get_unchecked_recommendations(), [])
        await storage.update_recommendation_result(rec["id"], 102, True, 2, evaluated_at=stamp,
                                                  evaluation={"net_pnl_percent":1.8,"round_trip_cost_bps":20})
        await storage.save_recommendation("CL=F", "unmatched", "short", None)
        async def verify():
            stats = await storage.get_accuracy_stats(verified_only=True, fixed_horizon=True)
            self.assertEqual((stats["total"], stats["excluded"], stats["pending"]), (1, 1, 0))
            self.assertEqual(stats["evidence"]["median_net"], 1.8)
            self.assertEqual((await storage.get_track_record_by_category(verified_only=True))[0]["count"], 1)
        await verify()
        # This table is checkpointed in the background. A partial checkpoint
        # must fail closed rather than serving an older or mixed cohort.
        with self.outage(), self.assertRaises(BackupUnavailable):
            await verify()
        failover.primary_down_until = 0
        await failover.refresh("recommendations")
        self.assertEqual(await failover.fields("recommendations", "phase"), ["clean"])
        with self.outage():
            await verify()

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

    async def test_legacy_recommendations_checkpoint_reconciles_after_schema_upgrade(self):
        table = "recommendations"
        token, blob = await failover.fields(table, "token", "base")
        old = failover.unpack(blob)
        from modules.track_record import EVALUATION_COLUMNS
        old["columns"] = [column for column in old["columns"] if column not in EVALUATION_COLUMNS]
        await failover.change(table, token, base=failover.pack(old))

        with self.outage():
            await storage.save_recommendation("NVDA", "legacy checkpoint", "long", 100)
            signal, = await storage.get_recent_recommendations()
            self.assertIsNone(signal["evaluated_at"])
            await storage.update_recommendation_result(
                signal["id"], 105, True, 5, evaluated_at="2025-01-02T13:00:00+00:00",
                evaluation={"benchmark_symbol": "SPY", "benchmark_start": "2025-01-02T11:00:00+00:00",
                            "benchmark_pnl_percent": 1.0, "matched_excess_percent": 4.0,
                            "round_trip_cost_bps": 20, "net_pnl_percent": 4.8},
            )

        await storage.init_db()
        result, = await storage.get_recent_recommendations()
        self.assertEqual(result["pnl_percent"], 5)
        self.assertIsNotNone(result["evaluated_at"])
        self.assertEqual(result["net_pnl_percent"], 4.8)
        self.assertEqual(result["benchmark_symbol"], "SPY")
        self.assertEqual((await storage.get_accuracy_stats(fixed_horizon=True))["correct"], 1)

    async def test_published_news_checkpoint_uses_recent_window(self):
        with psycopg.connect(self.dsn) as pg:
            pg.execute(
                "INSERT INTO published_news(news_id,title,published_at) "
                "VALUES ('old-item','old',now() - interval '10 days')"
            )
        await storage.mark_published("recent-item", "recent", "fixture", "", "test")
        await failover.refresh("published_news")

        phase, base = await failover.fields("published_news", "phase", "base")
        image = failover.unpack(base)
        news_id = image["columns"].index("news_id")
        backed_up = {row[news_id] for row in image["rows"]}
        self.assertEqual(phase, "clean")
        self.assertIn("recent-item", backed_up)
        self.assertNotIn("old-item", backed_up)

        with self.outage():
            self.assertTrue(await storage.is_published("recent-item"))
            self.assertFalse(await storage.is_published("old-item"))

    async def test_news_delivery_cursor_on_postgres(self):
        for day in ("10", "11"):
            await storage.archive_news_items([{
                "id": f"digest:HOURLY:{day}", "title": "Новости",
                "published_at": f"2026-12-{day}T08:00:00+00:00",
                "publication": {"headline_ru": "Новости", "edition": "HOURLY"},
            }])
        first, cursor = await storage.get_news_page(limit=1, by_delivery=True)
        second, cursor = await storage.get_news_page(limit=1, before=cursor, by_delivery=True)
        self.assertEqual([row["id"] for row in first + second], ["digest:HOURLY:11", "digest:HOURLY:10"])
        self.assertIsNotNone(first[0]["delivered_at"])
        self.assertIsNone(cursor)

    async def test_news_checkpoint_excludes_completed_analysis(self):
        await storage.archive_news_items([
            {"id": "pending-item", "title": "pending"},
            {"id": "completed-item", "title": "completed"},
        ])
        await storage.update_news_processing(
            "completed-item", "published", {"body": "large completed payload" * 1000}
        )
        await failover.refresh("news_items")

        phase, base = await failover.fields("news_items", "phase", "base")
        image = failover.unpack(base)
        news_id = image["columns"].index("news_id")
        backed_up = {row[news_id] for row in image["rows"]}
        self.assertEqual(phase, "clean")
        self.assertIn("pending-item", backed_up)
        self.assertNotIn("completed-item", backed_up)

        with self.outage():
            self.assertEqual([item["id"] for item in await storage.get_pending_news()],
                             ["pending-item"])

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

    async def test_worker_process_restarts_with_postgres_still_down(self):
        import asyncio
        import os
        import sys
        script = """
import asyncio
import os
import redis
from modules import failover, storage

async def command(args):
    return client.execute_command(*args)

async def main():
    await storage.init_db()
    if os.environ["STEP"] == "1":
        await storage.add_to_portfolio(29, "AAA", 1, 3, operation_id="first")
    else:
        assert (await storage.get_portfolio(29))[0]["quantity"] == 1
        await storage.add_to_portfolio(29, "AAA", 1, 3, operation_id="first")
        await storage.add_to_portfolio(29, "AAA", 1, 3, operation_id="second")
    os._exit(0)

client = redis.Redis(unix_socket_path=os.environ["TEST_SOCKET"], decode_responses=True)
failover.redis_command = command
asyncio.run(main())
"""
        for step in ("1", "2"):
            env = dict(os.environ, DATABASE_URL=self.dsn.split("?")[0] + "?host=" + str(self.root),
                       TEST_SOCKET=self.redis.socket_file, STEP=step)
            proc = await asyncio.create_subprocess_exec(sys.executable, "-c", script, env=env,
                                                      stderr=asyncio.subprocess.PIPE)
            _, stderr = await proc.communicate()
            self.assertEqual(proc.returncode, 0, stderr.decode())
        await storage.init_db()
        self.assertEqual((await storage.get_portfolio(29))[0]["quantity"], 2)

    async def test_breaking_pipeline_with_database_outage(self):
        from unittest.mock import AsyncMock
        from modules import dedup, pipeline
        from datetime import datetime, timezone
        item = {"id": "test-item", "title": "Synthetic integration fixture", "source": "fixture",
                "published_at": datetime.now(timezone.utc).isoformat()}
        send = AsyncMock(return_value=(True, None))
        with self.outage(), patch.object(dedup, "USE_REDIS", True), \
             patch.object(dedup, "_redis", failover.redis_command), \
             patch.object(pipeline.news_sources, "fetch_news", return_value=[item]), \
             patch.object(pipeline.news_sources, "fetch_breaking_news", side_effect=lambda _, pending: pending), \
             patch.object(pipeline.ai_analyzer, "analyze", return_value={"subject_en": "fixture", "impact_level": "high"}), \
             patch.object(pipeline, "_get_media", AsyncMock(return_value=None)), \
             patch.object(pipeline.telegram_sender, "send_photo_text_detailed", send):
            self.assertEqual(await pipeline.run_breaking(object()), 1)
            self.assertEqual(await pipeline.run_breaking(object()), 0)
            send.assert_awaited_once()
        await storage.init_db()
        self.assertTrue(await storage.is_published("test-item"))
        self.assertEqual((await storage.get_today_stats())["posts"], 1)

    async def test_poller_waits_for_redis_and_stops_if_lease_transfers(self):
        import asyncio
        from modules import dedup, redis_backup
        from unittest.mock import Mock
        clock = Mock(wraps=asyncio)
        async def fast_sleep(seconds):
            await asyncio.sleep(0)
        clock.sleep = fast_sleep
        commands = []
        async def command(args):
            commands.append(args[0])
            if len(commands) == 1:
                raise BackupUnavailable("Redis unavailable")
            return self.redis.execute_command(*args)
        async def release(name, owner):
            await command(["EVAL", "if redis.call('GET',KEYS[1]) == ARGV[1] then "
                           "return redis.call('DEL',KEYS[1]) end", 1, "triada:lock:"+name, owner])
        async def worker():
            async with dedup.polling_lease():
                self.redis.set("triada:lock:telegram_polling", "next-worker")
                await asyncio.Event().wait()
        clock.current_task = asyncio.current_task
        clock.get_running_loop = asyncio.get_running_loop
        clock.create_task = asyncio.create_task
        clock.CancelledError = asyncio.CancelledError
        with patch.object(dedup, "USE_REDIS", True), patch.object(dedup, "asyncio", clock), \
             patch.object(redis_backup, "redis_command", command), patch.object(dedup, "release_lock", release):
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.create_task(worker()), timeout=3)
        self.assertEqual(commands[:3], ["SET", "SET", "EVAL"])
        self.assertEqual(self.redis.get("triada:lock:telegram_polling"), "next-worker")
