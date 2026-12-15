"""Conservative publication checks. Use publisher text for exposure, not generated claims."""
import html
import re

_CHANNEL = re.compile(
    r"\b(?:sanctions?|tariffs?|embargo|exports?|imports?|oil|gas|crude|lng|opec|pipeline|"
    r"shipping|blockade|strait|trade deal|trade agreement|supply chain|ceasefire|"
    r"debt|default|bond yields?|stock market|equities|currency|futures|banking|"
    r"санкци\w*|пошлин\w*|эмбарго|экспорт\w*|импорт\w*|нефт\w*|газ\w*|опек|"
    r"постав\w*|пролив\w*|блокад\w*|торгов\w*|перемири\w*|дефолт\w*|валют\w*)\b", re.I)
_RISK_ON = re.compile(r"(?:рост|повыша\w*|усилива\w*|увеличива\w*)\s+(?:риск[- ]аппетит\w*|аппетит\w* к риску)", re.I)
_FLIGHT = re.compile(r"отток\w* (?:капитала |средств )?из акций|бегств\w* (?:от риска|в защитные)|уход\w* из рискованных", re.I)
_INSTRUMENTS = {
    "CL=F": r"\b(?:wti|west texas intermediate)\b",
    "BZ=F": r"\bbrent\b", "GC=F": r"\b(?:gold|золот\w*)\b",
    "^GSPC": r"\bs&p\s*500\b", "^VIX": r"\bvix\b",
    "BTC-USD": r"\b(?:bitcoin|btc|биткоин\w*)\b",
}


def screen(analysis, title, summary):
    impact = str(analysis.get("impact_text") or "").replace("‑", "-").replace("–", "-")
    for sentence in re.split(r"[.!?;]\s+", impact):
        if _RISK_ON.search(sentence) and _FLIGHT.search(sentence):
            return False
    if analysis.get("ai_category") != "geopolitics":
        return True

    raw = html.unescape(re.sub(r"<[^>]*>", " ", f"{title} {summary or ''}"))
    if not _CHANNEL.search(raw):
        return False

    def supported(symbol):
        if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9.^=-]{2,20}", symbol):
            return False
        return bool(re.search(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)", raw)
                    or (symbol in _INSTRUMENTS and re.search(_INSTRUMENTS[symbol], raw, re.I)))

    assets = analysis.get("affected_assets")
    analysis["affected_assets"] = [s for s in assets if supported(s)] if isinstance(assets, list) else []
    if not supported(analysis.get("ticker")):
        analysis.update(ticker=None, needs_chart=False, recommendation="neutral", asset_class="macro")
    return True
