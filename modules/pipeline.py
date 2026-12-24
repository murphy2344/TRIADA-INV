import asyncio
import html
import logging
import time
from datetime import datetime, timedelta, timezone
import pytz

from modules import news_sources, ai_analyzer, charting, media, formatter, miniapp_menu
from modules import dedup, storage, telegram_sender, critic, market_pulse, econ_calendar, earnings, sector_heatmap, forum_topics, telegram_monitor
from config.config import ADMIN_ID
from modules.group_editions import EDITIONS
from modules import ops_events, news_updates, edition_selection, news_evidence, editorial
from modules.track_record import ROUND_TRIP_COST_BPS, benchmark_for

logger = logging.getLogger(__name__)
MSK = pytz.timezone("Europe/Moscow")


def _is_relevant(analysis: dict) -> bool:
    if analysis is None:
        return False
    if analysis.get("relevant") is False:
        return False
    if analysis.get("post_type") == "skip":
        return False
    return True


def _topic_kwargs(analysis: dict | None = None) -> dict:
    """Destination kwargs: topic posts go to the forum group; general posts omit thread id."""
    kwargs = {"chat_id": forum_topics.target_chat_id()}
    if analysis:
        topic_key = forum_topics.route_topic(analysis)
        kwargs["topic_key"] = topic_key
        thread_id = forum_topics.get_topic_id(topic_key)
        if thread_id is not None:
            kwargs["message_thread_id"] = thread_id
    return kwargs


def _topic_kwargs_for_key(topic_key: str) -> dict:
    kwargs = {"chat_id": forum_topics.target_chat_id()}
    kwargs["topic_key"] = topic_key
    thread_id = forum_topics.get_topic_id(topic_key)
    if thread_id is not None:
        kwargs["message_thread_id"] = thread_id
    return kwargs


def _topic_kwargs_for_analyses(analyses: list[dict]) -> dict:
    """Route a digest using the first available analyzed news item."""
    for analysis in analyses:
        if analysis:
            return _topic_kwargs(analysis)
    return _topic_kwargs()


async def _edition_cover(kind, now, analyses):
    """Cover failures must never block the actual edition."""
    try:
        from modules.editorial_cover import render_cover
        return await asyncio.to_thread(render_cover, kind, now, analyses)
    except Exception:
        logger.exception("Editorial cover unavailable: %s", kind)
        return None


async def _get_media(
    analysis: dict,
    rss_image: str | None = None,
    post_category: str = "market",
) -> bytes | str | None:
    from modules import news_visual

    analysis.pop("_editorial_media_note", None)
    analysis.pop("_visual", None)
    ticker = analysis.get("ticker")
    url = rss_image or analysis.get("_rss_image")
    prefer_photo = analysis.get("ai_category") in {"geopolitics", "central_bank", "corporate"}
    if analysis.get("needs_chart") and ticker and not prefer_photo:
        try:
            image = await asyncio.wait_for(asyncio.to_thread(news_visual.chart, ticker), timeout=7)
            if image:
                analysis["_visual"] = "chart"
                analysis["_editorial_media_note"] = "На графике показана динамика за период. Влияние события отдельно не измерялось."
                return image
        except Exception as exc:
            logger.warning("Editorial chart unavailable: %s", type(exc).__name__)

    if isinstance(url, str) and url.startswith("https://"):
        try:
            image = await asyncio.wait_for(telegram_sender._download_remote_image(url), timeout=5)
            analysis["_visual"] = "photo"
            analysis["_editorial_media_note"] = "Иллюстрация из ленты источника."
            return image
        except Exception as exc:
            logger.info("Editorial photo unavailable: %s", type(exc).__name__)
    if post_category == "urgent":
        image = await _edition_cover("BREAKING", datetime.now(MSK), [analysis])
        if image:
            analysis["_visual"] = "cover"
            return image
    return None


async def _edition_media(kind, now, analyses, header):
    if not analyses:
        return None, header
    lead = analyses[0].copy()
    # Long recaps represent many dates. Don't imply today's quote is the
    # move caused by a story weeks ago.
    if kind in ("HOURLY", "MORNING", "EVENING"):
        image = await _get_media(lead)
        if image:
            if lead.get("_visual") == "chart":
                note = "График к новости 01 · динамика за период"
            else:
                note = "Фото к новости 01 · " + html.escape(str(lead.get("_source") or "источник")[:90])
            return image, header + f"\n\n<i>{note}</i>"
    return await _edition_cover(kind, now, analyses), header


async def _archive_news_items(items: list[dict]) -> bool:
    if not items:
        return True
    try:
        await storage.archive_news_items(items)
        if any(item.get("publication") for item in items):
            news_updates.published()
        return True
    except Exception:
        logger.exception("NEWS_ARCHIVE_FAILED items=%d", len(items))
        return False


async def _set_news_state(news_id: str, status: str, analysis: dict | None = None, post_type: str | None = None) -> bool:
    if not news_id:
        return False
    try:
        changed = await storage.update_news_processing(news_id, status, analysis=analysis, post_type=post_type)
        if not changed:
            return False
        if status == "published" and post_type == "BREAKING":
            news_updates.published()
        return True
    except Exception:
        logger.exception("NEWS_PROCESSING_STATE_FAILED news_id=%s status=%s", news_id, status)
        return False


