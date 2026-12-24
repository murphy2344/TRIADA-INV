from modules import db_compat, failover
from modules.track_record import ENTRY_PREFIX, VERIFIED, SCORED
import logging
from config.config import DB_PATH
import os

logger = logging.getLogger(__name__)

async def init_db():
    if failover.enabled():
        return await failover.start(initialize_primary)
    return await initialize_primary()


async def initialize_primary():
    if db_compat.is_postgres():
        # The migration is intentionally explicit and version-controlled.
        from pathlib import Path
        migration = Path(__file__).resolve().parent.parent / "migrations" / "001_initial_postgres.sql"
        if not migration.exists():
            raise RuntimeError(f"PostgreSQL migration file not found: {migration}")
        async with db_compat.connect(DB_PATH) as db:
            sql = migration.read_text(encoding="utf-8")
            sql = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
            for statement in sql.split(";"):
                statement = statement.strip()
                if statement:
                    await db.execute(statement)
            # PostgreSQL migrations may be rerun safely because tables use IF NOT EXISTS.
        logger.info("PostgreSQL database initialized")
        return
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    async with db_compat.connect(DB_PATH) as db:
        await init_sqlite_schema(db)
    logger.info("Database initialized")

async def init_sqlite_schema(db):
    await db.execute("""
        CREATE TABLE IF NOT EXISTS published_news (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id TEXT UNIQUE,
            title TEXT,
            source TEXT,
            url TEXT,
            published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            post_type TEXT
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS news_items (
            news_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source TEXT,
            source_domain TEXT,
            url TEXT,
            summary TEXT,
            published_at TEXT,
            source_count INTEGER DEFAULT 1,
            corroborating_sources_json TEXT,
            first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            processed_at TIMESTAMP,
            processing_status TEXT DEFAULT 'collected',
            analysis_json TEXT,
            post_type TEXT,
            retry_count INTEGER DEFAULT 0
        )
    """)
    async with db.execute("PRAGMA table_info(news_items)") as cursor:
        news_columns = {row[1] for row in await cursor.fetchall()}
    if "source_count" not in news_columns:
        await db.execute("ALTER TABLE news_items ADD COLUMN source_count INTEGER DEFAULT 1")
    if "corroborating_sources_json" not in news_columns:
        await db.execute("ALTER TABLE news_items ADD COLUMN corroborating_sources_json TEXT")
    if "retry_count" not in news_columns:
        await db.execute("ALTER TABLE news_items ADD COLUMN retry_count INTEGER DEFAULT 0")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_news_items_published_at ON news_items(published_at)")
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_news_items_edition_date "
        "ON news_items(post_type, (COALESCE(published_at, '')), news_id) "
        "WHERE processing_status = 'published' AND analysis_json IS NOT NULL"
    )
    await db.execute("CREATE INDEX IF NOT EXISTS idx_news_items_status ON news_items(processing_status, last_seen_at)")
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_news_items_feed_order "
        "ON news_items((COALESCE(processed_at, first_seen_at)), news_id) "
        "WHERE processing_status = 'published' AND analysis_json IS NOT NULL"
    )
    await db.execute("""
        CREATE TABLE IF NOT EXISTS bot_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT UNIQUE,
            posts_count INTEGER DEFAULT 0,
            errors_count INTEGER DEFAULT 0
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS recommendations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT,
            subject TEXT,
            recommendation TEXT,
            price_at_post REAL,
            posted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            checked INTEGER DEFAULT 0,
            correct INTEGER,
            price_after REAL,
            signal_id TEXT,
            entry_time TIMESTAMP,
            category TEXT DEFAULT 'market_move',
            confidence REAL,
            source TEXT,
            horizon_hours INTEGER DEFAULT 24,
            pnl_percent REAL,
            max_drawdown_percent REAL,
            direction_correct INTEGER
        )
    """)
    async with db.execute("PRAGMA table_info(recommendations)") as cursor:
        columns = {row[1] for row in await cursor.fetchall()}
    migrations = {
        "signal_id": "TEXT",
        "entry_time": "TIMESTAMP",
        "category": "TEXT DEFAULT 'market_move'",
        "confidence": "REAL",
        "source": "TEXT",
        "horizon_hours": "INTEGER DEFAULT 24",
        "pnl_percent": "REAL",
        "max_drawdown_percent": "REAL",
        "direction_correct": "INTEGER",
        "evaluated_at": "TIMESTAMP",
        "benchmark_symbol": "TEXT",
        "benchmark_start": "TIMESTAMP",
        "benchmark_pnl_percent": "REAL",
        "matched_excess_percent": "REAL",
        "round_trip_cost_bps": "INTEGER",
        "net_pnl_percent": "REAL",
    }
    for column, definition in migrations.items():
        if column not in columns:
            await db.execute(
                f"ALTER TABLE recommendations ADD COLUMN {column} {definition}"
            )
    await db.execute("""
        CREATE TABLE IF NOT EXISTS bot_meta (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    # User portfolios
    await db.execute("""
        CREATE TABLE IF NOT EXISTS user_portfolios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            ticker TEXT,
            quantity REAL,
            avg_price REAL,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, ticker)
        )
    """)
    # User price alerts
    await db.execute("""
        CREATE TABLE IF NOT EXISTS user_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            ticker TEXT,
            alert_type TEXT DEFAULT 'price',
            target_price REAL,
            direction TEXT,
            params TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            triggered INTEGER DEFAULT 0
        )
    """)
    # User watchlists
    await db.execute("""
        CREATE TABLE IF NOT EXISTS user_watchlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            ticker TEXT,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, ticker)
        )
    """)
    await db.commit()

@failover.operation("published_news", write=False)
async def is_published(news_id: str) -> bool:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id FROM published_news WHERE news_id = ?", (news_id,)
        ) as cursor:
            return await cursor.fetchone() is not None

@failover.operation("published_news", write=True)
async def mark_published(news_id: str, title: str, source: str, url: str, post_type: str):
    async with db_compat.connect(DB_PATH) as db:
        try:
            await db.execute(
                "INSERT OR IGNORE INTO published_news (news_id, title, source, url, post_type) VALUES (?, ?, ?, ?, ?)",
                (news_id, title, source, url, post_type)
            )
            await db.commit()
        except Exception as e:
            logger.error(f"DB mark_published error: {e}")
            raise

@failover.operation("published_news", write=False)
async def get_recent_titles(hours: int = 6) -> list:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT title FROM published_news WHERE published_at > datetime('now', ? || ' hours')",
            (f"-{hours}",)
        ) as cursor:
            rows = await cursor.fetchall()
            return [r[0] for r in rows]

@failover.operation("bot_stats", write=True)
async def increment_stats():
    from datetime import date
    today = date.today().isoformat()
    async with db_compat.connect(DB_PATH) as db:
        try:
            await db.execute(
                "INSERT INTO bot_stats (date, posts_count) VALUES (?, 1) "
                "ON CONFLICT(date) DO UPDATE SET posts_count = bot_stats.posts_count + EXCLUDED.posts_count",
                (today,)
            )
            await db.commit()
        except Exception as e:
            logger.error(f"DB increment_stats error: {e}")
            raise

@failover.operation("bot_stats", write=True)
async def increment_error_stats():
    """Increment the daily error counter used by the health dashboard."""
    from datetime import date
    today = date.today().isoformat()
    async with db_compat.connect(DB_PATH) as db:
        try:
            await db.execute(
                "INSERT INTO bot_stats (date, errors_count) VALUES (?, 1) "
                "ON CONFLICT(date) DO UPDATE SET errors_count = bot_stats.errors_count + 1",
                (today,)
            )
            await db.commit()
        except Exception as e:
            logger.error("DB increment_error_stats error: %s", e)
            raise


@failover.operation("bot_stats", write=False)
async def get_today_stats() -> dict:
    from datetime import date
    today = date.today().isoformat()
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT posts_count, errors_count FROM bot_stats WHERE date = ?", (today,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return {"posts": row[0], "errors": row[1]}
            return {"posts": 0, "errors": 0}


@failover.operation("recommendations", write=True)
async def save_recommendation(
    ticker: str,
    subject: str,
    recommendation: str,
    price_at_post: float | None,
    category: str = "market_move",
    confidence: float | None = None,
    source: str = "",
    *, quote_end: str | None = None, quote_identity: str | None = None,
):
    """Сохраняет рекомендацию с ценой на момент публикации — для последующей
    проверки трек-рекорда через 24 часа. Вызывается только когда есть тикер
    и рекомендация не 'neutral' (для neutral нет чёткого направления, которое
    можно проверить)."""
    async with db_compat.connect(DB_PATH) as db:
        try:
            from datetime import datetime, timezone
            from modules.track_record import horizon_for
            now = datetime.now(timezone.utc)
            await db.execute(
                "INSERT INTO recommendations "
                "(ticker, subject, recommendation, price_at_post, signal_id, entry_time, "
                "category, confidence, source, horizon_hours) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ticker, subject, recommendation, price_at_post,
                    (f"{ENTRY_PREFIX}{quote_end}|{quote_identity}|{ticker}:{now.isoformat()}"
                     if quote_end and quote_identity else f"{ticker}:{now.isoformat()}"),
                    now.isoformat(), category,
                    confidence, source, horizon_for(category),
                ),
            )
            await db.commit()
        except Exception as e:
            logger.error(f"DB save_recommendation error: {e}")
            raise


@failover.operation("recommendations", write=False)
async def get_unchecked_recommendations(older_than_hours: int | None = None) -> list:
    """Return unchecked signals whose configured horizon has elapsed."""
    async with db_compat.connect(DB_PATH) as db:
        if older_than_hours is None:
            query = (
                "SELECT id, ticker, recommendation, price_at_post, category, confidence, "
                "source, horizon_hours, posted_at, entry_time, signal_id FROM recommendations "
                f"WHERE checked = 0 AND {VERIFIED} AND posted_at >= datetime('now', ? || ' days') "
                "AND datetime('now') >= "
                "datetime(COALESCE(entry_time, posted_at), '+' || COALESCE(horizon_hours, 24) || ' hours')"
            )
            params = ("-12",)
        else:
            query = (
                "SELECT id, ticker, recommendation, price_at_post, category, confidence, "
                "source, horizon_hours, posted_at, entry_time, signal_id FROM recommendations "
                "WHERE checked = 0 AND posted_at <= datetime('now', ? || ' hours')"
            )
            params = (f"-{older_than_hours}",)
        async with db.execute(
            query, params,
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "id": r[0], "ticker": r[1], "recommendation": r[2],
                    "price_at_post": r[3], "category": r[4] or "market_move",
                    "confidence": r[5], "source": r[6] or "",
                    "horizon_hours": r[7] or 24, "posted_at": r[8], "entry_time": r[9],
                    "identity": (r[10] or "").partition("|")[2].partition("|")[0],
                }
                for r in rows
            ]


@failover.operation("recommendations", write=True)
async def update_recommendation_result(
    rec_id: int,
    price_after: float,
    correct: bool,
    pnl_percent: float | None = None,
    max_drawdown_percent: float | None = None,
    evaluated_at: str | None = None,
    *,
    evaluation: dict | None = None,
):
    evaluation = evaluation or {}
    async with db_compat.connect(DB_PATH) as db:
        try:
            await db.execute(
                "UPDATE recommendations SET checked = 1, correct = ?, "
                "direction_correct = ?, price_after = ?, pnl_percent = ?, "
                "max_drawdown_percent = ?, evaluated_at = ?, benchmark_symbol = ?, benchmark_start = ?, "
                "benchmark_pnl_percent = ?, matched_excess_percent = ?, round_trip_cost_bps = ?, net_pnl_percent = ? "
                "WHERE id = ? AND checked = 0",
                (
                    1 if correct else 0, 1 if correct else 0, price_after,
                    pnl_percent, max_drawdown_percent, evaluated_at,
                    evaluation.get("benchmark_symbol"), evaluation.get("benchmark_start"),
                    evaluation.get("benchmark_pnl_percent"), evaluation.get("matched_excess_percent"),
                    evaluation.get("round_trip_cost_bps"), evaluation.get("net_pnl_percent"), rec_id,
                ),
            )
            await db.commit()
        except Exception as e:
            logger.error(f"DB update_recommendation_result error: {e}")
            raise


@failover.operation("recommendations", write=False)
async def get_accuracy_stats(days: int = 7, *, fixed_horizon: bool = False, verified_only: bool = False, details: bool = True) -> dict:
    """% попаданий рекомендаций за последние N дней — для weekly recap и /status."""
    horizon_filter = f"AND {SCORED} " if verified_only else ("AND evaluated_at IS NOT NULL " if fixed_horizon else "")
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*), SUM(correct), AVG(pnl_percent), COUNT(net_pnl_percent), AVG(net_pnl_percent), "
            "COUNT(matched_excess_percent), AVG(matched_excess_percent) FROM recommendations "
            "WHERE checked = 1 " + horizon_filter + "AND posted_at >= datetime('now', ? || ' days')",
            (f"-{days}",),
        ) as cursor:
            row = await cursor.fetchone()
            total = row[0] or 0
            correct = row[1] or 0
            accuracy = round(correct / total * 100) if total else None
            async with db.execute(
                "SELECT COUNT(*), "
                "SUM(CASE WHEN checked = 0 THEN 1 ELSE 0 END), "
                f"SUM(CASE WHEN checked = 0 AND {VERIFIED} AND posted_at >= datetime('now', ? || ' days') THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN price_at_post IS NULL THEN 1 ELSE 0 END) "
                "FROM recommendations WHERE posted_at >= datetime('now', ? || ' days')",
                ("-12", f"-{days}"),
            ) as all_cursor:
                all_row = await all_cursor.fetchone()
            pending = (all_row[2] if verified_only else all_row[1]) or 0
            diagnostics = {"missing_entry": all_row[3] or 0}
            if verified_only and details:
                from modules.track_record import evidence
                async with db.execute(
                    "SELECT recommendation, horizon_hours, correct, net_pnl_percent FROM recommendations "
                    f"WHERE checked = 1 AND {SCORED} AND posted_at >= datetime('now', ? || ' days')",
                    (f"-{days}",),
                ) as sample:
                    diagnostics["evidence"] = evidence(await sample.fetchall())
            calibration = []
            if fixed_horizon and details:
                async with db.execute(
                    "SELECT CASE WHEN confidence < 0.5 THEN 0 WHEN confidence < 0.7 THEN 1 "
                    "WHEN confidence < 0.9 THEN 2 ELSE 3 END AS bucket, COUNT(*), AVG(confidence), AVG(CAST(correct AS REAL)) "
                    "FROM recommendations WHERE checked = 1 AND evaluated_at IS NOT NULL AND correct IS NOT NULL "
                    f"{horizon_filter}AND confidence >= 0 AND confidence <= 1 AND posted_at >= datetime('now', ? || ' days') "
                    "GROUP BY 1 ORDER BY 1", (f"-{days}",),
                ) as confidence_cursor:
                    labels = ("0–49%", "50–69%", "70–89%", "90–100%")
                    calibration = [
                        {"range": labels[bucket], "count": n, "mean_confidence_pct": round(float(expected) * 100, 1),
                         "hit_rate_pct": round(float(actual) * 100, 1)}
                        for bucket, n, expected, actual in await confidence_cursor.fetchall()
                    ]
            return {
                **diagnostics,
                # total remains the count of checked records for backward compatibility.
                "total": total,
                "correct": correct,
                "accuracy_pct": accuracy,
                "avg_pnl": round(row[2], 2) if row[2] is not None else 0.0,
                "net_count": row[3] or 0,
                "avg_net_pct": round(row[4], 2) if row[4] is not None else None,
                "benchmark_count": row[5] or 0,
                "avg_excess_pct": round(row[6], 2) if row[6] is not None else None,
                "calibration": calibration,
                "recorded": all_row[0] or 0,
                "pending": pending,
                "excluded": max(0, (all_row[0] or 0) - pending - total) if verified_only else 0,
                "legacy": max(0, (all_row[0] or 0) - (all_row[1] or 0) - total) if fixed_horizon else 0,
            }


@failover.operation("recommendations", write=False)
async def get_track_record_by_category(days: int = 7, *, fixed_horizon: bool = False, verified_only: bool = False) -> list[dict]:
    horizon_filter = f"AND {SCORED} " if verified_only else ("AND evaluated_at IS NOT NULL " if fixed_horizon else "")
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT category, COUNT(*), SUM(correct), AVG(pnl_percent) "
            "FROM recommendations WHERE checked = 1 " + horizon_filter
            + "AND posted_at >= datetime('now', ? || ' days') GROUP BY category",
            (f"-{days}",),
        ) as cursor:
            rows = await cursor.fetchall()
    result = []
    for category, count, correct, avg_pnl in rows:
        result.append({
            "category": category or "market_move",
            "count": count,
            "correct": correct or 0,
            "accuracy_pct": round((correct or 0) / count * 100) if count else 0,
            "avg_pnl": round(avg_pnl, 2) if avg_pnl is not None else 0.0,
        })
    return result


@failover.operation("recommendations", write=False)
async def get_recent_recommendations(days: int = 30, limit: int = 100, *, verified_only: bool = False) -> list[dict]:
    """Return a bounded, newest-first Track Record feed for the Mini App."""
    safe_days = max(1, min(int(days), 365))
    safe_limit = max(1, min(int(limit), 200))
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, ticker, subject, recommendation, price_at_post, price_after, "
            "pnl_percent, max_drawdown_percent, checked, correct, confidence, "
            "source, horizon_hours, posted_at, category, entry_time, evaluated_at, benchmark_symbol, "
            "benchmark_start, benchmark_pnl_percent, matched_excess_percent, round_trip_cost_bps, net_pnl_percent, "
            f"CASE WHEN checked = 1 AND {SCORED} THEN 'scored' "
            f"WHEN checked = 0 AND {VERIFIED} AND posted_at >= datetime('now', ? || ' days') THEN 'pending' "
            f"WHEN checked = 0 AND {VERIFIED} THEN 'expired' ELSE 'review' END, signal_id "
            "FROM recommendations WHERE posted_at >= datetime('now', ? || ' days') "
            "ORDER BY posted_at DESC LIMIT ?",
            ("-12", f"-{safe_days}", safe_limit),
        ) as cursor:
            rows = await cursor.fetchall()
    records = [
        {
            "id": row[0], "ticker": row[1] or "", "subject": row[2] or "",
            "recommendation": row[3] or "neutral", "price_at_post": row[4],
            "price_after": row[5], "pnl_percent": row[6],
            "max_drawdown_percent": row[7], "checked": bool(row[8]),
            "correct": bool(row[9]) if row[8] else None, "confidence": row[10],
            "source": row[11] or "", "horizon_hours": row[12],
            "posted_at": str(row[13] or ""), "category": row[14] or "market_move",
            "entry_time": str(row[15]) if row[15] else None, "evaluated_at": str(row[16]) if row[16] else None,
            "benchmark_symbol": row[17], "benchmark_start": str(row[18]) if row[18] else None,
            "benchmark_pnl_percent": row[19], "matched_excess_percent": row[20],
            "round_trip_cost_bps": row[21], "net_pnl_percent": row[22],
            "quality": row[23],
            "quote_identity": (row[24] or "").partition("|")[2].partition("|")[0] or None,
            "quote_end": row[24][len(ENTRY_PREFIX):].split("|")[0] if (row[24] or "").startswith(ENTRY_PREFIX) else None,
        }
        for row in rows
    ]
    if verified_only:
        for record in records:
            if record["quality"] in ("review", "expired"):
                for key in ("price_at_post", "price_after", "correct", "pnl_percent", "net_pnl_percent",
                            "max_drawdown_percent", "matched_excess_percent", "benchmark_pnl_percent"):
                    record[key] = None
    return records


@failover.operation("bot_meta", write=False)
async def get_meta(key: str) -> str | None:
    """Универсальное key-value хранилище для мелких значений (например,
    ID закреплённого сообщения с пульсом рынка)."""
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute("SELECT value FROM bot_meta WHERE key = ?", (key,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None


@failover.operation("bot_meta", write=True)
async def set_meta(key: str, value: str):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO bot_meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await db.commit()


async def was_alerted_recently(ticker: str, signal_type: str, cooldown_hours: int = 24) -> bool:
    """Return True only while the configured technical-alert cooldown is active."""
    from datetime import datetime, timedelta, timezone

    key = f"ta_alert:{ticker}:{signal_type}"
    value = await get_meta(key)
    if not value:
        return False
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)
        return datetime.now(timezone.utc) - timestamp < timedelta(hours=max(0, cooldown_hours))
    except (TypeError, ValueError):
        logger.warning("Invalid technical-alert timestamp for %s/%s", ticker, signal_type)
        return False


async def mark_alerted(ticker: str, signal_type: str):
    key = f"ta_alert:{ticker}:{signal_type}"
    import datetime
    await set_meta(key, datetime.datetime.utcnow().isoformat())


@failover.operation("bot_meta", write=True)
async def clear_stale_alerts(cooldown_hours: int = 24):
    """Чистит записи об алертах старше cooldown_hours — вызывать периодически,
    иначе was_alerted_recently будет молчать вечно (bot_meta без TTL)."""
    import datetime
    cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=cooldown_hours)
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT key, value FROM bot_meta WHERE substr(key, 1, 9) = ?",
            ("ta_alert:",),
        ) as cursor:
            rows = await cursor.fetchall()
        for key, value in rows:
            try:
                ts = datetime.datetime.fromisoformat(value)
                expired = ts < cutoff
            except (TypeError, ValueError):
                continue
            if expired:
                await db.execute("DELETE FROM bot_meta WHERE key = ?", (key,))
        await db.commit()


# ─── User Portfolio Functions ────────────────────────────────────────────────

@failover.operation("user_portfolios", write=True)
async def add_to_portfolio(user_id: int, ticker: str, quantity: float, avg_price: float):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO user_portfolios (user_id, ticker, quantity, avg_price)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id, ticker) DO UPDATE SET
               quantity = user_portfolios.quantity + EXCLUDED.quantity,
               avg_price = ((user_portfolios.quantity * user_portfolios.avg_price +
                            excluded.quantity * excluded.avg_price) /
                           (user_portfolios.quantity + excluded.quantity))""",
            (user_id, ticker.upper(), quantity, avg_price)
        )
        await db.commit()


