"""Small thread-safe bridge from worker threads and scheduled jobs. No raw errors."""
import contextvars
import threading
import time

JOBS = dict(
    breaking="Срочные новости", hourly="Рынки за час", morning="Утро", evening="Итоги дня",
    weekly="Итоги недели", monthly="Итоги месяца", exchange_openings="Открытия бирж",
    track_record="Проверка прогнозов", global_market_leaders="Лидеры рынка", market_pulse="Пульс",
    econ_calendar_weekly="Календарь недели", econ_calendar_today="Календарь дня",
    technical_alerts="RSI и SMA", telegram_monitor="Каналы Telegram", earnings_digest="Отчёты компаний",
    earnings_today="Отчёты сегодня", earnings_week="Отчёты недели", sector_heatmap="Карта секторов",
    cot_report="COT / CFTC", filings_13f="13F / SEC", user_alerts="Уведомления пользователей",
    market_snapshot="Сводка рынков", screener_breakouts="Пробои", screener_top_movers="Лидеры торгов",
    fear_greed_dashboard="Настроения рынка", sector_performance="Секторы США")
_lock = threading.Lock()
_events = {}
_tokens = {}
_run = contextvars.ContextVar("operations_run", default=None)


def record(label, level, detail):
    with _lock:
        item = [level, detail, int(time.time())]
        entry = _events.setdefault(label, [item, item])
        if level >= entry[0][0]:
            entry[0] = item
        entry[1] = item


def snapshot():
    with _lock:
        values = {k: (v[0][:], v[1][:]) for k, v in _events.items()}
        return values, dict(_tokens)


def acknowledge(snapshot):
    with _lock:
        for key, (peak, last) in snapshot.items():
            if key in _events and _events[key] == [peak, last]:
                _events[key][0] = last


def provider(name, ok):
    record(name, 0 if ok else 1, "ответ получен" if ok else "ошибка запроса")


def inference(provider, model, status, code, tokens):
    label = provider + " · " + model[:54]
    if tokens > 0:
        with _lock:
            _tokens[provider] = _tokens.get(provider, 0) + tokens
    if status == "success":
        record(label, 0, "анализ выполнен")
    elif str(code) == "429":
        record(label, 1, "ограничение запросов")
    else:
        record(label, 2, "ошибка анализа")


def job_failure():
    ctx = _run.get()
    if ctx is not None:
        ctx["failed"] = True
        return True
    return False


def delivery(ok):
    ctx = _run.get()
    if ctx is not None:
        ctx["sent"] = ctx.get("sent", True) and bool(ok)
    return ok


async def run_job(job_id, fn, *args, **kwargs):
    from modules import runtime_budget as budget

    async def execute():
        try:
            return await _profiled(job_id, fn, *args, **kwargs)
        finally:
            await budget.cleanup(job_id)

    if job_id in budget.HEAVY:
        async with budget.batch_lock():
            return await execute()
    return await execute()


async def _profiled(job_id, fn, *args, **kwargs):
    import logging
    from modules.ops_resources import memory_mib
    start_memory = memory_mib()
    started = time.monotonic()
    context = {"failed": False}
    token = _run.set(context)
    label = JOBS.get(job_id, "Задача")
    try:
        result = await fn(*args, **kwargs)
        if "sent" in context:
            ok = context["sent"]
            record("Публикация · " + label, 0 if ok else 2, "доставлена" if ok else "сбой доставки")
        failed = context["failed"] and context.get("sent") is not False
        record("Задача · " + label, 2 if failed else 0, "ошибка выполнения" if failed else "выполнена")
        return result
    finally:
        _run.reset(token)
        end_memory = memory_mib()
        if start_memory is not None and end_memory is not None:
            logging.getLogger(__name__).info(
                "JOB_PROFILE job=%s seconds=%.2f container_start_mib=%s container_end_mib=%s",
                job_id, time.monotonic()-started, start_memory, end_memory,
            )


def attach(scheduler):
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MISSED, EVENT_JOB_MAX_INSTANCES, EVENT_JOB_EXECUTED

    def listener(event):
        label = "Планировщик · " + JOBS.get(event.job_id, "Задача")
        if event.code == EVENT_JOB_EXECUTED:
            record(label, 0, "выполнена")
        else:
            record(label, 2, {EVENT_JOB_MISSED: "пропуск запуска", EVENT_JOB_MAX_INSTANCES: "предыдущий запуск не завершён",
                              EVENT_JOB_ERROR: "ошибка выполнения"}.get(event.code, "ошибка"))

    for job in scheduler.get_jobs():
        job.modify(func=run_job, args=(job.id, job.func, *job.args))
    scheduler.add_listener(listener, EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES | EVENT_JOB_EXECUTED)