async def _persist_analysis_results(analyses: list[dict], status: str = "analyzed") -> None:
    for analysis in analyses or []:
        news_id = analysis.get("_news_id")
        if not news_id:
            continue
        await _set_news_state(news_id, status, analysis=analysis, post_type=analysis.get("post_type") or status)


async def _archive_digest(kind, now, body, analyses=(), *, details=None):
    """Archive the same completed edition as the group, without re-running AI."""
    from datetime import timezone
    from html.parser import HTMLParser
    from urllib.parse import urlsplit

    published_at = now.astimezone(timezone.utc).isoformat()
    news_id = "digest:MARKET_PULSE" if kind == "MARKET_PULSE" else f"digest:{kind}:{published_at}"

    class EditionLinks(HTMLParser):
        def __init__(self):
            super().__init__()
            self.urls = []

        def handle_starttag(self, tag, attrs):
            if tag != "a":
                return
            url = dict(attrs).get("href") or ""
            try:
                parsed = urlsplit(url)
                if parsed.scheme in {"http", "https"} and parsed.hostname and url not in self.urls:
                    self.urls.append(url)
            except ValueError:
                return

    assets = {}
    for item in analyses:
        affected = item.get("affected_assets")
        for ticker in [item.get("ticker"), *(affected if isinstance(affected, list) else [])]:
            if isinstance(ticker, str):
                assets[ticker] = None
    links = EditionLinks()
    links.feed(body)
    title = EDITIONS[kind][1]
    summary = telegram_sender._plain_text(body).strip()
    await _archive_news_items([{
        "id": news_id, "title": title, "source": "TRIADA",
        "published_at": published_at, "summary": summary,
        "publication": {
            "headline_ru": title, "summary_ru": summary, "affected_assets": list(assets)[:20],
            "edition": kind, "edition_links": links.urls[:20],
            **({"edition_details": details} if details else {}),
        },
    }])


async def _publish_group_edition(bot, kind, text, destination, *, media=None, analyses=(), details=None):
    clean = editorial.report_text(text)
    if not clean:
        return ops_events.delivery(False)
    parts = telegram_sender.report_parts(clean)
    if not parts:
        logger.error("Unsafe or oversized group report: %s", kind)
        return ops_events.delivery(False)
    display = parts[0]
    if media is None:
        sent = await telegram_sender.send_text(bot, display, **destination)
    else:
        sent = await telegram_sender.send_photo_text(bot, media, display, **destination)
    for part in parts[1:]:
        if not sent:
            return ops_events.delivery(False)
        sent = await telegram_sender.send_text(bot, part, **destination)
    ops_events.delivery(sent)
    if sent:
        await _archive_digest(kind, datetime.now(MSK), text, analyses, details=details)
    return sent


async def _mark_digest_items(analyses, collected, kind):
    included = {item.get("_news_id") for item in analyses}
    for item in collected:
        if item["id"] in included:
            await storage.mark_published(item["id"], item["title"], item["source"], item["url"], kind)
            await dedup.mark_as_published(item["id"], item["title"])


async def _track_recommendation(analysis: dict):
    """Сохраняет рекомендацию с текущей ценой для трек-рекорда."""
    ticker = analysis.get("ticker")
    recommendation = analysis.get("recommendation", "neutral")
    if not isinstance(ticker, str) or not ticker or recommendation == "neutral":
        return
    ticker = charting.resolve_ticker(ticker.strip())
    ticker = miniapp_menu.valid_symbol(ticker)
    if not ticker or recommendation not in ("long", "short"):
        return
    entry = await asyncio.to_thread(charting.signal_entry, ticker)
    if entry is None:
        logger.info("Track Record: %s retained outside scoring (no comparable entry)", ticker)
        entry = (None, None, None)
    await storage.save_recommendation(
        ticker,
        analysis.get("subject", ""),
        recommendation,
        entry[0], quote_end=entry[1], quote_identity=entry[2],
        category=analysis.get("ai_category") or analysis.get("category", "market_move"),
        confidence=analysis.get("confidence"),
        source=analysis.get("_source", ""),
    )


_active_stories = set()


async def _publish_breaking_item(bot, item: dict, admin_id: str = None, *, digest_only=False) -> bool:
    # Scheduler callbacks share one loop. Avoid billing the hourly and live
    # paths twice when they select the same story at the hour boundary.
    uid = item["id"]
    if uid in _active_stories:
        return False
    _active_stories.add(uid)
    try:
        return await _process_story(bot, item, admin_id, digest_only)
    finally:
        _active_stories.discard(uid)