@failover.operation("user_portfolios", write=True)
async def remove_from_portfolio(user_id: int, ticker: str, quantity: float = None):
    async with db_compat.connect(DB_PATH) as db:
        if quantity is None:
            await db.execute(
                "DELETE FROM user_portfolios WHERE user_id = ? AND ticker = ?",
                (user_id, ticker.upper())
            )
        else:
            await db.execute(
                """UPDATE user_portfolios SET quantity = quantity - ?
                   WHERE user_id = ? AND ticker = ?""",
                (quantity, user_id, ticker.upper())
            )
            await db.execute(
                "DELETE FROM user_portfolios WHERE user_id = ? AND quantity <= 0",
                (user_id,)
            )
        await db.commit()


@failover.operation("user_portfolios", write=False)
async def get_portfolio(user_id: int) -> list:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT ticker, quantity, avg_price FROM user_portfolios WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [{"ticker": r[0], "quantity": r[1], "avg_price": r[2]} for r in rows]


# ─── User Alerts Functions ───────────────────────────────────────────────────

@failover.operation("user_alerts", write=True)
async def add_alert(user_id: int, ticker: str, target_price: float, direction: str):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO user_alerts (user_id, ticker, alert_type, target_price, direction)
               VALUES (?, ?, 'price', ?, ?)""",
            (user_id, ticker.upper(), target_price, direction)
        )
        await db.commit()


@failover.operation("user_alerts", write=True)
async def add_smart_alert(user_id: int, ticker: str, alert_type: str, params: dict = None):
    """Add a smart alert (breakout, RSI, volume, etc.)."""
    import json
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO user_alerts (user_id, ticker, alert_type, params)
               VALUES (?, ?, ?, ?)""",
            (user_id, ticker.upper(), alert_type, json.dumps(params or {}))
        )
        await db.commit()


