"""One private Telegram report and a persistent incident ledger for the active worker."""
import asyncio
import copy
import html
import json
import logging
import os
import time
from datetime import datetime
from urllib.parse import urlsplit

import aiohttp
from modules import ops_events as events, ops_resources as resources
from modules.ops_resources import MSK

LOG = logging.getLogger(__name__)
KEY = "triada:operations:v1"
REMINDER = 12 * 3600
LEVEL = ("Восстановлено", "Предупреждение", "Критично", "Лимит исчерпан")
EXTERNAL = ("Yahoo Finance", "Finnhub", "FRED", "CFTC", "SEC", "Каналы Telegram", "Twelve Data",
            "Alpha Vantage", "Chart-IMG", "Google CSE", "Pexels", "Pixabay", "Alternative.me")
START = time.monotonic()


def date(ts):
    return datetime.fromtimestamp(ts, MSK).strftime("%d.%m %H:%M")


def transition(old, observed, now):
    """Deduplicate by incident, not changing numbers. Unknown is not a recovery."""
    current, changes = copy.deepcopy(old), []
    for key, (level, detail) in observed.items():
        prev = old.get(key)
        if not level:
            if prev:
                current.pop(key)
                changes.append((0, key, detail))
            continue
        peak = prev["peak"] if prev else 0
        due = not prev or level > peak or now - prev["sent"] >= REMINDER
        if due:
            changes.append((level, key, detail))
        current[key] = dict(level=level, peak=max(peak, level), detail=detail,
                            sent=now if due else prev["sent"], since=prev["since"] if prev else now)
    return current, sorted(changes, key=lambda x: -x[0])


def schedule(scheduler):
    jobs = scheduler.get_jobs()
    active = [j for j in jobs if getattr(j, "next_run_time", None)]
    healthy = (getattr(scheduler, "state", None) == 1 and len(active) == len(jobs)
               and set(events.JOBS).issubset({j.id for j in active}))
    lines = []
    for job in sorted(jobs, key=lambda j: getattr(j, "next_run_time", None) or datetime.max.replace(tzinfo=MSK)):
        name = events.JOBS.get(job.id, "Дополнительная задача")
        when = getattr(job, "next_run_time", None)
        timing = "приостановлена"
        if when:
            timing = when.astimezone(MSK).strftime("%d.%m %H:%M")
            interval = getattr(job.trigger, "interval", None)
            if interval:
                timing += f" · каждые {int(interval.total_seconds()/60)} мин"
        lines.append(name + " · " + timing)
    return healthy, f"{len(active) if scheduler.state == 1 else 0} из {len(set(events.JOBS) | {j.id for j in jobs})}" + ("" if healthy else " · проверьте запуск"), lines


def render(title, summary, groups):
    # Bound escaped HTML as well as visible UTF-16. No partial tags or entities.
    header = "<b>TRIADA Operations</b> · " + html.escape(title) + "\n" + html.escape(summary)
    message = header + "\n<blockquote expandable>"
    rows = []
    for label, values in groups:
        if values:
            if label:
                rows.append("<b>" + html.escape(label) + "</b>")
            rows.extend(html.escape(str(v)) for v in values)
    for i, row in enumerate(rows):
        candidate = message + ("\n" if i else "") + row
        if len(candidate.encode("utf-16-le")) > 7960:
            message += f"\nЕщё строк · {len(rows)-i}"
            break
        message = candidate
    return message + "</blockquote>"


STARTUP_RESOURCES = (
    ("База приложения", "PostgreSQL"),
    ("Память Redis", "Redis"),
    ("ОЗУ контейнера", "Render · ОЗУ"),
    ("CPU контейнера", "Render · CPU"),
    ("Neon · вычисления", "Neon · вычисления"),
    ("Neon · трафик", "Neon · трафик"),
    ("Диск Upstash", "Upstash · диск"),
    ("Upstash · запросы за месяц", "Upstash · запросы"),
)
PANEL_NAMES = (
    ("Neon API", "Neon"),
    ("Upstash API", "Upstash"),
    ("Upstash · лимиты", "Upstash"),
    ("Render API", "Render"),
    ("Groq · каталог", "Groq"),
    ("Gemini · каталог", "Gemini"),
)


