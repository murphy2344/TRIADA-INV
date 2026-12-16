"""Public editorial presentation: evidence, interpretation, scenario and source."""
import html
import math
import re
from zoneinfo import ZoneInfo
from datetime import datetime
from urllib.parse import urlsplit


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    prefix = value[:limit - 1]
    sentence = max(prefix.rfind(mark) for mark in (". ", "! ", "? "))
    if sentence >= limit // 3:
        return prefix[:sentence + 1]
    return (prefix.rsplit(" ", 1)[0] or prefix).rstrip(" ,—") + "…"


def _e(value, limit=500):
    return html.escape(_text(value, limit))


def source_link(source, url):
    label = _e(source, 120) or "Источник не указан"
    try:
        parts = urlsplit(url or "")
        if (isinstance(url, str) and parts.scheme in {"http", "https"} and parts.hostname
                and parts.username is None and not re.search(r"[\s<>]", url) and len(url) <= 1500):
            return f'<a href="{html.escape(url, quote=True)}">{label}</a>'
    except (ValueError, TypeError, AttributeError):
        pass
    return label


def source_time(value):
    if not isinstance(value, str):
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return ""
        return dt.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y · %H:%M МСК")
    except ValueError:
        return ""


def _assets(analysis):
    assets = analysis.get("affected_assets")
    assets = assets if isinstance(assets, list) else []
    values = [analysis.get("ticker"), *assets]
    unique = {}
    for value in values:
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value or value.lower() in ("none", "null", "n/a"):
            continue
        # Human-readable currency pairs only. Keep the provider ID for charts.
        value = re.sub(r"^([A-Z]{3})([A-Z]{3})=X$", r"\1/\2", value)
        unique.setdefault(value.casefold(), _e(value, 32))
    return " · ".join(list(unique.values())[:4])


def _watch(analysis):
    text = _text(analysis.get("watch"), 145)
    if not re.search("[а-яА-ЯёЁ]{3,}", text) or re.search(r"\d|https?://", text):
        return ""
    if text in (analysis.get("impact_text"), analysis.get("scenario"), analysis.get("risk")):
        return ""
    return html.escape(text)


def _quote(body):
    # Telegram rejects nested quotes and code entities inside a quote.
    body = body.replace("<code>", "").replace("</code>", "")
    return f"<blockquote expandable>{body}</blockquote>"


def compact_report(text):
    """Fold long standalone group reports without changing the saved edition."""
    if ("<blockquote" in text or "<pre" in text or "<a " in text
            or (text.count("\n") < 5 and len(text) < 360)):
        return text
    heading, _, body = text.partition("\n")
    if not body.strip() or heading.count("<b>") != heading.count("</b>") or heading.count("<i>") != heading.count("</i>"):
        return text
    return heading + "\n" + _quote(body.lstrip("\n"))


def compact_digest(chunk):
    """One quote per Telegram message, with numbered source links outside."""
    if not chunk.strip() or "<blockquote" in chunk:
        return chunk
    links = []
    parts = []
    for block in chunk.split("\n\n"):
        story = re.match(r"<b>([0-9]{2})(?: / |</b>  )", block)
        if story:
            def move_link(match):
                links.append(f'<a href="{match[1]}">{story[1]}</a>')
                return match[2]
            block = re.sub(r'<a href="([^"]+)">([^<]+)</a>', move_link, block, count=1)
        parts.append(block)
    body = "\n\n".join(parts)
    footer = "\nИсточники  " + "  ·  ".join(links) if links else ""
    return _quote(body) + footer


