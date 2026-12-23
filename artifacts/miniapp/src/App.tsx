import { Price, Skeleton } from "./Motion";
import { ChevronLeft as ReturnArrow, Maximize2 } from "lucide-react";
import { follow, latest, useTicks, type Ticks } from "./live";
import { InstrumentLogo } from "./InstrumentLogo";
import { EdgeBack, capturePage } from "./EdgeBack";
import FuturesChart, { futuresContract } from "./FuturesChart";
import { PilotPanel, usePilot } from "./Pilot";
import { SectorHeatmap } from "./SectorHeatmap";
import { lazy, Suspense, useEffect, useLayoutEffect, type CSSProperties, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  BrainCircuit,
  BriefcaseBusiness,
  ChevronRight,
  Clock3,
  Globe2,
  Home,
  LineChart,
  Newspaper,
  ShieldCheck,
  Target,
  TrendingDown,
  TrendingUp,
  UserRound,
  Zap,
} from "lucide-react";
import { initialiseTelegram, readLaunchTarget } from "./telegram";
import triadaLogo from "./triada-logo.jpeg";
import { MarketTicker, tickerExtraSymbols, tickerOrder } from "./MarketTicker";
import { Sparkline } from "./Sparkline";
import { EditionReport, sectorLabel } from "./EditionReport";
import { GroupEditionsScreen, GroupOverview } from "./GroupEditions";
import { MarketDirectory, findInstrument, type DirectoryState } from "./MarketDirectory";
import { SessionSplash } from "./SessionSplash";
import { MarketSessions, useExchangeWindows } from "./MarketSessions";
import { useNews } from "./useNews";
import { AssetResearch, assetTitle } from "./AssetResearch";
import { PriceChart, SessionDetails } from "./PriceChart";
import { formatQuote, quoteCurrency } from "./marketFormat";
import { affectedSymbols, filterStories, launchAsset, personalNewsMatches, type NewsFilter } from "./marketJourney";
import {
  createSession,
  createAlert,
  deleteAlert,
  getAnalytics,
  getAsset,
  getMarket,
  getMarketMood,
  getPortfolioValuation,
  getTerminalSection,
  getPersonalOverview,
  getTrackRecord,
  runResearch,
  updateWatchlist,
  type AssetDetail,
  type LiveQuote,
  type ExchangeWindows,
  type MarketMoodData,
  type ValuedPosition,
  type NewsStory,
  type PersonalOverview,
  type SectorPerformance,
  type SessionUser,
  type TrackRecordData,
  type TerminalSection,
} from "./api";

type PrimaryScreen = "home" | "markets" | "news" | "portfolio" | "ai";
type Screen = PrimaryScreen | "analytics" | "alerts" | "history" | "group";
type Tone = "positive" | "negative" | "neutral";

interface MarketQuote {
  symbol: string;
  name: string;
  price: string;
  change: string;
  tone: Tone;
}

const quotes: MarketQuote[] = [
  { symbol: "SPX", name: "S&P 500", price: "6 842.17", change: "+0.64%", tone: "positive" },
  { symbol: "NDX", name: "Nasdaq 100", price: "25 104.32", change: "+0.91%", tone: "positive" },
  { symbol: "BTC", name: "Bitcoin", price: "$92 418", change: "−1.26%", tone: "negative" },
];

const previewTickerQuotes: LiveQuote[] = [
  { symbol: "SPY", price: 724.36, change_pct: .45, history: [718, 717, 721, 720, 722, 724.36], currency: "USD" },
  { symbol: "AAPL", price: 284.31, change_pct: 1.18, history: [279, 277.8, 278.5, 281, 282.3, 284.31], currency: "USD" },
  { symbol: "QQQ", price: 640.57, change_pct: 1.26, history: [632, 634, 637, 635, 638, 640.57], currency: "USD" },
  { symbol: "MSFT", price: 403.42, change_pct: -0.62, history: [406, 408, 407, 404, 405, 403.42], currency: "USD" },
  { symbol: "NVDA", price: 129.86, change_pct: -0.77, history: [131, 132, 130, 132, 130, 129.86], currency: "USD" },
  { symbol: "BTC-USD", price: 48593.71, change_pct: -1.26, history: [49214, 49100, 49255, 48920, 48560, 48593.71], currency: "USD" },
  { symbol: "ETH-USD", price: 1465.96, change_pct: 1.20, history: [1449, 1452, 1450, 1459, 1462, 1465.96], currency: "USD" },
  { symbol: "GLD", price: 355.80, change_pct: -0.75, history: [358, 356, 357, 355, 356, 355.80], currency: "USD" },
  { symbol: "TLT", price: 89.44, change_pct: .32, history: [89.15, 89.29, 89.21, 89.35, 89.44], currency: "USD" },
  { symbol: "^N225", price: 57564.61, change_pct: -3.76, history: [59815, 59603, 58501, 58994, 57564.61] },
  { symbol: "EURUSD=X", price: 1.1577, change_pct: .19, history: [1.1555, 1.154, 1.1561, 1.1577], currency: "USD" },
  { symbol: "AMZN", price: 226.04, change_pct: .17, history: [225.66, 225.74, 226.31, 226.04], currency: "USD" },
  { symbol: "SOL-USD", price: 73.11, change_pct: -1.40, history: [74.15, 74.38, 73.76, 73.11], currency: "USD" },
];

// Touch WebViews can defer :active until release. Keep scrolling native.
function usePressFeedback() {
  useEffect(() => {
    let pressed: HTMLElement | null = null;
    const release = () => {
      pressed?.removeAttribute("data-pressed");
      pressed = null;
    };
    let originX = 0, originY = 0;
    const move = (event: PointerEvent) => {
      if (pressed && Math.hypot(event.clientX - originX, event.clientY - originY) > 9) release();
    };
    const press = (event: PointerEvent) => {
      release();
      if (!event.isPrimary || event.pointerType === "mouse" || !(event.target instanceof Element)) return;
      originX = event.clientX;
      originY = event.clientY;
      pressed = event.target.closest<HTMLElement>(".app-shell button:enabled, .app-shell summary");
      pressed?.setAttribute("data-pressed", "");
    };
    window.addEventListener("pointerdown", press, true);
    window.addEventListener("pointermove", move, { capture: true, passive: true });
    const stops = ["pointerup", "pointercancel", "blur", "contextmenu"];
    stops.forEach(type => window.addEventListener(type, release, true));
    return () => {
      release();
      window.removeEventListener("pointerdown", press, true);
      window.removeEventListener("pointermove", move, true);
      stops.forEach(type => window.removeEventListener(type, release, true));
    };
  }, []);
}

const nav: Array<{ id: PrimaryScreen; label: string; icon: typeof Home }> = [
  { id: "home", label: "Обзор", icon: Home },
  { id: "markets", label: "Рынки", icon: LineChart },
  { id: "news", label: "Новости", icon: Newspaper },
  { id: "portfolio", label: "Портфель", icon: BriefcaseBusiness },
  { id: "ai", label: "AI Lab", icon: BrainCircuit },
];

const screenTitles: Record<Screen, string> = {
  home: "Обзор",
  markets: "Рынки",
  news: "Новости",
  group: "TRIADA · Группа",
  portfolio: "Портфель",
  ai: "AI Lab",
  analytics: "Аналитика",
  alerts: "Алерты",
  history: "Track Record",
};

function parseLaunchTarget(target: string | null): Screen {
  if (!target) return "home";
  if (launchAsset(target)) return target.startsWith("alert_") ? "alerts" : "markets";
  if (target.startsWith("news_")) return "news";
  if (target.startsWith("track_")) return "history";
  return "home";
}

function TriangleLogo({ markOnly = false }: { markOnly?: boolean }) {
  return <span className={markOnly ? "triangle-logo triangle-logo--mark" : "triangle-logo"}>
    <img src={triadaLogo} alt={markOnly ? "" : "TRIADA INVESTING"} />
  </span>;
}

function Change({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`change change--${tone}`}>{children}</span>;
}

function SectionHeader({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="section-header">
      <h2>{title}</h2>
      {action}
    </div>
  );
}