async def _process_story(bot, item, admin_id, digest_only):
    title = str(item.get("title") or "")[:180]

    async def fail(stage: str, exc) -> bool:
        detail = f"{type(exc).__name__}: {exc}" if isinstance(exc, Exception) else str(exc)
        await storage.increment_error_stats()
        logger.exception("BREAKING failed at %s for %s: %s", stage, title[:80], detail)
        if admin_id:
            await telegram_sender.notify_admin(
                bot,
                admin_id,
                (
                    "❌ <b>Пост не вышел (BREAKING)</b>\n"
                    f"<b>{html.escape(title)}</b>\n"
                    f"Этап: {html.escape(stage)}\n"
                    f"Причина: <code>{html.escape(detail[:700])}</code>"
                ),
            )
        return False

    try:
        processing_started = time.monotonic()
        await _archive_news_items([item])
        source_at = news_sources._news_timestamp(item.get("published_at"))
        if source_at and source_at > datetime.now(timezone.utc):
            logger.warning("NEWS_DEFERRED future source time id=%s", item.get("id"))
            return False
        if await dedup.is_duplicate(item["id"], item["title"]):
            await _set_news_state(item.get("id"), "duplicate")
            return False

        analysis = item.get("analysis")
        text = f"{item['title']}. {item.get('summary', '')}"
        corroborating = item.get("corroborating_sources") or []
        if corroborating:
            text += (
                f"\nПохожие публикации: {', '.join(corroborating)}. "
                f"Различных доменов: {item.get('source_count', len(corroborating))}. "
                "Похожие заголовки не являются самостоятельным подтверждением."
            )
        if not analysis:
            if ai_analyzer.pause_seconds():
                return False
            if ai_analyzer.routine_roundup(item["title"]):
                await _set_news_state(item["id"], "skipped")
                return False
            category = "HOURLY" if digest_only else "BREAKING"
            try:
                analysis = await asyncio.to_thread(ai_analyzer.analyze, text, category, queued=True)
            except ai_analyzer.AnalysisDeferred:
                return False
        if analysis is None:
            await _set_news_state(item.get("id"), "failed")
            return False
        analysis["_news_id"] = item.get("id", "")
        analysis["_source"] = item.get("source", "")
        analysis["_source_count"] = int(item.get("source_count") or 1)
        analysis["_corroborating_sources"] = item.get("corroborating_sources") or []
        analysis["_url"] = item.get("url", "")
        analysis["_raw_title"] = title
        if item.get("rss_image"):
            analysis["_rss_image"] = item["rss_image"]
        analysis["_source_at"] = item.get("published_at") or ""
        if not _is_relevant(analysis) or not news_evidence.screen(analysis, item["title"], item.get("summary")):
            await _set_news_state(item.get("id"), "skipped", analysis=analysis, post_type="BREAKING")
            logger.info("Skipped (not relevant): %s", title[:60])
            return False

        if (digest_only or analysis.get("impact_level") not in ("high", "critical")
                or analysis.get("source_reliability") == "rumor"):
            analysis["post_type"] = "market_move"
            saved = await _set_news_state(item.get("id"), "analyzed", analysis, "market_move")
            if saved and digest_only:
                logger.info("NEWS_DIGEST_READY impact=%s", analysis.get("impact_level"))
            return False

        await _set_news_state(item.get("id"), "ready_to_publish", analysis=analysis, post_type="BREAKING")
        subject_en = analysis.get("subject_en", "")
        category = analysis.get("category", "market_move")
        if await dedup.is_duplicate_event(subject_en, category):
            await _set_news_state(item.get("id"), "duplicate", analysis=analysis, post_type="BREAKING")
            logger.info("Skipped (duplicate event): %s / %s", subject_en, category)
            return False

        if analysis.get("impact_level") in ("high", "critical"):
            critic_result = await asyncio.to_thread(
                critic.review,
                analysis.get("summary", ""),
                analysis.get("recommendation", "neutral"),
                analysis.get("recommendation_text", ""),
            )
            if critic_result:
                analysis["_critic"] = critic_result

        media_obj = await _get_media(
            analysis, rss_image=item.get("rss_image"), post_category="urgent"
        )
        ticker = analysis.get("ticker")

        source = item.get("source") or ""
        if len(corroborating) > 1:
            source += f" + ещё {len(corroborating) - 1} источн."
        url = item.get("url") or ""
        caption = formatter.fmt_breaking(analysis, source, url)
        asset_url = miniapp_menu.asset_link(getattr(bot, "username", ""), ticker)
        ok, send_detail = await telegram_sender.send_photo_text_detailed(
            bot, media_obj, caption,
            reply_markup=formatter.breaking_keyboard(analysis, url, asset_url),
            **_topic_kwargs(analysis)
        )
        ops_events.delivery(ok)
        if not ok:
            await fail("Telegram отправка", send_detail)
            return False
        if send_detail and "fallback" in send_detail:
            analysis.pop("_editorial_media_note", None)
            analysis.pop("_visual", None)
        logger.info("EDITORIAL_SENT kind=BREAKING media=%s", analysis.get("_visual", "text"))

        delivered = datetime.now(timezone.utc)
        await storage.mark_published(item["id"], item["title"], source, url, "BREAKING")
        if await _set_news_state(item.get("id"), "published", analysis=analysis, post_type="BREAKING"):
            logger.info(
                "NEWS_DELIVERY news_id=%s source_at=%s first_seen_at=%s telegram_at=%s archived_at=%s processing_seconds=%.2f",
                item["id"], item.get("published_at") or "-", item.get("first_seen_at") or "-",
                delivered.isoformat(), datetime.now(timezone.utc).isoformat(), time.monotonic() - processing_started,
            )
        await dedup.mark_as_published(item["id"], item["title"])
        await dedup.mark_event_published(subject_en, category)
        await storage.increment_stats()
        await _track_recommendation(analysis)
        return True
    except Exception as exc:
        return await fail("обработка BREAKING", exc)