def breaking(analysis, source, url):
    level = {"critical": "Высокая значимость", "high": "Высокая значимость",
             "medium": "Средняя значимость", "low": "Низкая значимость"}.get(
                 analysis.get("impact_level"), "Значимость не определена")
    title = _e(analysis.get("headline_ru") or analysis.get("title") or analysis.get("subject"), 180)
    summary = _e(analysis.get("summary_ru") or analysis.get("summary"), 520)
    section = {"earnings": "ОТЧЁТНОСТЬ", "macro": "ЭКОНОМИКА", "central_bank": "СТАВКИ",
               "corporate": "КОМПАНИИ", "commodity": "СЫРЬЁ", "geopolitics": "ГЕОПОЛИТИКА",
               "regulatory": "РЕГУЛИРОВАНИЕ", "bonds": "ОБЛИГАЦИИ"}.get(analysis.get("ai_category"), "РЫНКИ")
    blocks = [f"TRIADA / {section} · {level}", f"<b>{title or 'Рыночное событие'}</b>"]
    if analysis.get("source_reliability") == "rumor":
        blocks.insert(2, "<i>Сообщение не подтверждено.</i>")
    elif analysis.get("source_reliability") == "partial":
        blocks.insert(2, "<i>Сведения подтверждены частично.</i>")
    assets = _assets(analysis)
    if assets:
        blocks.insert(2, assets)
    details = []
    if summary and summary.rstrip(".") != title.rstrip("."):
        details.append(summary)
    impact = _e(analysis.get("impact_text"), 400)
    if impact:
        details.append(f"<b>Почему важно</b>\n{impact}")
    watch = _watch(analysis)
    if watch:
        details.append(f"<b>За чем следить</b>\n{watch}")
    scenario = _e(analysis.get("scenario"), 350)
    risk = _e(analysis.get("risk"), 240)
    critic = analysis.get("_critic")
    dissent = _e(critic.get("critic_note"), 200) if isinstance(critic, dict) and critic.get("agree") is False else ""
    if scenario:
        details.append(f"<b>Сценарий · оценка модели</b>\n{scenario}")
    horizon = {"intraday": "Внутри дня", "short": "1–3 дня", "medium": "1–2 недели", "long": "От месяца"}.get(analysis.get("timeframe"))
    if horizon and scenario:
        details.append(f"Горизонт: {horizon}")
    if risk or scenario:
        details.append(f"<b>Риск</b>\n{risk or 'Условия реализации не уточнены.'}")
    if dissent:
        details.append(f"<b>Альтернативная оценка</b>\n{dissent}")
    media_note = _e(analysis.get("_editorial_media_note"), 100)
    if details:
        if media_note:
            details.append(f"<i>{media_note}</i>")
        blocks.append(_quote("\n\n".join(details)))
    elif media_note:
        blocks.append(f"<i>{media_note}</i>")
    published = source_time(analysis.get("_source_at"))
    blocks.append(source_link(source, url) + (f" · {published}" if published else ""))
    return "\n".join(blocks)


def _digest_head(analysis, index):
    title = _e(analysis.get("headline_ru") or analysis.get("title"), 130)
    warning = {"rumor": "Не подтверждено.", "partial": "Сведения подтверждены частично."}.get(
        analysis.get("source_reliability"))
    return "\n".join(filter(None, (f"<b>{index:02d} / {title or 'Рыночное событие'}</b>",
                                   _assets(analysis), f"<i>{warning}</i>" if warning else "")))


def digest_display(header, body, lead):
    """Move the first story heading to the visual, leaving the archive intact."""
    heading = _digest_head(lead, 1)
    before, found, after = body.partition(heading + "\n")
    if not found or (before and not before.endswith("\n\n")):
        return header, body
    # Keep attribution to the image below the lead, even for a photo fallback.
    top, sep, note = header.partition("\n\n<i>")
    caption = top + "\n" + heading + sep + note
    visible = html.unescape(re.sub(r"<[^>]*>", "", caption))
    if len(visible.encode("utf-16-le")) > 2048:
        return header, body
    return caption, before + "<b>01</b>  " + after


