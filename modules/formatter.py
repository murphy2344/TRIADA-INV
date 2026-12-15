import html
from modules import editorial
from datetime import datetime, timedelta
import pytz
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

MSK = pytz.timezone("Europe/Moscow")

IMPACT_MAP = {
    "low":    "🟢 Низкое",
    "medium": "🟡 Среднее",
    "high":   "🔴 Высокое",
}

REC_MAP = {
    "long":    "Лонг",
    "short":   "Шорт",
    "neutral": "Нейтрально",
}


def _e(text) -> str:
    if isinstance(text, list):
        text = ", ".join(str(x) for x in text)
    return html.escape(str(text or ""))


def _impact(a: dict) -> str:
    lvl = IMPACT_MAP.get(a.get("impact_level", ""), a.get("impact_level", ""))
    detail = _e(a.get("impact_text", ""))
    return f"{lvl} — {detail}" if detail else lvl


def _rec(a: dict) -> str:
    r = REC_MAP.get(a.get("recommendation", ""), a.get("recommendation", ""))
    text = _e(a.get("recommendation_text", ""))
    base = f"{r} — {text}" if text else r

    critic_result = a.get("_critic")
    if not critic_result:
        return base

    if critic_result.get("agree"):
        return base

    critic_note = _e(critic_result.get("critic_note", ""))
    if not critic_note:
        return base
    return (
        f"{base}\n\n"
        f"<b>ОДНАКО</b> — {critic_note}"
    )


def _chip_line(chip_data: dict | None) -> str:
    """Строка-чип в стиле Apple Stocks: TICKER  цена  ±%."""
    if not chip_data:
        return ""
    ticker = _e(chip_data.get("ticker", ""))
    last = chip_data.get("last")
    pct = chip_data.get("change_pct")
    if last is None or pct is None:
        return ""
    sign = "+" if pct >= 0 else ""
    arrow = "▲" if pct >= 0 else "▼"
    return f"<b>{ticker}</b>  <code>{last:,.2f}</code>  {arrow} <code>{sign}{pct:.2f}%</code>\n\n"


def fmt_breaking(analysis: dict, source: str | None, url: str | None, chip_data: dict | None = None) -> str:
    # Preserve the signature for callers; the chart already carries its own
    # source and date. Untimestamped quote chips are deliberately not printed.
    return editorial.breaking(analysis, source, url)


def breaking_keyboard(analysis: dict, source_url: str | None, asset_url: str = "") -> InlineKeyboardMarkup | None:
    ticker = analysis.get("ticker")
    rows = []
    if asset_url:
        rows.append([InlineKeyboardButton(f"Открыть {ticker}", url=asset_url)])
    elif ticker:
        rows.append([InlineKeyboardButton("График", callback_data=f"chart_{ticker}")])
    if source_url and editorial.source_link("Источник", source_url).startswith("<a "):
        rows.append([InlineKeyboardButton("Источник", url=source_url)])
    rows.append([InlineKeyboardButton("Track Record", callback_data="status")])
    return InlineKeyboardMarkup(rows) if rows else None


def fmt_hourly_header(now: datetime = None) -> str:
    now = now or datetime.now(MSK)
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=1)
    return f"TRIADA / ОБЗОР\n\n<b>Рынки за час</b>\n{start:%H:%M}–{end:%H:%M} МСК"


def fmt_hourly_body(analyses: list) -> str:
    return editorial.digest(analyses)


def fmt_morning(analyses: list, date_str: str, fng: str = "") -> tuple[str, str]:
    header = f"TRIADA / ОБЗОР\n\n<b>Перед открытием рынков</b>\n{_e(date_str)} · МСК"
    return header + (f"\n\nКрипторынок · страх и жадность\n{_e(fng)}" if fng else ""), editorial.digest(analyses)


def fmt_evening(analyses: list, date_str: str, fng: str = "") -> tuple[str, str]:
    header = f"TRIADA / ОБЗОР\n\n<b>Итоги торгового дня</b>\n{_e(date_str)} · МСК"
    return header, editorial.digest(analyses)


