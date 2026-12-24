"""Resilient multi-source RSS ingestion for global financial news.

Feeds are fetched concurrently with bounded workers. A failing publisher is
cooled down independently, so one 429/timeout never blocks healthy sources.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
import feedparser
import hashlib
import logging
import re
import threading
import time
import requests

from config.config import RSS_FEEDS, FINNHUB_API_KEY

logger = logging.getLogger(__name__)

_RUSSIAN_MARKET_STORY = re.compile(
    r"\b(?:MOEX|IMOEX|RTS\s+index|Russian stocks|Russia stocks|Russian equities|"
    r"Russian stock market|Moscow Exchange|MICEX|RUB|ruble|rouble)\b",
    re.IGNORECASE,
)


def is_excluded_russian_market_story(item: dict) -> bool:
    """Exclude Russian exchange/currency coverage, but retain geopolitics affecting global markets."""
    text = str(item.get("title") or item.get("summary") or "")
    return bool(_RUSSIAN_MARKET_STORY.search(text))

RSS_TIMEOUT_SECONDS = 8
RSS_FAILURE_COOLDOWN_SECONDS = 15 * 60
RSS_MAX_COOLDOWN_SECONDS = 6 * 60 * 60
RSS_MAX_WORKERS = 3
RSS_MAX_BYTES = 2 * 1024 * 1024
_parse_lock = threading.Lock()
RSS_USER_AGENT = "TRIADA-INV/1.0 (+global financial news reader)"
_feed_retry_after: dict[str, float] = {}
_feed_failures: dict[str, int] = {}
_feed_failure_logged: set[str] = set()
_host_retry_after: dict[str, float] = {}
_feed_cache_headers: dict[str, dict[str, str]] = {}
# Keep the last successful payload so conditional 304 responses and transient
# provider failures do not make the entire news cycle appear empty.
_feed_items_cache: dict[str, list[dict]] = {}
_feed_last_success: dict[str, float] = {}
_feed_last_status: dict[str, str] = {}
_feed_last_error: dict[str, str] = {}
_feed_attempts: dict[str, int] = {}
_feed_successes: dict[str, int] = {}
_state_lock = threading.Lock()
_finnhub_cache = (0.0, [])
_FINNHUB_CACHE_SECONDS = 300
_finnhub_lock = threading.Lock()


def _make_id(url: str, title: str) -> str:
    return hashlib.sha256(f"{url}\n{title}".encode("utf-8")).hexdigest()


def _extract_rss_image(entry) -> str | None:
    """Prefer a full-sized still to a thumbnail, video or tracking pixel."""
    choices = []
    for group in ("media_content", "enclosures", "links", "media_thumbnail"):
        for media in entry.get(group) or []:
            url = media.get("url") or media.get("href") or ""
            mime = (media.get("type") or "").lower()
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            if (mime or group in ("enclosures", "links")) and not mime.startswith("image/"):
                continue
            if media.get("medium") in ("video", "audio"):
                continue
            try:
                width = int(media.get("width") or 0)
                height = int(media.get("height") or 0)
            except (TypeError, ValueError):
                continue
            if (width and width < 240) or (height and height < 120):
                continue
            choices.append((group != "media_thumbnail", width, url))
    return max(choices)[2] if choices else None


def _published_at(entry) -> str:
    value = entry.get("published") or entry.get("updated") or ""
    if value:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError):
            pass
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        try:
            return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass
    return ""


def _feed_body(response):
    body = bytearray()
    chunks = response.iter_content(65536) if hasattr(type(response), "iter_content") else (response.content,)
    for chunk in chunks:
        if len(body) + len(chunk) > RSS_MAX_BYTES:
            raise ValueError("RSS payload exceeds limit")
        body.extend(chunk)
    return bytes(body)


def _fetch_one(source: str, feed_url: str, limit_per_feed: int) -> list[dict]:
    now = time.monotonic()
    host = urlparse(feed_url).netloc.lower()
    with _state_lock:
        if _feed_retry_after.get(source, 0) > now or _host_retry_after.get(host, 0) > now:
            return [dict(item) for item in _feed_items_cache.get(source, [])[:limit_per_feed]]
        headers = {"User-Agent": RSS_USER_AGENT, **_feed_cache_headers.get(source, {})}

    response = None
    try:
        with _state_lock:
            _feed_attempts[source] = _feed_attempts.get(source, 0) + 1
        response = requests.get(feed_url, stream=True, timeout=(3, RSS_TIMEOUT_SECONDS), headers=headers)
        monetary_only = (response.status_code == 404 and
                         feed_url == "https://www.federalreserve.gov/feeds/press_all.xml")
        if monetary_only:
            # Official narrower feed. Never send the main feed's validators
            # or fall back on throttling or access denial.
            if hasattr(response, "close"):
                response.close()
            response = requests.get("https://www.federalreserve.gov/feeds/press_monetary.xml", stream=True,
                                    timeout=(3, RSS_TIMEOUT_SECONDS), headers={"User-Agent": RSS_USER_AGENT})
        if response.status_code == 304:
            logger.debug("RSS_NOT_MODIFIED source=%s", source)
            with _state_lock:
                _feed_retry_after.pop(source, None)
                _feed_failures.pop(source, None)
                _feed_last_status[source] = "304_not_modified"
                _feed_last_error.pop(source, None)
                _feed_successes[source] = _feed_successes.get(source, 0) + 1
                _feed_last_success[source] = time.monotonic()
                cached = [dict(item) for item in _feed_items_cache.get(source, [])]
            logger.debug("RSS_CACHE_REUSED source=%s items=%d", source, len(cached))
            return cached[:limit_per_feed]
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "")
            try:
                cooldown = min(RSS_MAX_COOLDOWN_SECONDS, max(60, int(retry_after)))
            except (TypeError, ValueError):
                cooldown = RSS_FAILURE_COOLDOWN_SECONDS
            with _state_lock:
                _host_retry_after[host] = time.monotonic() + cooldown
            raise requests.HTTPError("HTTP 429 rate limited", response=response)
        response.raise_for_status()
        body = _feed_body(response)
        with _parse_lock:
            parsed = feedparser.parse(body)
            if getattr(parsed, "bozo", False) and not parsed.entries:
                raise ValueError(f"RSS parse error: {getattr(parsed, 'bozo_exception', 'unknown')}")

            cache_headers = {}
            if response.headers.get("ETag"):
                cache_headers["If-None-Match"] = response.headers["ETag"]
            if response.headers.get("Last-Modified"):
                cache_headers["If-Modified-Since"] = response.headers["Last-Modified"]

            items = []
            for entry in parsed.entries[:limit_per_feed]:
                title = (entry.get("title") or "").strip()
                url = (entry.get("link") or "").strip()
                if not title or not url:
                    continue
                items.append({
                    "id": _make_id(url, title),
                    "title": title,
                    "source": source,
                    "url": url,
                    "summary": (entry.get("summary") or entry.get("description") or "")[:1200],
                    "rss_image": _extract_rss_image(entry),
                    "published_at": _published_at(entry),
                    "source_domain": host,
                })
            del parsed, body
        if not items:
            raise ValueError("No usable articles in RSS response")
        if monetary_only:
            logger.info("RSS_LIMITED_COVERAGE source=Federal Reserve scope=monetary")
        with _state_lock:
            _feed_cache_headers[source] = {} if monetary_only else cache_headers
            _feed_items_cache[source] = [dict(item) for item in items]
            _feed_last_success[source] = time.monotonic()
            _feed_last_status[source] = str(response.status_code)
            _feed_last_error.pop(source, None)
            _feed_successes[source] = _feed_successes.get(source, 0) + 1
            _feed_retry_after.pop(source, None)
            _feed_failures.pop(source, None)
            _feed_failure_logged.discard(source)
        logger.info("RSS_SOURCE_OK source=%s items=%d", source, len(items))
        return items
    except Exception as exc:
        with _state_lock:
            failures = _feed_failures.get(source, 0) + 1
            _feed_failures[source] = failures
            response_status = getattr(getattr(exc, "response", None), "status_code", None)
            _feed_last_status[source] = str(response_status or type(exc).__name__)
            _feed_last_error[source] = str(exc)[:180]
            cooldown = min(
                RSS_MAX_COOLDOWN_SECONDS,
                RSS_FAILURE_COOLDOWN_SECONDS * (2 ** min(failures - 1, 4)),
            )
            _feed_retry_after[source] = time.monotonic() + cooldown
            first_log = source not in _feed_failure_logged
            _feed_failure_logged.add(source)
        if first_log:
            # Keep operational diagnostics useful without leaking full URLs or query parameters.
            detail = re.sub(r"https?://\S+", "<url>", str(exc)).replace("\n", " ")[:120]
            logger.warning(
                "RSS_SOURCE_FAIL source=%s host=%s status=%s cooldown_s=%d error=%s detail=%s",
                source, host, response_status or "n/a", cooldown, type(exc).__name__, detail,
            )
        # Serve the last known-good payload during an outage. Downstream
        # publication deduplication prevents reposting already handled items.
        with _state_lock:
            cached = [dict(item) for item in _feed_items_cache.get(source, [])]
        if cached:
            logger.info("RSS_STALE_CACHE_USED source=%s items=%d", source, len(cached[:limit_per_feed]))
        return cached[:limit_per_feed]
    finally:
        if hasattr(response, "close"):
            response.close()


def _fetch_finnhub_general_news():
    """Optional second global-news provider; cached to conserve API quota."""
    global _finnhub_cache
    if not FINNHUB_API_KEY:
        return []
    now = time.monotonic()
    with _finnhub_lock:
        if now - _finnhub_cache[0] < _FINNHUB_CACHE_SECONDS:
            return list(_finnhub_cache[1])
        try:
            response = requests.get(
                "https://finnhub.io/api/v1/news",
                params={"category": "general", "token": FINNHUB_API_KEY},
                timeout=(3, RSS_TIMEOUT_SECONDS),
                headers={"User-Agent": RSS_USER_AGENT},
            )
            response.raise_for_status()
            payload = response.json()
            items = []
            for article in payload if isinstance(payload, list) else []:
                title = (article.get("headline") or "").strip()
                url = (article.get("url") or "").strip()
                if not title or not url:
                    continue
                try:
                    published = datetime.fromtimestamp(
                        int(article.get("datetime")), timezone.utc
                    ).isoformat()
                except (TypeError, ValueError, OSError, OverflowError):
                    published = ""
                items.append({
                    "id": _make_id(url, title),
                    "title": title,
                    "source": article.get("source") or "Finnhub",
                    "url": url,
                    "summary": (article.get("summary") or "")[:1200],
                    "rss_image": article.get("image") or None,
                    "published_at": published,
                    "source_domain": urlparse(url).netloc.lower(),
                })
            _finnhub_cache = (time.monotonic(), items[:80])
            from modules import ops_events
            ops_events.provider("Finnhub", True)
            logger.info("NEWS_PROVIDER_OK provider=Finnhub items=%d", len(items))
            return list(_finnhub_cache[1])
        except Exception as exc:
            from modules import ops_events
            ops_events.provider("Finnhub", False)
            logger.warning("NEWS_PROVIDER_FAIL provider=Finnhub error=%s", type(exc).__name__)
            stale_items = list(_finnhub_cache[1])
            _finnhub_cache = (time.monotonic(), stale_items)
            if stale_items:
                logger.info("NEWS_PROVIDER_STALE_CACHE provider=Finnhub items=%d", len(stale_items))
            return stale_items


def _title_tokens(title):
    stop = {
        "the", "and", "for", "with", "from", "that", "this", "after", "before",
        "says", "said", "will", "into", "over", "about", "после", "перед", "для",
        "что", "как", "это",
    }
    tokens = set()
    for word in (title or "").lower().replace("-", " ").split():
        token = "".join(char for char in word if char.isalnum())
        if len(token) > 2 and token not in stop:
            tokens.add(token)
    return tokens


def _attach_corroborating_sources(items):
    """Attach distinct publishers for strongly similar headlines."""
    token_sets = [_title_tokens(item.get("title", "")) for item in items]
    for index, item in enumerate(items):
        domains = {item.get("source_domain") or item.get("source", "")}
        sources = {item.get("source", "")}
        own_tokens = token_sets[index]
        if len(own_tokens) >= 3:
            for other_index, other in enumerate(items):
                if index == other_index or not token_sets[other_index]:
                    continue
                other_domain = other.get("source_domain") or other.get("source", "")
                if other_domain in domains:
                    continue
                intersection = len(own_tokens & token_sets[other_index])
                union = len(own_tokens | token_sets[other_index])
                if union and intersection / union >= 0.62:
                    domains.add(other_domain)
                    sources.add(other.get("source", ""))
        item["corroborating_sources"] = sorted(source for source in sources if source)
        item["source_count"] = len(domains)

def fetch_news(limit_per_feed: int = 3) -> list:
    """Collect news from all healthy configured feeds without serial blocking."""
    items = []
    if RSS_FEEDS:
        workers = min(RSS_MAX_WORKERS, len(RSS_FEEDS))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="triada-rss") as pool:
            futures = {
                pool.submit(_fetch_one, source, url, limit_per_feed): source
                for source, url in RSS_FEEDS.items()
            }
            for future in as_completed(futures):
                source = futures[future]
                try:
                    items.extend(future.result())
                except Exception:
                    logger.exception("RSS_WORKER_FAIL source=%s", source)

    # Merge RSS and Finnhub before deduplication so syndicated copies are not
    # processed twice and publisher provenance can be retained.
    items.extend(_fetch_finnhub_general_news())
    before_scope_filter = len(items)
    items = [item for item in items if not is_excluded_russian_market_story(item)]
    excluded_count = before_scope_filter - len(items)
    if excluded_count:
        logger.info("NEWS_SCOPE_FILTERED russian_market_items=%d", excluded_count)
    unique = {}
    for item in items:
        key = _make_id(item["url"], item["title"])
        unique.setdefault(key, item)
    result = list(unique.values())
    _attach_corroborating_sources(result)
    result.sort(key=lambda item: item.get("published_at") or "", reverse=True)
    health = get_source_health()
    healthy = sum(1 for row in health["sources"].values() if row["last_status"] in {"200", "304_not_modified"})
    failed = sum(1 for row in health["sources"].values() if row["last_error"])
    logger.info(
        "NEWS_SOURCE_HEALTH rss_configured=%d rss_healthy=%d rss_failed=%d rss_cooling=%d finnhub_items=%d",
        len(RSS_FEEDS), healthy, failed, health["cooling_down"], len(_finnhub_cache[1]),
    )
    logger.info(
        "RSS_COLLECTION sources=%d healthy_items=%d configured=%d",
        len({item["source"] for item in result}), len(result), len(RSS_FEEDS),
    )
    return result


def _news_timestamp(value):
    try:
        timestamp = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=timezone.utc)


def fresh_breaking_candidates(items, *, now=None):
    """Keep delayed and undated inventory in the archive and digest path."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=30)
    picked = []
    for item in items:
        published = _news_timestamp(item.get("published_at"))
        seen = _news_timestamp(item.get("first_seen_at"))
        if published is not None and cutoff <= published <= now and (seen is None or cutoff <= seen <= now):
            picked.append(item)
    return picked


