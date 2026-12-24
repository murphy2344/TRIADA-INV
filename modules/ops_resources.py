"""Measurements in provider units. A missing ceiling never means an unlimited plan."""
import asyncio
import base64
import math
import os
import time
from datetime import datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo
from urllib.parse import quote

import aiohttp

MSK = ZoneInfo("Europe/Moscow")
MIB = 1024 ** 2
CG = Path("/sys/fs/cgroup")


def number(value):
    try:
        n = float(value)
        if not isinstance(value, bool) and math.isfinite(n) and n >= 0:
            return n
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def threshold(pct):
    return sum(pct >= x for x in (70, 90, 100))


def project_resource(history, key, now, used, limit, period="", end=None):
    """Hourly snapshots, reset on quota renewal, decrease or budget change."""
    series = history.setdefault(key, {})
    if series.get("scope") != [period, limit]:
        series.clear()
        series.update(scope=[period, limit], samples=[])
    samples = series["samples"]
    if samples and (used < samples[-1][1] or now < samples[-1][0]):
        samples.clear()
    points = samples + [[now, used]]
    if not samples or now - samples[-1][0] >= 3600:
        samples.append([now, used])
        del samples[:-72]
    if len(points) < 7 or now - points[0][0] < 21600:
        return None, False
    rates = [(v-u)/(t-s) for (s, u), (t, v) in zip(points, points[1:]) if t-s >= 300]
    if len(rates) < 6:
        return None, False
    typical = median(rates[:-1])
    spike = typical > 0 and rates[-1] >= 3 * typical and rates[-1]*3600 >= limit * .01
    rate = (used - points[0][1]) / (now - points[0][0])
    if rate <= 0 or used >= limit or sum(r > 0 for r in rates) < 3:
        return None, spike
    eta = now + (limit-used)/rate
    if eta > now + 90*86400 or (end and eta >= end):
        return None, spike
    return eta, spike


def metric(rows, issues, history, now, name, used, limit=None, unit="", *, trend=False,
           period="", end=None, budget=False):
    used, limit = number(used), number(limit)
    def fmt(x):
        if 0 < x < 0.01:
            return "<0.01" + unit
        return f"{x:,.2f}".rstrip("0").rstrip(".").replace(",", " ") + unit
    if used is None or not limit:
        rows.append(f"{name} · {fmt(used) if used is not None else 'нет данных'}"
                    + (f" / {fmt(limit)}" if limit else " · лимит н/д"))
        return
    pct = used * 100 / limit
    level = threshold(pct)
    text = f"{fmt(used)} / {fmt(limit)}{' (бюджет)' if budget else ''} · остаток {fmt(max(0,limit-used))} · {math.floor(pct*10)/10:g}%"
    if trend:
        eta, spike = project_resource(history, name, now, used, limit, period, end)
        if eta:
            text += " · прогноз " + datetime.fromtimestamp(eta, MSK).strftime("%d.%m %H:%M")
            if eta <= now + 72*3600:
                level = max(level, 1)
        if spike:
            text += " · быстрый рост"
            level = max(level, 1)
    rows.append(name + " · " + text)
    issues[name] = (level, text)


def missing_settings():
    keys = ("NEON_API_KEY", "UPSTASH_DATABASE_ID", "UPSTASH_EMAIL",
            "UPSTASH_API_KEY", "RENDER_API_KEY", "RENDER_SERVICE_ID")
    return [key for key in keys if not os.getenv(key, "").strip()]


def memory_mib():
    try:
        return round(int((CG / "memory.current").read_text()) / MIB, 2)
    except (OSError, ValueError):
        return None


def local(rows, issues, history, now, previous):
    def read(name):
        try:
            return (CG / name).read_text().strip()
        except OSError:
            return ""
    memory = number(read("memory.current"))
    ceiling = number(read("memory.max"))
    peak = number(read("memory.peak"))
    if peak is not None:
        rows.append(f"Пик памяти контейнера · {peak/MIB:.1f} МиБ")
    try:
        kills = int(dict(line.split() for line in read("memory.events").splitlines())["oom_kill"])
        before = previous.get("kills", kills)
        previous["kills"] = kills
        rows.append(f"Остановки из-за памяти · {kills}")
        if kills > before:
            issues["Память контейнера"] = (2, f"Новых остановок · {kills-before}")
    except (KeyError, ValueError):
        pass
    metric(rows, issues, history, now, "ОЗУ контейнера", memory/MIB if memory is not None else None,
           ceiling/MIB if ceiling else None, " МиБ")
    try:
        quota, interval = read("cpu.max").split()
        limit = number(quota)
        cores = limit / int(interval) if limit else None
        current = int(dict(line.split() for line in read("cpu.stat").splitlines())["usage_usec"])
        stamp = time.monotonic()
        old = previous.get("cpu")
        usage = None
        if not old or stamp - old[0] >= 10:
            previous["cpu"] = (stamp, current)
            if old:
                usage = (current-old[1])/(stamp-old[0])/1e6
            previous["avg"] = usage
        metric(rows, issues, history, now, "CPU контейнера", previous.get("avg"), cores, " яд.")
    except (KeyError, ValueError, ZeroDivisionError):
        rows.append("CPU контейнера · нет данных")