async def run_breaking(bot, admin_id: str = None):
    collected = await asyncio.to_thread(news_sources.fetch_news, 2)
    archive_ok = await _archive_news_items(collected)
    try:
        pending = await storage.get_pending_news(limit=100) if archive_ok else collected
    except Exception:
        logger.exception("NEWS_QUEUE_READ_FAILED; falling back to current collection")
        pending = collected
    # The durable queue does not include RSS images. Rejoin only an exact story ID.
    images = {item["id"]: item["rss_image"] for item in collected if item.get("rss_image")}
    for item in pending:
        if item.get("id") in images:
            item["rss_image"] = images[item["id"]]
    pause = ai_analyzer.pause_seconds()
    if pause:
        logger.info("NEWS_AI_PAUSED retry_in_s=%d pending=%d", pause, len(pending))
        pending = [row for row in pending if row.get("analysis")]
    live = news_sources.fresh_breaking_candidates(pending)
    live_ids = {row["id"] for row in live}
    news_list = await asyncio.to_thread(news_sources.fetch_breaking_news, 8, live)
    logger.info("NEWS_QUEUE pending=%d fresh=%d outside_urgent_window=%d fetched=%d",
                len(pending), len(live), len(pending) - len(live), len(collected))

    # Filter repeated headlines before AI and bound work per two-minute poll.
    unique_items = []
    seen_titles = []
    for item in news_list:
        title = str(item.get("title") or "")
        if any(dedup._similarity(title, old_title) >= 0.6 for old_title in seen_titles):
            logger.info("BREAKING prefilter duplicate title=%s", title[:100])
            continue
        unique_items.append(item)
        seen_titles.append(title)
        if len(unique_items) >= 2:
            break

    if len(news_list) > len(unique_items):
        logger.info("BREAKING batch bounded: fetched=%d selected=%d", len(news_list), len(unique_items))

    posted = 0
    for item in unique_items:
        if await _publish_breaking_item(bot, item, admin_id):
            posted += 1
    # Spend at most one unused slot on older items, without ever promoting
    # them to an urgent alert or restarting the Track Record clock.
    if len(unique_items) < 2 and not ai_analyzer.pause_seconds():
        now = datetime.now(timezone.utc)
        late = [item for item in pending if edition_selection.eligible(
            item.get("published_at"), now - timedelta(hours=12), now - timedelta(minutes=30))
            and item["id"] not in live_ids]
        for item in news_sources.fetch_breaking_news(1, late) if late else ():
            await _publish_breaking_item(bot, item, admin_id, digest_only=True)
    return posted


async def run_telegram_monitor(bot, admin_id: str = None) -> int:
    """Fetch selected Telegram channels and send them through the BREAKING pipeline."""
    try:
        items = await telegram_monitor.fetch_new_messages()
        posted = 0
        for item in items:
            if await _publish_breaking_item(bot, item, admin_id):
                posted += 1
        return posted
    except Exception as exc:
        logger.exception("run_telegram_monitor error")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Telegram-мониторинг: {exc}")
        return 0