def fetch_breaking_news(limit_per_feed: int = 2, items: list[dict] | None = None) -> list:
    """Select a small, priority-ranked slice from the durable pending queue."""
    urgent_keywords = (
        "breaking", "urgent", "flash", "emergency", "crisis", "crash",
        "collapse", "default", "war", "attack", "sanctions", "recession",
    )
    high_impact_keywords = (
        "fed", "powell", "central bank", "rate decision", "inflation", "cpi",
        "jobs report", "tariff", "tariffs", "opec", "bank failure", "ecb", "fomc", "boj",
        "rate cut", "rate hike", "payrolls", "gdp", "фрс", "ецб", "инфляция", "ставку",
    )
    all_news = items if items is not None else fetch_news(limit_per_feed)
    all_news = [item for item in all_news if not is_excluded_russian_market_story(item)]
    now = datetime.now(timezone.utc)
    fresh_after = now - timedelta(minutes=90)
    scored = []
    for item in all_news:
        headline = (str(item.get("title") or "") + " " + str(item.get("summary") or "")).lower()
        # "war" in "forward" and "fed" in "staffed" are not urgent signals.
        terms = set(re.findall(r"[a-zа-яё]+", headline))
        score = 3 if terms.intersection(urgent_keywords) else (
            2 if any(word in (headline if " " in word else terms) for word in high_impact_keywords) else 0
        )
        if not score and terms.intersection({"earnings", "guidance", "eps", "revenue", "прибыль", "выручка"}):
            score = 1
        observed = _news_timestamp(item.get("published_at"))
        if observed and observed > now:
            observed = None
        tier = 2 if observed and observed >= fresh_after else 1 if observed else 0
        scored.append((tier, score, observed or datetime.min.replace(tzinfo=timezone.utc), item))
    scored.sort(key=lambda row: row[:3], reverse=True)
    selected = [row[3] for row in scored[:max(1, limit_per_feed)]]
    return selected