def fmt_weekly(analyses: list, fng: str = "", accuracy: dict | None = None) -> tuple[str, str]:
    header = "TRIADA / ОБЗОР\n\n<b>Неделя на рынках</b>"
    if fng:
        header += f"\n\nКрипторынок · страх и жадность\n{_e(fng)}"
    body = editorial.digest(analyses, 5)
    if accuracy and accuracy.get("total"):
        body += (f"\n\n<b>Track Record · 7 дней</b>\nСовпадение направления: "
                 f"{_e(accuracy.get('correct'))}/{_e(accuracy.get('total'))}. "
                 "Не показатель доходности.")
    return header, body




PERIOD_LABELS = {"day": "За день", "week": "За неделю", "month": "За месяц", "year": "За год"}


def fmt_leaders(all_periods: dict) -> tuple[str, str]:
    header = "<b>ЛИДЕРЫ РОСТА И ПАДЕНИЯ | МИРОВОЙ РЫНОК</b>\n\n#МировойРынок #ЛидерыРынка #Инвестиции"
    body = "<blockquote expandable>"

    any_data = False
    for period in ("day", "week", "month", "year"):
        gainers, losers = all_periods.get(period, ([], []))
        if not gainers and not losers:
            continue
        any_data = True
        body += f"<b>{PERIOD_LABELS[period]}</b>\n"
        if gainers:
            body += "🟢 Рост:\n"
            for g in gainers:
                body += f"  {_e(g['ticker'])} ({_e(g['name'])}): +{g['change_pct']:.2f}%\n"
        if losers:
            body += "🔴 Падение:\n"
            for l in losers:
                body += f"  {_e(l['ticker'])} ({_e(l['name'])}): {l['change_pct']:.2f}%\n"
        body += "\n"

    if not any_data:
        body += "Нет данных за выбранные периоды (возможно, выходной день на бирже)."

    body += "</blockquote>\nИсточник: Yahoo Finance"
    return header, body


def fmt_monthly(analyses: list) -> tuple[str, str]:
    return "TRIADA / ОБЗОР\n\n<b>Месяц на рынках</b>", editorial.digest(analyses, 5)


def fmt_technical_alert(ticker: str, signals: list) -> str:
    lines = [f"• {_e(s['text'])}" for s in signals]
    return (
        f"<b>ТЕХНИЧЕСКИЙ СИГНАЛ — {_e(ticker)}</b>\n\n" + "\n".join(lines) +
        "\n\n<i>Не является торговой рекомендацией — технический индикатор к сведению.</i>\n\n"
        f"#ТехАлерт #{_e(ticker).replace('-', '')} #Инвестиции"
    )


def fmt_exchange_open(exchange: str, index: str, now: datetime = None) -> str:
    if not now:
        now = datetime.now(MSK)
    time_str = now.strftime("%H:%M МСК")
    return (
        f"Открылась торговая сессия: <b>{_e(exchange)}</b> ({_e(index)}) — {time_str}\n\n"
        f"#Биржа #Открытие #Рынок"
    )


def fmt_econ_calendar_weekly(releases: list) -> str:
    if not releases:
        return ""
    lines = [f"• {_e(r['name'])} — <code>{r['date'].strftime('%d.%m')}</code>" for r in releases]
    return (
        "<b>ГЛАВНЫЕ ЭКОНОМИЧЕСКИЕ СОБЫТИЯ НЕДЕЛИ</b>\n\n" + "\n".join(lines) +
        "\n\n#ЭкономКалендарь #Макро #Инвестиции"
    )


def fmt_earnings_upcoming(items: list) -> str:
    if not items:
        return ""
    lines = [f"• <b>{_e(i['ticker'])}</b> — <code>{i['date'].strftime('%d.%m')}</code>" for i in items]
    return "<b>СКОРО ОТЧЁТНОСТЬ</b>\n\n" + "\n".join(lines) + "\n\n#Отчетность #Акции #Инвестиции"


