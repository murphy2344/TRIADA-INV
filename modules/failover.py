"""Bounded per-table checkpoints for the Telegram worker's PostgreSQL storage.

Redis holds immutable base images plus the current offline image. PostgreSQL
reconciliation only applies changed rows, with a before-image check under a
table lock. A frozen Redis generation and a transactional receipt fence retries.
"""
import asyncio
import base64
import functools
import hashlib
import json
import logging
import os
import secrets
import time
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import aiosqlite

from modules import db_compat
from modules.redis_backup import BackupLimit, BackupUnavailable, redis_command

log = logging.getLogger(__name__)
TABLES = {
    "user_portfolios": "id", "user_watchlists": "id", "user_alerts": "id",
    "bot_meta": "key", "published_news": "id", "bot_stats": "id",
    "recommendations": "id", "news_items": "news_id",
}
MAX_ROWS = 10000
MAX_BYTES = 2 * 1024 * 1024
MAX_WIRE = 512 * 1024
PROBE_SECONDS = 60
primary_down_until = 0.0
initialized = False
modes = {}
fenced = set()
pending_refresh = {}
unconfirmed = set()


class Conflict(BackupUnavailable):
    """Previous source row or generation changed; retain the backup for review."""


class ConcurrentChange(Conflict):
    """Another writer won the Redis compare-and-set."""


def enabled():
    return (db_compat.is_postgres() and bool(os.getenv("UPSTASH_REDIS_REST_URL"))
            and bool(os.getenv("UPSTASH_REDIS_REST_TOKEN")))


def set_mode(table, mode):
    if modes.get(table) != mode:
        log.warning("Storage %s: %s", table, mode)
        modes[table] = mode


def availability_error(exc):
    import psycopg
    state = getattr(exc, "sqlstate", None) or ""
    return (isinstance(exc, (psycopg.OperationalError, TimeoutError, OSError))
            and (not state or state.startswith(("08", "53", "58"))
                 or state in {"57P01", "57P02", "57P03"}))


def key(table):
    # Exclude role/password and connection options; keep the database namespace.
    url = urlsplit(db_compat.DATABASE_URL)
    scope = hashlib.sha256(f"{url.hostname}:{url.port}/{url.path}".encode()).hexdigest()[:20]
    return f"triada:backup:v2:{scope}:{table}"


