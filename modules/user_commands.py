"""User commands for personal trading assistant features."""
import asyncio
import logging
import math
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from modules import storage, charting, miniapp_menu

logger = logging.getLogger(__name__)


async def cmd_portfolio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show user's portfolio with current P&L."""
    user_id = update.effective_user.id
    portfolio = await storage.get_portfolio(user_id)

    if not portfolio:
        keyboard = [
            [InlineKeyboardButton("➕ Добавить позицию", callback_data="portfolio_add")],
            [InlineKeyboardButton("📚 Инструкция", callback_data="portfolio_help")]
        ]
        await update.message.reply_text(
            "📊 <b>Ваш портфель пуст</b>\n\n"
            "Добавьте позицию командой:\n"
            "<code>/add TICKER количество цена</code>\n\n"
            "Пример: <code>/add AAPL 10 170.5</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # Fetch current prices
    tickers = [p["ticker"] for p in portfolio]
    prices = await asyncio.to_thread(_fetch_prices, tickers)

    total_value = 0
    total_cost = 0
    lines = []

    for pos in portfolio:
        ticker = pos["ticker"]
        qty = pos["quantity"]
        avg_price = pos["avg_price"]
        current_price = prices.get(ticker, avg_price)

        position_value = qty * current_price
        position_cost = qty * avg_price
        pnl = position_value - position_cost
        pnl_pct = (pnl / position_cost * 100) if position_cost > 0 else 0

        total_value += position_value
        total_cost += position_cost

        emoji = "🟢" if pnl >= 0 else "🔴"
        lines.append(
            f"{emoji} <b>{ticker}</b> × {qty}\n"
            f"   Средняя: ${avg_price:.2f} → Текущая: ${current_price:.2f}\n"
            f"   P&L: <code>{pnl:+.2f}$</code> ({pnl_pct:+.1f}%)"
        )

    total_pnl = total_value - total_cost
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0

    text = (
        f"📊 <b>Ваш портфель</b>\n\n"
        f"{''.join(lines)}\n\n"
        f"<b>Итого:</b>\n"
        f"Стоимость: <code>${total_value:,.2f}</code>\n"
        f"Вложено: <code>${total_cost:,.2f}</code>\n"
        f"P&L: <code>{total_pnl:+,.2f}$</code> ({total_pnl_pct:+.1f}%)"
    )

    keyboard = [
        [InlineKeyboardButton("➕ Добавить", callback_data="portfolio_add"),
         InlineKeyboardButton("➖ Удалить", callback_data="portfolio_remove")],
        [InlineKeyboardButton("🔄 Обновить", callback_data="portfolio_refresh")]
    ]

    await update.message.reply_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(keyboard))


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Add position to portfolio: /add TICKER quantity price"""
    user_id = update.effective_user.id

    if len(context.args) < 3:
        await update.message.reply_text(
            "Использование: <code>/add TICKER количество цена</code>\n\n"
            "Пример: <code>/add AAPL 10 170.5</code>",
            parse_mode="HTML"
        )
        return

    try:
        ticker = context.args[0].upper()
        quantity = float(context.args[1])
        price = float(context.args[2])

        if quantity <= 0 or price <= 0:
            await update.message.reply_text("❌ Количество и цена должны быть положительными")
            return

        await storage.add_to_portfolio(user_id, ticker, quantity, price, operation_id=f"{user_id}:{update.update_id}")
        await update.message.reply_text(
            f"✅ Добавлено в портфель:\n"
            f"<b>{ticker}</b> × {quantity} по ${price:.2f}",
            parse_mode="HTML"
        )
    except ValueError:
        await update.message.reply_text("❌ Неверный формат. Используйте числа для количества и цены.")
    except Exception as e:
        logger.error(f"Error adding to portfolio: {e}")
        await update.message.reply_text("❌ Ошибка при добавлении позиции")


async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove position from portfolio: /remove TICKER [quantity]"""
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text(
            "Использование: <code>/remove TICKER [количество]</code>\n\n"
            "Без количества — удалит всю позицию",
            parse_mode="HTML"
        )
        return

    try:
        ticker = context.args[0].upper()
        quantity = float(context.args[1]) if len(context.args) > 1 else None

        await storage.remove_from_portfolio(user_id, ticker, quantity, operation_id=f"{user_id}:{update.update_id}")

        if quantity:
            await update.message.reply_text(f"✅ Удалено: <b>{ticker}</b> × {quantity}", parse_mode="HTML")
        else:
            await update.message.reply_text(f"✅ Позиция <b>{ticker}</b> полностью удалена", parse_mode="HTML")
    except Exception as e:
        logger.error(f"Error removing from portfolio: {e}")
        await update.message.reply_text("❌ Ошибка при удалении позиции")


