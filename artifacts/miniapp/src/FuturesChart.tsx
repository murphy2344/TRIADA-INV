const contracts: Record<string, { root: string; name: string; unit: string }> = {
  "HG=F": { root: "HG", name: "Фьючерс на медь", unit: "фунт" },
  "ALI=F": { root: "ALI", name: "Фьючерс на алюминий", unit: "метрическая тонна" },
};

export function futuresContract(ticker: string) {
  return Object.hasOwn(contracts, ticker) ? contracts[ticker] : undefined;
}

export default function FuturesChart({ ticker }: { ticker: string }) {
  const contract = futuresContract(ticker);
  if (!contract) return null;
  const symbol = `COMEX:${contract.root}1!`;
  const link = `https://www.tradingview.com/symbols/COMEX-${contract.root}1%21/`;
  const settings = JSON.stringify({
    symbol, autosize: true, interval: "D", timezone: "Etc/UTC", theme: "dark",
    locale: "ru", allow_symbol_change: false, hide_side_toolbar: true, withdateranges: true,
  });
  const html = `<!doctype html><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>html,body{height:100%;margin:0;background:#101114}</style>
    <div class="tradingview-widget-container" style="height:100%">
    <div class="tradingview-widget-container__widget" style="height:100%"></div>
    <script async src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js">${settings}</script></div>`;
  return <section className="futures-provider-chart" aria-label="Резервный график фьючерса">
    <iframe title={`График ${symbol} от TradingView`} srcDoc={html}
      sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" loading="lazy"/>
    <a className="text-action" href={link} target="_blank" rel="noopener noreferrer">Открыть на TradingView ↗</a>
    <small>{symbol} · непрерывный фьючерс · TradingView</small>
  </section>;
}
