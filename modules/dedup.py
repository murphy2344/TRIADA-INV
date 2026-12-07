from contextlib import asynccontextmanager, suppress
import uuid
import asyncio
import re
import os
import json
import logging
import hashlib
import aiohttp
from modules.storage import is_published, get_recent_titles, mark_published as sqlite_mark

logger = logging.getLogger(__name__)

UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "").strip().strip('"').rstrip("/")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "").strip().strip('"')
USE_REDIS = bool(UPSTASH_URL and UPSTASH_TOKEN)
PREFIX = "triada"
TTL = 21600  # 6 hours


if not USE_REDIS:
    logger.warning("UPSTASH_REDIS_REST_URL/TOKEN not set — using SQLite dedup (not persistent across restarts)")


async def _redis(cmd: list):
    """Execute a single Upstash Redis REST command."""
    headers = {
        "Authorization": f"Bearer {UPSTASH_TOKEN}",
        "Content-Type": "application/json",
    }
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                UPSTASH_URL, data=json.dumps(cmd), headers=headers,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as r:
                data = await r.json()
                return data.get("result")
    except Exception as e:
        logger.error(f"Upstash Redis error {cmd[0]}: {e}")
        return None


def _extract_keywords(text: str) -> set:
    text = text.lower()
    words = re.findall(r'\b[a-zа-яё]{4,}\b', text)
    stopwords = {
        "that", "this", "with", "from", "they", "have", "will", "been",
        "were", "what", "when", "which", "than", "then", "also", "more",
        "после", "перед", "через", "этого", "этот", "этом", "также",
    }
    return set(w for w in words if w not in stopwords)


def _similarity(title1: str, title2: str) -> float:
    kw1 = _extract_keywords(title1)
    kw2 = _extract_keywords(title2)
    if not kw1 or not kw2:
        return 0.0
    return len(kw1 & kw2) / len(kw1 | kw2)


# ── Redis helpers ─────────────────────────────────────────────────────────────

async def _redis_is_published(news_id: str) -> bool:
    result = await _redis(["GET", f"{PREFIX}:pub:{news_id}"])
    return result is not None


async def _redis_get_recent_titles() -> list[str]:
    result = await _redis(["LRANGE", f"{PREFIX}:titles", "0", "499"])
    return result if isinstance(result, list) else []


async def _redis_mark(news_id: str, title: str):
    await _redis(["SET", f"{PREFIX}:pub:{news_id}", "1", "EX", str(TTL)])
    await _redis(["LPUSH", f"{PREFIX}:titles", title])
    await _redis(["LTRIM", f"{PREFIX}:titles", "0", "499"])
    await _redis(["EXPIRE", f"{PREFIX}:titles", "86400"])


async def acquire_lock(name: str, owner: str, ttl: int = 120) -> bool:
    """Acquire a short-lived distributed lock in Upstash Redis.

    This is used for startup-only critical sections such as forum topic
    creation and Telegram long polling.  SET NX makes two overlapping Render
    processes mutually exclusive during a deploy.
    """
    if not USE_REDIS:
        return False
    result = await _redis(
        ["SET", f"{PREFIX}:lock:{name}", owner, "NX", "EX", str(ttl)]
    )
    return result == "OK"


async def renew_lock(name: str, owner: str, ttl: int = 120) -> bool:
    """Renew a lock only while it still exists and belongs to this process."""
    if not USE_REDIS:
        return False
    # Compare owner and extend the TTL atomically. Separate GET and SET calls
    # can race with expiry and another process acquiring the lock.
    result = await _redis([
        "EVAL",
        "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end",
        "1",
        f"{PREFIX}:lock:{name}",
        owner,
        str(ttl),
    ])
    return result == 1


async def release_lock(name: str, owner: str) -> None:
    """Release a lock only if it is still owned by this process."""
    if not USE_REDIS:
        return
    # Compare and delete atomically so an expired/reacquired lock owned by
    # another process can never be removed by this process.
    await _redis([
        "EVAL",
        "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
        "1",
        f"{PREFIX}:lock:{name}",
        owner,
    ])


# ── Public interface ───────────────────────────────────────────────────────────

async def is_duplicate(news_id: str, title: str, threshold: float = 0.6) -> bool:
    # Check exact ID match
    if USE_REDIS:
        if await _redis_is_published(news_id):
            return True
        recent = await _redis_get_recent_titles()
    else:
        if await is_published(news_id):
            return True
        recent = await get_recent_titles(hours=6)

    # Jaccard similarity check
    for recent_title in recent:
        if _similarity(title, recent_title) >= threshold:
            logger.info(f"Duplicate: '{title[:50]}' ~ '{recent_title[:50]}'")
            return True
    return False


def _event_fingerprint(subject_en: str, category: str) -> str:
    """Ключ события, НЕ зависящий от текста/языка заголовка. Разные
    источники дают разный news_id и сильно разный текст заголовка (иногда
    на разных языках) для ОДНОГО И ТОГО ЖЕ события — Jaccard по словам это
    не ловит. Здесь сравниваем по теме (subject_en) + категории."""
    key = (subject_en or "").strip().lower()
    # Preserve Unicode letters: the analyzer currently emits Russian event
    # subjects, so ASCII-only normalization made every Cyrillic fingerprint empty.
    key = re.sub(r"[^\w ]", "", key, flags=re.UNICODE).replace("_", " ")
    key = re.sub(r"\s+", " ", key).strip()
    return f"{category}:{key}"