def _favorite_buttons(tickers):
    buttons = []
    for value in tickers:
        ticker = miniapp_menu.valid_symbol(value)
        if ticker:
            button = miniapp_menu.launch_button(ticker, f"alert_{ticker}")
            if button:
                buttons.append(button)
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


async def show_alerts(update):
    user_id = update.effective_user.id
    watched, alerts = await asyncio.gather(storage.get_watchlist(user_id), storage.get_user_alerts(user_id))
    rows = _favorite_buttons(watched[:12])
    lines = ["<b>Оповещения по избранному</b>"]
    if rows:
        lines.append("Выберите актив и задайте цену в терминале. Оповещение придёт в личный чат.")
    elif not watched:
        lines.append("Добавьте актив в избранное, например <code>/watch NVDA</code>.")
    if not rows or len(watched) > 12:
        lines.append("Задать цену вручную · <code>/alert NVDA 150</code>")
    if alerts:
        lines.append("\n<b>Активные оповещения</b>")
        for alert in alerts:
            target = alert.get("target_price")
            condition = ("выше" if alert.get("direction") == "above" else "ниже")
            label = f"{condition} {target:g}" if target is not None else "техническое"
            lines.append(f"{escape(alert['ticker'])} · {label} · №{alert['id']}")
        lines.append("Удалить · <code>/delalert ID</code>")
    rows.append([InlineKeyboardButton("Избранное", callback_data="user_watchlist"),
                 InlineKeyboardButton("Мои новости", callback_data="user_news")])
    chunks = [lines[:60]]
    chunks.extend(lines[i:i+60] for i in range(60, len(lines), 60))
    for index, chunk in enumerate(chunks):
        await update.effective_message.reply_text("\n".join(chunk), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows) if index == 0 else None)


async def show_watchlist(update):
    watched = await storage.get_watchlist(update.effective_user.id)
    text = " · ".join(escape(t) for t in watched[:100]) or "Пока нет активов."
    if len(watched) > 100:
        text += f" и ещё {len(watched) - 100}"
    await update.effective_message.reply_text(
        f"<b>Избранное</b>\n{text}\n\nДобавить · <code>/watch NVDA</code>\n"
        "Убрать · <code>/unwatch NVDA</code>",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("Оповещения", callback_data="user_alerts"),
            InlineKeyboardButton("Мои новости", callback_data="user_news"),
        ]]))


