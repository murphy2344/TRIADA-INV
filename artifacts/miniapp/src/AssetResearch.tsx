import { useEffect, useState } from "react";
import { getTerminalSection, type TerminalData, type TerminalSection } from "./api";

const labels: Record<string, string> = {
  rsi: "RSI (14)", sma_20: "SMA 20", sma_50: "SMA 50", sma_200: "SMA 200",
  volume_ratio: "Объём / средний за 20 сессий",
  distance_from_high: "От максимума закрытия за 52 недели",
  revenue: "Выручка", revenue_growth: "Рост выручки", profit_margin: "Чистая маржа",
  total_cash: "Денежные средства", total_debt: "Долг",
  operating_cash_flow: "Операционный денежный поток", free_cash_flow: "Свободный денежный поток",
  pe_ratio: "P/E", forward_pe: "Прогнозный P/E", target_mean: "Средняя цель",
  target_low: "Минимальная цель", target_high: "Максимальная цель", number_of_analysts: "Число аналитиков",
};
const indexNames: Record<string, string> = {
  "^GSPC": "S&P 500", "^IXIC": "Nasdaq Composite", "^NDX": "Nasdaq-100",
  "^VIX": "Индекс волатильности VIX", "^TNX": "Доходность 10-летних облигаций США",
};
const num = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("ru-RU", { notation: "compact", maximumFractionDigits: 2 });
const perc = new Intl.NumberFormat("ru-RU", { style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero" });
const dateLabel = (value: string) => new Date(value).toLocaleDateString("ru-RU", { timeZone: "UTC" });
export const assetTitle = (ticker: string) => indexNames[ticker] ?? ticker;

function metricValue(key: string, value: number) {
  if (key === "revenue_growth" || key === "profit_margin") return perc.format(value);
  if (key === "distance_from_high") return perc.format(value / 100);
  if (key === "volume_ratio") return `${num.format(value)}×`;
  if (["revenue", "total_cash", "total_debt", "operating_cash_flow", "free_cash_flow"].includes(key)) return compact.format(value);
  return num.format(value);
}

export function AssetResearch({ ticker, section, initData, preview, onSelect }: {
  ticker: string; section: TerminalSection; initData: string; preview: boolean; onSelect: (ticker: string) => void;
}) {
  const [data, setData] = useState<TerminalData | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (preview) return;
    const controller = new AbortController();
    getTerminalSection(initData, ticker, section, controller.signal).then(result => {
      if (!controller.signal.aborted) setData(result);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [initData, preview, retry, section, ticker]);

  if (failed) return <div className="empty-state" role="status">Данные временно недоступны. <button className="text-action"
    onClick={() => { setFailed(false); setRetry(value => value + 1); }}>Повторить</button></div>;
  if (!data) return preview ? null : <p className="directory-note" role="status">Загружаем данные…</p>;

  if (section === "context") {
    if (data.benchmark) return <button className="text-action" onClick={() => onSelect(data.benchmark!)}>Открыть индекс S&P 500</button>;
    if (!data.gauges?.length) return null;
    return <section className="panel thesis-card">
      <h3>Контекст рынка</h3>
      <div className="directory-results">{data.gauges.map(symbol => {
        const quote = data.quotes?.find(item => item.symbol === symbol);
        const change = quote?.day_change_pct ?? quote?.change_pct;
        const suffix = symbol === "^TNX" ? "%" : " п.";
        return <button className="terminal-row" key={symbol} onClick={() => onSelect(symbol)}>
          <span>{assetTitle(symbol)}</span><b>{quote ? `${num.format(quote.price)}${suffix}` : "—"}</b>
          <small>{change != null && symbol !== "^TNX" ? perc.format(change / 100) : "—"}</small>
        </button>;
      })}</div>
      {!!data.funds?.length && <><h3>Фонды на индекс</h3><div className="directory-filters">
        {data.funds.map(symbol => <button key={symbol} onClick={() => onSelect(symbol)}>{symbol}</button>)}
      </div></>}
    </section>;
  }
  if (section === "calendar") return <section className="panel thesis-card">
    <h3>Макрокалендарь · 14 дней</h3>
    {data.events?.length ? data.events.map(event => <div className="terminal-row" key={`${event.date}:${event.name}`}>
      <span>{event.name}</span><b>{dateLabel(event.date)}</b>
    </div>) : <p>Поставщик пока не вернул даты релизов.</p>}
    <p className="directory-note">Источник: FRED.</p>
  </section>;
  if (section === "peers") return <section className="panel thesis-card">
    <h3>Компании того же сектора</h3>
    {data.peers?.length ? data.peers.map(item => <button className="terminal-row" onClick={() => onSelect(item.symbol)} key={item.symbol}>
      <span>{item.symbol} · {item.name}</span><b>P/E {item.pe_ratio == null ? "—" : num.format(item.pe_ratio)}</b>
    </button>) : <p>Данные по компаниям сектора недоступны.</p>}
  </section>;

  const values = Object.entries(data.metrics ?? {}).filter((entry): entry is [string, number] => entry[1] != null);
  return <>
    {values.length > 0 && <div className="metric-grid">{values.map(([key, value]) => <div className="metric" key={key}>
      <small>{labels[key]}</small><strong>{metricValue(key, value)}</strong>
    </div>)}</div>}
    {section === "reports" && <section className="panel thesis-card">
      <h3>Квартальные отчёты · EPS</h3>
      {data.earnings?.length ? <div className="terminal-earnings">
        <div><b>Дата</b><b>Прогноз</b><b>Факт</b><b>Сюрприз</b></div>
        {data.earnings.map(item => <div key={item.date}>
          <span>{dateLabel(item.date)}</span><span>{item.estimate == null ? "—" : num.format(item.estimate)}</span>
          <span>{item.actual == null ? "—" : num.format(item.actual)}</span>
          <span>{item.surprise_pct == null ? "—" : perc.format(item.surprise_pct / 100)}</span>
        </div>)}
      </div> : <p>Календарь и результаты пока недоступны.</p>}
    </section>}
    {section === "reports" && <section className="panel thesis-card">
      <h3>Отчёты SEC EDGAR</h3>
      {data.filings?.length ? data.filings.map(item => <a className="terminal-row" key={item.url} href={item.url}
        target="_blank" rel="noopener noreferrer">
        <span>{item.form}{item.period ? ` · период до ${dateLabel(item.period)}` : ""}</span><b>{dateLabel(item.filed)}</b>
      </a>) : <p>Поставщик пока не вернул документы эмитента.</p>}
    </section>}
    {!values.length && section !== "reports" && <p className="empty-state">Поставщик пока не вернул показатели.</p>}
    <p className="directory-note">Рыночные показатели: Yahoo Finance.{section === "technical" ? " Расчёт по дневным закрытиям." : ""}</p>
  </>;
}
