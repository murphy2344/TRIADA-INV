import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

try:
    from modules import storage, dedup
except ModuleNotFoundError as exc:
    if exc.name == "aiosqlite":
        raise unittest.SkipTest("SQLite adapter is not installed")
    raise


class FakeCursor:
    def __init__(self, database):
        self.database = database

    def __await__(self):
        async def ready():
            return self
        return ready().__await__()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def fetchone(self):
        return next(iter(self.database.rows), None)

    async def fetchall(self):
        return self.database.rows


class FakeDatabase:
    def __init__(self):
        self.statements = []
        self.committed = False
        self.rows = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return FakeCursor(self)

    async def commit(self):
        self.committed = True


class NewsArchiveStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_recent_news_compares_publication_date_to_iso_text(self):
        db = FakeDatabase()
        db.rows = [
            ("news-en", "Publisher", "https://example.com/en",
              "2026-12-08T12:00:00+00:00", 2, '{"subject":"Fed"}', "published"),
            ("news-ru", "Publisher", "https://example.com/ru",
              "2026-12-08T12:00:00+00:00", 2,
             '{"subject":"Решение ФРС","summary":"Ставка сохранена"}', "published"),
        ]
        with patch.object(storage.db_compat, "connect", return_value=db):
            items = await storage.get_recent_news()

        self.assertEqual([item["id"] for item in items], ["news-ru"])
        self.assertEqual(items[0]["title"], "Решение ФРС")
        self.assertEqual(items[0]["summary"], "Ставка сохранена")
        self.assertEqual(items[0]["url"], "https://example.com/ru")
        sql, params = db.statements[0]
        self.assertIn("published_at >= ?", sql)
        self.assertIn("first_seen_at >= ?", sql)
        self.assertIn("processing_status = 'published'", sql)
        self.assertEqual(params[0], params[1].isoformat())
        self.assertEqual(params[1].tzinfo, timezone.utc)

    async def test_cursor_walks_all_archived_articles_with_equal_dates(self):
        timestamp = "2026-12-01T10:00:00+00:00"
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(storage, "DB_PATH", str(Path(directory) / "news.db")), \
                    patch.object(storage.db_compat, "DATABASE_URL", ""):
                async with storage.db_compat.connect(storage.DB_PATH) as db:
                    await storage.init_sqlite_schema(db)
                    for index in range(120):
                        await db.execute(
                            "INSERT INTO news_items (news_id, title, published_at, processing_status, analysis_json) VALUES (?, ?, ?, ?, ?)",
                            (f"id-{index:03}", "source", timestamp, "published",
                             '{"title":"Рыночное событие"}' if index % 20 else '{"title":"Untitled"}'),
                        )
                    await db.commit()
                first, cursor = await storage.get_news_page()
                second, cursor = await storage.get_news_page(before=cursor)
                last, cursor = await storage.get_news_page(before=cursor)
        ids = [row["id"] for row in first + second + last]
        self.assertEqual(len(ids), 114)
        self.assertEqual(ids, sorted(set(ids), reverse=True))
        self.assertIsNone(cursor)

    async def test_live_feed_orders_and_pages_by_delivery_not_source_time(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(storage, "DB_PATH", str(Path(directory) / "news.db")), \
                    patch.object(storage.db_compat, "DATABASE_URL", ""):
                async with storage.db_compat.connect(storage.DB_PATH) as db:
                    await storage.init_sqlite_schema(db)
                    for identifier, source_time, delivery in [
                        ("first", "2026-12-10T10:00:00+00:00", "2026-12-11 08:00:00"),
                        ("second", "2026-12-09T10:00:00+00:00", "2026-12-11 08:10:00"),
                    ]:
                        await db.execute(
                            "INSERT INTO news_items (news_id, title, published_at, processed_at, processing_status, analysis_json) "
                            "VALUES (?, ?, ?, ?, 'published', ?)",
                            (identifier, "Рынок", source_time, delivery, '{"title":"Рынок"}'),
                        )
                    await db.commit()
                first, cursor = await storage.get_news_page(limit=1, by_delivery=True)
                second, cursor = await storage.get_news_page(limit=1, before=cursor, by_delivery=True)
                self.assertEqual(first[0]["id"], "second")
                self.assertEqual(first[0]["delivered_at"], "2026-12-11T08:10:00+00:00")
                self.assertEqual(second[0]["id"], "first")
                self.assertIsNone(cursor)

    async def test_group_filter_and_mutable_pulse_with_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(storage, "DB_PATH", str(Path(directory) / "news.db")), \
                    patch.object(storage.db_compat, "DATABASE_URL", ""):
                async with storage.db_compat.connect(storage.DB_PATH) as db:
                    await storage.init_sqlite_schema(db)
                for day in ("01", "02"):
                    await storage.archive_news_items([{
                        "id": "digest:MARKET_PULSE", "title": "Пульс рынка",
                        "summary": f"Обновление {day}", "published_at": f"2026-12-{day}T08:00:00+00:00",
                        "publication": {"edition": "MARKET_PULSE", "headline_ru": "Пульс рынка",
                                        "summary_ru": f"Обновление {day}"},
                    }, {
                        "id": f"digest:COT_REPORT:{day}", "title": "Позиции",
                        "published_at": f"2026-12-{day}T08:00:00+00:00",
                        "publication": {"edition": "COT_REPORT", "headline_ru": "Позиции"},
                    }])
                pulse, cursor = await storage.get_news_page(edition="MARKET_PULSE")
                self.assertIsNone(cursor)
                self.assertEqual([row["summary"] for row in pulse], ["Обновление 02"])
                first, cursor = await storage.get_news_page(limit=1, edition="COT_REPORT")
                second, cursor = await storage.get_news_page(limit=1, before=cursor, edition="COT_REPORT")
                self.assertEqual([row["id"] for row in first + second], ["digest:COT_REPORT:02", "digest:COT_REPORT:01"])
                self.assertIsNone(cursor)

    async def test_archive_news_items_upserts_only_valid_records(self):
        db = FakeDatabase()
        with patch.object(storage.db_compat, "connect", return_value=db):
            count = await storage.archive_news_items([
                {
                    "id": "news-1", "title": "Fed holds rates",
                    "source": "Publisher", "source_domain": "example.com",
                    "url": "https://example.com/1", "summary": "Summary",
                    "published_at": "2026-10-31T12:00:00+00:00",
                },
                {"id": "", "title": "Missing id"},
            ])

        self.assertEqual(count, 1)
        self.assertTrue(db.committed)
        self.assertEqual(len(db.statements), 1)
        sql, params = db.statements[0]
        self.assertIn("ON CONFLICT(news_id) DO UPDATE", sql)
        self.assertEqual(params[0], "news-1")

    async def test_processing_result_is_saved_as_unicode_json(self):
        db = FakeDatabase()
        db.rows = [("news-1",)]
        analysis = {"summary": "ФРС сохранила ставку", "confidence": 0.82}
        with patch.object(storage.db_compat, "connect", return_value=db):
            changed = await storage.update_news_processing(
                "news-1", "analyzed", analysis=analysis, post_type="BREAKING"
            )

        self.assertTrue(changed)

        self.assertTrue(db.committed)
        sql, params = db.statements[0]
        self.assertIn("analysis_json = COALESCE", sql)
        self.assertIn("retry_count = COALESCE(retry_count, 0)", sql)
        self.assertIn("ФРС", params[1])
        self.assertEqual(params[0], "analyzed")
        self.assertEqual(params[3], "analyzed")
        self.assertEqual(params[-1], "news-1")


class PendingNewsQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_news_restores_source_provenance(self):
        db = FakeDatabase()
        db.rows = [("news-2", "Fed decision", "Publisher", "https://example.com/2",
                    "Summary", "2026-10-31T12:00:00+00:00", 2, '["Publisher A", "Publisher B"]', 1, None, "2026-10-31T12:06:00+00:00")]
        with patch.object(storage.db_compat, "connect", return_value=db):
            items = await storage.get_pending_news(limit=25)
        self.assertIn("published_at DESC", db.statements[0][0])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "news-2")
        self.assertEqual(items[0]["source_count"], 2)
        self.assertEqual(items[0]["corroborating_sources"], ["Publisher A", "Publisher B"])
        self.assertEqual(items[0]["retry_count"], 1)
        self.assertEqual(items[0]["first_seen_at"], "2026-10-31T12:06:00+00:00")
        query, params = db.statements[0]
        self.assertIn("processing_status = 'failed'", query)
        self.assertIn("COALESCE(retry_count, 0) < 10", query)
        self.assertIn("processed_at <= ?", query)
        # Nine retry tiers are passed as (retry_count, cutoff) pairs,
        # followed by the lower and upper UTC bounds and bounded page size.
        self.assertEqual(len(params), 21)
        self.assertIn("published_at <= ?", query)
        self.assertLess(params[-3], params[-2])
        self.assertEqual([params[index] for index in range(0, 18, 2)], list(range(1, 10)))
        self.assertTrue(all(isinstance(params[index], datetime) for index in range(1, 18, 2)))
        self.assertTrue(all(params[index].tzinfo == timezone.utc for index in range(1, 18, 2)))
        self.assertEqual(params[-1], 25)


class EventFingerprintTests(unittest.TestCase):
    def test_cyrillic_event_subject_produces_nonempty_fingerprint(self):
        fingerprint = dedup._event_fingerprint('ФРС сохранила ключевую ставку', 'macro')
        self.assertEqual(fingerprint, 'macro:фрс сохранила ключевую ставку')

    def test_event_fingerprint_normalizes_punctuation_and_case(self):
        first = dedup._event_fingerprint('Federal Reserve: Holds Rates!', 'macro')
        second = dedup._event_fingerprint('federal reserve holds rates', 'macro')
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
