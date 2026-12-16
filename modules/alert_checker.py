"""Background alert checker - runs every 5 minutes to check price alerts."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from html import escape
from modules import storage, smart_alerts, miniapp_market

logger = logging.getLogger(__name__)


async def check_alerts(bot, admin_id: str = None):
    """Check all active alerts and notify users when triggered."""
    try:
        alerts = await storage.get_all_active_alerts()
        if not alerts:
            return

        # Separate price alerts and smart alerts
        price_alerts = [a for a in alerts if a.get('alert_type') == 'price']
        smart_alert_list = [a for a in alerts if a.get('alert_type') != 'price']

        # Check price alerts
        triggered_count = await _check_price_alerts(bot, price_alerts)

        # Check smart alerts
        triggered_count += await _check_smart_alerts(bot, smart_alert_list)

        if triggered_count > 0:
            logger.info(f"Processed {triggered_count} triggered alerts")

    except Exception as e:
        logger.error(f"Error checking alerts: {e}")
        from modules import ops_events
        if admin_id and not ops_events.job_failure():
            try:
                await bot.send_message(
                    chat_id=admin_id,
                    text=f"❌ Ошибка проверки алертов: {e}"
                )
            except Exception:
                pass


async def _check_price_alerts(bot, alerts: list) -> int:
    """Check price-based alerts."""
    if not alerts:
        return 0

    # Group alerts by ticker to minimize API calls
    ticker_alerts = {}
    for alert in alerts:
        ticker = alert['ticker']
        if ticker not in ticker_alerts:
            ticker_alerts[ticker] = []
        ticker_alerts[ticker].append(alert)

    # Fetch prices for all tickers
    tickers_list = list(ticker_alerts.keys())
    prices = await asyncio.to_thread(_fetch_prices, tickers_list)

    triggered_count = 0

    for ticker, quote in prices.items():
        if not quote:
            continue
        ticker_price = quote["price"]

        for alert in ticker_alerts[ticker]:
            target = alert['target_price']
            direction = alert['direction']

            triggered = False
            if direction == 'above' and ticker_price >= target:
                triggered = True
                emoji = "▲"
                text = f"пробила уровень вверх"
            elif direction == 'below' and ticker_price <= target:
                triggered = True
                emoji = "▼"
                text = f"пробила уровень вниз"

            if triggered:
                try:
                    message = (
                        f"🔔 <b>Алерт сработал!</b>\n\n"
                        f"{emoji} <b>{escape(ticker)}</b> {text}\n"
                        f"Целевая цена: <code>{target:.4f}</code>\n"
                        f"Цена наблюдения: <code>{ticker_price:.4f}</code>\n"
                        f"{escape(quote['source'])} · {escape(quote['observed_at'])}"
                    )
                    await bot.send_message(
                        chat_id=alert['user_id'],
                        text=message,
                        parse_mode="HTML"
                    )
                    await storage.mark_alert_triggered(alert["id"])
                    triggered_count += 1
                    _log_alert_delivery("price", ticker)
                except Exception as e:
                    logger.error("ALERT_DELIVERY_FAILED type=price symbol=%s error=%s", ticker, type(e).__name__)

    return triggered_count


async def _check_smart_alerts(bot, alerts: list) -> int:
    """Check smart alerts (breakout, RSI, volume, etc.)."""
    if not alerts:
        return 0

    triggered_count = 0

    for alert in alerts:
        try:
            ticker = alert['ticker']
            alert_type = alert['alert_type']
            params = alert.get('params', {})

            result = await smart_alerts.check_smart_alert(alert_type, ticker, params)

            if result and result.get('triggered'):
                try:
                    message = f"🔔 <b>Умный алерт сработал!</b>\n\n{result['message']}"
                    await bot.send_message(
                        chat_id=alert['user_id'],
                        text=message,
                        parse_mode="HTML"
                    )
                    await storage.mark_alert_triggered(alert["id"])
                    triggered_count += 1
                    _log_alert_delivery(alert_type, ticker)
                except Exception as e:
                    logger.error("ALERT_DELIVERY_FAILED type=%s symbol=%s error=%s", alert_type, ticker, type(e).__name__)

        except Exception as e:
            logger.error(f"Error checking smart alert {alert.get('id')}: {e}")
            continue

    return triggered_count


def _log_alert_delivery(alert_type, ticker):
    logger.info("ALERT_DELIVERED type=%s symbol=%s at=%s",
                alert_type, ticker, datetime.now(timezone.utc).isoformat())


def _fetch_prices(tickers: list) -> dict:
    """Fetch current prices through the shared Yahoo cooldown."""
    result = {}
    for ticker in tickers:
        try:
            quote = miniapp_market.quote(ticker, "1d")
            observed_at = (quote or {}).get("observed_at")
            result[ticker] = None
            if observed_at and len(observed_at) > 10:
                observed = datetime.fromisoformat(observed_at)
                age = datetime.now(timezone.utc) - observed
                if timedelta(0) <= age <= timedelta(minutes=45):
                    result[ticker] = quote
        except Exception as e:
            logger.error(f"Error fetching price for {ticker}: {e}")
            result[ticker] = None
    return result
