"""Public editorial presentation: evidence, interpretation, scenario and source."""
import html
import math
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
    if sentence >= limit // 2:
        return prefix[:sentence + 1]
    return (prefix.rsplit(" ", 1)[0] or prefix).rstrip(" ,—") + "…"


def _e(value, limit=500):
    return html.escape(_text(value, limit))


def source_link(source, url):
    label = _e(source, 120) or "Источник не указан"
    try:
        parts = urlsplit(url or "")
        if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and len(url) <= 1500:
            return f'<a href="{html.escape(url, quote=True)}">{label}</a>'
    except (ValueError, TypeError):
        pass
    return label


def source_time(value):
    if not isinstance(value, str):
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return ""
        return dt.strftime("%d.%m.%Y %H:%M %z")
    except ValueError:
        return ""


def _assets(analysis):
    assets = analysis.get("affected_assets")
    if not isinstance(assets, list):
        return ""
    return " · ".join(_e(x, 32) for x in assets[:6] if isinstance(x, str) and x.strip())


def breaking(analysis, source, url):
    level = {"critical": "Высокая значимость", "high": "Высокая значимость",
             "medium": "Средняя значимость", "low": "Низкая значимость"}.get(
                 analysis.get("impact_level"), "Значимость не определена")
    title = _e(analysis.get("headline_ru") or analysis.get("title") or analysis.get("subject"), 180)
    summary = _e(analysis.get("summary_ru") or analysis.get("summary"), 520)
    blocks = [f"TRIADA / РЫНКИ · {level}", f"<b>{title or 'Рыночное событие'}</b>",
              summary or "Подробности события пока недоступны."]
    if analysis.get("source_reliability") == "rumor":
        blocks.insert(2, "<i>Сообщение не подтверждено.</i>")
    elif analysis.get("source_reliability") == "partial":
        blocks.insert(2, "<i>Сведения подтверждены частично.</i>")
    impact = _e(analysis.get("impact_text"), 400)
    if impact:
        blocks.append(f"<b>Почему важно</b>\n{impact}")
    assets = _assets(analysis)
    if assets:
        blocks.append(f"<b>В фокусе</b>  {assets}")
    scenario = _e(analysis.get("scenario"), 350)
    risk = _e(analysis.get("risk"), 240)
    critic = analysis.get("_critic")
    dissent = _e(critic.get("critic_note"), 200) if isinstance(critic, dict) and critic.get("agree") is False else ""
    details = []
    if scenario:
        details.append(f"<b>Сценарий · оценка модели</b>\n{scenario}")
    horizon = {"intraday": "Внутри дня", "short": "1–3 дня", "medium": "1–2 недели", "long": "От месяца"}.get(analysis.get("timeframe"))
    if horizon and scenario:
        details.append(f"Горизонт: {horizon}")
    if risk or scenario:
        details.append(f"<b>Риск</b>\n{risk or 'Условия реализации не уточнены.'}")
    if dissent:
        details.append(f"<b>Альтернативная оценка</b>\n{dissent}")
    if details:
        blocks.append("\n\n".join(details))
    media_note = _e(analysis.get("_editorial_media_note"), 100)
    if media_note:
        blocks.append(f"<i>{media_note}</i>")
    published = source_time(analysis.get("_source_at"))
    blocks.append(source_link(source, url) + (f" · {published}" if published else ""))
    return "\n\n".join(blocks)


def digest(analyses, limit=4):
    blocks = []
    # Keep messages below Telegram's 4096 visible-character limit even on
    # months with many stories. Link markup is not counted in visible text.
    for index, analysis in enumerate(analyses[:limit], 1):
        title = _e(analysis.get("headline_ru") or analysis.get("title"), 130)
        summary = _e(analysis.get("summary_ru") or analysis.get("summary"), 180)
        impact = _e(analysis.get("impact_text"), 150)
        lines = [f"<b>{index:02d} / {title or 'Рыночное событие'}</b>", summary]
        if summary.rstrip(".") == title.rstrip("."):
            lines.pop()
        if analysis.get("source_reliability") == "rumor":
            lines.append("<i>Не подтверждено.</i>")
        elif analysis.get("source_reliability") == "partial":
            lines.append("<i>Сведения подтверждены частично.</i>")
        if impact and impact != summary:
            level = {"high": "высокая", "critical": "высокая", "medium": "средняя", "low": "низкая"}.get(analysis.get("impact_level"))
            heading = f"Значимость · {level}" if level else "Влияние · оценка"
            lines.append(f"<b>{heading}</b>  {impact}")
        assets = _assets(analysis)
        if assets:
            lines.append(assets)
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
        except (ValueError, TypeError):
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

    image = Image.new("RGB", (1200, 675), "#000000")
    draw = ImageDraw.Draw(image)
    def font(size, bold=False):
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        return ImageFont.truetype(name, size)
    # Use percent change instead of unverified price currency or contract unit.
    color = "#82C9A6" if points[-1] >= 0 else "#E58E91"
    draw.text((64, 46), "TRIADA INVESTING", fill="#9A9AA2", font=font(24, True))
    draw.text((64, 108), ticker[:24], fill="#FFFFFF", font=font(46, True))
    draw.text((64, 171), f"{points[-1]:+.2f}%", fill=color, font=font(68, True))
    draw.text((64, 262), "Изменение от первого закрытия в выборке", fill="#ABABB2", font=font(26))
    lo, hi = min(points), max(points)
    padding = max((hi - lo) * 0.12, 0.1)
    lo, hi = lo - padding, hi + padding
    for i in range(3):
        value = hi - (hi - lo) * i / 2
        y = 344 + i * 112
        draw.line((64, y, 1000, y), fill="#25252B", width=1)
        draw.text((1020, y - 14), f"{value:+.2f}%", fill="#ABABB2", font=font(22))
    coords = [(64 + 936 * i / (len(points) - 1), 344 + 224 * (hi - v) / (hi - lo))
              for i, v in enumerate(points)]
    draw.line(coords, fill=color, width=5, joint="curve")
    draw.text((64, 616), f"Yahoo Finance · дневные закрытия · {len(points)} точек · {data['observed_at'][:10]}",
              fill="#ABABB2", font=font(25))
    result = io.BytesIO()
    image.save(result, format="JPEG", quality=90)
    return result.getvalue()