@failover.operation("user_alerts", write=False)
async def get_user_alerts(user_id: int) -> list:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            """SELECT id, ticker, alert_type, target_price, direction, params FROM user_alerts
               WHERE user_id = ? AND triggered = 0""",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            import json
            return [
                {
                    "id": r[0],
                    "ticker": r[1],
                    "alert_type": r[2] or "price",
                    "target_price": r[3],
                    "direction": r[4],
                    "params": json.loads(r[5]) if r[5] else {}
                }
                for r in rows
            ]


@failover.operation("user_alerts", write=False)
async def get_all_active_alerts() -> list:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, user_id, ticker, alert_type, target_price, direction, params FROM user_alerts WHERE triggered = 0"
        ) as cursor:
            rows = await cursor.fetchall()
            import json
            return [
                {
                    "id": r[0],
                    "user_id": r[1],
                    "ticker": r[2],
                    "alert_type": r[3] or "price",
                    "target_price": r[4],
                    "direction": r[5],
                    "params": json.loads(r[6]) if r[6] else {}
                }
                for r in rows
            ]


@failover.operation("user_alerts", write=True)
async def mark_alert_triggered(alert_id: int):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE user_alerts SET triggered = 1 WHERE id = ?",
            (alert_id,)
        )
        await db.commit()