async def _run_edition(bot, kind, admin_id=None):
    now = datetime.now(MSK)
    start, end = edition_selection.window(kind, now)
    if kind == "HOURLY":
        # Supplement the fast queue with sources outside its polling slice.
        collected = await asyncio.to_thread(news_sources.fetch_news, 3)
        await _archive_news_items(collected)
        pending = await storage.get_pending_news(limit=100)
        images = {item["id"]: item["rss_image"] for item in collected if item.get("rss_image")}
        fresh = [dict(item, rss_image=images.get(item["id"])) for item in pending if not item.get("analysis")
                 and edition_selection.eligible(item.get("published_at"), start, end)]
        for item in news_sources.fetch_breaking_news(4, fresh) if fresh else ():
            if ai_analyzer.pause_seconds():
                break
            await _publish_breaking_item(bot, item, admin_id, digest_only=True)
    analyses = await edition_selection.select(kind, now)
    if kind == "HOURLY":
        fresh = []
        for a in analyses:
            if await dedup.is_duplicate(a["_news_id"], a["_raw_title"]):
                continue
            if await dedup.is_duplicate_event(a.get("subject_en", ""), a.get("category", "market_move")):
                continue
            fresh.append(a)
        analyses = fresh
    if not analyses and kind not in ("MORNING", "EVENING"):
        logger.info("No eligible stories for %s", kind)
        return 0

    extra = ""
    if kind == "HOURLY":
        header, body = formatter.fmt_hourly_header(now), formatter.fmt_hourly_body(analyses)
    elif kind == "WEEKLY":
        header, body = formatter.fmt_weekly(
            analyses, await _get_fear_greed(), await storage.get_accuracy_stats(days=7, fixed_horizon=True, verified_only=True, details=False))
    elif kind == "MONTHLY":
        header, body = formatter.fmt_monthly(analyses)
    elif kind == "MORNING":
        header, body = formatter.fmt_morning(analyses, now.strftime("%d.%m.%Y"), await _get_fear_greed())
        try:
            from modules import market_snapshot
            extra = market_snapshot.format_market_snapshot(await market_snapshot.fetch_market_snapshot())
        except Exception:
            logger.exception("Morning market data unavailable")
    else:
        header, body = formatter.fmt_evening(analyses, now.strftime("%d.%m.%Y"))
        try:
            from modules import market_screener
            movers = await market_screener.scan_top_movers()
            if any(movers.values()):
                extra = market_screener.format_screener_results("top_movers", movers)
        except Exception:
            logger.exception("Evening leaders unavailable")

    if kind in ("WEEKLY", "MONTHLY"):
        extra = editorial.recap_context(analyses)
    if not analyses and not extra:
        return 0
    if kind != "HOURLY":
        period = f"{start:%d.%m %H:%M} – {end:%d.%m %H:%M} МСК"
        body = f"<i>Подборка из архива · {period}</i>\n\n{body}" if analyses else ""
    body = "\n\n".join(filter(None, (body, editorial.report_text(extra))))
    photo, header = await _edition_media(kind, now, analyses, header)
    display = body
    if analyses:
        header, display = editorial.digest_display(header, body, analyses[0])
    if not ops_events.delivery(await telegram_sender.send_two_messages(
            bot, photo, header, display, compact=True, **_topic_kwargs_for_analyses(analyses))):
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"Не удалось отправить выпуск {kind}.")
        return 0
    # Recaps never retimestamp previously published breaking news.
    if kind == "HOURLY":
        await _persist_analysis_results(analyses, "published")
        items = [dict(id=a["_news_id"], title=a["_raw_title"], source=a["_source"], url=a["_url"])
                 for a in analyses]
        await _mark_digest_items(analyses, items, kind)
        for a in analyses:
            await dedup.mark_event_published(a.get("subject_en", ""), a.get("category", "market_move"))
    await _archive_digest(kind, now, body, analyses)
    await storage.increment_stats()
    return 1


async def run_hourly(bot, admin_id: str = None):
    return await _run_edition(bot, "HOURLY", admin_id)


async def run_morning(bot, admin_id: str = None):
    return await _run_edition(bot, "MORNING", admin_id)


async def run_evening(bot, admin_id: str = None):
    return await _run_edition(bot, "EVENING", admin_id)


async def run_weekly(bot, admin_id: str = None):
    return await _run_edition(bot, "WEEKLY", admin_id)


async def run_monthly(bot, admin_id: str = None):
    return await _run_edition(bot, "MONTHLY", admin_id)


async def _previous_close(exchange, opening):
    from modules import exchange_sessions, market_snapshot
    try:
        symbol = exchange["symbol"]
        day = await asyncio.to_thread(exchange_sessions.last_completed_session, exchange["code"], opening)
        row = await asyncio.wait_for(market_snapshot._fetch_ticker_data(symbol), timeout=5)
        if not day or not row or row.get("symbol") != symbol:
            return ""
        if row["date"] == day:
            value = row["price"]
        elif row["previous_date"] == day:
            value = row["prev_close"]
        else:
            return ""
        if value > 0:
            return f"Закрытие {day} · {value:,.2f} п."
    except Exception as exc:
        logger.info("Opening context unavailable: %s", type(exc).__name__)
    return ""


async def run_exchange_openings(bot, now=None):
    """Announce a regular opening once using the Mini App trading calendar."""
    from datetime import timedelta, timezone
    from modules.exchange_sessions import BOT_OPENING_EXCHANGES, exchange_windows

    now = now or datetime.now(timezone.utc)
    for exchange in await asyncio.to_thread(exchange_windows, now):
        if exchange["code"] not in BOT_OPENING_EXCHANGES:
            continue
        for session in exchange["sessions"]:
            opening = datetime.fromisoformat(session["open"])
            if not timedelta(0) <= now - opening < timedelta(minutes=10):
                continue
            key = f"exchange-open:{exchange['code']}"
            if await storage.get_meta(key) == session["open"]:
                continue
            text = formatter.fmt_exchange_open(exchange["name"], exchange["symbol"], opening.astimezone(MSK))
            close = await _previous_close(exchange, opening) if session.get("close") else ""
            if close:
                text += "\n" + close + "\n<i>Yahoo Finance · предыдущая сессия</i>"
            sent = await _publish_group_edition(
                bot, "EXCHANGE_OPEN", text, _topic_kwargs_for_key("markets"),
                media=await _edition_cover("EXCHANGE_OPEN", opening.astimezone(MSK), [{
                    "title": exchange["name"], "ticker": exchange["symbol"], "_source": close,
                }]), analyses=[{"ticker": exchange["symbol"]}],
            )
            if sent:
                await storage.set_meta(key, session["open"])