def fmt_earnings_today(items: list) -> str:
    """Format earnings happening today with timing (BMO/AMC)."""
    if not items:
        return ""

    bmo = [i for i in items if i.get('time') == 'BMO']
    amc = [i for i in items if i.get('time') == 'AMC']

    lines = ["📅 <b>EARNINGS TODAY</b>\n"]

    if bmo:
        lines.append("<b>До открытия (BMO):</b>")
        for i in bmo:
            est = i.get('estimate')
            est_str = f" (ожидание: ${est:.2f})" if est else ""
            lines.append(f"• <b>{_e(i['ticker'])}</b>{est_str}")
        lines.append("")

    if amc:
        lines.append("<b>После закрытия (AMC):</b>")
        for i in amc:
            est = i.get('estimate')
            est_str = f" (ожидание: ${est:.2f})" if est else ""
            lines.append(f"• <b>{_e(i['ticker'])}</b>{est_str}")

    return "\n".join(lines) + "\n\n#Отчетность #Акции"


def fmt_earnings_week(items: list) -> str:
    """Format earnings for the week ahead."""
    if not items:
        return ""

    from collections import defaultdict
    by_day = defaultdict(list)

    for i in items:
        day_name = i.get('day_name', 'Unknown')
        by_day[day_name].append(i)

    lines = ["📅 <b>EARNINGS THIS WEEK</b>\n"]

    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

    for day in days_order:
        if day in by_day:
            lines.append(f"<b>{day}:</b>")
            for i in by_day[day]:
                est = i.get('estimate')
                est_str = f" (${est:.2f})" if est else ""
                lines.append(f"• <b>{_e(i['ticker'])}</b>{est_str}")
            lines.append("")

    return "\n".join(lines) + "#Отчетность #Акции"


def fmt_earnings_recent(items: list) -> str:
    if not items:
        return ""
    lines = []
    for i in items:
        est = i.get("estimate")
        rep = i.get("reported")
        surprise = i.get("surprise_pct")
        beat = i.get("beat")

        est_str = f"{est:.2f}" if est is not None else "н/д"
        rep_str = f"{rep:.2f}" if rep is not None else "н/д"
        surprise_str = f" ({'+' if (surprise or 0) >= 0 else ''}{surprise:.1f}%)" if surprise is not None else ""

        # Add emoji based on beat/miss
        if beat == "beat":
            emoji = "✅"
        elif beat == "miss":
            emoji = "❌"
        else:
            emoji = "➖"

        lines.append(
            f"{emoji} <b>{_e(i['ticker'])}</b>: факт <code>{rep_str}</code> "
            f"vs прогноз <code>{est_str}</code>{surprise_str}"
        )
    return "<b>ОТЧЁТНОСТЬ: ФАКТ ПРОТИВ ПРОГНОЗА</b>\n\n" + "\n".join(lines) + "\n\n#Отчетность #Акции #Инвестиции"


def fmt_sector_heatmap(changes: dict, sectors_labels: dict) -> str:
    if not changes:
        return ""
    items = sorted(changes.items(), key=lambda kv: kv[1], reverse=True)
    lines = []
    for etf, pct in items:
        name = sectors_labels.get(etf, etf)
        sign = "+" if pct >= 0 else ""
        lines.append(f"• {_e(name)}: <code>{sign}{pct:.2f}%</code>")
    return "<b>ТЕПЛОВАЯ КАРТА СЕКТОРОВ</b>\n\n" + "\n".join(lines) + "\n\n#Секторы #США #Инвестиции"


def fmt_econ_calendar_today(releases: list) -> str:
    if not releases:
        return ""
    lines = [f"• {_e(r['name'])}" for r in releases]
    return (
        "<b>СЕГОДНЯ — ВАЖНЫЕ ЭКОНОМИЧЕСКИЕ ДАННЫЕ</b>\n\n" + "\n".join(lines) +
        "\n\nОжидается повышенная волатильность.\n\n"
        "#ЭкономКалендарь #Макро #Волатильность"
    )