def pack(image):
    raw = json.dumps(image, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode()
    if len(raw) > MAX_BYTES:
        raise BackupLimit("Checkpoint exceeds uncompressed size budget")
    encoded = base64.b64encode(zlib.compress(raw)).decode()
    if len(encoded) > MAX_WIRE:
        raise BackupLimit("Checkpoint exceeds Redis transfer budget")
    return encoded


def unpack(blob):
    if not blob or len(blob) > MAX_WIRE:
        raise BackupUnavailable("Missing or oversized checkpoint")
    stream = zlib.decompressobj()
    raw = stream.decompress(base64.b64decode(blob, validate=True), MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not stream.eof:
        raise BackupUnavailable("Invalid checkpoint")
    return json.loads(raw)


async def fields(table, *names):
    return await redis_command(["HMGET", key(table), *names])


async def change(table, token, **values):
    script = """
local old = redis.call('HGET', KEYS[1], 'token') or ''
if old ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[1], unpack(ARGV, 2))
return 1
"""
    new = uuid.uuid4().hex
    args = [token or "", "token", new]
    for name, value in values.items():
        args.extend([name, value])
    if await redis_command(["EVAL", script, 1, key(table), *args]) != 1:
        raise ConcurrentChange("Checkpoint changed concurrently")
    return new


def normalize(row):
    return [v.astimezone(timezone.utc).isoformat(" ") if isinstance(v, datetime) else v for v in row]


async def checkpoint(pg, table):
    predicate = ""
    if table == "news_items":
        # Only the recoverable processing queue is needed during an outage.
        # Completed analysis payloads dominate the archive size and published
        # items are already protected from duplicates by published_news.
        predicate = (" WHERE last_seen_at >= CURRENT_TIMESTAMP - INTERVAL '4 days'"
                     " AND (processing_status IN ('collected','ready_to_publish')"
                     " OR (processing_status='failed' AND COALESCE(retry_count,0) < 10))")
    elif table == "published_news":
        # The full publication archive grows without bound. Failover only needs
        # the same recent working set that can reappear in active news feeds.
        predicate = " WHERE published_at >= CURRENT_TIMESTAMP - INTERVAL '4 days'"
    # Bound rows and bytes before pulling large JSON/text fields across the network.
    # Checkpoints store column names once. Counting every key on every row
    # incorrectly disables the recommendations backup well before its limit.
    # pack() still enforces the exact uncompressed and wire budgets.
    row_json = ("array_to_json(ARRAY(SELECT value FROM json_each(row_to_json(t))))"
                if table == "recommendations" else "row_to_json(t)")
    cur = await pg.execute(f"SELECT count(*), coalesce(sum(octet_length({row_json}::text)),0) FROM "
                           f"(SELECT * FROM {table}{predicate} LIMIT %s) t", (MAX_ROWS + 1,))
    count, size = await cur.fetchone()
    if count > MAX_ROWS or size > MAX_BYTES:
        raise BackupLimit("PostgreSQL checkpoint exceeds size budget")
    cur = await pg.execute(f"SELECT * FROM {table}{predicate}")
    cols = [d.name for d in cur.description]
    rows = [normalize(row) for row in await cur.fetchall()]
    cur = await pg.execute("SELECT id, fingerprint FROM triada_storage_receipts WHERE scope=%s "
                           "AND created_at >= now() - interval '7 days' ORDER BY created_at DESC LIMIT %s", (table, MAX_ROWS + 1))
    seen = dict(await cur.fetchall())
    if len(seen) > MAX_ROWS:
        raise BackupLimit("Receipt budget exceeded")
    return {"columns": cols, "rows": rows, "seen": seen}


async def schema(pg):
    migration = Path(__file__).resolve().parents[1] / "migrations" / "002_storage_failover.sql"
    await pg.execute(migration.read_text(encoding="utf-8"))
    for table in TABLES:
        await pg.execute("INSERT INTO triada_storage_versions VALUES (%s,%s,NULL) "
                         "ON CONFLICT DO NOTHING", (table, uuid.uuid4().hex))


def row_map(image, table):
    offset = image["columns"].index(TABLES[table])
    return {row[offset]: row for row in image["rows"]}


def upgrade_checkpoint(table, image):
    """Project legacy recommendations into the additive evaluation schema."""
    if table != "recommendations":
        return image
    from modules.track_record import EVALUATION_COLUMNS

    columns = image["columns"]
    ordered = [column for column in columns if column not in EVALUATION_COLUMNS] + list(EVALUATION_COLUMNS)
    if ordered == columns:
        return image
    offsets = {column: index for index, column in enumerate(columns)}
    return {**image, "columns": ordered,
            "rows": [[row[offsets[column]] if column in offsets else None for column in ordered]
                     for row in image["rows"]]}


async def apply_changes(pg, table, base, work):
    # Column names come only from the actual PostgreSQL schema.
    cur = await pg.execute(f"SELECT * FROM {table} LIMIT 0")
    columns = [d.name for d in cur.description]
    base = upgrade_checkpoint(table, base)
    work = upgrade_checkpoint(table, work)
    if columns != base["columns"] or columns != work["columns"]:
        raise Conflict("Checkpoint schema differs from PostgreSQL")
    old, new = row_map(base, table), row_map(work, table)
    pk = TABLES[table]
    # Release unique keys before re-inserting an item removed and then added
    # offline (the new row has a different identity).
    removed = old.keys() - new.keys()
    for ident in [*removed, *new]:
        before, after = old.get(ident), new.get(ident)
        if before == after:
            continue
        cur = await pg.execute(f"SELECT * FROM {table} WHERE {pk}=%s", (ident,))
        present = await cur.fetchone()
        if (normalize(present) if present else None) != before:
            raise Conflict("Concurrent modification of a backed-up row")
        if after is None:
            await pg.execute(f"DELETE FROM {table} WHERE {pk}=%s", (ident,))
        elif before is None:
            params = ",".join(["%s"] * len(columns))
            await pg.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({params})", after)
        else:
            assignments = ",".join(c+"=%s" for c in columns if c != pk)
            vals = [v for c, v in zip(columns, after) if c != pk]
            await pg.execute(f"UPDATE {table} SET {assignments} WHERE {pk}=%s", (*vals, ident))
    for ident in work["seen"].keys() - base["seen"].keys():
        await pg.execute("INSERT INTO triada_storage_receipts(scope,id,fingerprint) VALUES (%s,%s,%s)",
                         (table, ident, work["seen"][ident]))


async def sync(table):
    async with db_compat.connect_postgres() as conn:
        pg = conn.raw
        cur = await pg.execute("SELECT version,recovered FROM triada_storage_versions "
                               "WHERE scope=%s FOR UPDATE", (table,))
        version, recovered = await cur.fetchone()
        token, phase, rev = await fields(table, "token", "phase", "version")
        if phase in {"dirty", "recovering"}:
            fenced.add(table)
        if phase == "clean" and rev == version:
            fenced.discard(table)
            return
        await pg.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")
        if phase == "dirty":
            token = await change(table, token, phase="recovering")
            phase = "recovering"
        if phase == "recovering":
            set_mode(table, "recovering")
        if phase == "recovering" and recovered != token:
            actual, base, work = await fields(table, "token", "base", "work")
            if actual != token:
                raise Conflict("Recovery generation changed")
            await apply_changes(pg, table, unpack(base), unpack(work))
            version = uuid.uuid4().hex
            await pg.execute("UPDATE triada_storage_versions SET version=%s,recovered=%s WHERE scope=%s",
                             (version, token, table))
        try:
            blob = pack(await checkpoint(pg, table))
        except BackupUnavailable:
            if phase in (None, "clean", "preparing", "full"):
                await change(table, token, phase="full", version=version)
            raise
        # The receipt and row changes must commit before Redis releases the fence.
        await pg.commit()
        await change(table, token, phase="clean", version=version, base=blob, work="")
        fenced.discard(table)


class Transaction:
    """Storage functions borrow this connection; the outer operation owns commit."""
    def __init__(self, connection):
        self.execute = connection.execute

    async def commit(self):
        pass


async def invoke(fn, conn, args, kwargs):
    binding = db_compat.bound_connection.set(Transaction(conn))
    try:
        return await fn(*args, **kwargs)
    finally:
        db_compat.bound_connection.reset(binding)


async def offline(table, fn, args, kwargs, write, ident, fingerprint):
    from modules.storage import init_sqlite_schema
    token, phase, base, work = await fields(table, "token", "phase", "base", "work")
    if phase not in {"clean", "dirty"}:
        raise BackupUnavailable("No writable checkpoint: " + str(phase))
    image = upgrade_checkpoint(table, unpack(work if phase == "dirty" else base))
    if ident and ident in image["seen"]:
        if image["seen"][ident] != fingerprint:
            raise Conflict("Operation identifier reused")
        return
    async with aiosqlite.connect(":memory:") as local:
        await init_sqlite_schema(local)
        cols = image["columns"]
        cur = await local.execute(f"PRAGMA table_info({table})")
        if set(cols) != {r[1] for r in await cur.fetchall()}:
            raise Conflict("SQLite projection schema differs")
        params = ",".join("?" for _ in cols)
        await local.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({params})", image["rows"])
        if TABLES[table] == "id":
            # Keep offline identities outside the ordinary PostgreSQL sequence.
            await local.execute("DELETE FROM sqlite_sequence WHERE name=?", (table,))
            await local.execute("INSERT INTO sqlite_sequence VALUES (?,?)",
                                (table, (1 << 52) + secrets.randbits(50)))
        result = await invoke(fn, local, args, kwargs)
        if write:
            cur = await local.execute(f"SELECT {','.join(cols)} FROM {table}")
            image["rows"] = await cur.fetchall()
            if ident:
                image["seen"][ident] = fingerprint
            if len(image["rows"]) > MAX_ROWS or len(image["seen"]) > MAX_ROWS:
                raise BackupLimit("Offline capacity exceeded")
            await change(table, token, phase="dirty", work=pack(image))
        return result


class RecoveryRequired(BackupUnavailable):
    """Retry the operation after reconciling a durable offline generation."""


async def fence_primary_commit(table):
    # The version row is locked until COMMIT. A concurrent recovery waits for
    # the outcome before replacing this marker with a fresh primary image.
    # Rotate even a preparing/full/missing generation. An older sync may
    # already have committed its snapshot and still be waiting to publish it.
    script = """
local phase = redis.call('HGET', KEYS[1], 'phase')
if phase == 'dirty' or phase == 'recovering' then return 0 end
redis.call('HSET', KEYS[1], 'phase', 'preparing', 'token', ARGV[1])
return 1
"""
    result = await redis_command(["EVAL", script, 1, key(table), uuid.uuid4().hex])
    if result == 0:
        fenced.add(table)
        raise RecoveryRequired("Pending offline changes")
    if result != 1:
        raise BackupUnavailable("Unconfirmed primary commit fence")


async def primary(table, fn, args, kwargs, write, ident, fingerprint):
    async with db_compat.connect_postgres() as conn:
        if write:
            await conn.raw.execute("UPDATE triada_storage_versions SET version=%s WHERE scope=%s",
                                   (uuid.uuid4().hex, table))
        else:
            # A different worker may have acknowledged an offline write.
            phase, = await fields(table, "phase")
            if phase in {"dirty", "recovering"}:
                fenced.add(table)
                raise RecoveryRequired("Pending offline changes")
        if ident:
            cur = await conn.raw.execute("INSERT INTO triada_storage_receipts(scope,id,fingerprint) "
                                         "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                                         (table, ident, fingerprint))
            if not await cur.fetchone():
                cur = await conn.raw.execute("SELECT fingerprint FROM triada_storage_receipts "
                                             "WHERE scope=%s AND id=%s", (table, ident))
                if (await cur.fetchone())[0] != fingerprint:
                    raise Conflict("Operation identifier reused")
                return
        result = await invoke(fn, conn, args, kwargs)
        if write:
            # Without a durable fence a restart could use an old clean image
            # and acknowledge the same operation a second time.
            await fence_primary_commit(table)
            # From here a broken connection has an unknown commit outcome. Never
            # execute the same financial operation in Redis on that evidence.
            try:
                await conn.raw.commit()
            except Exception as exc:
                if availability_error(exc):
                    record_outage(exc)
                    set_mode(table, "commit unknown")
                    raise BackupUnavailable("PostgreSQL commit outcome unknown") from None
                raise
        return result


def operation(table, write):
    def decorate(fn):
        @functools.wraps(fn)
        async def route(*args, **kwargs):
            ident = kwargs.pop("operation_id", None)
            if not enabled():
                return await fn(*args, **kwargs)
            fingerprint = None
            if ident:
                fingerprint = hashlib.sha256(json.dumps([fn.__name__, args, kwargs], sort_keys=True,
                                                       allow_nan=False).encode()).hexdigest()
            if initialized and time.monotonic() >= primary_down_until:
                try:
                    if table in fenced or modes.get(table) == "reserve":
                        await sync(table)
                    try:
                        value = await primary(table, fn, args, kwargs, write, ident, fingerprint)
                    except (RecoveryRequired, ConcurrentChange):
                        await sync(table)
                        value = await primary(table, fn, args, kwargs, write, ident, fingerprint)
                except BackupUnavailable:
                    raise
                except Exception as exc:
                    if not availability_error(exc):
                        raise
                    record_outage(exc)
                else:
                    if write:
                        if table.startswith("user_"):
                            unconfirmed.add(table)
                        pending_refresh[table] = uuid.uuid4().hex
                    if write and table.startswith("user_"):
                        try:
                            await refresh(table)
                        except Exception as exc:
                            # The primary transaction has already committed.
                            if availability_error(exc):
                                record_outage(exc)
                            else:
                                log.error("Backup refresh failed: %s", type(exc).__name__)
                            set_mode(table, "backup impaired")
                    return value
            try:
                if table in unconfirmed:
                    raise BackupUnavailable("Latest primary write is not backed up yet")
                for attempt in range(3):
                    try:
                        value = await offline(table, fn, args, kwargs, write, ident, fingerprint)
                        break
                    except ConcurrentChange:
                        if attempt == 2:
                            raise
                        await asyncio.sleep(0)
                if write:
                    fenced.add(table)
            except BackupLimit:
                set_mode(table, "backup limit")
                raise
            except BackupUnavailable:
                set_mode(table, "unavailable")
                raise
            set_mode(table, "reserve")
            return value
        return route
    return decorate


def record_outage(exc):
    global primary_down_until
    primary_down_until = time.monotonic() + PROBE_SECONDS
    quota = getattr(exc, "sqlstate", "") == "53000" or "quota" in str(exc).lower()
    set_mode("postgres", "postgres quota" if quota else "offline")


async def refresh(table):
    import psycopg
    generation = pending_refresh.get(table)
    try:
        await sync(table)
    except ConcurrentChange:
        return
    except (Conflict, psycopg.IntegrityError):
        set_mode(table, "conflict")
    except BackupLimit:
        set_mode(table, "backup limit")
    except BackupUnavailable:
        set_mode(table, "backup impaired")
    else:
        set_mode(table, "primary")
        if pending_refresh.get(table) == generation:
            pending_refresh.pop(table, None)
            unconfirmed.discard(table)


async def start(initialize):
    global initialized, primary_down_until
    try:
        await initialize()
        async with db_compat.connect_postgres() as conn:
            await schema(conn.raw)
        initialized = True
        primary_down_until = 0
        for table in TABLES:
            await refresh(table)
    except Exception as exc:
        if not availability_error(exc):
            raise
        record_outage(exc)
    else:
        set_mode("postgres", "primary")


MODE_LABELS = {
    "capacity ok": "в пределах бюджета", "capacity warning": "занято от 80% бюджета",
    "recovering": "восстановление из Redis", "primary": "основная БД", "reserve": "резерв Redis", "offline": "нет связи",
    "postgres quota": "исчерпана квота Neon", "backup limit": "достигнут лимит резерва",
    "unavailable": "операция недоступна", "backup impaired": "резерв не подтверждён",
    "conflict": "конфликт при восстановлении", "commit unknown": "результат COMMIT неизвестен",
}

async def monitor(initialize, notify):
    previous = {}
    next_measure = 0
    next_refresh = time.monotonic() + 300
    while True:
        if notify is not None and modes != previous:
            try:
                observed = dict(modes)
                from modules.status_format import storage_changes
                await notify(storage_changes(previous, observed, MODE_LABELS))
                previous = observed
            except Exception as exc:
                log.warning("Storage notification failed: %s", type(exc).__name__)
        await asyncio.sleep(5)
        if primary_down_until and time.monotonic() < primary_down_until:
            continue
        if not primary_down_until and initialized and time.monotonic() < next_refresh:
            continue
        next_refresh = time.monotonic() + 300
        try:
            if not initialized or primary_down_until:
                await start(initialize)
            else:
                for table in TABLES:
                    if table in pending_refresh or modes.get(table) != "primary":
                        await refresh(table)
            if initialized and not primary_down_until and time.monotonic() >= next_measure:
                await measure_capacity()
                next_measure = time.monotonic() + 3600
        except Exception as exc:
            log.warning("Storage probe failed: %s", type(exc).__name__)
            if availability_error(exc):
                record_outage(exc)


usage = {}


def record_capacity(store, used, limit):
    """Report observed bytes and optionally compare them to an operator budget."""
    limit = int(limit or 0)
    usage[store] = {"used_bytes": int(used), "budget_bytes": limit or None,
                    "measured_at": datetime.now(timezone.utc).isoformat()}
    if limit > 0:
        set_mode(store + " capacity", "capacity warning" if int(used) >= limit * .8 else "capacity ok")


async def measure_capacity():
    try:
        async with db_compat.connect_postgres() as conn:
            cur = await conn.raw.execute("SELECT pg_database_size(current_database())")
            used, = await cur.fetchone()
            record_capacity("postgres", used, os.getenv("TRIADA_PG_STORAGE_BUDGET_BYTES"))
    except Exception as exc:
        log.warning("PostgreSQL capacity measurement unavailable: %s", type(exc).__name__)
    try:
        info = await redis_command(["INFO", "memory"])
        if isinstance(info, str):
            info = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
        if isinstance(info, dict) and "used_memory" in info:
            record_capacity("redis", info["used_memory"], os.getenv("TRIADA_REDIS_STORAGE_BUDGET_BYTES")
                            or info.get("maxmemory"))
    except Exception as exc:
        log.warning("Redis capacity measurement unavailable: %s", type(exc).__name__)


def admin_summary():
    lines = [f"{table} — {MODE_LABELS[mode]}" for table, mode in sorted(modes.items())]
    for store, sample in sorted(usage.items()):
        used = sample["used_bytes"] / (1024 ** 2)
        limit = sample["budget_bytes"]
        budget = f" из {limit / (1024 ** 2):.1f}" if limit else ""
        lines.append(f"{store}: {used:.1f}{budget} МиБ · {sample['measured_at'][:16]} UTC")
    return "\n".join(lines) or "Идёт проверка хранилищ"
