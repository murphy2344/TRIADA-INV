import { Skeleton } from "./Motion";
import { useEffect, useState } from "react";
import { formatQuote } from "./marketFormat";
import { getTerminalSection, type Filing, type Statement, type TerminalData, type TerminalSection } from "./api";

const labels: Record<string, string> = {
  rsi: "RSI (14)", sma_20: "SMA 20", sma_50: "SMA 50", sma_200: "SMA 200",
  volume_ratio: "Объём / средний за 20 сессий",
  distance_from_high: "От максимума закрытия за 52 недели",
  revenue: "Выручка", revenue_growth: "Рост выручки", profit_margin: "Чистая маржа",
  total_cash: "Денежные средства", total_debt: "Долг",
  operating_cash_flow: "Операционный денежный поток", free_cash_flow: "Свободный денежный поток",
  pe_ratio: "P/E", forward_pe: "Прогнозный P/E", target_mean: "Средняя цель",
  strong_buy: "Активно покупать", buy: "Покупать", hold: "Держать", sell: "Продавать", strong_sell: "Активно продавать",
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

function FilingLink({ filing, children }: { filing: Filing; children: string }) {
  return <a className="report-source" href={filing.url} target="_blank" rel="noopener noreferrer">{children} ↗</a>;
}

function FinancialReports({ data }: { data: TerminalData }) {
  const [selected, setSelected] = useState(0);
  const statements = [...(data.statements ?? [])].sort((a, b) => Number(a.annual) - Number(b.annual) || b.period.localeCompare(a.period));
  const report: Statement | undefined = statements[selected];
  const previous = report && statements.find(item => {
    const days = (Date.parse(report.period) - Date.parse(item.period)) / 86_400_000;
    return item.annual === report.annual && item.currency === report.currency && days >= 350 && days <= 380;
  });
  const metrics = report ? [
    { label: "Выручка", value: report.revenue, previous: previous?.revenue, perShare: false },
    { label: "Валовая прибыль", value: report.gross_profit, previous: previous?.gross_profit, perShare: false },
    { label: "Операционная прибыль", value: report.operating_income, previous: previous?.operating_income, perShare: false },
    { label: "Чистая прибыль", value: report.net_income, previous: previous?.net_income, perShare: false },
    { label: "На акцию (EPS)", value: report.eps, previous: previous?.eps, perShare: true },
  ].filter(item => item.value != null) : [];
  const upcoming = (data.earnings ?? []).filter(item => new Date(item.date).getTime() > Date.now() && item.actual == null)
    .sort((a, b) => a.date.localeCompare(b.date))[0];
  const consensus = report && !report.annual ? (data.earnings ?? []).find(item =>
    item.date.startsWith(report.filed) && item.estimate != null && item.actual != null
    && report.eps != null && Math.abs(item.actual - report.eps) < .005) : undefined;
  const periodLabel = (item: Statement) => item.annual
    ? `Год · ${item.period.slice(0, 4)}`
    : new Date(item.period).toLocaleDateString("ru-RU", { day: "numeric", month: "short", year: "2-digit", timeZone: "UTC" });
  return <section className="panel report-panel screen-enter" aria-labelledby="report-title">
    <div className="report-heading"><h3 id="report-title">Финансовые результаты</h3>{report && <span>{report.currency}</span>}</div>
    {report ? <>
      <div className="report-periods" aria-label="Отчётный период">
        {statements.map((item, index) => <button key={`${item.period}:${item.annual}`} type="button"
          aria-pressed={selected === index} onClick={() => setSelected(index)}>{periodLabel(item)}</button>)}
      </div>
      <div key={`${report.period}:${report.annual}`} className="report-result screen-enter" aria-live="polite">
        <p>{report.annual ? "Финансовый год" : "Квартал"} до {dateLabel(report.period)}</p>
        <dl className="report-metrics">{metrics.map(({ label, value, previous, perShare }) => <div key={label}>
          <dt>{label}</dt>
          <dd>{new Intl.NumberFormat("ru-RU", {
            style: "currency", currency: report.currency,
            notation: perShare ? "standard" : "compact", maximumFractionDigits: 2,
          }).format(value!)}</dd>
          {value != null && previous != null && previous > 0 && <dd className="report-yoy">{perc.format(value / previous - 1)} г/г</dd>}
        </div>)}</dl>
        {consensus && <p className="report-consensus">Консенсус EPS {num.format(consensus.estimate!)} {report.currency}
          {consensus.surprise_pct != null && ` · сюрприз ${perc.format(consensus.surprise_pct / 100)}`} · Yahoo Finance</p>}
        <footer><span>Опубликовано {dateLabel(report.filed)}</span>{report.url && <FilingLink filing={report}>Оригинал SEC</FilingLink>}</footer>
      </div>
    </> : <p className="directory-note">Показатели по отчётным периодам пока недоступны.</p>}
    {upcoming && <div className="report-next"><span>Следующий отчёт · ожидается</span><strong>{dateLabel(upcoming.date)}</strong></div>}
    {!!data.filings?.length && <details className="report-documents">
      <summary>Архив документов SEC</summary>
      {data.filings.map(item => <div key={item.url} className="report-document">
        <span>{item.form} · {dateLabel(item.filed)}</span><FilingLink filing={item}>Оригинал</FilingLink>
      </div>)}
    </details>}
  </section>;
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
  if (preview && section === "reports") return <FinancialReports data={{ statements: [
    { annual: false, period: "2026-09-26", filed: "2026-10-29", currency: "USD", revenue: 91.2e9,
      net_income: 22.4e9, eps: 1.53, form: "10-Q", url: "" },
    { annual: false, period: "2026-06-27", filed: "2026-07-30", currency: "USD", revenue: 86.8e9,
      net_income: 20.1e9, eps: 1.38, form: "10-Q", url: "" },
  ] }} />;
  if (!data) return preview ? null : <Skeleton label="Загружаем данные"/>;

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
      <span>{event.name}{event.source && <small className="directory-note"> · {event.source}</small>}</span>
      <b>{dateLabel(event.date)}</b>
    </div>) : <p>Подтверждённых дат на ближайшие 14 дней пока нет.</p>}
  </section>;
  if (section === "peers") return <section className="panel thesis-card">
    <h3>Компании того же сектора</h3>
    {data.peers?.length ? data.peers.map(item => <button className="terminal-row" onClick={() => onSelect(item.symbol)} key={item.symbol}>
      <span>{item.symbol}{item.name !== item.symbol && ` · ${item.name}`}</span>
      {item.pe_ratio != null && <b>P/E {num.format(item.pe_ratio)}</b>}
    </button>) : <p>Данные по компаниям сектора недоступны.</p>}
    {data.source && <p className="directory-note">Источник · {data.source}</p>}
  </section>;

  if (section === "reports") return <FinancialReports data={data} />;

  const values = Object.entries(data.metrics ?? {}).filter((entry): entry is [string, number] => entry[1] != null);
  if (!values.length) return <div className="empty-state" role="status">
    {section === "technical" ? "Пока недостаточно дневных баров для расчёта." : "Цели и рейтинги аналитиков временно недоступны."}
    {" "}<button className="text-action" onClick={() => { setData(null); setRetry(value => value + 1); }}>Повторить</button>
  </div>;
  const source = [data.source, data.observed_at && dateLabel(data.observed_at),
    section === "technical" && "Дневные бары"].filter(Boolean).join(" · ");
  return <section className="panel thesis-card">
    <h3>{section === "technical" ? "Технические показатели" : data.ratings ? "Распределение рекомендаций" : "Целевые цены аналитиков"}</h3>
    <div className="metric-grid">{values.map(([key, value]) => <div className="metric" key={key}>
      <small>{labels[key]}</small><strong>{key.startsWith("target_") && data.currency
        ? formatQuote(value, ticker, data.currency) : metricValue(key, value)}</strong>
    </div>)}</div>
    {source && <p className="directory-note">{source}</p>}
  </section>;
}