def startup_resource_lines(rows):
    """Present observed values only; consolidate missing measurements elsewhere."""
    lines = []
    for label, alias in STARTUP_RESOURCES:
        prefix = label + " · "
        row = next((r for r in rows if r.startswith(prefix)), None)
        if not row:
            continue
        parts = row[len(prefix):].split(" · ")
        if parts[0].startswith("нет данных"):
            continue
        amount = parts[0].replace(" / ", "/")
        # Remove the repeated unit only when the two measurements use it.
        for unit in (" МиБ", " ГиБ", " CU·ч", " яд."):
            if unit + "/" in amount and unit in amount.split("/", 1)[1]:
                amount = amount.replace(unit + "/", "/", 1)
        pct = next((p for p in parts[1:] if p.endswith("%")), "")
        remaining = next((p for p in parts[1:] if p.startswith("остаток ")), "")
        limit = "лимит неизвестен" if "лимит н/д" in parts else ""
        lines.append(" · ".join(filter(None, (alias, amount, pct, remaining or limit))))
    return lines


def render_startup(now, current, issues, core, rows, providers, changes=()):
    """A deliberately short launch dashboard, not a fully expanded diagnostic dump."""
    esc = html.escape
    def healthy(name):
        return issues.get(name, (None, ""))[0] == 0

    sections = ["<b>Система запущена</b>",
                "<i>" + esc(date(now) + " МСК") + "</i>"]
    status = (f"Открытых инцидентов: {len(current)}" if current
              else "По проверенным данным сбоев нет")
    sections.append(esc(status))
    health = []
    labels = [("PostgreSQL", "PostgreSQL"), ("Upstash Redis", "Redis"),
              ("Render · веб-сервис", "Render")]
    available = [alias for name, alias in labels if healthy(name)]
    if available:
        health.append(", ".join(available) + (" — доступен" if len(available) == 1 else " — доступны"))
    if any(name == "Render · нет адреса проверки" for name in core):
        health.append("Render · нет адреса проверки")
    if healthy("Telegram · группа"):
        topics = next((r for r in core if r.startswith("Темы · ")), None)
        health.append("Telegram · " + (topics.removeprefix("Темы · ").removeprefix("проверено ")
                        + " тем" if topics and healthy("Темы") else "права администратора"))
    for name in ("Планировщик", "Хранилище"):
        if healthy(name):
            item = next((r for r in core if r.startswith(name + " · ")), None)
            if item:
                health.append(item + (" задач" if name == "Планировщик" else ""))
    today = next((r for r in core if r.startswith("Сегодня · ")), None)
    if today:
        health.append(today)
    if health:
        sections.append("\n<b>Инфраструктура</b>\n" + "\n".join(map(esc, health)))

    values = startup_resource_lines(rows)
    reset = next((r for r in rows if r.startswith("Конец периода Neon · ")), None)
    if reset:
        values.append(reset)
    sections.append("\n<b>Ресурсы</b>\n" + ("\n".join(map(esc, values)) if values
                    else "Измерения пока недоступны"))

    integrations = []
    ai = [alias for label, alias in PANEL_NAMES[-2:]
          if label + " · доступен" in providers]
    if ai:
        integrations.append("AI · доступны каталоги " + ", ".join(ai))
    missing = list(dict.fromkeys(alias for label, alias in PANEL_NAMES
                   if label + " · доступ не настроен" in providers))
    if missing:
        integrations.append("API управления не настроены: " + ", ".join(missing))
    elif "API управления · нет данных" in providers:
        integrations.append("Данные панелей пока недоступны")
    if integrations:
        sections.append("\n<b>Интеграции</b>\n" + "\n".join(map(esc, integrations)))

    problems = []
    for name, value in sorted(current.items(), key=lambda p: -p[1]["level"])[:3]:
        detail = " ".join(str(value["detail"]).split())
        if len(detail) > 110:
            detail = detail[:107] + "…"
        problems.append(LEVEL[value["level"]] + " · " + name + " — " + detail)
    if len(current) > 3:
        problems.append(f"Ещё {len(current)-3} инцидентов — /status")
    recovered = [name for level, name, _ in changes if not level]
    if recovered:
        problems.append("Восстановлено: " + ", ".join(recovered[:3])
                        + (f" и ещё {len(recovered)-3}" if len(recovered)>3 else ""))
    if problems:
        sections.append("\n<b>Требует внимания</b>\n" + "\n".join(map(esc, problems)))
    sections.append("\n/status — полный отчёт и расписание")
    return "\n".join(sections)