def fmt_track_record_result(results: list) -> str:
    """Format checked signals with returns adjusted for long/short direction."""
    if not results:
        return ""

    lines = []
    for r in results:
        ticker = _e(r["ticker"])
        recommendation = str(r.get("recommendation") or "neutral").lower()
        rec = REC_MAP.get(recommendation, recommendation)
        price_at = r["price_at_post"]
        price_after = r["price_after"]
        raw_change_pct = (
            (price_after - price_at) / price_at * 100
            if price_at else 0.0
        )
        # PnL is a directional return: a falling asset is positive for short.
        change_pct = r.get("pnl_percent")
        if change_pct is None:
            change_pct = raw_change_pct if recommendation == "long" else (
                -raw_change_pct if recommendation == "short" else 0.0
            )
        sign = "+" if change_pct >= 0 else ""
        ok_icon = "✅" if r["correct"] else "❌"
        horizon = int(r.get("horizon_hours") or 24)
        lines.append(
            f"{ok_icon} <b>{ticker}</b> — {rec} · горизонт {horizon} ч\n"
            f"Цена входа: <code>{price_at:,.2f}</code> → итог: <code>{price_after:,.2f}</code> "
            f"(доходность по направлению: <code>{sign}{change_pct:.2f}%</code>)"
        )

    return (
        "<b>🎯 СВЕРКА РЕЗУЛЬТАТОВ СИГНАЛОВ</b>\n\n"
        + "\n\n".join(lines)
        + "\n\n#ТрекРекорд #Инвестиции"
    )


def fmt_cot_report(items: list) -> str:
    """COT (Commitments of Traders) — позиции крупных спекулянтов и хеджеров."""
    if not items:
        return ""

    lines = []
    for item in items:
        long_s = item.get("large_spec_long", 0)
        short_s = item.get("large_spec_short", 0)
        netto = long_s - short_s
        sentiment = "бычий настрой 🟢" if netto > 0 else "медвежий настрой 🔴"
        sign = "+" if netto >= 0 else ""

        # Берём короткое имя из названия контракта (до первой запятой/тире)
        contract_full = item.get("contract", item.get("ticker", ""))
        short_name = contract_full.split(" - ")[0].split(",")[0].strip()

        lines.append(
            f"<b>{_e(short_name)}</b>\n"
            f"Крупные спекулянты нетто: <code>{sign}{netto:,}</code> контрактов — {sentiment}\n"
            f"(лонг: <code>{long_s:,}</code> / шорт: <code>{short_s:,}</code>)"
        )

    date_str = items[0].get("date", "") if items else ""
    header = f"<b>ПОЗИЦИИ КРУПНЫХ ИГРОКОВ (COT)</b>"
    if date_str:
        header += f"\n<i>Отчёт CFTC за {date_str}</i>"

    return (
        header + "\n\n"
        + "\n\n".join(lines)
        + "\n\n<i>Источник: CFTC Commitments of Traders (Legacy Combined)</i>\n\n"
        "#COT #КрупныеИгроки #Фьючерсы #Инвестиции"
    )


def fmt_13f_digest(items: list) -> str:
    """13F Filings — что покупают крупные институциональные фонды."""
    if not items:
        return ""

    sections = []
    for item in items:
        fund_name = _e(item.get("fund_name", "Неизвестный фонд"))
        positions = item.get("positions", [])
        period = _e(item.get("report_period", ""))

        pos_lines = []
        for pos in positions[:5]:
            val = pos.get("value", 0)
            val_str = f"${val * 1000:,.0f}" if val else "н/д"
            pos_lines.append(f"• {_e(pos['name'])}: <code>{val_str}</code>")

        section = f"<b>{fund_name}</b>"
        if period:
            section += f" <i>({period})</i>"
        if pos_lines:
            section += "\nТоп-5 позиций:\n" + "\n".join(pos_lines)
        else:
            section += "\n<i>Позиции не удалось получить</i>"

        sections.append(section)

    return (
        "<b>ЧТО ПОКУПАЮТ КРУПНЫЕ ФОНДЫ (13F)</b>\n\n"
        + "\n\n".join(sections)
        + "\n\n<i>Данные за последний поданный квартал, публикуются с задержкой "
        "до 45 дней по требованию SEC.</i>\n\n"
        "#13F #КрупныеФонды #Институционалы #Инвестиции"
    )