def get_source_health() -> dict:
    """Return per-source operational metrics without exposing credentials."""
    now = time.monotonic()
    with _state_lock:
        sources = {}
        for source in RSS_FEEDS:
            last_success = _feed_last_success.get(source)
            cooling = _feed_retry_after.get(source, 0) > now
            sources[source] = {
                "state": "cooling_down" if cooling else (
                    "healthy" if last_success is not None and not _feed_last_error.get(source)
                    else "stale_or_failed" if _feed_last_error.get(source)
                    else "not_checked"
                ),
                "last_status": _feed_last_status.get(source, "never"),
                "last_error": _feed_last_error.get(source, ""),
                "attempts": _feed_attempts.get(source, 0),
                "successes": _feed_successes.get(source, 0),
                "last_success_age_seconds": (
                    round(max(0.0, now - last_success), 1) if last_success is not None else None
                ),
                "cached_items": len(_feed_items_cache.get(source, [])),
                "has_cache": bool(_feed_items_cache.get(source, [])),
            }
        return {
            "configured": len(RSS_FEEDS),
            "cooling_down": sum(1 for until in _feed_retry_after.values() if until > now),
            "failed_sources": sum(1 for row in sources.values() if row["last_error"]),
            "cached_validators": len(_feed_cache_headers),
            "cached_feeds": len(_feed_items_cache),
            "feeds_with_payload": sum(bool(items) for items in _feed_items_cache.values()),
            "sources": sources,
        }