async def get(session, url, **kwargs):
    async with session.get(url, allow_redirects=False, **kwargs) as response:
        if response.status != 200:
            raise ValueError("provider unavailable")
        result = await response.json()
        if not isinstance(result, dict):
            raise ValueError("invalid payload")
        return result


async def panels(force, cache):
    from config.config import GEMINI_API_KEY, GROQ_API_KEY
    env = os.getenv
    neon = env("NEON_API_KEY")
    project = env("NEON_PROJECT_ID", "morning-haze-47816489")
    up = env("UPSTASH_DATABASE_ID")
    email, secret = env("UPSTASH_EMAIL"), env("UPSTASH_API_KEY")
    render = env("RENDER_API_KEY")
    service = env("RENDER_SERVICE_ID")
    def bearer(token):
        return {"headers": {"Authorization": f"Bearer {token}"}}
    basic = base64.b64encode(f"{email}:{secret}".encode()).decode("ascii")
    checks = {
        "Neon API": (neon and project, "https://console.neon.tech/api/v2/projects/" + quote(project, safe=""),
                     bearer(neon), "project", dict),
        "Upstash API": (up and email and secret, "https://api.upstash.com/v2/redis/stats/" + quote(up or "", safe="") + "?period=1h",
                        {"headers": {"Authorization": "Basic " + basic}}, "total_monthly_requests", (int,float)),
        "Upstash · лимиты": (up and email and secret, "https://api.upstash.com/v2/redis/database/" + quote(up or "", safe=""),
                             {"headers": {"Authorization": "Basic " + basic}}, "database_id", str),
        "Render API": (render and service, "https://api.render.com/v1/services/" + quote(service or "", safe=""),
                       bearer(render), "id", str),
        "Groq · каталог": (GROQ_API_KEY, "https://api.groq.com/openai/v1/models", bearer(GROQ_API_KEY), "data", list),
        "Gemini · каталог": (GEMINI_API_KEY, "https://generativelanguage.googleapis.com/v1beta/models",
                             {"headers":{"x-goog-api-key": GEMINI_API_KEY}}, "models", list),
    }
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as session:
        async def fetch(name, enabled, url, kwargs, field, kind):
            if not enabled:
                return None, {}
            if not force and name in cache and time.monotonic()-cache[name][0] < 900:
                return cache[name][1]
            try:
                payload = await get(session, url, **kwargs)
                valid = isinstance(payload.get(field), kind)
                if name == "Neon API":
                    valid = valid and payload[field].get("id") == project
                if name == "Upstash · лимиты":
                    valid = valid and payload[field] == up
                if name == "Render API":
                    valid = valid and payload["id"] == service and payload.get("suspended") != "suspended"
                if not valid or (kind is list and not payload[field]):
                    raise ValueError("invalid response")
                if name == "Neon API":
                    source = payload["project"]
                    payload = {k: source.get(k) for k in ("compute_time_seconds", "consumption_period_start",
                               "consumption_period_end", "data_transfer_bytes")}
                elif name == "Upstash API":
                    payload = {field: payload[field], "current_storage": payload.get("current_storage")}
                elif name == "Upstash · лимиты":
                    payload = {k: payload.get(k) for k in ("db_memory_threshold", "db_disk_threshold")}
                else:
                    payload = {}
                cache[name] = (time.monotonic(), (True, payload))
                return True, payload
            except Exception:
                cache.pop(name, None)
                return False, {}
        return dict(zip(checks, await asyncio.gather(*(fetch(k,*v) for k,v in checks.items()))))


def panel_metrics(data, rows, issues, history, now):
    project = data["Neon API"][1]
    end = None
    try:
        dt = datetime.fromisoformat(project["consumption_period_end"].replace("Z", "+00:00"))
        if dt.tzinfo:
            end = dt.timestamp()
    except (TypeError, KeyError, AttributeError, ValueError):
        pass
    for field, name, unit, scale, budget in (
        ("compute_time_seconds", "Neon · вычисления", " CU·ч", 3600, "TRIADA_NEON_CU_HOURS"),
        ("data_transfer_bytes", "Neon · трафик", " ГиБ", 1024**3, "TRIADA_NEON_TRANSFER_GIB")):
        raw = number(project.get(field))
        metric(rows, issues, history, now, name, raw/scale if raw is not None else None,
               os.getenv(budget), unit, budget=True, trend=bool(end and end > now),
               period=project.get("consumption_period_start"), end=end)
    if end:
        rows.append("Конец периода Neon · " + datetime.fromtimestamp(end, MSK).strftime("%d.%m %H:%M МСК"))
    limits = data.get("Upstash · лимиты", (None, {}))[1]
    disk = number(data["Upstash API"][1].get("current_storage"))
    size = number(limits.get("db_disk_threshold"))
    if size or disk is not None:
        metric(rows, issues, history, now, "Диск Upstash", disk/MIB if disk is not None else None,
               size/MIB if size else None, " МиБ", trend=True)
    value = data["Upstash API"][1].get("total_monthly_requests")
    metric(rows, issues, history, now, "Upstash · запросы за месяц", value,
           os.getenv("TRIADA_UPSTASH_MONTHLY_REQUESTS"), budget=True, trend=True,
           period=datetime.fromtimestamp(now, ZoneInfo("UTC")).strftime("%Y-%m"))