async def run_leaders(bot, admin_id: str = None) -> int:
    """Global top movers across supported international markets."""
    try:
        from modules import market_screener
        movers = await market_screener.scan_top_movers()
        if not any(movers.values()):
            logger.info("run_leaders: no global top movers available")
            return 0
        text = market_screener.format_screener_results("top_movers", movers)
        ok = await _publish_group_edition(
            bot, "GLOBAL_LEADERS", text, _topic_kwargs_for_key("markets"),
            analyses=[{"ticker": row["symbol"]} for rows in movers.values() for row in rows],
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as exc:
        logger.error("Global leaders error: %s", exc)
        if admin_id:
            await telegram_sender.notify_admin(
                bot, admin_id, f"❌ Не удалось получить глобальных лидеров рынка: {exc}"
            )
        return 0

async def update_market_pulse(bot, admin_id: str = None):
    """Обновляет закреплённое сообщение с пульсом рынка."""
    try:
        snapshot = await asyncio.to_thread(market_pulse.collect_pulse)
        if not any(row["value"] is not None for row in snapshot["quotes"]):
            return False
        text = market_pulse.build_pulse_text(snapshot)
        current_id = await storage.get_meta("pulse_message_id")
        new_id = await telegram_sender.update_pinned_message(bot, editorial.compact_report(text), current_id)
        ops_events.delivery(bool(new_id))
        if new_id and new_id != current_id:
            await storage.set_meta("pulse_message_id", new_id)
        if new_id:
            await _archive_digest("MARKET_PULSE", datetime.now(MSK), text, details=snapshot)
        return bool(new_id)
    except Exception as e:
        logger.error(f"update_market_pulse error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Не удалось обновить пульс рынка: {e}")
        return False


async def run_sector_heatmap(bot, admin_id: str = None) -> int:
    try:
        changes = await asyncio.to_thread(sector_heatmap.fetch_sector_changes)
        if not changes:
            return 0
        text = formatter.fmt_sector_heatmap(changes, sector_heatmap.SECTORS)
        image = await asyncio.to_thread(sector_heatmap.generate_heatmap_image, changes)
        ok = await _publish_group_edition(
            bot, "SECTOR_HEATMAP", text, _topic_kwargs_for_key("markets"), media=image,
            details={"sectors": [
                {"symbol": symbol, "label": sector_heatmap.SECTORS.get(symbol, symbol), "change_pct": float(change)}
                for symbol, change in changes.items()
            ]},
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_sector_heatmap error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Тепловая карта секторов: {e}")
        return 0


async def run_earnings_digest(bot, admin_id: str = None) -> int:
    posted = 0
    try:
        upcoming = await asyncio.to_thread(earnings.check_upcoming, 3)
        text_upcoming = formatter.fmt_earnings_upcoming(upcoming)
        if text_upcoming:
            if await _publish_group_edition(
                bot, "EARNINGS_UPCOMING", text_upcoming, _topic_kwargs_for_key("companies"),
                analyses=upcoming,
            ):
                await storage.increment_stats()
                posted += 1

        recent = await asyncio.to_thread(earnings.check_recent_results, 2)
        new_recent = []
        for r in recent:
            key = f"earnings:{r['ticker']}:{r['date'].date().isoformat()}"
            if not await storage.get_meta(key):
                new_recent.append(r)
        text_recent = formatter.fmt_earnings_recent(new_recent)
        if text_recent:
            if await _publish_group_edition(
                bot, "EARNINGS_RECENT", text_recent, _topic_kwargs_for_key("companies"),
                analyses=new_recent,
            ):
                for row in new_recent:
                    await storage.set_meta(f"earnings:{row['ticker']}:{row['date'].date().isoformat()}", "posted")
                await storage.increment_stats()
                posted += 1

        return posted
    except Exception as e:
        logger.error(f"run_earnings_digest error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Дайджест отчётностей: {e}")
        return posted


async def run_earnings_today(bot, admin_id: str = None) -> int:
    """Earnings happening today - morning post."""
    try:
        today = await asyncio.to_thread(earnings.check_today)
        if not today:
            logger.info("run_earnings_today: no earnings today")
            return 0

        text = formatter.fmt_earnings_today(today)
        ok = await _publish_group_edition(bot, "EARNINGS_TODAY", text, _topic_kwargs_for_key("companies"), analyses=today)
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_earnings_today error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Earnings Today: {e}")
        return 0


async def run_earnings_week(bot, admin_id: str = None) -> int:
    """Earnings calendar for the week - Monday morning post."""
    try:
        week = await asyncio.to_thread(earnings.check_this_week)
        if not week:
            logger.info("run_earnings_week: no earnings this week")
            return 0

        text = formatter.fmt_earnings_week(week)
        ok = await _publish_group_edition(bot, "EARNINGS_WEEK", text, _topic_kwargs_for_key("companies"), analyses=week)
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_earnings_week error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Earnings Week: {e}")
        return 0


async def run_sector_performance(bot, admin_id: str = None) -> int:
    """Sector performance - which sectors are leading today."""
    try:
        from modules import sector_performance

        sectors = await sector_performance.fetch_all_sectors()
        if not sectors:
            logger.info("run_sector_performance: no data available")
            return 0

        text = sector_performance.format_sector_performance(sectors)
        ok = await _publish_group_edition(bot, "SECTOR_PERFORMANCE", text, _topic_kwargs_for_key("markets"))
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_sector_performance error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Sector Performance: {e}")
        return 0


async def run_technical_alerts(bot, admin_id: str = None) -> int:
    """Publish new group technical signals with the day-long deduplication window."""
    import modules.technical_alerts as technical_alerts

    posted = 0
    try:
        await storage.clear_stale_alerts(cooldown_hours=24)
    except Exception as e:
        logger.error(f"clear_stale_alerts error: {e}")

    for ticker in technical_alerts.WATCHLIST:
        try:
            info = await asyncio.to_thread(technical_alerts.analyze_ticker, ticker)
            signals = technical_alerts.detect_signals(info)
            new_signals = []
            for s in signals:
                if not await storage.was_alerted_recently(ticker, s["type"]):
                    new_signals.append(s)
            if not new_signals:
                continue

            text = formatter.fmt_technical_alert(ticker, new_signals)
            ok = await _publish_group_edition(
                bot, "TECHNICAL_ALERT", text,
                _topic_kwargs({"ticker": ticker, "asset_class": "commodity" if ticker in {"GC=F", "CL=F"}
                               else "crypto" if ticker == "BTC-USD" else "equity"}),
                analyses=[{"ticker": ticker}],
            )
            if ok:
                for signal in new_signals:
                    await storage.mark_alerted(ticker, signal["type"])
                await storage.increment_stats()
                posted += 1
        except Exception as e:
            logger.error(f"run_technical_alerts error ({ticker}): {e}")
            continue

    return posted


async def run_econ_calendar_weekly(bot, admin_id: str = None) -> int:
    try:
        releases = await asyncio.to_thread(econ_calendar.fetch_upcoming, 7)
        if not releases:
            logger.info("run_econ_calendar_weekly: no upcoming releases (FRED_API_KEY missing or no events)")
            return 0
        text = formatter.fmt_econ_calendar_weekly(releases)
        if not text:
            return 0
        ok = await _publish_group_edition(
            bot, "ECON_WEEK", text, _topic_kwargs_for_key("markets")
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_econ_calendar_weekly error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Экономкалендарь (неделя): {e}")
        return 0


async def run_econ_calendar_today(bot, admin_id: str = None) -> int:
    try:
        releases = await asyncio.to_thread(econ_calendar.get_today_releases)
        if not releases:
            logger.info("run_econ_calendar_today: no events today")
            return 0
        text = formatter.fmt_econ_calendar_today(releases)
        if not text:
            return 0
        ok = await _publish_group_edition(
            bot, "ECON_TODAY", text, _topic_kwargs_for_key("markets")
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_econ_calendar_today error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Экономкалендарь (сегодня): {e}")
        return 0


async def check_recommendations(bot=None, admin_id: str = None):
    """Evaluate matured signals using the bars inside each original horizon."""
    pending = await storage.get_unchecked_recommendations()
    if not pending:
        return 0

    results = []
    benchmark_cache = {}
    for rec in pending:
        if not rec.get("identity"):
            continue
        metrics = await asyncio.to_thread(
            charting.get_price_metrics,
            rec["ticker"],
            rec["price_at_post"],
            rec.get("entry_time") or rec.get("posted_at"),
            rec.get("recommendation", "long"),
            rec.get("horizon_hours", 24),
            benchmark=benchmark_for(rec["ticker"], rec["identity"]),
            benchmark_cache=benchmark_cache, identity=rec["identity"],
        )
        if not metrics:
            logger.warning(
                "Track Record: signal id=%s ticker=%s remains pending; "
                "price metrics are unavailable",
                rec.get("id"), rec.get("ticker"),
            )
            continue
        price_after = metrics["price_after"]
        went_up = price_after > rec["price_at_post"]
        long = rec["recommendation"] == "long"
        correct = went_up if long else price_after < rec["price_at_post"]
        gross = metrics["pnl_percent"] if long else -metrics["pnl_percent"]
        net = gross - ROUND_TRIP_COST_BPS / 100
        await storage.update_recommendation_result(
            rec["id"],
            price_after,
            correct,
            pnl_percent=gross,
            max_drawdown_percent=metrics["max_drawdown_percent"],
            evaluated_at=metrics["evaluated_at"],
            evaluation={**metrics, "net_pnl_percent": net, "round_trip_cost_bps": ROUND_TRIP_COST_BPS},
        )
        if not -50 <= gross <= 50:
            logger.warning("Track Record: signal %s requires price review", rec["id"])
            continue
        results.append({
            "ticker": rec["ticker"],
            "recommendation": rec["recommendation"],
            "price_at_post": rec["price_at_post"],
            "price_after": price_after,
            "correct": correct,
            "pnl_percent": gross,
            "max_drawdown_percent": metrics["max_drawdown_percent"],
            "horizon_hours": rec.get("horizon_hours", 24),
        })

    if results and bot:
        text = formatter.fmt_track_record_result(results)
        if text:
            ok = await _publish_group_edition(
                bot, "TRACK_RECORD", text, _topic_kwargs_for_key("markets"), analyses=results,
            )
            if ok:
                await storage.increment_stats()

    return len(results)


async def run_cot_report(bot, admin_id: str = None) -> int:
    """COT (Commitments of Traders) — позиции крупных игроков от CFTC."""
    try:
        from modules import cot_report
        items = await asyncio.to_thread(cot_report.fetch_all_cot)
        if not items:
            logger.info("run_cot_report: no COT data available")
            return 0
        text = formatter.fmt_cot_report(items)
        if not text:
            return 0
        ok = await _publish_group_edition(bot, "COT_REPORT", text, _topic_kwargs_for_key("commodities"))
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_cot_report error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ COT Report: {e}")
        return 0


async def run_13f_digest(bot, admin_id: str = None) -> int:
    """13F Filings — квартальные отчёты крупных фондов от SEC EDGAR."""
    try:
        from modules import filings_13f
        items = await asyncio.to_thread(filings_13f.fetch_all_13f)
        if not items:
            logger.info("run_13f_digest: no 13F data available")
            return 0
        text = formatter.fmt_13f_digest(items)
        if not text:
            return 0
        ok = await _publish_group_edition(bot, "FILINGS_13F", text, _topic_kwargs_for_key("companies"))
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_13f_digest error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ 13F Digest: {e}")
        return 0


async def run_market_snapshot(bot, admin_id: str = None) -> int:
    """Market snapshot - overview of global markets every 4 hours."""
    try:
        from modules import market_snapshot

        data = await market_snapshot.fetch_market_snapshot()
        if not data:
            logger.info("run_market_snapshot: no data available")
            return 0

        text = market_snapshot.format_market_snapshot(data)
        if not text:
            return 0
        ok = await _publish_group_edition(bot, "MARKET_SNAPSHOT", text, _topic_kwargs_for_key("markets"))
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_market_snapshot error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Market Snapshot: {e}")
        return 0


async def run_screener_breakouts(bot, admin_id: str = None) -> int:
    """Daily screener - breakouts with volume."""
    try:
        from modules import market_screener

        results = await market_screener.scan_breakouts()
        if not results:
            logger.info("run_screener_breakouts: no breakouts found")
            return 0

        text = market_screener.format_screener_results("breakouts", results)
        ok = await _publish_group_edition(bot, "SCREENER_BREAKOUTS", text, _topic_kwargs_for_key("markets"),
            analyses=[{"ticker": row["symbol"]} for row in results[:5]],
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_screener_breakouts error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Screener Breakouts: {e}")
        return 0


async def run_screener_top_movers(bot, admin_id: str = None) -> int:
    """Daily screener - top gainers and losers."""
    try:
        from modules import market_screener

        results = await market_screener.scan_top_movers()
        if not any(results.values()):
            logger.info("run_screener_top_movers: no data")
            return 0

        text = market_screener.format_screener_results("top_movers", results)
        ok = await _publish_group_edition(bot, "SCREENER_TOP_MOVERS", text, _topic_kwargs_for_key("markets"),
            analyses=[{"ticker": row["symbol"]} for rows in results.values() for row in rows],
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_screener_top_movers error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Screener Top Movers: {e}")
        return 0


async def run_fear_greed_dashboard(bot, admin_id: str = None) -> int:
    """Fear & Greed Dashboard - sentiment indicators."""
    try:
        from modules import fear_greed

        indicators = await fear_greed.fetch_all_indicators()
        if not any(indicators.values()):
            logger.info("run_fear_greed_dashboard: no data available")
            return 0

        text = fear_greed.format_dashboard(indicators)
        ok = await _publish_group_edition(
            bot, "FEAR_GREED", text, _topic_kwargs_for_key("markets"),
            details={"crypto": indicators.get("fear_greed"), "vix": indicators.get("vix")},
        )
        if ok:
            await storage.increment_stats()
            return 1
        return 0
    except Exception as e:
        logger.error(f"run_fear_greed_dashboard error: {e}")
        if admin_id:
            await telegram_sender.notify_admin(bot, admin_id, f"❌ Fear & Greed Dashboard: {e}")
        return 0


async def _get_fear_greed() -> str:
    import aiohttp
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                "https://api.alternative.me/fng/",
                timeout=aiohttp.ClientTimeout(total=8)
            ) as r:
                data = await r.json()
                row = data["data"][0]
                value = int(row["value"])
                if not 0 <= value <= 100:
                    return ""
                labels = {
                    "Extreme Fear": "Крайний страх", "Fear": "Страх",
                    "Neutral": "Нейтрально", "Greed": "Жадность",
                    "Extreme Greed": "Крайняя жадность",
                }
                label = labels.get(row.get("value_classification"), "Состояние не уточнено")
                observed = datetime.fromtimestamp(int(row["timestamp"]), timezone.utc)
                return f"{value}/100 · {label} · Alternative.me · {observed:%d.%m.%Y %H:%M} UTC"
    except Exception:
        return ""
