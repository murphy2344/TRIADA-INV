import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone

from modules import ops_events as events, operations as ops, ops_resources as res
from modules import scheduler, telegram_sender


class Resources(unittest.TestCase):
    def test_usage_thresholds_and_missing_ceiling(self):
        for used, level in [(0,0), (69.99,0), (70,1), (89.99,1), (90,2), (100,3), (110,3)]:
            issues, rows = {}, []
            res.metric(rows, issues, {}, 0, "test", used, 100)
            self.assertEqual(issues["test"][0], level)
            self.assertNotIn("остаток -", rows[0])
        issues, rows = {}, []
        res.metric(rows, issues, {}, 0, "test", 42, 0)
        self.assertIn("лимит н/д", rows[0])
        self.assertFalse(issues)

    def test_growth_enough_history_then_reset(self):
        history = {}
        for hour in range(6):
            eta, _ = res.project_resource(history,"CU",hour*3600, hour*2, 100, "dec")
            self.assertIsNone(eta)
        eta, _ = res.project_resource(history,"CU",21600,12,100,"dec")
        self.assertAlmostEqual(eta, 50*3600)
        self.assertTrue(res.project_resource(history,"CU",25200,22,100,"dec")[1])
        self.assertIsNone(res.project_resource(history,"CU",28800,24,100,"dec",30000)[0])
        self.assertIsNone(res.project_resource(history,"CU",32400,27,100,"jan")[0])
        self.assertIsNone(res.project_resource(history,"CU",36000,1,100,"jan")[0])
        self.assertEqual(len(history["CU"]["samples"]),1)

    def test_no_repeat_on_fluctuation_unknown_or_restart(self):
        current, alerts = ops.transition({}, {"База":(1,"70%")}, 1)
        self.assertEqual(len(alerts),1)
        current, alerts = ops.transition(json.loads(json.dumps(current)), {"База":(1,"75%")},2)
        self.assertFalse(alerts)
        current, alerts = ops.transition(current, {},3)
        self.assertFalse(alerts)
        self.assertIn("База",current)
        current, alerts = ops.transition(current, {"База":(2,"91%")},4)
        self.assertEqual(alerts[0][0],2)
        current, alerts = ops.transition(current, {"База":(1,"88%")},5)
        self.assertFalse(alerts)
        current, alerts = ops.transition(current, {"База":(2,"94%")},6)
        self.assertFalse(alerts)
        current, alerts = ops.transition(current, {"База":(3,"100%")},7)
        self.assertEqual(alerts[0][0],3)
        current, alerts = ops.transition(current, {"База":(3,"100%")},7+ops.REMINDER)
        self.assertEqual(len(alerts),1)
        current, alerts = ops.transition(current, {"База":(0,"30%")},9+ops.REMINDER)
        self.assertEqual(alerts[0][0],0)
        self.assertFalse(current)

    def test_report_html_is_bounded(self):
        text = ops.render("Запуск","A&B",[("Отчёт",["<логи>"]*3000)])
        self.assertIn("&lt;логи&gt;",text)
        self.assertLessEqual(len(text.encode("utf-16-le")),8192)
        self.assertTrue(text.endswith("</blockquote>"))


    def test_startup_compact_actual_resource_observations(self):
        issues = {"PostgreSQL": (0, "доступен"), "Upstash Redis": (0, "доступен"),
                  "Render · веб-сервис": (0, "доступен"), "Telegram · группа": (0, "права администратора"),
                  "Темы": (0, "проверено 5 из 5"), "Планировщик": (0, "26 из 26"),
                  "Хранилище": (0, "основная база")}
        core = [k + " · " + v[1] for k, v in issues.items()]
        core.append("Сегодня · публикаций 38, ошибок 0")
        rows = ["База приложения · 57.96 МиБ · лимит н/д",
                "Память Redis · 0.51 МиБ / 64 МиБ · остаток 63.49 МиБ · 0.7%",
                "ОЗУ контейнера · 120.68 МиБ / 512 МиБ · остаток 391.32 МиБ · 23.5%",
                "CPU контейнера · нет данных / 0.15 яд.",
                "Neon · вычисления · нет данных · лимит н/д",
                "Neon · трафик · нет данных · лимит н/д"]
        providers = ["Neon API · доступ не настроен", "Upstash API · доступ не настроен",
                     "Upstash · лимиты · доступ не настроен", "Render API · доступ не настроен",
                     "Groq · каталог · доступен", "Gemini · каталог · доступен",
                     "Нет наблюдений · " + ", ".join(ops.EXTERNAL)]
        text = ops.render_startup(0, {}, issues, core, rows, providers)
        self.assertIn("PostgreSQL, Redis, Render — доступны", text)
        self.assertIn("Telegram · 5 из 5 тем", text)
        self.assertIn("Планировщик · 26 из 26 задач", text)
        self.assertIn("Redis · 0.51/64 МиБ · 0.7% · остаток 63.49 МиБ", text)
        self.assertIn("PostgreSQL · 57.96 МиБ · лимит неизвестен", text)
        self.assertIn("API управления не настроены: Neon, Upstash, Render", text)
        self.assertNotIn("CPU контейнера", text)
        self.assertNotIn("Нет наблюдений", text)
        self.assertNotIn("<blockquote", text)
        self.assertLess(len(text.encode("utf-16-le")), 1800)

    def test_startup_reports_real_incident_and_neon_quota(self):
        problems = {"PostgreSQL": {"level": 2, "detail": "<нет ответа>"},
                    "Neon · вычисления": {"level": 1, "detail": "90 CU·ч"}}
        rows = ["Neon · вычисления · 90 CU·ч / 100 CU·ч (бюджет) · остаток 10 CU·ч · 90%",
                "Neon · трафик · 2 ГиБ / 5 ГиБ (бюджет) · остаток 3 ГиБ · 40%"]
        msg = ops.render_startup(0, problems, {"Upstash Redis": (0, "доступен"),
                                 "PostgreSQL": (2, "нет ответа")}, [], rows, [])
        self.assertIn("Открытых инцидентов: 2", msg)
        self.assertIn("Redis — доступен", msg)
        self.assertNotIn("PostgreSQL, Redis", msg)
        self.assertIn("Критично · PostgreSQL — &lt;нет ответа&gt;", msg)
        self.assertIn("Neon · вычисления · 90/100 CU·ч (бюджет) · 90% · остаток 10 CU·ч", msg)
        self.assertNotIn("сбоев нет", msg)

    def test_neon_units_and_upstash_month(self):
        rows, issues = [], {}
        data = {"Neon API": (True, {"compute_time_seconds": 32400, "data_transfer_bytes":0}),
                "Upstash API": (True, {"total_monthly_requests": 75})}
        with patch.dict(os.environ, {"TRIADA_NEON_CU_HOURS":"10","TRIADA_UPSTASH_MONTHLY_REQUESTS":"100"}):
            res.panel_metrics(data, rows, issues, {}, 1)
        self.assertIn("остаток 1 CU·ч",rows[0])
        self.assertIn("90%",rows[0])
        self.assertIn("75%",rows[-1])


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = AsyncMock()
        self.scheduler = scheduler.build_scheduler(self.bot, "123")
        events.attach(self.scheduler)
        self.scheduler.start()
        self.addCleanup(self.scheduler.shutdown, wait=False)
        self.monitor = ops.Monitor(self.bot,"123",self.scheduler)
        self.enterContext(patch.object(events, "_events", {}))
        self.enterContext(patch.object(events, "_tokens", {}))

    async def test_real_jobs_registered_and_one_startup_then_manual(self):
        self.assertEqual(set(j.id for j in self.scheduler.get_jobs()), set(events.JOBS))
        self.assertTrue(all(j.func is events.run_job for j in self.scheduler.get_jobs()))
        with patch("modules.storage.get_meta", AsyncMock(return_value=None)), \
             patch("modules.storage.set_meta", AsyncMock()) as save, \
             patch("modules.dedup.USE_REDIS",False), \
             patch("modules.storage.get_today_stats",AsyncMock(return_value={"errors":0,"posts":9})), \
             patch("modules.storage.get_accuracy_stats",AsyncMock(return_value={})), \
             patch("modules.redis_backup.redis_command",AsyncMock(side_effect=lambda cmd: "PONG" if cmd[0]=="PING" else "used_memory:1024\\r\\nmaxmemory:2048")), \
             patch.object(ops,"database",AsyncMock(return_value=1000000)), \
             patch.object(ops,"group",AsyncMock(return_value=True)), \
             patch.object(ops,"web",AsyncMock(return_value=True)), \
             patch.dict(os.environ,{"RENDER_EXTERNAL_URL":"https://test.onrender.com"}), \
             patch.object(res,"local"), patch.object(res,"panels",AsyncMock(return_value={
                 label:(None,{}) for label in ("Neon API","Upstash API","Render API")})):
            await self.monitor.tick()
            await self.monitor.tick()
            self.bot.send_message.assert_awaited_once()
            text = self.bot.send_message.await_args.kwargs["text"]
            self.assertIn("26 из 26", text)
            self.assertNotIn("13F / SEC", text)
            self.assertNotIn("<blockquote", text)
            self.assertIn("Система запущена", text)
            self.assertIn("API управления не настроены: Neon, Upstash, Render", text)
            self.assertIn("/status — полный отчёт", text)
            self.assertLess(len(text.encode("utf-16-le")), 1800)
            self.assertNotIn("Нет наблюдений", text)
            self.assertNotIn("✅", text)
            await self.monitor.tick(manual=True)
            self.assertEqual(self.bot.send_message.await_count,2)
            self.assertEqual(self.bot.send_message.await_args.kwargs["chat_id"],"123")
            full = self.bot.send_message.await_args.kwargs["text"]
            self.assertIn("Статус", full)
            self.assertIn("13F / SEC", full)
            self.assertIn("<blockquote expandable>", full)
            self.assertIn("доступ не настроен", full)
            saved = save.await_args.args[1]
            new = ops.Monitor(self.bot,"123",self.scheduler)
            with patch("modules.storage.get_meta",AsyncMock(return_value=saved)):
                await new.restore()
                self.assertEqual(new.state["open"],self.monitor.state["open"])

    async def test_failed_send_retries_without_acknowledgement(self):
        self.monitor.loaded = self.monitor.started = True
        self.monitor.collect = AsyncMock(return_value=({"Redis":(2,"ошибка")},[],[],[],[]))
        self.monitor.save = AsyncMock()
        self.bot.send_message.side_effect = [RuntimeError(), None]
        with self.assertRaises(RuntimeError):
            await self.monitor.tick()
        self.assertFalse(self.monitor.state["open"])
        await self.monitor.tick()
        await self.monitor.tick()
        self.assertEqual(self.bot.send_message.await_count,2)

    async def test_job_failure_does_not_send_raw_details(self):
        async def broken():
            await telegram_sender.notify_admin(self.bot,"123","raw exception: secret")
        await events.run_job("hourly", broken)
        self.bot.send_message.assert_not_called()
        snapshot,_ = events.snapshot()
        self.assertEqual(snapshot["Задача · Рынки за час"][1][0],2)
        self.assertNotIn("secret",str(snapshot))

    async def test_publication_requires_real_recovery(self):
        async def publish():
            events.delivery(False)
        await events.run_job("breaking",publish)
        await events.run_job("breaking",AsyncMock(return_value=0))
        snapshot,_ = events.snapshot()
        self.assertEqual(snapshot["Публикация · Срочные новости"][1][0],2)

    async def test_provider_failure_not_erased_by_success_between_checks(self):
        events.inference("Groq","M","error","429",0)
        events.inference("Groq","M","success","",100)
        snapshot,tokens = events.snapshot()
        self.assertEqual(snapshot["Groq · M"][0][0],1)
        self.assertEqual(tokens["Groq"],100)
        events.acknowledge(snapshot)
        self.assertEqual(events.snapshot()[0]["Groq · M"][0][0],0)

    async def test_panels_discard_secrets_and_cache_only_success(self):
        async def sample(session,url,**kwargs):
            if "upstash.com/v2/redis/database/" in url:
                return {"database_id":"db","rest_token":"never-store","db_memory_threshold":2048}
            if "upstash.com/v2/redis/stats/" in url:
                return {"total_monthly_requests":70,"current_storage":512}
            if "neon.tech" in url:
                return {"project":{"id":"project","compute_time_seconds":5400}}
            if "render.com" in url:
                return {"id":"service","suspended":"not_suspended"}
            return {"models":[{}],"data":[{}]}
        cache = {}
        with patch.dict(os.environ, {"NEON_API_KEY":"fake","NEON_PROJECT_ID":"project",
                       "RENDER_API_KEY":"fake","RENDER_SERVICE_ID":"service",
                       "UPSTASH_EMAIL":"test","UPSTASH_API_KEY":"fake","UPSTASH_DATABASE_ID":"db"}), \
             patch.object(res, "get", AsyncMock(side_effect=sample)) as request:
            data = await res.panels(False,cache)
            self.assertTrue(data["Render API"][0])
            self.assertEqual(data["Neon API"][1]["compute_time_seconds"],5400)
            self.assertNotIn("never-store",str(cache))
            calls = request.await_count
            await res.panels(False,cache)
            self.assertEqual(request.await_count,calls)
            request.side_effect = ValueError()
            self.assertFalse((await res.panels(True,cache))["Render API"][0])
            self.assertNotIn("Render API",cache)