async def is_duplicate_event(subject_en: str, category: str) -> bool:
    """Вызывать ПОСЛЕ AI-анализа, когда уже известны subject_en/category.
    Это вторая, более надёжная проверка — ловит дубли независимо от
    формулировки и языка исходного заголовка."""
    fingerprint = _event_fingerprint(subject_en, category)
    if fingerprint.endswith(":") or not fingerprint.split(":", 1)[1]:
        return False  # пустой subject_en — нечего сравнивать

    if USE_REDIS:
        result = await _redis(["GET", f"{PREFIX}:event:{fingerprint}"])
        return result is not None
    else:
        # SQLite fallback: используем ту же таблицу через title-подобное
        # сравнение — храним fingerprint как обычный "заголовок"
        recent = await get_recent_titles(hours=6)
        return fingerprint in recent


async def mark_event_published(subject_en: str, category: str):
    fingerprint = _event_fingerprint(subject_en, category)
    if fingerprint.endswith(":") or not fingerprint.split(":", 1)[1]:
        return
    if USE_REDIS:
        await _redis(["SET", f"{PREFIX}:event:{fingerprint}", "1", "EX", str(TTL)])
    else:
        # SQLite fallback: сохраняем fingerprint как обычную запись с
        # синтетическим news_id, чтобы get_recent_titles() его тоже видел
        # при следующей проверке is_duplicate_event()
        import hashlib
        from modules.storage import mark_published
        synthetic_id = hashlib.md5(fingerprint.encode()).hexdigest()
        await mark_published(synthetic_id, fingerprint, "event_fingerprint", "", "EVENT")


async def mark_as_published(news_id: str, title: str):
    """Call this after successful post to register in dedup store."""
    if USE_REDIS:
        await _redis_mark(news_id, title)
    # Always also mark in SQLite as secondary record
    # (storage.mark_published is called from pipeline separately)


async def check_redis_connection() -> tuple[bool, str]:
    """Проверяет соединение с Upstash Redis через PING.
    Возвращает (True, "") если OK, (False, причина) если ошибка."""
    if not USE_REDIS:
        return False, "переменные UPSTASH_REDIS_REST_URL / TOKEN не заданы"
    try:
        headers = {
            "Authorization": f"Bearer {UPSTASH_TOKEN}",
            "Content-Type": "application/json",
        }
        async with aiohttp.ClientSession() as s:
            async with s.post(
                UPSTASH_URL,
                data=json.dumps(["PING"]),
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                status = r.status
                raw = await r.text()
                logger.info(f"Redis PING → HTTP {status}: {raw[:200]}")
                if status == 401:
                    return False, f"HTTP 401 — неверный токен (UPSTASH_REDIS_REST_TOKEN)"
                if status == 404:
                    return False, f"HTTP 404 — неверный URL базы данных (UPSTASH_REDIS_REST_URL)"
                if status != 200:
                    return False, f"HTTP {status}: {raw[:120]}"
                import json as _json
                data = _json.loads(raw)
                result = data.get("result")
                if result == "PONG":
                    return True, ""
                return False, f"неожиданный ответ: {raw[:120]}"
    except aiohttp.ClientConnectorError as e:
        return False, f"нет соединения с хостом: {e}"
    except asyncio.TimeoutError:
        return False, "таймаут 8с — хост не отвечает"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


@asynccontextmanager
async def polling_lease():
    """Only one worker may poll Telegram or schedule publications at a time."""
    if not USE_REDIS:
        yield
        return

    from modules.redis_backup import BackupUnavailable, redis_command
    owner = uuid.uuid4().hex
    key = f"{PREFIX}:lock:telegram_polling"
    ttl = 120
    busy_since = None
    delay = 2
    loop = asyncio.get_running_loop()
    while True:
        requested = loop.time()
        try:
            acquired = await redis_command(["SET", key, owner, "NX", "EX", ttl])
        except BackupUnavailable:
            # Redis may be down while PostgreSQL is healthy. Keep the web
            # process alive, with polling paused, until ownership is knowable.
            logger.warning("Polling paused: Redis lease service unavailable")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
            busy_since = None
            continue
        if acquired == "OK":
            break
        if busy_since is None:
            busy_since = requested
        if loop.time() - busy_since >= 180:
            raise RuntimeError("Another process owns Telegram polling")
        await asyncio.sleep(2)

    parent = asyncio.current_task()
    async def renew():
        last_ok = requested
        while True:
            await asyncio.sleep(10 if loop.time() - last_ok >= 30 else 30)
            before = loop.time()
            try:
                renewed = await redis_command([
                    "EVAL", "if redis.call('get',KEYS[1]) == ARGV[1] then "
                    "return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end",
                    1, key, owner, ttl,
                ])
            except BackupUnavailable:
                if loop.time() < last_ok + ttl - 30:
                    continue
                renewed = False
            if not renewed:
                logger.error("Polling ownership lost; stopping the Telegram worker")
                parent.cancel()
                return
            last_ok = before

    task = asyncio.create_task(renew())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await release_lock("telegram_polling", owner)
