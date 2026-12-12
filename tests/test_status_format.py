import unittest
from modules.status_format import storage_changes, startup_status


class StatusFormatTests(unittest.TestCase):
    def test_initial_healthy_summary(self):
        message = storage_changes({}, {"user_portfolios": "primary", "postgres": "primary"}, {"primary": "основная БД"})
        self.assertIn("2 компонента", message)
        self.assertNotIn("user_portfolios", message)
        self.assertNotIn("Портфели", message)

    def test_degraded_storage_names_are_visible(self):
        message = storage_changes({"user_portfolios": "primary"}, {"user_portfolios": "reserve"}, {"reserve": "резерв Redis"})
        self.assertIn("! резерв Redis", message)
        self.assertIn("Портфели", message)

    def test_startup_warning_and_escaping(self):
        text = startup_status(timestamp="11.12.2026 08:05", db_label="<DB>", db_ok=False,
                              redis_ok=True, redis_configured=True, topics=5, topics_total=5,
                              jobs=26, scheduler_ok=True, ai_models=("AI&",))
        self.assertIn("Требуется внимание", text)
        self.assertIn("&lt;DB&gt;", text)
        self.assertIn("AI&amp;", text)
        self.assertIn("26 активных", text)
        self.assertIn("Статус внешних API при запуске неизвестен", text)

    def test_ready_summary_and_expandable_operational_details(self):
        message = startup_status(timestamp="11.12.2026 08:05", db_label="Основная БД", db_ok=True,
                                 redis_ok=True, redis_configured=True, topics=5, topics_total=5,
                                 jobs=26, scheduler_ok=True, ai_models=("AI",))
        self.assertIn("<b>Система готова</b>", message)
        summary, details = message.split("<blockquote expandable>")
        self.assertIn("Планировщик · <b>26 активных</b>", summary)
        self.assertIn("COT / CFTC", details)
        self.assertIn("Модели AI", details)