@failover.operation("user_alerts", write=True)
async def delete_alert(user_id: int, alert_id: int):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM user_alerts WHERE id = ? AND user_id = ?",
            (alert_id, user_id)
        )
        await db.commit()


# ─── User Watchlist Functions ────────────────────────────────────────────────

@failover.operation("user_watchlists", write=True)
async def add_to_watchlist(user_id: int, ticker: str):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO user_watchlists (user_id, ticker) VALUES (?, ?)",
            (user_id, ticker.upper())
        )
        await db.commit()


@failover.operation("user_watchlists", write=True)
async def remove_from_watchlist(user_id: int, ticker: str):
    async with db_compat.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM user_watchlists WHERE user_id = ? AND ticker = ?",
            (user_id, ticker.upper())
        )
        await db.commit()


@failover.operation("user_watchlists", write=False)
async def get_watchlist(user_id: int) -> list:
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT ticker FROM user_watchlists WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [r[0] for r in rows]


@failover.operation("news_items", write=True)
async def archive_news_items(items: list[dict]) -> int:
    """Persist raw collected news before analysis; safe to call repeatedly."""
    if not items:
        return 0
    import json
    from modules.news_sources import _news_timestamp
    from datetime import timezone
    archived = 0
    async with db_compat.connect(DB_PATH) as db:
        for item in items:
            news_id = str(item.get("id") or "").strip()
            title = str(item.get("title") or "").strip()
            source_time = _news_timestamp(item.get("published_at"))
            published = source_time.astimezone(timezone.utc).isoformat() if source_time else ""
            if not news_id or not title:
                continue
            await db.execute(
                """
                INSERT INTO news_items
                    (news_id, title, source, source_domain, url, summary, published_at, source_count, corroborating_sources_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(news_id) DO UPDATE SET
                    last_seen_at = CURRENT_TIMESTAMP,
                    summary = CASE
                        WHEN excluded.summary IS NOT NULL AND excluded.summary <> ''
                        THEN excluded.summary ELSE news_items.summary END,
                    published_at = CASE
                        WHEN excluded.published_at IS NOT NULL AND excluded.published_at <> ''
                        THEN excluded.published_at ELSE news_items.published_at END,
                    source_count = excluded.source_count,
                    corroborating_sources_json = excluded.corroborating_sources_json
                WHERE
                    COALESCE(excluded.summary, '') <> COALESCE(news_items.summary, '')
                    OR COALESCE(excluded.published_at, '') <> COALESCE(news_items.published_at, '')
                    OR COALESCE(excluded.source_count, 1) <> COALESCE(news_items.source_count, 1)
                    OR COALESCE(excluded.corroborating_sources_json, '') <> COALESCE(news_items.corroborating_sources_json, '')
                """,
                (
                    news_id, title, str(item.get("source") or ""),
                    str(item.get("source_domain") or ""), str(item.get("url") or ""),
                    str(item.get("summary") or ""), published,
                    int(item.get("source_count") or 1),
                    json.dumps(item.get("corroborating_sources") or [], ensure_ascii=False),
                ),
            )
            publication = item.get("publication")
            if publication is not None:
                await db.execute(
                    "UPDATE news_items SET processing_status = 'published', analysis_json = ?, "
                    "post_type = ?, processed_at = CURRENT_TIMESTAMP WHERE news_id = ?",
                    (json.dumps(publication, ensure_ascii=False), publication["edition"], news_id),
                )
            archived += 1
        await db.commit()
    logger.info("NEWS_ARCHIVE_UPSERT count=%d", archived)
    return archived