function MarketChart({ values, loading }: { values?: number[]; loading: boolean }) {
  const clean = (values ?? []).filter(Number.isFinite);
  const min = clean.length ? Math.min(...clean) : 0;
  const max = clean.length ? Math.max(...clean) : 1;
  const rising = clean.length < 2 || clean[clean.length - 1] >= clean[0];
  const points = clean.map((value, index) => {
    const x = clean.length === 1 ? 180 : index / (clean.length - 1) * 360;
    const y = 138 - ((value - min) / Math.max(max - min, 0.000001)) * 124;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  if (clean.length < 2 && loading) return <Skeleton chart label="Загружаем график"/>;
  if (clean.length < 2) return <div className="overview-chart-status" role="status">
    История котировки временно недоступна
  </div>;
  return (
    <div className="market-chart chart-reveal" role="img" aria-label="График рынка">
      <div className="chart-grid" />
      <svg aria-hidden="true" viewBox="0 0 360 150" preserveAspectRatio="none">
        <defs>
          <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={rising ? "var(--green)" : "var(--red)"} stopOpacity="0.24" />
            <stop offset="100%" stopColor={rising ? "var(--green)" : "var(--red)"} stopOpacity="0" />
          </linearGradient>
        </defs>
        <polygon className="area" points={`0,150 ${points} 360,150`} />
        <polyline className={rising ? "main-line" : "main-line line-red"} points={points} fill="none" />
      </svg>
      {clean.length > 1 && <><span className="chart-label chart-label--high">{max.toLocaleString("ru-RU", { maximumFractionDigits: 2 })}</span><span className="chart-label chart-label--low">{min.toLocaleString("ru-RU", { maximumFractionDigits: 2 })}</span></>}
    </div>
  );
}

const fmtPrice = (value: number | null | undefined, currency = "USD") => value == null ? "—" : new Intl.NumberFormat("ru-RU", { ...(/^[A-Z]{3}$/.test(currency) ? { style: "currency", currency } : {}), maximumFractionDigits: value < 10 ? 4 : 2 }).format(value);
const fmtChange = (value: number | null | undefined) => value == null ? "—" : `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
const toneFor = (value: number | null | undefined): Tone => value == null ? "neutral" : value >= 0 ? "positive" : "negative";

function OverviewMood({ initData, preview }: { initData: string; preview: boolean }) {
  const [mood, setMood] = useState<MarketMoodData | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (preview) return;
    return follow(300_000, async signal => {
      try {
        const result = await getMarketMood(initData, signal);
        if (!signal.aborted) { setMood(result); setError(false); }
      } catch { if (!signal.aborted) setError(true); }
    });
  }, [initData, preview]);

  return <details className="market-mood">
    <summary><small>Настроение рынка США</small><strong>{mood?.label ?? (preview ? "Пример" : error ? "Недоступно" : "Загрузка…")}</strong></summary>
    <div className="mood-details">
      {mood && <>
        <span>SPY <b>{fmtChange(mood.spy?.change_pct)}</b></span>
        <span>VIX <b>{fmtChange(mood.vix?.change_pct)}</b></span>
        <span>Секторы в плюсе <b>{mood.sectors.total ? `${mood.sectors.rising} из ${mood.sectors.total}` : "—"}</b></span>
        <small>{mood.date ? `Бар за ${new Date(mood.date).toLocaleDateString("ru-RU", { timeZone: "UTC" })} · Yahoo Finance` : "Дата данных неизвестна"}</small>
      </>}
      {!mood && <small>{preview ? "SPY, VIX и динамика отраслевых ETF" : error ? "Показатели временно недоступны" : "Загружаем данные…"}</small>}
    </div>
  </details>;
}

function UpcomingEvent({ initData }: { initData: string }) {
  const [event, setEvent] = useState<{ name: string; date: string }>();
  useEffect(() => {
    if (!initData) return;
    const controller = new AbortController();
    getTerminalSection(initData, "MARKET", "calendar", controller.signal).then(data => {
      if (!controller.signal.aborted) setEvent(data.events?.[0]);
    }).catch(() => {});
    return () => controller.abort();
  }, [initData]);
  return event ? <div className="overview-event"><Clock3 size={15}/><span><b>Ближайшее событие</b> {event.name}</span>
    <time dateTime={event.date}>{new Date(event.date).toLocaleDateString("ru-RU", { timeZone: "UTC", day: "numeric", month: "short" })}</time></div> : null;
}

function HomeScreen({ open, openEdition, overview, liveQuotes, benchmark, chartLoading, stories, preview, initData, exchanges, selectAsset }: {
  open: (screen: Screen) => void; openEdition: (edition: string) => void; overview: PersonalOverview | null; liveQuotes: LiveQuote[];
  benchmark: AssetDetail | null; chartLoading: boolean; stories: NewsStory[];
  preview: boolean; initData: string; exchanges: ExchangeWindows[] | null; selectAsset: (ticker: string) => void;
}) {
  const liveWatchlist = overview?.watchlist ?? [];
  const visibleQuotes: LiveQuote[] = liveQuotes.length ? liveQuotes.slice(0, 5) : preview ? quotes.map(q => ({ symbol: q.symbol, price: Number(q.price.replace(/[^0-9.]/g, "")), change_pct: Number(q.change.replace("−", "-").replace("%", "")), history: q.tone === "negative"
    ? [100, 99.3, 99.5, 98.9, 99.1, 98.74] : [100, 100.15, 100.1, 100.4, 100.35, 100.64] })) : [];
  const benchmarkReady = (benchmark?.history.length ?? 0) > 1;
  const spyHistory = visibleQuotes.find(quote => quote.symbol === "SPY" && quote.history.length > 1);
  const lead = benchmarkReady && benchmark?.symbol === "SPY" ? benchmark
    : spyHistory ?? (benchmarkReady ? benchmark : visibleQuotes.find(quote => quote.history.length > 1))
      ?? benchmark ?? visibleQuotes[0];
  const chartChange = (lead?.history.length ?? 0) > 1 ? lead?.change_pct : lead?.day_change_pct ?? lead?.change_pct;
  const observed = lead?.observed_at && new Date(lead.observed_at).toLocaleDateString("ru-RU", { timeZone: "UTC", day: "numeric", month: "short" });
  const leadStory = stories.find(story => story.analysis?.impact_level === "high") ?? stories[0];
  return (
    <>
      <header className="hero">
        <h1>Рынок сегодня</h1>
        <OverviewMood initData={initData} preview={preview} />
      </header>

      <div className="market-dashboard">
        <section className="panel chart-panel overview-chart">
          <h2>Динамика рынка</h2>
          <div className="chart-heading">
            {lead ? <button className="overview-chart-link" onClick={() => selectAsset(lead.symbol)}>
              {lead.symbol}<ChevronRight size={17} />
            </button> : <strong>SPY</strong>}
            <div className="market-chart-quote">
              {lead && <strong><Price>{formatQuote(lead.price, lead.symbol, lead.currency)}</Price></strong>}
              {chartChange != null && <Change tone={toneFor(chartChange)}>{fmtChange(chartChange)}</Change>}
            </div>
          </div>
          <MarketChart key={lead?.symbol} values={lead?.history} loading={chartLoading} />
          {lead && <div className="data-footnote"><Clock3 size={12} />
            {[preview ? "Демонстрационные данные" : lead.source, observed,
              lead.symbol !== "SPY" ? "Показан другой инструмент: нет графика SPY" : "",
              benchmarkReady && lead === benchmark ? benchmark?.interval === "1d" ? "Дневные бары" : "Торговая сессия" :
                lead.history.length > 1 ? "5 дней" : "Последняя котировка"].filter(Boolean).join(" · ")}
          </div>}
        </section>
        <div className="market-notes">
          <GroupOverview initData={initData} preview={preview} onOpen={openEdition}/>
          {leadStory && <button className="overview-catalyst" onClick={() => open("news")}>
            <span><small>{leadStory.analysis?.impact_level === "high" ? "Важное событие" : "Последняя новость"}</small><b>{leadStory.title}</b></span>
            <ChevronRight size={17} />
          </button>}
          <UpcomingEvent initData={initData} />
        </div>
      </div>

      <section className="market-watch">
        <SectionHeader title="Рыночные ориентиры" />
        <div className="quote-strip" aria-label="Рыночные ориентиры">
          {visibleQuotes.map((quote) => (
            <button className="quote-card" key={quote.symbol} onClick={() => selectAsset(quote.symbol)}>
              <div className="quote-top"><span className="symbol"><InstrumentLogo symbol={quote.symbol} size={20}/>{quote.symbol}</span><Change tone={toneFor(quote.change_pct ?? quote.day_change_pct)}>{fmtChange(quote.change_pct ?? quote.day_change_pct)}</Change></div>
              <strong><Price>{formatQuote(quote.price, quote.symbol, quote.currency)}</Price></strong>
              <small>{quote.symbol === "SPY" ? "ETF на S&P 500" : quote.symbol === "QQQ" ? "ETF на Nasdaq-100" : "Последняя котировка"}{quote.change_pct == null && quote.day_change_pct != null ? " · за день" : ""}</small>
              <Sparkline values={quote.history}/>
            </button>
          ))}
          {!visibleQuotes.length && <div className="empty-state">Котировки временно недоступны.</div>}
        </div>
      </section>

      <MarketSessions exchanges={exchanges} onSelect={selectAsset}/>

      <div className="shortcut-grid">
        <button className="shortcut" onClick={() => open("analytics")}><span className="shortcut-icon"><BarChart3 size={20} /></span><span><b>Аналитика</b><small>Динамика секторов</small></span><ChevronRight size={17} /></button>
        <button className="shortcut" onClick={() => open("alerts")}><span className="shortcut-icon"><Bell size={20} /></span><span><b>Алерты</b><small>{overview?.alerts.length ?? 0} активных правил</small></span><ChevronRight size={17} /></button>
      </div>

      <section>
        <SectionHeader title="Избранное" action={<button className="text-action" onClick={() => open("markets")}>Все активы</button>} />
        <div className="list-panel">
          {liveWatchlist.length > 0 ? liveWatchlist.slice(0, 5).map((ticker) => (
            <button className="asset-row" key={ticker} onClick={() => selectAsset(ticker)}>
              <InstrumentLogo symbol={ticker}/>
              <span className="asset-name"><b>{ticker}</b><small>В избранном</small></span>
              {(() => { const q = liveQuotes.find(item => item.symbol === ticker); return <span className="asset-price"><b><Price>{formatQuote(q?.price, ticker, q?.currency)}</Price></b><Change tone={toneFor(q?.change_pct)}>{fmtChange(q?.change_pct)}</Change></span>; })()}
            </button>
          )) : <div className="empty-state">Добавьте тикеры через команду /watch в боте.</div>}
        </div>
      </section>

    </>
  );
}

const ChartTerminal = lazy(() => import("./ChartTerminal"));

function MarketsScreen({ asset, ticker, period, loading, onBack, onPeriod, openAlerts, initData, preview, onSelect, stories, onHome }: {
  asset: AssetDetail | null; ticker: string; period: string; loading: boolean;
  onBack: () => void; onPeriod: (period: string) => void; openAlerts: () => void;
  initData: string; preview: boolean; onSelect: (ticker: string) => void;
  stories: NewsStory[]; onHome: () => void;
}) {
  const [tab, setTab] = useState<TerminalSection>("context");
  const [terminal, setTerminal] = useState(false);
  const isIndex = ticker.startsWith("^");
  const isCompany = !isIndex && !ticker.endsWith("=F") && !ticker.endsWith("=X") && !ticker.endsWith("-USD")
    && (!asset?.instrument_type || asset.instrument_type === "EQUITY")
    && !["SPY", "IVV", "VOO", "QQQ", "GLD"].includes(ticker);
  const tabs: [TerminalSection, string][] = [["context", "Обзор"], ["technical", "Теханализ"]];
  if (isCompany) tabs.push(["reports", "Отчётность"], ["analysts", "Аналитики"], ["peers", "Сектор"]);
  if (isIndex || ticker === "SPY") tabs.push(["calendar", "Макрокалендарь"]);
  const newsAliases = ticker === "^GSPC" || ticker === "SPY" ? ["^GSPC", "SPX", "SPY"] : [ticker];
  const relatedNews = stories.filter(story =>
    affectedSymbols(story).some(symbol => newsAliases.includes(symbol))).slice(0, 4);
  const instrument = findInstrument(ticker);
  const contract = futuresContract(ticker);
  const currency = quoteCurrency(ticker, asset?.currency || (contract ? "USD" : undefined));
  const displayPrice = formatQuote(asset?.price, ticker, currency);
  const lastBar = asset?.observed_at;
  const chartDate = lastBar && (lastBar.length === 10
    ? new Date(lastBar).toLocaleDateString("ru-RU", { timeZone: "UTC" })
    : `${new Date(lastBar).toLocaleString("ru-RU", { timeZone: "UTC", dateStyle: "short", timeStyle: "short" })} UTC`);
  const observedAge = lastBar && lastBar.length > 10 ? Date.now() - Date.parse(lastBar) : null;
  const quoteTiming = chartDate ? [
    lastBar?.length === 10 ? "дневной бар" : "время наблюдения",
    chartDate,
    observedAge != null && observedAge > 45 * 60_000 ? "более 45 мин назад" : "",
  ].filter(Boolean).join(" · ") : "время котировки неизвестно";
  const dayChange = asset?.day_change_pct;
  const priorClose = asset?.session?.previous_close;
  const dayDelta = asset && priorClose != null ? asset.price - priorClose : null;
  return (
    <>
      <button className="text-action directory-back" onClick={onBack}><ReturnArrow size={16}/>К списку активов</button>
      <section className="asset-hero">
        <div className="asset-title"><InstrumentLogo symbol={ticker} size={46}/><div><h1>{assetTitle(ticker) !== ticker ? assetTitle(ticker) : (asset?.name && asset.name !== ticker ? asset.name : instrument?.name ?? contract?.name ?? ticker)}</h1><p>{ticker} · {isIndex ? "Индекс / индикатор" : [asset?.exchange || instrument?.exchange || (contract ? "COMEX" : ""), contract ? `USD / ${contract.unit}` : currency].filter(Boolean).join(" · ") || "Рынок"}</p></div></div>
        <button className="round-action" onClick={openAlerts} aria-label="Создать алерт"><Bell size={19} /></button>
        <div className="asset-quote"><strong><Price>{loading && !asset ? "…" : displayPrice}</Price></strong>
          {dayChange != null && !isIndex && <Change tone={toneFor(dayChange)}>{dayDelta != null ? `${dayDelta > 0 ? "+" : ""}${formatQuote(dayDelta, ticker, currency)} · ` : ""}{fmtChange(dayChange)} за сессию</Change>}
          {ticker !== "^TNX" && isIndex && dayChange != null && <Change tone={toneFor(dayChange)}>{dayDelta != null
            ? `${dayDelta > 0 ? "+" : ""}${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(dayDelta)} п. · ` : ""}{fmtChange(dayChange)} за сессию</Change>}
        </div>
        <p className="freshness"><Clock3 size={13} /> {asset ? asset.source || (preview ? "Демонстрационные данные" : "Источник котировки не указан") : loading ? "Загружаем котировку…" : "Котировка временно недоступна"}
          {asset && ` · ${quoteTiming}`}
        </p>
      </section>
      <div className="chart-terminal-entry">
        <button className="text-action" type="button" onClick={() => setTerminal(true)}>Развернуть график <Maximize2 size={15}/></button>
      </div>
      {!preview && contract && !loading && (asset?.bars?.length ?? 0) < 2
        ? <FuturesChart ticker={ticker}/>
        : <PriceChart key={period} asset={asset} period={period} loading={loading} onPeriod={onPeriod}/>}
      {terminal && <Suspense fallback={<p role="status">Открываем график…</p>}>
        <ChartTerminal ticker={ticker} asset={asset} initData={initData} preview={preview}
          onHome={onHome} onClose={() => setTerminal(false)}/>
      </Suspense>}
      {!loading && ticker === "^GSPC" && (asset?.bars?.length ?? 0) < 2 &&
        <button className="text-action" onClick={() => onSelect("SPY")}>Открыть график фонда SPY</button>}
      {asset && <SessionDetails asset={asset} isIndex={isIndex}/>}
      <div className="directory-filters" aria-label="Аналитика по активу">{tabs.map(([id, label]) =>
        <button key={id} onClick={() => setTab(id)} aria-pressed={tab === id}>{label}</button>)}</div>
      {tab === "context" && ticker === "^GSPC" && <p className="directory-note">Индекс крупных компаний США. Уровень индекса отображается в пунктах.</p>}
      {(tab !== "context" || isIndex || ticker === "SPY") &&
        <AssetResearch key={tab} ticker={ticker} section={tab} initData={initData} preview={preview} onSelect={onSelect}/>}
      {tab === "context" && relatedNews.length > 0 && <section className="panel thesis-card">
        <h3>Новости по инструменту</h3>
        {relatedNews.map(story => {
          const edition = typeof story.analysis?.edition === "string" ? story.analysis.edition
            : story.id.startsWith("digest:TRACK_RECORD:") ? "TRACK_RECORD" : "";
          return <article key={story.id} className="terminal-news">
            <strong>{story.title}</strong>
            {story.published_at && <time className="source" dateTime={story.published_at}>
              {new Date(story.published_at).toLocaleDateString("ru-RU")}
            </time>}
            {edition ? <EditionReport body={story.summary} edition={edition} title={story.title} onSelect={onSelect} symbols={newsAliases}/>
              : <p>{story.summary}</p>}
          </article>;
        })}
      </section>}
    </>
  );
}

const previewStories: NewsStory[] = [{
  id: "preview-nvda", title: "Пример новости о NVIDIA", summary: "Так выглядит событие в ленте TRIADA.",
  source: "Демонстрация", url: "", published_at: "", source_count: 1, status: "preview",
  analysis: { ticker: "NVDA", impact_level: "high", impact_text: "В рабочей ленте здесь будет объяснение, на что влияет событие." },
}, {
  id: "preview-spy", title: "Пример новости рынка США", summary: "Эта карточка связана с фондом SPY.",
  source: "Демонстрация", url: "", published_at: "", source_count: 1, status: "preview",
  analysis: { ticker: "SPY", impact_level: "medium" },
}, {
  id: "preview-track-record", title: "Итоги торговых сигналов",
  summary: "🎯 СВЕРКА РЕЗУЛЬТАТОВ СИГНАЛОВ ✅ SPY — Лонг · горизонт 48 ч Цена входа: 703.50 → итог: 705.37 (доходность по направлению: +0.27%) ❌ NVDA — Шорт · горизонт 48 ч Цена входа: 125.57 → итог: 127.44 (доходность по направлению: -1.49%) #ТрекРекорд",
  source: "Демонстрация", url: "", published_at: "2026-12-11T21:00:00Z", source_count: 1, status: "preview",
  analysis: { edition: "TRACK_RECORD", affected_assets: ["SPY", "NVDA"] },
}];

function editionSourceLabel(link: string) {
  try {
    const host = new URL(link).hostname.replace(/^www\./i, "");
    const names: Record<string, string> = { "marketwatch.com": "MarketWatch", "reuters.com": "Reuters", "bloomberg.com": "Bloomberg", "cnbc.com": "CNBC", "finance.yahoo.com": "Yahoo Finance", "ft.com": "Financial Times", "wsj.com": "The Wall Street Journal" };
    return names[host] ?? host;
  } catch { return "Источник"; }
}

function NewsScreen({ stories, overview, exchanges, onSelect, openPortfolio, cursor, paging, loadOlder }: {
  stories: NewsStory[]; overview: PersonalOverview | null; exchanges: ExchangeWindows[] | null; onSelect: (ticker: string) => void;
  openPortfolio: () => void;
  cursor: string | null; paging: "idle" | "loading" | "error"; loadOlder: (older?: boolean) => Promise<void>;
}) {
  const end = useRef<HTMLDivElement>(null);
  const [filter, setFilter] = useState<NewsFilter>("all");
  const filters: [NewsFilter, string][] = [["all", "Все"], ["watchlist", "Избранное"], ["portfolio", "Портфель"]];
  const visible = filterStories(stories, filter, overview);
  useEffect(() => {
    if (!end.current || !cursor || paging !== "idle" || filter !== "all" || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) void loadOlder(true);
    }, { rootMargin: "220px" });
    observer.observe(end.current);
    return () => observer.disconnect();
  }, [cursor, filter, loadOlder, paging]);
  return <>
    <MarketSessions exchanges={exchanges} onSelect={onSelect}/>
    <div className="filter-row">{filters.map(([id, label]) => <button key={id}
      className={filter === id ? "active" : ""} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>)}</div>
    <div className="event-timeline">{visible.length ? visible.map(story => {
      const analysis = story.analysis ?? {};
      const impact = analysis.impact_level;
      const explanation = typeof analysis.impact_text === "string" ? analysis.impact_text : "";
      const related = affectedSymbols(story);
      const personal = personalNewsMatches(story, overview);
      const edition = typeof analysis.edition === "string";
      const links = Array.isArray(analysis.edition_links)
        ? analysis.edition_links.filter((link): link is string => typeof link === "string" && /^https?:\/\//i.test(link))
        : [];
      const sourceUrl = /^https?:\/\//i.test(story.url) ? story.url : "";
      const displayTime = story.delivered_at ?? story.published_at;
      return <article className="event-card" key={story.id}>
        <div className="news-meta">
          <span className={`impact impact--${impact === "high" ? "high" : impact === "medium" ? "medium" : "low"}`}>
            {impact === "high" ? "Высокое влияние" : impact === "medium" ? "Среднее влияние" : edition ? "Публикация группы" : "Новость"}
          </span>
          <time dateTime={displayTime || undefined} title={story.delivered_at ? "Публикация TRIADA" : undefined}>
            {displayTime ? new Date(displayTime).toLocaleString("ru-RU") : "Время неизвестно"}
          </time>
        </div>
        {story.delivered_at && story.published_at && story.delivered_at !== story.published_at &&
          <small className="source">У источника · <time dateTime={story.published_at}>{new Date(story.published_at).toLocaleString("ru-RU")}</time></small>}
        <h2>{story.title}</h2>
        {edition ? <EditionReport body={story.summary} edition={String(analysis.edition)} title={story.title} onSelect={onSelect}/>
          : <p>{story.summary}</p>}
        <div className="ticker-row">{related.slice(0, 5).map(symbol =>
          <button type="button" className="ticker-link" key={symbol} onClick={() => onSelect(symbol)}>{symbol} <ChevronRight size={12}/></button>)}</div>
        {personal.length > 0 && <div className="news-personal">
          <h3>Почему вы видите эту новость</h3>
          <ul>{personal.map(match => <li key={match.symbol}>
            <button type="button" className="text-action" onClick={() => onSelect(match.symbol)}>{match.symbol}</button>
            <span>{[match.held ? "В портфеле" : "", match.watched ? "В избранном" : "",
              match.primary ? "Основной тикер публикации" : "Связанный тикер по оценке TRIADA"].filter(Boolean).join(" · ")}</span>
          </li>)}</ul>
          {personal.some(match => match.held) && <button className="text-action" onClick={openPortfolio}>Открыть портфель<ChevronRight size={14}/></button>}
        </div>}
        {explanation && <p className="news-impact"><b>Оценка влияния</b> {explanation}</p>}
        {edition ? links.map(link => <a key={link} className="event-more" href={link} target="_blank" rel="noopener noreferrer">
          {editionSourceLabel(link)} <ChevronRight size={16} /></a>) : sourceUrl ? <a className="event-more" href={sourceUrl} target="_blank" rel="noopener noreferrer">
          {story.source || "Источник"} <ChevronRight size={16} /></a> : <span className="source">{story.source}</span>}
      </article>;
    }) : <div className="empty-state">{filter !== "all" && !overview ? "Загружаем ваш список активов…" : cursor ? "В загруженных материалах пока нет подходящих новостей." : "В этой категории нет новостей."}</div>}</div>
    {cursor && <div ref={end} className="news-pagination">
      <button className="text-action" disabled={paging === "loading"} onClick={() => void loadOlder(true)}>
        {paging === "loading" ? "Загружаем…" : paging === "error" ? "Повторить загрузку" : "Загрузить ещё"}
      </button>
    </div>}
  </>;
}

const previewHoldings = [
  { ticker: "AAPL", quantity: 12, avg_price: 262.43, value: 3411.72 },
  { ticker: "NVDA", quantity: 18, avg_price: 170.02, value: 3445.92 },
  { ticker: "TLT", quantity: 26, avg_price: 92.27, value: 2348.84 },
];

function PortfolioScreen({ overview, initData, onSelect, ticks }: {
  ticks: Ticks;
  overview: PersonalOverview | null; initData: string; onSelect: (ticker: string) => void;
}) {
  const [valued, setValued] = useState<{ positions: ValuedPosition[]; total: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!overview) return;
    return follow(180_000, async signal => {
      try {
        const result = await getPortfolioValuation(initData, signal);
        if (!signal.aborted) { setValued(result); setFailed(false); }
      } catch { if (!signal.aborted) setFailed(true); }
    });
  }, [initData, overview, revision]);
  if (overview) {
    const rows = (valued?.positions ?? []).map(row => {
      const tick = ticks[row.ticker];
      if (!tick?.observed_at || row.currency !== "USD" || row.price == null || row.value_usd == null ||
          (row.observed_at && Date.parse(row.observed_at) >= Date.parse(tick.observed_at))) return row;
      return { ...row, price: tick.price, value_usd: tick.price * row.quantity };
    });
    const complete = valued && valued.total > 0 && rows.length === valued.total
      && new Set(rows.map(item => item.ticker)).size === rows.length && rows.every(item => item.value_usd != null);
    const total = complete ? rows.reduce((sum, item) => sum + (item.value_usd ?? 0), 0) : null;
    return <>
      <section className="portfolio-total"><span className="eyebrow">Стоимость портфеля · USD</span>
        <h1><Price>{total == null ? "—" : fmtPrice(total)}</Price></h1>
        <p>{failed ? "Оценка временно недоступна." : !valued ? "Проверяем котировки и курсы…" :
          !valued.total ? "В портфеле пока нет позиций." : complete ? "Пересчёт по последним доступным курсам." :
          "Для полной оценки нужны подтверждённые котировки и курсы всех позиций."}</p>
        {failed && <button className="text-action" onClick={() => { setFailed(false); setRevision(value => value + 1); }}>Повторить</button>}
      </section>
      <section><SectionHeader title="Позиции" /><div className="list-panel">
        {(rows.length ? rows : overview.portfolio.map(item => ({
          ticker: item.ticker, quantity: item.quantity, average: item.avg_price, currency: null, price: null, fx: null,
        }))).map(item => {
          const pnl = item.price != null && item.average > 0 ? (item.price / item.average - 1) * 100 : null;
          return <button className="asset-row" key={item.ticker} onClick={() => onSelect(item.ticker)}>
            <InstrumentLogo symbol={item.ticker}/>
            <span className="asset-name"><b>{item.ticker}</b><small>{item.quantity} шт. · средняя {item.currency ? fmtPrice(item.average, item.currency) : "—"}</small>
              {item.fx?.date && <small>{item.currency}/USD {item.fx.rate.toLocaleString("ru-RU", { maximumFractionDigits: 6 })} · {item.fx.date}</small>}</span>
            <span className="asset-price"><b><Price>{item.currency && item.price != null ? fmtPrice(item.price * item.quantity, item.currency) : "—"}</Price></b>
              <Change tone={toneFor(pnl)}>{pnl == null ? "—" : `${fmtChange(pnl)} · ${item.currency}`}</Change></span>
          </button>;
        })}
      </div></section>
    </>;
  }
  const total = previewHoldings.reduce((sum, item) => sum + item.value, 0);
  return <>
    <section className="portfolio-total"><span className="eyebrow">Стоимость позиций · USD</span>
      <h1>{fmtPrice(total, "USD")}</h1><p>Демонстрационный портфель</p></section>
    <section><SectionHeader title="Позиции"/><div className="list-panel">
      {previewHoldings.map(item => <button className="asset-row" key={item.ticker} onClick={() => onSelect(item.ticker)}>
        <InstrumentLogo symbol={item.ticker}/>
        <span className="asset-name"><b>{item.ticker}</b><small>{item.quantity} шт.</small></span>
        <span className="asset-price"><b>{fmtPrice(item.value, "USD")}</b></span>
      </button>)}
    </div></section>
  </>;
}

function AiScreen({ open, initData, preview }: { open: (screen: Screen) => void; initData: string; preview: boolean }) {
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [ideas, setIdeas] = useState<Array<Record<string, unknown>>>([]);
  const submit = async () => {
    if (preview || loading) return;
    setLoading(true);
    setMessage("");
    setIdeas([]);
    try {
      const result = await runResearch(initData);
      setIdeas(result.ideas ?? []);
      setMessage(result.error ?? (result.ideas?.length ? "" : "По выбранным активам нет сигналов."));
    } catch {
      setMessage("Сканер временно недоступен. Попробуйте позже.");
    } finally {
      setLoading(false);
    }
  };
  return <>
    <section className="ai-hero">
      <h1>Сканер активов</h1>
      <p>Технические сигналы по портфелю и избранному.</p>
      <button className="primary-button" onClick={submit} disabled={loading || preview}>
        <Activity size={18} /> {loading ? "Проверяем активы…" : "Проверить активы"}
      </button>
    </section>
    {message && <div className="empty-state" role="status">{message}</div>}
    {ideas.length > 0 && <section className="panel recent-research"><SectionHeader title="Сигналы" />
      {ideas.map((idea, index) => <div className="research-row" key={`${String(idea.ticker)}-${index}`}>
        <span className="research-icon"><Activity size={18}/></span>
        <span><b>{String(idea.ticker)} · {String(idea.action)}</b><small>{String(idea.reason)}
          {typeof idea.rsi === "number" && ` · RSI ${idea.rsi.toFixed(1)}`}</small></span>
        {typeof idea.score === "number" && <Change tone={toneFor(idea.score)}>{idea.score > 0 ? "+" : ""}{idea.score}</Change>}
      </div>)}
    </section>}
    <section className="panel recent-research"><button className="research-row" onClick={() => open("history")}>
      <span className="research-icon"><Target size={18}/></span>
      <span><b>Track Record</b><small>Зафиксированные результаты рекомендаций</small></span><ChevronRight size={17}/>
    </button></section>
  </>;
}

function AnalyticsScreen({ sectors, loading, failed, onSelect }: {
  sectors: SectorPerformance[]; loading: boolean; failed: boolean; onSelect: (ticker: string) => void;
}) {
  const [range, setRange] = useState<"day" | "week">("day");
  const values = sectors.map(item => item.observation_status === "stale" ? null :
    range === "day" ? item.change_pct : item.week_change_pct).filter((value): value is number => value != null);
  const positive = values.filter(value => value > 0).length;
  const map = sectors.map(sector => ({
    label: sectorLabel(sector.symbol, sector.name), symbol: sector.symbol,
    change: sector.observation_status === "stale" ? null : range === "day" ? sector.change_pct : sector.week_change_pct,
  }));
  const leader = map.reduce<typeof map[number] | undefined>((best, sector) =>
    sector.change != null && (best?.change == null || sector.change > best.change) ? sector : best, undefined);
  const metrics = [
    ["Рост", values.length ? `${positive}/${values.length}` : "—"],
    ["Среднее", values.length ? fmtChange(values.reduce((a, b) => a + b, 0) / values.length) : "—"],
    ["Лидер", leader?.symbol ?? "—"],
    ["Падение", values.length ? `${values.filter(value => value < 0).length}/${values.length}` : "—"],
  ];
  return <>
    <section className="panel sector-analytics">
      <SectionHeader title="Тепловая карта секторов"/>
      <div className="filter-row" role="group" aria-label="Период карты">
        <button className={range === "day" ? "active" : ""} aria-pressed={range === "day"} onClick={() => setRange("day")}>День</button>
        <button className={range === "week" ? "active" : ""} aria-pressed={range === "week"} onClick={() => setRange("week")}>5 сессий</button>
      </div>
      {failed && <p className="muted" role="status">{sectors.length
        ? "Обновление недоступно. Показаны сохранённые в этой сессии данные."
        : "Не удалось загрузить котировки. Повторим при обновлении."}</p>}
      {sectors.some(s => s.observation_status === "stale") &&
        <p className="method-note">Часть котировок старше последней закрытой сессии. Их значения доступны в источниках под картой.</p>}
      {loading && !sectors.length ? <Skeleton label="Загружаем отраслевые ETF"/> :
        <SectorHeatmap sectors={map} onSelect={onSelect}/>}
      {sectors.length > 0 && <details className="original-edition"><summary>Источники и время котировок</summary>
        <ul className="sector-source-list">{sectors.map(sector => {
          const value = range === "day" ? sector.change_pct : sector.week_change_pct;
          const timestamp = sector.observed_at;
          const daily = sector.observation_kind === "daily_bar";
          const observed = timestamp && Number.isFinite(Date.parse(timestamp))
            ? daily ? timestamp : new Date(timestamp).toLocaleString("ru-RU") : "Время неизвестно";
          return <li key={sector.symbol}><b>{sector.symbol}</b><span>{value == null ? "Нет данных для периода" :
            [sector.source ?? "Источник неизвестен", daily ? "Дневной бар" : "Последняя котировка", observed,
              sector.observation_status === "stale" ? `Устарело · ${fmtChange(value)}` : ""].filter(Boolean).join(" · ")}</span></li>;
        })}</ul>
      </details>}
    </section>
    <div className="metric-grid">{metrics.map(([label, value]) =>
      <div className="metric" key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
  </>;
}

function AlertsScreen({ overview, initData, preview, initialTicker, onAlerts }: { overview: PersonalOverview | null; initData: string; preview: boolean; initialTicker: string | null; onAlerts: (alerts: PersonalOverview["alerts"]) => void }) {
  const alerts = overview?.alerts ?? [];
  const [creating, setCreating] = useState(Boolean(initialTicker));
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [price, setPrice] = useState("");
  const [direction, setDirection] = useState<"above" | "below">("above");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const save = async () => { const target = Number(price.trim().replace(",", ".")); if (!ticker.trim() || !Number.isFinite(target) || target <= 0 || preview || saving) return; setSaving(true); setError(""); try { const result = await createAlert(initData, ticker.trim().toUpperCase(), target, direction); onAlerts(result.alerts); setCreating(false); setPrice(""); } catch { setError("Не удалось сохранить алерт."); } finally { setSaving(false); } };
  const remove = async (id: number) => { if (preview) return; try { const result = await deleteAlert(initData, id); onAlerts(result.alerts); } catch { setError("Не удалось удалить алерт."); } };
  return <><header className="view-heading"><h1>Алерты</h1><button className="primary-button" onClick={() => setCreating(value => !value)}><Bell size={18}/> {creating ? "Закрыть форму" : "Создать алерт"}</button></header>{creating && <section className="panel research-box"><input aria-label="Тикер" value={ticker} onChange={event => setTicker(event.target.value)} placeholder="AAPL"/><input aria-label="Целевая цена" inputMode="decimal" value={price} onChange={event => setPrice(event.target.value)} placeholder="290"/><div className="filter-row"><button className={direction === "above" ? "active" : ""} onClick={() => setDirection("above")}>Выше</button><button className={direction === "below" ? "active" : ""} onClick={() => setDirection("below")}>Ниже</button></div><button onClick={save} disabled={!price || !ticker || preview || saving}>{saving ? "Сохраняем…" : "Сохранить"}</button></section>}{error && <div className="empty-state">{error}</div>}<div className="list-panel alerts-list">{alerts.length === 0 ? <div className="empty-state">Активных алертов нет</div> : alerts.map(a=><div className="alert-row" key={a.id}><InstrumentLogo symbol={a.ticker ?? "?"}/><span><b>{a.ticker} · {a.alert_type}</b><small>{a.target_price != null ? `${a.direction === 'above' ? 'Выше' : 'Ниже'} ${fmtPrice(a.target_price)}` : 'Smart alert'}</small></span><button className="text-action" onClick={() => remove(a.id)}>Удалить</button></div>)}</div><section className="panel explainer"><ShieldCheck size={20}/><div><b>Уведомления в Telegram</b><p>Сообщим, когда цена достигнет заданного уровня.</p></div></section></>;
}

const previewTrackRecord: TrackRecordData = {
  stats: { total: 1, correct: 1, accuracy_pct: 100, recorded: 2, pending: 1, avg_pnl: 1.4,
    net_count: 1, avg_net_pct: 1.2, benchmark_count: 1, avg_excess_pct: .7, legacy: 0,
    calibration: [{ range: "70–89%", count: 1, mean_confidence_pct: 75, hit_rate_pct: 100 }] },
  categories: [],
  records: [
    { id: 1, ticker: "NVDA", subject: "Демонстрационный сигнал", recommendation: "long", checked: true,
      correct: true, source: "Демо", horizon_hours: 24, posted_at: "2026-12-10T12:00:00Z",
      evaluated_at: "2026-12-11T12:00:00Z", category: "company", pnl_percent: 1.4, net_pnl_percent: 1.2,
      round_trip_cost_bps: 20, benchmark_symbol: "SPY", benchmark_pnl_percent: .6, matched_excess_percent: .7 },
    { id: 2, ticker: "AAPL", subject: "Демонстрационное ожидание", recommendation: "long", checked: false,
      source: "Демо", horizon_hours: 48, posted_at: "2026-12-11T12:00:00Z", category: "company" },
  ],
};

function HistoryScreen({ data }: { data: TrackRecordData | null }) {
  const filters = [["all", "Все"], ["open", "В ожидании"], ["checked", "Оценены"], ["legacy", "Вне оценки"]] as const;
  const [filter, setFilter] = useState<(typeof filters)[number][0]>("all");
  const records = (data?.records ?? []).filter(item => {
    const status = item.quality === "review" || item.quality === "expired" ? "legacy"
      : !item.checked ? "open" : item.evaluated_at ? "checked" : "legacy";
    return filter === "all" || filter === status;
  });
  const stats = data?.stats;
  return <>
    <header className="view-heading"><h1>Track Record</h1></header>
    <section className="panel track-report">
      <SectionHeader title="Сигналы за 30 дней" />
      {stats ? <dl className="track-report-summary">
        <div><dt>Верное направление</dt><dd>{stats.accuracy_pct == null ? "—" : `${stats.accuracy_pct}%`}</dd><small>{stats.correct} из {stats.total}</small></div>
        <div><dt>После издержек</dt><dd>{fmtChange(stats.avg_net_pct)}</dd><small>Выборка {stats.net_count ?? 0}</small></div>
        <div><dt>К ориентиру</dt><dd>{stats.avg_excess_pct == null ? "—" : `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2, signDisplay: "exceptZero" }).format(stats.avg_excess_pct)} п.п.`}</dd><small>Совпали окна у {stats.benchmark_count ?? 0}</small></div>
        <div><dt>В ожидании оценки</dt><dd>{stats.pending}</dd><small>Вне оценки · {stats.excluded ?? stats.legacy ?? 0}</small></div>
      </dl> : <p className="empty-state">Статистика пока недоступна.</p>}
      {stats?.evidence && <details className="original-edition">
        <summary>Проверка результатов · {stats.total} из {stats.recorded}</summary>
        <p>Медиана после затрат {fmtChange(stats.evidence.median_net)} · в плюсе {stats.evidence.positive} из {stats.evidence.n}</p>
        {stats.evidence.groups.map(group => <p key={group.label}>{group.label} · {group.n} оценок · верно {group.hit}% · после затрат {fmtChange(group.net)} из {group.net_count}</p>)}
        {stats.evidence.stress != null && <p>При удвоении затрат до 0,40% за оборот средний результат был бы {fmtChange(stats.evidence.stress)}.</p>}
      </details>}
      {stats && !stats.total && !!stats.excluded && <p>Пока нет сопоставимых результатов. История сохранена в разделе «Вне оценки».</p>}
      <details className="original-edition"><summary>Методика и уверенность модели</summary>
        <p>Вход по последней закрытой минуте Yahoo Finance, выход по полной часовой свече. Модель затрат — 0,20% за оборот. Без подтверждения инструмента, при движении свыше 50% по модулю или отсутствии данных спустя 12 дней сигнал исключается из оценки. Ранние записи сохранены отдельно.</p>
        <p>Для акций США в долларах ориентир — SPY, для криптовалют в парах к доллару — BTC-USD. Сравнение начинается с открытия первой полной свечи. Для остальных инструментов сравнение доступно выборочно.</p>
        <p>Показаны средние по оценённым сигналам. Издержки моделируются для каждого сигнала отдельно. Сравнение с SPY или BTC-USD учитывает только совпавшие окна и направление сигнала. Окна могут пересекаться. Результаты годятся для оценки сигналов и не отражают доходность портфеля.</p>
        <p>Сравнение уверенности модели с долей верных направлений. Малые выборки недостаточны для выводов.</p>
        {(stats?.calibration ?? []).map(bucket => <div className="track-calibration" key={bucket.range}>
          <b>{bucket.range}</b><span>n = {bucket.count}</span><span>Модель {bucket.mean_confidence_pct}%</span><span>Факт {bucket.hit_rate_pct}%</span>
        </div>)}
      </details>
    </section>
    <div className="filter-row" role="group" aria-label="Статус сигнала">
      {filters.map(([id, label]) => <button key={id} className={filter === id ? "active" : ""} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>)}
    </div>
    <div className="track-list">{records.length ? records.map(item => <article className="track-row" key={item.id}>
      <InstrumentLogo symbol={item.ticker ?? "?"}/>
      <span>
        <b>{item.ticker || "Рынок"} · {item.recommendation.toUpperCase()}</b>
        {item.subject && <small>{item.subject}</small>}
        {item.quote_end && <small>Yahoo Finance · {item.quote_identity} · {new Date(item.quote_end).toLocaleString("ru-RU")}</small>}
        <small>{item.horizon_hours ?? "—"} ч · {item.quality === "review" ? "Вне оценки · нужна сверка цен" : item.quality === "expired" ? "Нет сопоставимых данных" : item.evaluated_at ? new Date(item.evaluated_at).toLocaleString("ru-RU") : item.checked ? "Прежняя методика" : "Ожидает оценки"}</small>
        {item.benchmark_symbol && item.benchmark_pnl_percent != null && <small>Ориентир {item.benchmark_symbol} · {fmtChange(item.benchmark_pnl_percent)}</small>}
        {item.net_pnl_percent != null && <small>После модели издержек в {item.round_trip_cost_bps} б.п. · {fmtChange(item.net_pnl_percent)}</small>}
      </span>
      <span className="asset-price"><b>{fmtChange(item.pnl_percent)}</b><small>До издержек</small></span>
    </article>) : <div className="empty-state">Сохранённых рекомендаций в этом фильтре нет.</div>}</div>
  </>;
}

function LockedScreen({ invalid = false }: { invalid?: boolean }) {
  return <main className="locked"><TriangleLogo/><h1>{invalid ? "Не удалось подтвердить сессию" : "Откройте TRIADA в Telegram"}</h1><p>{invalid ? "Закройте Mini App и откройте его заново через бота TRIADA INVESTING." : "Авторизация и доступ к персональным данным выполняются только через защищённый запуск Mini App."}</p><ShieldCheck size={22}/></main>;
}

function App() {
  const webApp = useMemo(() => initialiseTelegram(), []);
  const params = new URLSearchParams(window.location.search);
  usePressFeedback();
  const preview = import.meta.env.DEV || params.get("preview") === "1";
  const [splashFinished, setSplashFinished] = useState(() => preview && params.get("splash") !== "1");
  const demoData = preview;
  const initData = webApp?.initData ?? "";
  const [target] = useState(() => readLaunchTarget(webApp));
  const [screen, setScreen] = useState<Screen>(() => parseLaunchTarget(target));
  const [initialEdition, setInitialEdition] = useState("MARKET_PULSE");
  const [groupOrigin, setGroupOrigin] = useState<"home" | "news" | "analytics">("news");
  const [alertTicker, setAlertTicker] = useState(() => target?.startsWith("alert_") ? launchAsset(target) : null);
  const [sessionUser, setSessionUser] = useState<SessionUser | null>(null);
  const [overview, setOverview] = useState<PersonalOverview | null>(null);
  const [liveQuotes, setLiveQuotes] = useState<LiveQuote[]>([]);
  const [tickerExtras, setTickerExtras] = useState<LiveQuote[]>([]);
  const [benchmark, setBenchmark] = useState<AssetDetail | null>(null);
  const tapeQuotes = useMemo(() => {
    const bySymbol = new Map((preview ? previewTickerQuotes : [...tickerExtras, ...liveQuotes])
      .map(quote => [quote.symbol, quote]));
    if (!preview && benchmark?.source && benchmark.observed_at && !bySymbol.has(benchmark.symbol)) {
      bySymbol.set(benchmark.symbol, { ...benchmark, change_pct: null });
    }
    const ordered = tickerOrder.flatMap(symbol => {
      const quote = bySymbol.get(symbol);
      bySymbol.delete(symbol);
      return quote ? [quote] : [];
    });
    return [...ordered, ...bySymbol.values()];
  }, [benchmark, liveQuotes, preview, tickerExtras]);
  const [chartLoading, setChartLoading] = useState(!preview);
  const [trackRecord, setTrackRecord] = useState<TrackRecordData | null>(null);
  const [sectors, setSectors] = useState<SectorPerformance[]>([]);
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [analyticsFailed, setAnalyticsFailed] = useState(false);
  const [selectedTicker, setSelectedTicker] = useState(() => launchAsset(target) ?? "AAPL");
  const [marketDetail, setMarketDetail] = useState(() => parseLaunchTarget(target) === "markets");
  const [previewFavorites, setPreviewFavorites] = useState<string[]>([]);
  const [assetPeriod, setAssetPeriod] = useState("1d");
  const [asset, setAsset] = useState<AssetDetail | null>(null);
  const [assetLoading, setAssetLoading] = useState(false);
  const [authStatus, setAuthStatus] = useState<"loading" | "ready" | "failed">(
    preview ? "ready" : "loading",
  );

  const { stories, cursor, status: newsStatus, paging, refresh } = useNews(initData, !preview && authStatus === "ready", preview ? previewStories : []);
  const exchanges = useExchangeWindows(initData, authStatus === "ready", preview);
  const pilot = usePilot(preview ? "" : initData, sessionUser?.id);

  useEffect(() => {
    if (preview) return;
    if (!webApp?.initData) {
      setAuthStatus("failed");
      return;
    }
    const controller = new AbortController();
    createSession(webApp.initData, controller.signal)
      .then((user) => {
        setSessionUser(user);
        setAuthStatus("ready");
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setAuthStatus("failed");
      });
    return () => controller.abort();
  }, [preview, webApp]);

  useEffect(() => {
    if (preview || authStatus !== "ready") return;
    return follow(180_000, async signal => {
      await Promise.allSettled([
        getPersonalOverview(initData, signal).then(result => { if (!signal.aborted) setOverview(result); }),
        getTrackRecord(initData, signal).then(({ stats, categories, records }) => {
          if (!signal.aborted) setTrackRecord({ stats, categories, records });
        }),
      ]);
    });
  }, [authStatus, initData, preview]);

  useEffect(() => {
    if (preview || authStatus !== "ready") return;
    return follow(180_000, async signal => {
      await Promise.allSettled([
        getMarket(initData, [], "5d", signal).then(result => {
          if (!signal.aborted && result.quotes.length) setLiveQuotes(result.quotes);
        }),
        getMarket(initData, tickerExtraSymbols, "5d", signal, "catalog").then(result => {
          if (!signal.aborted && result.quotes.length) setTickerExtras(result.quotes);
        }),
      ]);
    });
  }, [authStatus, initData, preview]);

  useEffect(() => {
    if (preview || authStatus !== "ready") return;
    return follow(60_000, async signal => {
      try {
        const spy = await getAsset(initData, "SPY", "1d", signal).then(r => r.asset).catch(() => null);
        if (signal.aborted) return;
        if (spy) setBenchmark(spy);
        if ((spy?.history.length ?? 0) < 2) {
          const btc = await getAsset(initData, "BTC-USD", "1d", signal);
          if (!signal.aborted && (btc.asset.history?.length ?? 0) > 1) setBenchmark(btc.asset);
        }
      } finally { if (!signal.aborted) setChartLoading(false); }
    });
  }, [authStatus, initData, preview]);

  useEffect(() => {
    if (preview || authStatus !== "ready" || screen !== "markets" || !marketDetail) return;
    setAssetLoading(true);
    setAsset(null);
    return follow(60_000, async signal => {
      try {
        const result = await getAsset(initData, selectedTicker, assetPeriod, signal);
        if (!signal.aborted) setAsset(result.asset);
      } finally { if (!signal.aborted) setAssetLoading(false); }
    });
  }, [assetPeriod, authStatus, initData, marketDetail, preview, screen, selectedTicker]);

  useEffect(() => {
    if (preview || authStatus !== "ready" || screen !== "analytics") return;
    let active: AbortController | null = null;
    const refresh = () => {
      if (document.hidden || active) return;
      const request = new AbortController();
      active = request;
      setAnalyticsLoading(true);
      void getAnalytics(initData, request.signal).then(result => {
        if (request.signal.aborted) return;
        setSectors(result.sectors);
        setAnalyticsFailed(false);
      }).catch(() => {
        if (!request.signal.aborted) setAnalyticsFailed(true);
      }).finally(() => {
        active = null;
        if (!request.signal.aborted) setAnalyticsLoading(false);
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 300_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active?.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [authStatus, initData, preview, screen]);

  const [catalog, setCatalog] = useState("");
  const ticks = useTicks(!preview && authStatus === "ready" ? initData : "", [
    ...(screen === "markets" ? marketDetail ? [selectedTicker] : catalog.split(",") : []),
    ...(screen === "portfolio" ? overview?.portfolio.map(row => row.ticker) ?? [] : []),
    ...tickerOrder, ...liveQuotes.map(quote => quote.symbol), ...(overview?.watchlist ?? []),
  ]);
  const prices = useMemo(() => liveQuotes.map(q => latest(q, ticks)), [liveQuotes, ticks]);
  const tape = useMemo(() => tapeQuotes.map(q => latest(q, ticks)), [tapeQuotes, ticks]);

  const route = { screen, marketDetail, selectedTicker, assetPeriod, initialEdition, groupOrigin, alertTicker };
  const directory = useRef<DirectoryState | null>(null);
  const trail = useRef<Array<typeof route & { scroll: number; preview?: HTMLElement }>>([]);
  const restore = useRef(0);
  const detail = screen === "markets" && marketDetail;
  const remember = () => {
    trail.current.push({ ...route, scroll: window.scrollY, preview: capturePage() });
    const older = trail.current.at(-4);
    if (older) delete older.preview;
    if (trail.current.length > 32) trail.current.shift();
  };
  const back = () => {
    const dialog = document.querySelector("dialog[open]");
    if (dialog) {
      dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
      return;
    }
    const previous = trail.current.pop();
    restore.current = previous?.scroll ?? 0;
    if (!previous) {
      setMarketDetail(false);
      setScreen(detail ? "markets" : screen === "group" ? groupOrigin : "home");
      return;
    }
    if (previous.selectedTicker !== selectedTicker) setAsset(null);
    setSelectedTicker(previous.selectedTicker);
    setAssetPeriod(previous.assetPeriod);
    setMarketDetail(previous.marketDetail);
    setInitialEdition(previous.initialEdition);
    setGroupOrigin(previous.groupOrigin);
    setAlertTicker(previous.alertTicker);
    setScreen(previous.screen);
  };
  useLayoutEffect(() => {
    window.scrollTo({ top: restore.current, behavior: "instant" });
    restore.current = 0;
  }, [screen, marketDetail, selectedTicker]);
  const backAction = useRef(back);
  useLayoutEffect(() => { backAction.current = back; });
  const canGoBack = screen !== "home" && splashFinished && authStatus === "ready";
  useEffect(() => {
    const button = webApp?.BackButton;
    if (!button || !canGoBack) return;
    const run = () => backAction.current();
    button.onClick(run);
    button.show();
    return () => { button.offClick(run); button.hide(); };
  }, [canGoBack, webApp]);

  if (!webApp?.initData && !preview) return <LockedScreen />;
  if (authStatus === "failed") return <LockedScreen invalid />;
  if (!splashFinished) return <SessionSplash ready={authStatus === "ready"} onComplete={setSplashFinished} />;

  const open = (next: Screen) => {
    if (next === "home") trail.current = [];
    else if (next !== screen) remember();
    else if (detail) trail.current = [];
    if (next === "markets") setMarketDetail(false);
    if (next === "alerts") setAlertTicker(null);
    setScreen(next);
  };
  const openEdition = (edition: string) => {
    setInitialEdition(edition);
    setGroupOrigin(screen === "home" || screen === "analytics" ? screen : "news");
    open("group");
  };
  const selectAsset = (ticker: string) => {
    if (!detail || ticker !== selectedTicker) remember();
    if (ticker !== selectedTicker) setAsset(null);
    setAssetPeriod("1d");
    setSelectedTicker(ticker);
    setMarketDetail(true);
    setScreen("markets");
    window.scrollTo(0, 0);
  };
  const changeFavorite = async (ticker: string, saved: boolean) => {
    const update = (symbols: string[], symbol: string) =>
      saved ? Array.from(new Set([...symbols, symbol])) : symbols.filter(item => item !== symbol);
    if (preview) {
      setPreviewFavorites(symbols => update(symbols, ticker));
      return;
    }
    const result = await updateWatchlist(initData, ticker, saved);
    setOverview(current => current ? { ...current, watchlist: update(current.watchlist, result.ticker) } : current);
  };
  const primary = screen === "group" ? "news" : nav.some(item => item.id === screen) ? screen as PrimaryScreen : null;
  const name = sessionUser?.first_name;
  const previewAsset: AssetDetail | null = preview ? { symbol: "AAPL", name: "Apple", price: 284.31, change_pct: 1.18, history: [271,274,272,278,281,284.31], exchange: "NASDAQ", currency: "USD", market_cap: 4.23e12, trailing_pe: 38.6, forward_pe: 32.1, fifty_two_week_low: 164, fifty_two_week_high: 288, volume: 48200000, sector: "Technology", industry: "Consumer Electronics", beta: 1.2, recommendation: "buy", target_mean_price: 292 } : null;
  if (previewAsset && assetPeriod === "1d") {
    previewAsset.interval = "15m";
    previewAsset.bars = [279, 280.5, 277.8, 278.5, 281, 282.3, 281.1, 283, 282, 284.31].map((close, i, values) => ({
      time: new Date(Date.UTC(2026, 11, 8, 14, 30 + 15 * i)).toISOString(),
      close, open: values[i - 1] ?? 278, high: Math.max(close, values[i - 1] ?? 278) + .4,
      low: Math.min(close, values[i - 1] ?? 278) - .4, volume: 1_000_000 + i * 120_000,
    }));
    previewAsset.session = { date: "2026-12-08", close: 284.31, previous_close: 281,
      open: 278, high: 284.71, low: 277.4, volume: 15_400_000 };
    previewAsset.day_change_pct = (284.31 / 281 - 1) * 100;
  }
  const previewSelectedQuote = preview ? previewTickerQuotes.find(quote => quote.symbol === selectedTicker) : undefined;
  const quoteOnly = previewSelectedQuote ?? ticks[selectedTicker];
  const previewTickerAsset: AssetDetail | null = quoteOnly ? {
    ...quoteOnly, name: quoteOnly.symbol, exchange: "", currency: quoteCurrency(selectedTicker),
    market_cap: null, trailing_pe: null, forward_pe: null, fifty_two_week_low: null,
    fifty_two_week_high: null, volume: null, sector: "", industry: "",
    beta: null, recommendation: "", target_mean_price: null,
  } : null;
  const newsOverview: PersonalOverview | null = preview ? {
    as_of: "", watchlist: previewFavorites, portfolio: previewHoldings,
    alerts: [], truncated: { watchlist: false, portfolio: false, alerts: false },
  } : overview;
  const updateAlerts = (alerts: PersonalOverview["alerts"]) => setOverview(current => current ? { ...current, alerts } : current);

  return (
    <div className="app-shell">
      <div className="app-masthead">
        {demoData && <div className="demo-banner">ДЕМО-РЕЖИМ · ЦИФРЫ НЕ ЯВЛЯЮТСЯ РЫНОЧНЫМИ ДАННЫМИ</div>}
        <header className="topbar">
          <button className="brand" onClick={() => open("home")} aria-label="TRIADA INVESTING · Обзор"><TriangleLogo markOnly/></button>
          <span className="screen-title">{screenTitles[screen]}</span>
          <div className="top-actions"><button onClick={() => open("alerts")} aria-label="Алерты"><Bell size={19}/>{(overview?.alerts.length ?? 0) > 0 && <i />}</button><button onClick={() => open("portfolio")} aria-label="Профиль">{name ? name[0].toUpperCase() : <UserRound size={18}/>}</button></div>
        </header>
        <MarketTicker quotes={tape} onSelect={selectAsset}/>
      </div>
      <main className={screen === "markets" ? "content" : "content screen-enter"} data-screen={screen} key={screen}>
        {screen === "home" && <HomeScreen open={open} openEdition={openEdition} overview={overview} liveQuotes={prices} benchmark={preview && previewAsset
          ? { ...previewAsset, symbol: "SPY", price: 724.36, change_pct: .45, history: [718, 717.2, 720, 719.5, 720.7, 722.1, 721.4, 724.36], interval: "5m" }
          : benchmark ? latest(benchmark, ticks) : null} chartLoading={chartLoading} stories={stories} preview={preview} initData={initData} exchanges={exchanges} selectAsset={selectAsset}/>}
        {screen === "markets" && <>
          <div hidden={marketDetail}>
            <MarketDirectory ticks={ticks} onSymbols={setCatalog} memory={directory} initData={initData} preview={preview} active={!marketDetail}
              saved={preview ? previewFavorites : overview?.watchlist ?? []} canSave={preview || overview != null}
              onFavorite={changeFavorite} onSelect={selectAsset} onAnalytics={() => open("analytics")}/>
          </div>
          {marketDetail && <MarketsScreen key={selectedTicker}
            asset={asset ? latest(asset, ticks) : (preview && selectedTicker === "AAPL" ? previewAsset : previewTickerAsset)} ticker={selectedTicker}
            period={assetPeriod} loading={assetLoading} onBack={() => {
              if (trail.current.at(-1)?.screen === "markets" && !trail.current.at(-1)?.marketDetail) back();
              else open("markets");
            }}
            onPeriod={setAssetPeriod} openAlerts={() => { remember(); setAlertTicker(selectedTicker); setScreen("alerts"); }}
            initData={initData} preview={preview} onSelect={selectAsset} stories={stories} onHome={() => { open("home"); window.scrollTo(0, 0); }}/>}
        </>}
        {screen === "news" && <header className="view-heading">
          <h1>Новости</h1>
          <button className="text-action" onClick={() => openEdition("HOURLY")}>Публикации группы<ChevronRight size={15}/></button>
        </header>}
        {screen === "group" && <GroupEditionsScreen initData={initData} initialEdition={initialEdition}
          preview={preview} selectAsset={selectAsset} onBack={back}
          backLabel={groupOrigin === "home" ? "К обзору" : groupOrigin === "analytics" ? "К аналитике" : "К новостям"}/>}
        {screen === "news" && (preview || newsStatus === "ready" ? <NewsScreen stories={stories} overview={newsOverview} exchanges={exchanges} onSelect={selectAsset} openPortfolio={() => open("portfolio")} cursor={cursor} paging={paging} loadOlder={refresh}/> :
          <div className="empty-state" role="status">{newsStatus === "loading" ? <Skeleton label="Загружаем новости"/> : <>
            Не удалось загрузить новости. <button className="text-action" onClick={() => void refresh()}>Повторить</button>
          </>}</div>)}
        {screen === "portfolio" && (overview || preview ? <>
          <PortfolioScreen ticks={ticks} overview={overview} initData={initData} onSelect={selectAsset}/>
          {!preview && <PilotPanel pilot={pilot}/>}
        </> : <div className="empty-state">Портфель пока не загружен.</div>)}
        {screen === "ai" && <AiScreen open={open} initData={initData} preview={preview}/>}
        {screen === "analytics" && <><header className="view-heading"><h1>Аналитика</h1></header><AnalyticsScreen sectors={sectors} loading={analyticsLoading} failed={analyticsFailed} onSelect={selectAsset}/><button className="group-entry" onClick={() => openEdition("MARKET_SNAPSHOT")}>Публикации группы<ChevronRight size={17}/></button></>}
        {screen === "alerts" && <AlertsScreen key={alertTicker ?? "all"} overview={overview} initData={initData} preview={preview} initialTicker={alertTicker} onAlerts={updateAlerts}/>}
        {screen === "history" && <HistoryScreen data={preview ? previewTrackRecord : trackRecord}/>}
      </main>
      {canGoBack && <EdgeBack preview={trail.current.at(-1)?.preview} key={detail ? "asset:" + selectedTicker : "edge:" + screen} back={back}/>}
      <nav className="bottom-nav" style={{ "--tab": nav.findIndex(item => item.id === primary) } as CSSProperties} aria-label="Основная навигация">{nav.map(({id,label,icon:Icon})=><button className={primary === id ? "active" : ""} aria-current={primary === id ? "page" : undefined} onClick={() => open(id)} key={id}><Icon size={20} strokeWidth={1.7}/><span>{label}</span></button>)}</nav>
    </div>
  );
}

export default App;