async def cmd_alert(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set price alert: /alert TICKER price"""
    user_id = update.effective_user.id

    if len(context.args) < 2:
        return await show_alerts(update)

    try:
        ticker = miniapp_menu.valid_symbol(context.args[0])
        target_price = float(context.args[1].replace(",", "."))
        if not ticker or not math.isfinite(target_price) or target_price <= 0:
            await update.message.reply_text("Укажите тикер и положительную цену. Пример /alert NVDA 150")
            return

        # Fetch current price to determine direction
        current_price = await asyncio.to_thread(_fetch_price, ticker)
        if current_price is None:
            await update.message.reply_text(f"❌ Не удалось получить цену для {ticker}")
            return

        direction = "above" if target_price > current_price else "below"

        await storage.add_alert(user_id, ticker, target_price, direction, operation_id=f"{user_id}:{update.update_id}")

        await update.message.reply_text(
            f"<b>{ticker}</b> · Оповещение установлено\nЦель {target_price:g} · Сейчас {current_price:g}",
            parse_mode="HTML"
        )
    except ValueError:
        await update.message.reply_text("❌ Неверный формат цены")
    except Exception as e:
        logger.error(f"Error setting alert: {e}")
        await update.message.reply_text("❌ Ошибка при установке алерта")


async def cmd_delalert(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Delete alert: /delalert ID"""
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text("Использование: <code>/delalert ID</code>", parse_mode="HTML")
        return

    try:
        alert_id = int(context.args[0])
        await storage.delete_alert(user_id, alert_id, operation_id=f"{user_id}:{update.update_id}")
        await update.message.reply_text("Оповещение удалено")
    except ValueError:
        await update.message.reply_text("❌ ID должен быть числом")
    except Exception as e:
        logger.error(f"Error deleting alert: {e}")
        await update.message.reply_text("❌ Ошибка при удалении алерта")


async def cmd_watch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show watchlist or add tickers: /watch [TICKER1 TICKER2 ...]"""
    user_id = update.effective_user.id

    if not context.args:
        return await show_watchlist(update)

    if not all(miniapp_menu.valid_symbol(t) for t in context.args):
        await update.message.reply_text("Укажите тикеры через пробел. Пример /watch AAPL NVDA")
        return
    added = []
    for ticker in context.args:
        ticker = ticker.upper()
        await storage.add_to_watchlist(user_id, ticker, operation_id=f"{user_id}:{update.update_id}:{ticker}")
        added.append(ticker)

    await update.message.reply_text(
        f"В избранном · {', '.join(added)}",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Настроить оповещения", callback_data="user_alerts")]]),
        parse_mode="HTML"
    )


async def cmd_unwatch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove ticker from watchlist: /unwatch TICKER"""
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text("Использование: <code>/unwatch TICKER</code>", parse_mode="HTML")
        return

    ticker = context.args[0].upper()
    await storage.remove_from_watchlist(user_id, ticker, operation_id=f"{user_id}:{update.update_id}")
    await update.message.reply_text(f"<b>{escape(ticker)}</b> удалён из избранного", parse_mode="HTML")


async def cmd_chart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Get chart for ticker: /chart TICKER"""
    if not context.args:
        await update.message.reply_text("Использование: <code>/chart TICKER</code>", parse_mode="HTML")
        return

    ticker = context.args[0].upper()

    try:
        image = await asyncio.to_thread(charting.build_chart, ticker)
        if image:
            await update.message.reply_photo(
                photo=image,
                caption=f"<b>{ticker}</b> · график TRIADA INVESTING",
                parse_mode="HTML"
            )
        else:
            await update.message.reply_text("❌ Не удалось построить график")
    except Exception as e:
        logger.error(f"Error building chart: {e}")
        await update.message.reply_text("❌ Ошибка при построении графика")


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Get quick stats for ticker: /stats TICKER"""
    if not context.args:
        await update.message.reply_text("Использование: <code>/stats TICKER</code>", parse_mode="HTML")
        return

    ticker = context.args[0].upper()

    try:
        data = await asyncio.to_thread(_fetch_ticker_info, ticker)
        if not data:
            await update.message.reply_text(f"❌ Не удалось получить данные для {ticker}")
            return

        text = (
            f"📊 <b>{data['name']}</b> ({ticker})\n\n"
            f"Цена: <code>${data['price']:.2f}</code>\n"
            f"Изменение: <code>{data['change']:+.2f}%</code>\n\n"
            f"Market Cap: <code>${data['market_cap']}</code>\n"
            f"P/E: <code>{data['pe']}</code>\n"
            f"Volume: <code>{data['volume']}</code>\n"
            f"52W Range: <code>${data['low_52w']:.2f} — ${data['high_52w']:.2f}</code>"
        )

        keyboard = [[InlineKeyboardButton("📈 График", callback_data=f"chart_{ticker}")]]

        await update.message.reply_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception as e:
        logger.error(f"Error fetching stats: {e}")
        await update.message.reply_text("❌ Ошибка при получении данных")


# ─── Helper Functions ─────────────────────────────────────────────────────────

def _fetch_price(ticker: str) -> float | None:
    try:
        hist = charting._fetch_yfinance_history(ticker, "1d")
        if hist is None or hist.empty:
            return None
        return float(hist['Close'].iloc[-1])
    except Exception:
        return None


def _fetch_prices(tickers: list) -> dict:
    result = {}
    for ticker in tickers:
        price = _fetch_price(ticker)
        if price:
            result[ticker] = price
    return result


def _fetch_ticker_info(ticker: str) -> dict | None:
    try:
        info = charting._fetch_yfinance_info(ticker) or {}
        hist = charting._fetch_yfinance_history(ticker, "1d")

        if hist is None or hist.empty:
            return None

        current_price = float(hist['Close'].iloc[-1])
        prev_close = info.get('previousClose', current_price)
        change = ((current_price - prev_close) / prev_close * 100) if prev_close else 0

        market_cap = info.get('marketCap', 0)
        if market_cap >= 1e12:
            mc_str = f"{market_cap/1e12:.2f}T"
        elif market_cap >= 1e9:
            mc_str = f"{market_cap/1e9:.2f}B"
        elif market_cap >= 1e6:
            mc_str = f"{market_cap/1e6:.2f}M"
        else:
            mc_str = "н/д"

        volume = info.get('volume', 0)
        if volume >= 1e9:
            vol_str = f"{volume/1e9:.2f}B"
        elif volume >= 1e6:
            vol_str = f"{volume/1e6:.2f}M"
        else:
            vol_str = f"{volume:,}"

        return {
            'name': info.get('shortName', ticker),
            'price': current_price,
            'change': change,
            'market_cap': mc_str,
            'pe': info.get('trailingPE', 'н/д'),
            'volume': vol_str,
            'low_52w': info.get('fiftyTwoWeekLow', 0),
            'high_52w': info.get('fiftyTwoWeekHigh', 0),
        }
    except Exception as e:
        logger.error(f"Error fetching ticker info: {e}")
        return None


async def cmd_smartalert(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set smart alert: /smartalert TICKER type [params]

    Types:
    - breakout LEVEL - пробой вверх
    - breakdown LEVEL - пробой вниз
    - rsi_oversold - RSI < 30
    - rsi_overbought - RSI > 70
    - volume_spike - объем > 2x средний
    - golden_cross - 50 SMA > 200 SMA
    - death_cross - 50 SMA < 200 SMA
    """
    user_id = update.effective_user.id

    if len(context.args) < 2:
        await update.message.reply_text(
            "🔔 <b>Умные алерты</b>\n\n"
            "Использование: <code>/smartalert TICKER тип [параметры]</code>\n\n"
            "<b>Доступные типы:</b>\n"
            "• <code>breakout LEVEL</code> — пробой вверх\n"
            "• <code>breakdown LEVEL</code> — пробой вниз\n"
            "• <code>rsi_oversold</code> — RSI < 30\n"
            "• <code>rsi_overbought</code> — RSI > 70\n"
            "• <code>volume_spike</code> — объем > 2x средний\n"
            "• <code>golden_cross</code> — 50 SMA > 200 SMA\n"
            "• <code>death_cross</code> — 50 SMA < 200 SMA\n\n"
            "<b>Примеры:</b>\n"
            "<code>/smartalert AAPL breakout 180</code>\n"
            "<code>/smartalert TSLA rsi_oversold</code>\n"
            "<code>/smartalert SPY golden_cross</code>",
            parse_mode="HTML"
        )
        return

    try:
        ticker = context.args[0].upper()
        alert_type = context.args[1].lower()

        params = {}

        # Parse parameters based on alert type
        if alert_type in ["breakout", "breakdown"]:
            if len(context.args) < 3:
                await update.message.reply_text(f"❌ Укажите уровень для {alert_type}")
                return
            params["level"] = float(context.args[2])

        # Validate alert type
        valid_types = ["breakout", "breakdown", "rsi_oversold", "rsi_overbought",
                      "volume_spike", "golden_cross", "death_cross"]
        if alert_type not in valid_types:
            await update.message.reply_text(f"❌ Неизвестный тип алерта: {alert_type}")
            return

        await storage.add_smart_alert(user_id, ticker, alert_type, params, operation_id=f"{user_id}:{update.update_id}")

        # Format message
        type_names = {
            "breakout": f"🚀 Пробой ${params.get('level', 0):.2f}",
            "breakdown": f"📉 Пробой вниз ${params.get('level', 0):.2f}",
            "rsi_oversold": "📊 RSI перепродан (<30)",
            "rsi_overbought": "📊 RSI перекуплен (>70)",
            "volume_spike": "💥 Всплеск объема (>2x)",
            "golden_cross": "✨ Golden Cross (50>200 SMA)",
            "death_cross": "💀 Death Cross (50<200 SMA)",
        }

        await update.message.reply_text(
            f"✅ <b>Умный алерт установлен:</b>\n\n"
            f"<b>{ticker}</b>\n"
            f"{type_names.get(alert_type, alert_type)}\n\n"
            f"Проверяется каждые 5 минут",
            parse_mode="HTML"
        )
    except ValueError:
        await update.message.reply_text("❌ Неверный формат параметров")
    except Exception as e:
        logger.error(f"Error setting smart alert: {e}")
        await update.message.reply_text("❌ Ошибка при установке алерта")


async def cmd_analyze(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Analyze portfolio: /analyze"""
    user_id = update.effective_user.id

    await update.message.reply_text("📊 Анализирую ваш портфель...")

    try:
        from modules import portfolio_analyzer

        # Get user's portfolio
        portfolio = await storage.get_portfolio(user_id)

        if not portfolio:
            await update.message.reply_text(
                "❌ Ваш портфель пуст.\n\n"
                "Добавьте позиции командой:\n"
                "<code>/add TICKER количество цена</code>",
                parse_mode="HTML"
            )
            return

        # Perform analysis
        analysis = await portfolio_analyzer.analyze_portfolio(portfolio)
        result_text = portfolio_analyzer.format_portfolio_analysis(analysis)

        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error analyzing portfolio: {e}")
        await update.message.reply_text("❌ Ошибка при анализе портфеля")


async def cmd_compare(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Compare multiple tickers: /compare AAPL MSFT GOOGL"""
    if not context.args or len(context.args) < 2:
        await update.message.reply_text(
            "📊 <b>Сравнение тикеров</b>\n\n"
            "Использование: <code>/compare TICKER1 TICKER2 [TICKER3 ...]</code>\n\n"
            "<b>Примеры:</b>\n"
            "<code>/compare AAPL MSFT</code>\n"
            "<code>/compare AAPL MSFT GOOGL</code>\n"
            "<code>/compare TSLA NIO RIVN</code>\n\n"
            "Сравнивает:\n"
            "• Цену и капитализацию\n"
            "• Оценку (P/E, P/S, P/B)\n"
            "• Рост (выручка, прибыль)\n"
            "• Доходность (1М, 3М, 6М, 1Y)\n"
            "• Корреляцию цен",
            parse_mode="HTML"
        )
        return

    tickers = [arg.upper() for arg in context.args]

    if len(tickers) > 5:
        await update.message.reply_text("❌ Максимум 5 тикеров для сравнения")
        return

    await update.message.reply_text(f"📊 Сравниваю {', '.join(tickers)}...")

    try:
        from modules import ticker_compare

        comparison = await ticker_compare.compare_tickers(tickers)
        result_text = ticker_compare.format_comparison(comparison)

        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error comparing tickers: {e}")
        await update.message.reply_text("❌ Ошибка при сравнении тикеров")


async def cmd_backtest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Backtest a trade: /backtest buy AAPL 2020-01-01 10000"""
    if not context.args or len(context.args) < 4:
        await update.message.reply_text(
            "📈 <b>Бэктестинг сделок</b>\n\n"
            "Использование: <code>/backtest действие TICKER дата сумма</code>\n\n"
            "<b>Примеры:</b>\n"
            "<code>/backtest buy AAPL 2020-01-01 10000</code>\n"
            "<code>/backtest sell TSLA 2021-11-01 5000</code>\n\n"
            "<b>Действия:</b>\n"
            "• <code>buy</code> — длинная позиция\n"
            "• <code>sell</code> — короткая позиция (шорт)\n\n"
            "Покажет:\n"
            "• Сколько бы вы заработали/потеряли\n"
            "• Годовую доходность\n"
            "• Сравнение с S&P 500",
            parse_mode="HTML"
        )
        return

    try:
        action = context.args[0].lower()
        ticker = context.args[1].upper()
        date = context.args[2]
        amount = float(context.args[3])

        if action not in ["buy", "sell"]:
            await update.message.reply_text("❌ Действие должно быть 'buy' или 'sell'")
            return

        await update.message.reply_text(f"📊 Тестирую сделку {action.upper()} {ticker}...")

        from modules import backtester

        result = await backtester.backtest_trade(action, ticker, date, amount)
        result_text = backtester.format_backtest(result)

        await update.message.reply_text(result_text, parse_mode="HTML")

    except ValueError:
        await update.message.reply_text("❌ Неверный формат суммы. Используйте число.")
    except Exception as e:
        logger.error(f"Error running backtest: {e}")
        await update.message.reply_text("❌ Ошибка при выполнении бэктеста")


async def cmd_news(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Match the published archive to the user's private positions and watchlist."""
    from html import escape

    if update.effective_chat.type != "private":
        await update.effective_message.reply_text("Откройте /news в личном чате с ботом.")
        return
    user_id = update.effective_user.id
    try:
        portfolio, watchlist, stories = await asyncio.gather(
            storage.get_portfolio(user_id), storage.get_watchlist(user_id), storage.get_recent_news(limit=100),
        )
        owned = {miniapp_menu.news_key(item["ticker"]) for item in portfolio}
        watched = {miniapp_menu.news_key(ticker) for ticker in watchlist}
        rows = []
        for story in stories:
            analysis = story.get("analysis") or {}
            related = analysis.get("affected_assets")
            assets = {miniapp_menu.news_key(asset) for asset in
                      [analysis.get("ticker"), *(related if isinstance(related, list) else [])]} - {""}
            holdings = sorted(assets & owned)
            saved = sorted(assets & watched)
            if holdings or saved:
                relevance = " · ".join(filter(None, (
                    f"В портфеле: {', '.join(holdings)}" if holdings else "",
                    f"В избранном: {', '.join(saved)}" if saved else "",
                )))
                reason = str(analysis.get("impact_text") or "")[:160]
                rows.append(f"<b>{escape(story['title'][:140])}</b>\n{escape(relevance)}"
                            + (f"\n{escape(reason)}" if reason else ""))
            if len(rows) == 5:
                break
        await update.effective_message.reply_text("\n\n".join(rows) if rows else "В последних публикациях нет совпадений с вашими активами.",
                                        parse_mode="HTML", disable_web_page_preview=True)
    except Exception as exc:
        logger.warning("Personal news unavailable: %s", type(exc).__name__)
        await update.effective_message.reply_text("Новости временно недоступны.")


async def cmd_ideas(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generate AI trade ideas: /ideas"""
    user_id = update.effective_user.id

    # Get user's portfolio and watchlist
    portfolio = await storage.get_portfolio(user_id)
    watchlist = await storage.get_watchlist(user_id)

    portfolio_tickers = [p["ticker"] for p in portfolio] if portfolio else []

    await update.message.reply_text("💡 Анализирую рынок и генерирую торговые идеи...")

    try:
        from modules import trade_ideas

        data = await trade_ideas.generate_trade_ideas(
            portfolio_tickers=portfolio_tickers,
            watchlist_tickers=watchlist,
        )
        result_text = trade_ideas.format_trade_ideas(data)

        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error generating trade ideas: {e}")
        await update.message.reply_text("❌ Ошибка при генерации идей")


async def cmd_fundamentals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show fundamental analysis for a ticker."""
    if not context.args:
        await update.message.reply_text(
            "📊 <b>Фундаментальный анализ</b>\n\n"
            "Использование: <code>/fundamentals TICKER</code>\n\n"
            "Пример: <code>/fundamentals AAPL</code>\n\n"
            "Показывает финансовые отчёты, оценку (P/E, P/S, P/B), "
            "рентабельность, рост, дивиденды и денежные потоки.",
            parse_mode="HTML"
        )
        return

    ticker = context.args[0].upper()
    await update.message.reply_text(f"⏳ Загружаю фундаментальные данные для {ticker}...")

    try:
        from modules import fundamentals

        data = await fundamentals.fetch_fundamentals(ticker)
        if not data:
            await update.message.reply_text(
                f"❌ Не удалось получить данные для {ticker}\n"
                "Проверьте правильность тикера."
            )
            return

        result_text = fundamentals.format_fundamentals(data)
        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error fetching fundamentals for {ticker}: {e}")
        await update.message.reply_text("❌ Ошибка при загрузке данных")


async def cmd_peers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Compare ticker with industry peers."""
    if not context.args:
        await update.message.reply_text(
            "🔍 <b>Сравнение с конкурентами</b>\n\n"
            "Использование: <code>/peers TICKER</code>\n\n"
            "Пример: <code>/peers TSLA</code>\n\n"
            "Сравнивает компанию с основными конкурентами "
            "по ключевым метрикам: P/E, рентабельность, рост, ROE.",
            parse_mode="HTML"
        )
        return

    ticker = context.args[0].upper()
    await update.message.reply_text(f"⏳ Сравниваю {ticker} с конкурентами...")

    try:
        from modules import fundamentals

        data = await fundamentals.fetch_peers(ticker)
        if not data:
            await update.message.reply_text(
                f"❌ Не удалось получить данные для {ticker}\n"
                "Проверьте правильность тикера."
            )
            return

        result_text = fundamentals.format_peers(data)
        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error fetching peers for {ticker}: {e}")
        await update.message.reply_text("❌ Ошибка при загрузке данных")


async def cmd_analysts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show analyst ratings and price targets."""
    if not context.args:
        await update.message.reply_text(
            "🎯 <b>Мнение аналитиков</b>\n\n"
            "Использование: <code>/analysts TICKER</code>\n\n"
            "Пример: <code>/analysts NVDA</code>\n\n"
            "Показывает консенсус-рейтинг аналитиков Уолл-стрит, "
            "целевые цены и недавние изменения рекомендаций.",
            parse_mode="HTML"
        )
        return

    ticker = context.args[0].upper()
    await update.message.reply_text(f"⏳ Загружаю мнения аналитиков для {ticker}...")

    try:
        from modules import fundamentals

        data = await fundamentals.fetch_analysts(ticker)
        if not data:
            await update.message.reply_text(
                f"❌ Не удалось получить данные для {ticker}\n"
                "Проверьте правильность тикера."
            )
            return

        result_text = fundamentals.format_analysts(data)
        await update.message.reply_text(result_text, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Error fetching analyst data for {ticker}: {e}")
        await update.message.reply_text("❌ Ошибка при загрузке данных")