@failover.operation("news_items", write=True)
async def update_news_processing(
    news_id: str, status: str, analysis: dict | None = None, post_type: str | None = None
) -> bool:
    """Store the latest processing state and normalized AI result for an item."""
    import json
    if not news_id:
        return False
    payload = json.dumps(analysis, ensure_ascii=False, default=str) if analysis is not None else None
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            """
            UPDATE news_items
            SET processing_status = ?, analysis_json = COALESCE(?, analysis_json),
                post_type = COALESCE(?, post_type),
                retry_count = COALESCE(retry_count, 0) + CASE WHEN ? = 'failed' THEN 1 ELSE 0 END,
                processed_at = CASE WHEN ? IN ('analyzed', 'ready_to_publish', 'skipped', 'failed', 'published', 'duplicate')
                                    THEN CURRENT_TIMESTAMP ELSE processed_at END
            WHERE (processing_status <> 'published' OR ? = 'published') AND news_id = ?
            RETURNING news_id
            """,
            (status, payload, post_type, status, status, status, news_id),
        ) as cursor:
            changed = await cursor.fetchone() is not None
        await db.commit()
        return changed


@failover.operation("news_items", write=False)
async def get_pending_news(limit: int = 100) -> list[dict]:
    """Return collected news awaiting AI processing, newest sourced market events first."""
    import json
    from datetime import datetime, timedelta, timezone
    safe_limit = max(1, min(int(limit), 500))
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=72)).isoformat()
    # Retry transient AI/provider failures with exponential backoff. The cap
    # keeps retries alive long enough to outlast daily quota cooldowns without
    # letting a permanently broken item consume the queue forever.
    retry_conditions = []
    retry_params = []
    for retry_count in range(1, 10):
        delay_minutes = min(12 * 60, 15 * (2 ** (retry_count - 1)))
        # Keep this as an aware datetime: PostgreSQL stores processed_at as
        # TIMESTAMPTZ, while SQLite adapts datetime values to its timestamp text.
        retry_cutoff = now - timedelta(minutes=delay_minutes)
        retry_conditions.append("(COALESCE(retry_count, 0) = ? AND processed_at <= ?)")
        retry_params.extend((retry_count, retry_cutoff))
    retry_sql = " OR ".join(retry_conditions)
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            f"""
            SELECT news_id, title, source, url, summary, published_at,
                   source_count, corroborating_sources_json, retry_count, analysis_json, first_seen_at
            FROM news_items
            WHERE (
                processing_status IN ('collected', 'ready_to_publish')
                OR (processing_status = 'failed' AND COALESCE(retry_count, 0) < 10
                    AND ({retry_sql}))
            )
              AND (published_at IS NULL OR published_at = '' OR (published_at >= ? AND published_at <= ?))
            ORDER BY
                CASE WHEN published_at IS NULL OR published_at = '' THEN 1 ELSE 0 END,
                published_at DESC,
                first_seen_at DESC
            LIMIT ?
            """,
            (*retry_params, cutoff, now.isoformat(), safe_limit),
        ) as cursor:
            rows = await cursor.fetchall()
    result = []
    for row in rows:
        try:
            corroborating = json.loads(row[7] or "[]")
        except (TypeError, ValueError):
            corroborating = []
        try:
            analysis = json.loads(row[9]) if row[9] else None
        except (TypeError, ValueError):
            analysis = None
        result.append({
            "id": row[0], "title": row[1], "source": row[2] or "",
            "url": row[3] or "", "summary": row[4] or "",
            "published_at": row[5] or "", "source_count": int(row[6] or 1),
            "retry_count": int(row[8] or 0),
            "first_seen_at": str(row[10]) if row[10] else "",
            "corroborating_sources": corroborating if isinstance(corroborating, list) else [],
            "analysis": analysis if isinstance(analysis, dict) else None,
        })
    return result