def digest(analyses, limit=4):
    blocks = []
    # Keep messages below Telegram's 4096 visible-character limit even on
    # months with many stories. Link markup is not counted in visible text.
    for index, analysis in enumerate(analyses[:limit], 1):
        title = _e(analysis.get("headline_ru") or analysis.get("title"), 130)
        summary = _e(analysis.get("summary_ru") or analysis.get("summary"), 180)
        impact = _e(analysis.get("impact_text"), 150)
        lines = [_digest_head(analysis, index)]
        if summary.rstrip(".") != title.rstrip("."):
            lines.append(summary)
        level = {"high": "высокая", "critical": "высокая", "medium": "средняя", "low": "низкая"}.get(analysis.get("impact_level"))
        if level:
            lines.insert(1, f"<i>Значимость · {level}</i>")
        if impact and impact != summary:
            lines.append(f"<b>Влияние · оценка</b>  {impact}")
        if index == 1 and _watch(analysis):
            lines.append(f"<b>За чем следить</b>  {_watch(analysis)}")
        published = source_time(analysis.get("_source_at"))
        lines.append(source_link(analysis.get("_source"), analysis.get("_url")) +
                     (f" · {published}" if published else ""))
        blocks.append("\n".join(line for line in lines if line))
    return "\n\n".join(blocks) or "Новых подтверждённых материалов для этой подборки нет."


def chart_points(data, ticker):
    """Only same-symbol, dated, finite observed close series; no invented quotes."""
    if not isinstance(data, dict) or data.get("ticker") != ticker:
        return None
    if not source_time(data.get("observed_at")):
        try:
            if len(data.get("observed_at", "")) != 10:
                return None
            datetime.strptime(data["observed_at"], "%Y-%m-%d")
        except (ValueError, TypeError, AttributeError):
            return None
    values = data.get("values")
    if not isinstance(values, list) or not 2 <= len(values) <= 550:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for v in values):
        return None
    points = [(v / values[0] - 1) * 100 for v in values]
    return points if all(math.isfinite(v) for v in points) else None


def render_chart(data, ticker):
    """A small Pillow chart using actual daily closes and explicit attribution."""
    points = chart_points(data, ticker)
    if points is None:
        return None
    from PIL import Image, ImageDraw, ImageFont
    import io

    image = Image.new("RGB", (1200, 675), "#08090B")
    draw = ImageDraw.Draw(image)

    def label(x, y, text, size, color="#F6F6F8", bold=False, anchor="lt", width=1072):
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        font = ImageFont.truetype(name, size)
        while size > 16 and draw.textlength(text, font=font) > width:
            size -= 2
            font = ImageFont.truetype(name, size)
        draw.text((x, y), text, fill=color, font=font, anchor=anchor)

    muted = "#A6ABB5"
    color = "#7EDCB3" if points[-1] > 0 else "#FF9494" if points[-1] < 0 else muted
    label(58, 46, "TRIADA   /   РЫНКИ", 24, muted, True)
    label(1142, 46, data.get("source", "Yahoo Finance"), 24, muted, anchor="rt")
    label(58, 114, ticker[:24], 64, bold=True, width=545)
    label(1142, 110, f"{points[-1]:+.2f}%", 69, color, True, "rt", 480)
    label(58, 207, "Дневные значения", 26, muted)
    label(1142, 207, "За весь период графика", 26, muted, anchor="rt")
    lo, hi = min(points), max(points)
    padding = max((hi - lo) * 0.12, 0.1)
    lo, hi = lo - padding, hi + padding

    def y(v):
        return 279 + 251 * (hi - v) / (hi - lo)

    for value in (hi, (hi+lo)/2, lo):
        draw.line((58, y(value), 969, y(value)), fill="#292C32", width=2)
        label(1142, y(value), f"{value:+.2f}%", 23, muted, anchor="rm", width=157)
    for x in range(58, 969, 16):
        draw.line((x, y(0), x+7, y(0)), fill="#636772", width=2)
    coords = [(58 + 911 * i / (len(points)-1), y(v)) for i, v in enumerate(points)]
    draw.line(coords, fill=color, width=5, joint="curve")
    draw.ellipse((960, y(points[-1])-9, 978, y(points[-1])+9), fill=color)
    first = data.get("started_at")
    last = data["observed_at"][:10]
    dates = f"{first}   —   {last}" if first else f"По {last}"
    label(58, 598, dates, 25, muted)
    label(1142, 598, f"Наблюдений   {len(points)}", 25, muted, anchor="rt")
    result = io.BytesIO()
    image.save(result, format="JPEG", quality=92)
    return result.getvalue()
