"""Data-driven editorial covers, rendered locally without market/API calls."""
import io
import html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from modules.group_editions import EDITIONS
from modules import editorial

LIMITS = {"BREAKING": 1, "EXCHANGE_OPEN": 1, "HOURLY": 4, "MORNING": 4, "EVENING": 4, "WEEKLY": 5, "MONTHLY": 5}
_TICKER = re.compile(r"[A-Za-z0-9^][A-Za-z0-9^.=/_-]{0,23}\Z")


def cover_context(kind, now, analyses):
    """Describe only the stories actually included in the edition body."""
    if kind not in LIMITS or not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Invalid edition or timezone")
    now = now.astimezone(ZoneInfo("Europe/Moscow"))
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

    context = cover_context(kind, now, analyses)
    image = Image.new("RGB", (1200, 675), "#08090B")
    draw = ImageDraw.Draw(image)

    def font(size, bold=False):
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)

    def line(text, x, y, size, width, bold=False, color="#F1F4F8", anchor="lt"):
        face = font(size, bold)
        if draw.textlength(text, font=face) > width:
            while text and draw.textlength(text + "…", font=face) > width:
                text = text[:-1]
            text = text.rstrip() + "…"
        draw.text((x, y), text, font=face, fill=color, anchor=anchor)

    muted = "#B3BDCA"
    accent = "#9FC7FF"
    lead = analyses[0] if analyses else {}
    section = editorial.section_name(lead) if kind == "BREAKING" else context["title"].upper()
    if kind == "EXCHANGE_OPEN":
        section = "ОТКРЫТИЕ ТОРГОВ"
    if kind == "HOURLY":
        section = "РЫНКИ ЗА ЧАС"
    watch = editorial._watch(lead) if len(analyses) == 1 and kind in ("BREAKING", "HOURLY") else ""
    if watch and lead.get("source_reliability") == "confirmed" and not watch.endswith("…"):
        section = "ЗА ЧЕМ СЛЕДИТЬ"
    else:
        watch = ""
    line(section, 60, 53, 29, 620, True, accent)
    line(context["date"], 1140, 54, 27, 445, False, muted, "rt")
    draw.line((60, 123, 1140, 123), fill="#323840", width=2)
    titles = [editorial._text(a.get("headline_ru") or a.get("title"), 180)
              for a in analyses[:LIMITS[kind]]]
    titles = [title for title in titles if title]
    if watch:
        titles = [html.unescape(watch)]
    if len(titles) >= 2:
        titles_to_show = titles[:3]
    else:
        titles_to_show = titles or [context["title"]]
    multiple = len(titles_to_show) > 1
    height = 404 // len(titles_to_show)
    for index, title in enumerate(titles_to_show):
        width = 997 if multiple else 1078
        for size in range(40 if multiple else 64, 29, -2):
            rows = [""]
            face = font(size, True)
            for word in title.split():
                candidate = (rows[-1] + " " + word).strip()
                if rows[-1] and draw.textlength(candidate, font=face) > width:
                    rows.append(word)
                else:
                    rows[-1] = candidate
            if len(rows) <= (2 if multiple else 4) and len(rows) * (size + 10) <= height - 14:
                break
        if multiple and len(rows) > 2:
            rows = [rows[0], rows[1].rsplit(" ", 1)[0] + "…"]
        top = 143 + index * height + (height - len(rows) * (size + 10)) // 2
        if multiple:
            line(f"{index+1:02}", 60, top + 3, 29, 65, True, accent)
        for n, row in enumerate(rows):
            line(row, 138 if multiple else 60, top + n * (size + 10), size, width, True)
    draw.line((60, 548, 1140, 548), fill="#323840", width=2)
    assets = list(dict.fromkeys(editorial.asset_label(t) for t in context["tickers"]))
    warning = {"rumor": "Не подтверждено", "partial": "Частично подтверждено"}.get(lead.get("source_reliability"))
    if multiple and any(a.get("source_reliability") == "partial" for a in analyses[:3]):
        warning = "Есть неполные данные"
    source = editorial._text(lead.get("_source"), 70) if len(titles) == 1 else ""
    left = "  ·  ".join(assets[:2] if multiple else assets) or source
    right = warning or (source if assets else "") or (f"Материалов в обзоре · {len(titles)}" if len(titles) > 1 else "")
    split = 285 if kind == "EXCHANGE_OPEN" else 600
    line(left, 60, 594, 31, split if right else 1078, True)
    line(right, 1140, 596, 27, 1053 - split, False, muted, "rt")
    result = io.BytesIO()
    image.save(result, format="JPEG", quality=90, optimize=True)
    return result.getvalue()
