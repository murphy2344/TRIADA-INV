"""Descriptive cross-market comparisons from a single set of observed quotes."""
from datetime import date
from math import isfinite


def observations(rows):
    """Compare only instruments with matching start and end session dates."""
    quotes = {}
    for row in rows:
        try:
            period = (date.fromisoformat(row["previous_date"]), date.fromisoformat(row["observed_date"]))
            change = row["change_pct"]
            if period[0] >= period[1] or isinstance(change, bool) or not isfinite(change):
                continue
            quotes[row["ticker"]] = (period, change)
        except (KeyError, ValueError, TypeError):
            continue
    if "^GSPC" not in quotes:
        return ""
    period, sp = quotes["^GSPC"]
    peers = {ticker: delta for ticker, (dates, delta) in quotes.items() if dates == period}
    lines = []
    if "^IXIC" in peers:
        nasdaq = peers["^IXIC"]
        spread = nasdaq - sp
        if abs(spread) >= 0.01:
            verb = "опередил S&amp;P 500" if spread > 0 else "отстал от S&amp;P 500"
            lines.append(f"Nasdaq Composite {verb} на {abs(spread):.2f} п.п.")
        else:
            lines.append("Разница в динамике Nasdaq Composite и S&amp;P 500 меньше 0,01 п.п.")
    if "^VIX" in peers and abs(sp) >= 0.01 and abs(peers["^VIX"]) >= 0.01:
        action = "вырос" if sp > 0 else "снизился"
        volatility = "повысилась" if peers["^VIX"] > 0 else "снизилась"
        lines.append(f"S&amp;P 500 {action} на {abs(sp):.2f}%. Ожидаемая волатильность по VIX {volatility}.")
    if not lines:
        return ""
    return (f"<b>США · {period[0]:%d.%m}–{period[1]:%d.%m.%Y}</b>\n" + " ".join(lines))