@failover.operation("news_items", write=False)
async def get_recent_news(limit: int = 50, hours: int = 72) -> list[dict]:
    stories, _ = await _read_news_page(limit, hours=hours)
    return stories


@failover.operation("news_items", write=False)
async def get_news_page(
    limit: int = 50, before: tuple[str, str] | None = None, *, edition: str | None = None,
    by_delivery: bool = False,
):
    return await _read_news_page(limit, before=before, edition=edition, by_delivery=by_delivery)


async def _read_news_page(limit, *, before=None, hours=None, edition=None, by_delivery=False):
    """Page the published archive by publication date and immutable news ID."""
    import json
    import re
    from datetime import datetime, timedelta, timezone

    limit = max(1, min(int(limit), 100))
    sort_date = "COALESCE(processed_at, first_seen_at)" if by_delivery else "COALESCE(published_at, '')"
    conditions = ["processing_status = 'published'", "analysis_json IS NOT NULL"]
    parameters = []
    if edition is not None:
        conditions.append("post_type = ?")
        parameters.append(edition)
        if edition != "BREAKING":
            conditions.append("substr(news_id, 1, 7) = 'digest:'")
    if hours is not None:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, min(int(hours), 24 * 14)))).replace(microsecond=0)
        conditions.append(f"(published_at >= ? OR ({sort_date} = '' AND first_seen_at >= ?))")
        parameters.extend((cutoff.isoformat(), cutoff))
    if before is not None:
        conditions.append(f"({sort_date} < ? OR ({sort_date} = ? AND news_id < ?))")
        parameters.extend((before[0], before[0], before[1]))

    delivery_column = ", COALESCE(processed_at, first_seen_at)" if by_delivery else ""
    scan_limit = limit * 3
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT news_id, source, url, published_at, source_count, analysis_json, processing_status"
            f"{delivery_column} FROM news_items WHERE {' AND '.join(conditions)} "
            f"ORDER BY {sort_date} DESC, news_id DESC LIMIT ?",
            (*parameters, scan_limit + 1),
        ) as cursor:
            rows = await cursor.fetchall()

    result = []
    position = None
    for index, row in enumerate(rows[:scan_limit], 1):
        news_id, source, url, published_at, source_count, raw_analysis, status = row[:7]
        ordered_at = row[7] if by_delivery else published_at
        position = (str(ordered_at or ""), str(news_id)) if index < len(rows) else None
        try:
            analysis = json.loads(raw_analysis)
        except (TypeError, ValueError):
            continue
        if not isinstance(analysis, dict):
            continue
        title = next((value.strip() for value in (analysis.get("headline_ru"), analysis.get("subject"), analysis.get("title"))
                      if isinstance(value, str) and re.search(r"[А-Яа-яЁё]{3,}", value)), "")
        if not title:
            continue
        summary = analysis.get("summary_ru") or analysis.get("summary")
        if not isinstance(summary, str) or not re.search(r"[А-Яа-яЁё]{3,}", summary):
            summary = ""
        result.append({
            "id": news_id, "title": title, "source": source or "",
            "url": url or "", "summary": summary.strip(),
            "published_at": str(published_at or ""), "source_count": int(source_count or 1),
            "analysis": analysis, "status": status,
        })
        if by_delivery and ordered_at:
            delivered = datetime.fromisoformat(str(ordered_at))
            result[-1]["delivered_at"] = (delivered if delivered.tzinfo else delivered.replace(tzinfo=timezone.utc)).isoformat()
        if len(result) == limit:
            break
    return result, position


async def editorial_rows(start, end, *, pending_only=False):
    """Source timestamps are UTC ISO text. Read one day at a time for long editions."""
    from datetime import timedelta, timezone
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    states = "processing_status = 'analyzed'" if pending_only else "processing_status IN ('published','analyzed')"
    while start < end:
        stop = min(end, start + timedelta(days=1))
        for row in await _edition_day(start.isoformat(), stop.isoformat(), states):
            yield row
        start = stop


@failover.operation("news_items", write=False)
async def _edition_day(start, stop, states):
    async with db_compat.connect(DB_PATH) as db:
        async with db.execute(
            f"""SELECT news_id, title, source, url, published_at, analysis_json, summary
            FROM news_items WHERE {states} AND analysis_json IS NOT NULL
            AND substr(news_id,1,7) <> 'digest:' AND published_at >= ? AND published_at < ?
            ORDER BY published_at DESC, news_id""",
            (start, stop),
        ) as cursor:
            return await cursor.fetchall()