async def guarded(fn, timeout=7):
    try:
        return await asyncio.wait_for(fn, timeout)
    except Exception as exc:
        LOG.warning("Operations probe unavailable (%s)", type(exc).__name__)
        return None


async def database():
    from modules import db_compat
    if not db_compat.is_postgres():
        return None
    async with db_compat.connect_postgres() as conn:
        cur = await conn.raw.execute("SELECT pg_database_size(current_database())")
        return (await cur.fetchone())[0]


async def web():
    base = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    url = urlsplit(base)
    if url.scheme != "https" or not (url.hostname or "").endswith(".onrender.com"):
        return None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as session:
        payload = await resources.get(session, base + "/health")
        return payload.get("status") == "ok"


async def group(bot, group_id):
    chat = await bot.get_chat(group_id)
    member = await bot.get_chat_member(chat.id, bot.id)
    return bool(chat.is_forum and member.status in ("creator", "administrator"))


def redis_info(info):
    if isinstance(info, str):
        info = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
    return info if isinstance(info, dict) else {}


class Monitor:
    def __init__(self, bot, admin_id, scheduler):
        self.bot, self.admin, self.scheduler = bot, admin_id, scheduler
        self.lock = asyncio.Lock()
        self.state = {"open": {}, "history": {}, "last": {}, "updated": 0}
        self.cache, self.cpu = {}, {}
        self.observed = {}
        self.loaded = self.started = False
        self.saved = None

    async def restore(self):
        from modules import storage, redis_backup, dedup
        reads = [guarded(storage.get_meta(KEY), 10)]
        if dedup.USE_REDIS:
            reads.append(guarded(redis_backup.redis_command(["GET", KEY])))
        for raw in await asyncio.gather(*reads):
            if raw:
                try:
                    value = json.loads(raw)
                    if (value.get("updated", 0) > self.state["updated"] and
                            all(isinstance(value.get(k), dict) for k in ("open", "history", "last"))):
                        self.state = value
                except (ValueError, TypeError, AttributeError):
                    continue
        self.loaded = True

    async def save(self, now):
        from modules import storage, redis_backup, dedup
        # Coalesce routine observations into hourly checkpoints. Persist transitions immediately.
        signature = ([(k,v["peak"],v["level"],v["sent"]) for k,v in self.state["open"].items()],
                     int(now//3600))
        if self.saved == signature:
            return
        self.state["updated"] = now
        raw = json.dumps(self.state, ensure_ascii=False, separators=(",",":"))
        async def write():
            await storage.set_meta(KEY, raw)
            return True
        writes = [guarded(write(), 12)]
        if dedup.USE_REDIS:
            writes.append(guarded(redis_backup.redis_command(["SET", KEY, raw])))
        ok = any(await asyncio.gather(*writes))
        if ok:
            self.saved = signature
        events.record("История мониторинга", 0 if ok else 2, "сохранена" if ok else "не удалось сохранить")

    async def collect(self, now, manual):
        from modules import storage, failover, redis_backup, forum_topics, ai_analyzer, news_sources, dedup, db_compat
        rows, core, providers, issues = [], [], [], {}
        history = self.state["history"]
        def check(label, ok, reason="нет ответа", success="доступен", level=2):
            detail = success if ok else reason
            issues[label] = (0 if ok else level, detail)
            core.append(f"{label} · {detail}")
        redis = redis_backup.redis_command
        group_id = forum_topics.normalize_group_chat_id(forum_topics.GROUP_CHAT_ID)
        full = manual or not self.started
        db, pong, memory, public, chat, panels = await asyncio.gather(
            guarded(database()), guarded(redis(["PING"])), guarded(redis(["INFO","memory"])),
            guarded(web()), guarded(group(self.bot, group_id)), guarded(resources.panels(manual, self.cache), 8))
        stats, accuracy = (None, None)
        if full:
            stats, accuracy = await asyncio.gather(guarded(storage.get_today_stats()), guarded(storage.get_accuracy_stats(days=7)))
        check("PostgreSQL", db is not None, "нет ответа" if db_compat.is_postgres() else "не настроен")
        check("Upstash Redis", pong == "PONG", "нет ответа" if dedup.USE_REDIS else "не настроен")
        if os.getenv("RENDER_EXTERNAL_URL"):
            check("Render · веб-сервис", public, "проверка не прошла")
        else:
            core.append("Render · нет адреса проверки")
        check("Telegram · группа", chat, "проверьте доступ и права", "права администратора")
        total = len(forum_topics.TOPIC_NAMES)
        known = sum(bool(forum_topics.get_topic_id(k)) for k in forum_topics.TOPIC_NAMES)
        verified = sum(forum_topics.get_topic_id(k) in forum_topics.VERIFIED for k in forum_topics.TOPIC_NAMES)
        check("Темы", verified == total, f"проверено {verified} из {total}, настроено {known}", f"проверено {verified} из {total}", 1)
        healthy, count, jobs = schedule(self.scheduler)
        check("Планировщик", healthy, count, count)
        affected = {k:v for k,v in failover.modes.items() if k in failover.TABLES and v != "primary"}
        modes = sorted({failover.MODE_LABELS.get(v,"требуется проверка") for v in affected.values()})
        if failover.enabled():
            check("Хранилище", not affected and failover.initialized and not failover.primary_down_until,
                  ", ".join(modes) or "основная база не подтверждена", "основная база", 2)
        if any(v in ("reserve", "recovering") for v in affected.values()):
            issues["Резерв Redis"] = (2, "обслуживает часть данных")
        elif failover.initialized and not affected:
            issues["Резерв Redis"] = (0, "работает основное хранилище")
        if stats is not None:
            core.append(f"Сегодня · публикаций {stats['posts']}, ошибок {stats['errors']}")
        else:
            core.append("Публикации сегодня · нет данных")
        if accuracy and accuracy.get("accuracy_pct") is not None:
            core.append(f"Прогнозы за 7 дней · совпадений {accuracy['accuracy_pct']}% из {accuracy['total']}")
        info = redis_info(memory)
        up_limit = (panels or {}).get("Upstash · лимиты", (None, {}))[1].get("db_memory_threshold")
        for label, used, limit, variable in (
            ("База приложения", db, None, "TRIADA_PG_STORAGE_BUDGET_BYTES"),
            ("Память Redis", info.get("used_memory"), up_limit or info.get("maxmemory"), "TRIADA_REDIS_STORAGE_BUDGET_BYTES")):
            budget = resources.number(os.getenv(variable))
            ceiling = resources.number(limit)
            cap = min(budget, ceiling) if budget and ceiling else budget or ceiling
            used = resources.number(used)
            resources.metric(rows, issues, history, now, label, used/resources.MIB if used is not None else None,
                             cap/resources.MIB if cap else None, " МиБ", trend=True, budget=bool(budget and budget == cap))
        resources.local(rows, issues, history, now, self.cpu)
        if panels:
            issues["Проверка API"] = (0, "доступна")
            resources.panel_metrics(panels, rows, issues, history, now)
            for name,(ok, _) in panels.items():
                if ok is None:
                    providers.append(name + " · доступ не настроен")
                else:
                    detail = "доступен" if ok else "проверка не прошла"
                    providers.append(name + " · " + detail)
                    issues[name] = (0 if ok else 1, detail)
        else:
            providers.append("API управления · нет данных")
            issues["Проверка API"] = (1, "нет данных")
        rss = news_sources.get_source_health()
        good = sum(r["state"] == "healthy" for r in rss["sources"].values())
        failed = rss["failed_sources"]
        checked = good + failed
        if checked:
            issues["Ленты RSS"] = (2 if not good else 1 if failed >= max(2, checked*.25) else 0,
                                    f"доступно {good} из {rss['configured']}")
        providers.append(f"RSS · доступны {good}, с ошибками {failed}" if checked else "RSS · ещё не проверены")
        snapshot, tokens = events.snapshot()
        self.observed = snapshot
        last = self.state["last"]
        for key,(peak, recent) in snapshot.items():
            value = peak if not manual and peak[0] > recent[0] else recent
            issues[key] = tuple(value[:2])
            if not key.startswith(("Задача · ", "Планировщик · ", "Публикация · ")):
                last[key] = recent
        models = [p + " · " + m[:54] for p,m in ai_analyzer._providers()]
        if not models:
            issues["Анализ новостей"] = (2, "нет настроенных моделей")
        missing = []
        for name in models + list(EXTERNAL):
            if name in last:
                _, detail, ts = last[name]
                providers.append(f"{name} · {detail} · {date(ts)}")
            else:
                missing.append(name)
        if missing:
            providers.append("Нет наблюдений · " + ", ".join(missing))
        rows.extend(f"{p} · учтено {n} токенов с запуска, лимит н/д" for p,n in tokens.items())
        rows.append("Render · часы и трафик тарифа н/д")
        if not tokens:
            rows.append("AI · использование токенов и лимиты н/д")
        if full:
            LOG.info("Operations APIs %s", " ".join(
                f"{label}={status}" for label, (status, _) in (panels or {}).items()))
            LOG.info("Operations checks pg=%s redis=%s web=%s group=%s verified_topics=%s active=%s missing_panels=%d",
                     db is not None, pong == "PONG", public, chat, verified, healthy,
                     sum(ok is None for ok, _ in (panels or {}).values()))
        return issues, core, rows, providers, jobs

    async def tick(self, manual=False):
        async with self.lock:
            if not self.loaded:
                await self.restore()
            now = int(time.time())
            issues, core, rows, providers, jobs = await self.collect(now, manual)
            current, changes = transition(self.state["open"], issues, now)
            startup = not self.started
            if manual or startup:
                problems = [f"{LEVEL[v['level']]} · {k} · {v['detail']}" +
                            (" · последнее наблюдение" if k not in issues else "")
                            for k,v in sorted(current.items(), key=lambda x:-x[1]["level"])]
                if startup:
                    problems.extend(f"Восстановлено · {k}" for level,k,_ in changes if not level)
                title = "Статус" if manual else "Запуск"
                summary = f"{date(now)} МСК · {int((time.monotonic()-START)/60)} мин работы\n"
                summary += f"Открытых проблем · {len(current)}" if current else "По проверенным данным сбоев нет"
                if any("доступ не настроен" in line for line in providers):
                    summary += "\nЧасть API не подключена"
                if startup and not manual:
                    message = render_startup(now, current, issues, core, rows, providers, changes)
                else:
                    message = render(title, summary, [("Система", core), ("События", problems),
                        ("Ресурсы · расход / лимит", rows), ("Интеграции · последние проверки", providers),
                        ("Следующие запуски · МСК", jobs)])
            elif changes:
                message = render("События", f"{date(now)} МСК · {len(changes)} изменений", [("", [
                    f"{LEVEL[level]} · {key}\n{detail}" for level,key,detail in changes])])
            else:
                message = None
            if message:
                await self.bot.send_message(chat_id=self.admin, text=message, parse_mode="HTML",
                                            disable_web_page_preview=True)
                LOG.info("Operations report sent kind=%s open=%d jobs=%d",
                         "manual" if manual else "startup" if startup else "events", len(current), len(jobs))
            if not manual:
                events.acknowledge(self.observed)
                self.started = True
                self.state["open"] = current
                await self.save(now)

    async def run(self):
        while True:
            try:
                await self.tick()
            except Exception as exc:
                LOG.warning("Operations cycle failed (%s)", type(exc).__name__)
            await asyncio.sleep(60)
