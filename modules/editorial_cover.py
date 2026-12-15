"""Data-driven editorial covers, rendered locally without market/API calls."""
import io
import re
from datetime import datetime

from modules.group_editions import EDITIONS

LIMITS = {"HOURLY": 4, "MORNING": 4, "EVENING": 4, "WEEKLY": 5, "MONTHLY": 5}
_TICKER = re.compile(r"[A-Za-z0-9^][A-Za-z0-9^.=/_-]{0,23}\Z")


def cover_context(kind, now, analyses):
    """Describe only the stories actually included in the edition body."""
    if kind not in LIMITS or not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Invalid edition or timezone")
    stories = analyses[:LIMITS[kind]]
    tickers = []
    for story in stories:
        assets = story.get("affected_assets")
        candidates = ([story.get("ticker")] + assets[:6]
                      if isinstance(assets, list) else [story.get("ticker")])
        for ticker in candidates:
            if isinstance(ticker, str):
                ticker = ticker.strip()
                if _TICKER.fullmatch(ticker) and ticker not in tickers:
                    tickers.append(ticker)
    return {
        "title": EDITIONS[kind][1],
        "date": now.strftime("%d.%m.%Y  ·  %H:%M МСК"),
        "count": len(stories),
        "tickers": tickers[:4],
    }


def render_cover(kind, now, analyses):
    from PIL import Image, ImageDraw, ImageFont
    from zoneinfo import ZoneInfo

    context = cover_context(kind, now.astimezone(ZoneInfo("Europe/Moscow"))
                            if now.utcoffset() is not None else now, analyses)
    image = Image.new("RGB", (1200, 675), "#08090B")
    draw = ImageDraw.Draw(image)

    def font(size, bold=False):
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)

    def fitted(text, xy, size, width, bold=False, fill="#F5F5F7"):
        while size > 16:
            f = font(size, bold)
            if draw.textlength(text, font=f) <= width:
                break
            size -= 2
        f = font(size, bold)
        while text and draw.textlength(text, font=f) > width:
            text = text[:-1]
        draw.text(xy, text, font=f, fill=fill)

    draw.rectangle((0, 0, 1200, 8), fill="#B5B8C0")
    draw.text((64, 49), "TRIADA INVESTING", font=font(27, True), fill="#E5E5EA")
    draw.text((64, 102), "РЕДАКЦИОННЫЙ ВЫПУСК", font=font(22), fill="#9B9CA3")
    draw.line((64, 153, 1136, 153), fill="#303238", width=2)
    fitted(context["title"], (64, 205), 74, 1072, True)
    fitted(context["date"], (64, 312), 31, 1072, fill="#AEB0B8")
    draw.line((64, 394, 1136, 394), fill="#303238", width=2)
    draw.text((64, 429), "МАТЕРИАЛЫ В ВЫПУСКЕ", font=font(22), fill="#9B9CA3")
    draw.text((64, 472), f"{context['count']:02d}", font=font(66, True), fill="#F5F5F7")
    if context["tickers"]:
        draw.text((345, 429), "ИНСТРУМЕНТЫ В ФОКУСЕ", font=font(22), fill="#9B9CA3")
        fitted("  ·  ".join(context["tickers"]), (345, 487), 35, 790, True)
    draw.text((64, 612), "Факты  /  Контекст  /  Рынки", font=font(23), fill="#9B9CA3")
    result = io.BytesIO()
    image.save(result, format="JPEG", quality=90, optimize=True)
    return result.getvalue()
