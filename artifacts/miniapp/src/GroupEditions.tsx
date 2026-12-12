import { useEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { getGroupEditions, type GroupEdition, type NewsStory } from "./api";
import { affectedSymbols } from "./marketJourney";

const marketNumber = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

function formatEditionTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

function percentage(value: number | null) {
  return typeof value === "number" && Number.isFinite(value)
    ? `${value > 0 ? "+" : ""}${marketNumber.format(value)}%` : "—";
}

type PulseQuote = {
  label: string;
  ticker: string;
  value: number | null;
  change_pct: number | null;
  observed_date?: string | null;
};

type EditionDetails = {
  quotes?: PulseQuote[];
  source?: string;
  crypto?: { value: number; source: string; observed_at?: string } | null;
  vix?: { value: number; source: string; observed_date?: string } | null;
  sectors?: { symbol: string; label: string; change_pct: number }[];
};

const PULSE = "MARKET_PULSE";
const FEAR = "FEAR_GREED";

const dateOnly = (value?: string | null) => value && /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? new Date(value).toLocaleDateString("ru-RU", { day: "numeric", month: "short", timeZone: "UTC" })
  : "";

function scoreBand(score: number) {
  if (score <= 25) return { index: 0, label: "Крайний страх" };
  if (score <= 45) return { index: 1, label: "Страх" };
  if (score <= 55) return { index: 2, label: "Нейтрально" };
  if (score <= 75) return { index: 3, label: "Жадность" };
  return { index: 4, label: "Крайняя жадность" };
}

function getDetails(story?: NewsStory): EditionDetails {
  const saved = story?.analysis?.edition_details as EditionDetails | undefined;
  if (saved) return saved;
  // Older group editions stored the published report as text.
  if (story?.analysis?.edition === FEAR) {
    const score = story.summary.match(/\b(100|[0-9]{1,2})\/100\b/);
    const vix = story.summary.match(/VIX[^\n]*\n[^\d\n]*([0-9]+(?:[.,][0-9]+)?)/);
    return {
      crypto: score ? { value: Number(score[1]), source: "Alternative.me" } : null,
      vix: vix ? { value: Number(vix[1].replace(",", ".")), source: "Yahoo Finance" } : null,
    };
  }
  if (story?.analysis?.edition === PULSE) {
    const rows: [string, string, string][] = [
      ["SPX", "S&P 500", "^GSPC"], ["NDX", "Nasdaq Composite", "^IXIC"], ["VIX", "VIX", "^VIX"],
      ["DXY", "Индекс доллара", "DX-Y.NYB"], ["WTI", "Нефть WTI", "CL=F"], ["Gold", "Золото", "GC=F"],
    ];
    const quotes = rows.flatMap(([label, name, ticker]) => {
      const match = story.summary.match(new RegExp(`\\b${label}\\s+([0-9,]+(?:\\.[0-9]+)?)\\s+([+-]?[0-9]+(?:\\.[0-9]+)?)%`));
      return match ? [{ label: name, ticker, value: Number(match[1].replaceAll(",", "")), change_pct: Number(match[2]) }] : [];
    });
    return { quotes, source: "Yahoo Finance" };
  }
  return {};
}

const demoTime = "2026-12-11T21:00:00Z";
const demoEditions: NewsStory[] = [{
  id: "demo-pulse", title: "Пульс рынка", source: "Демо", url: "", summary: "",
  published_at: demoTime, source_count: 1, status: "preview",
  analysis: { edition: PULSE, edition_details: { source: "Демо", quotes: [
    { label: "SPX", ticker: "^GSPC", value: 6842.17, change_pct: .64, observed_date: "2026-12-11" },
    { label: "Nasdaq Composite", ticker: "^IXIC", value: 23240.63, change_pct: -.28, observed_date: "2026-12-11" },
    { label: "DXY", ticker: "DX-Y.NYB", value: 99.32, change_pct: .35, observed_date: "2026-12-11" },
    { label: "WTI", ticker: "CL=F", value: 61.85, change_pct: .19, observed_date: "2026-12-11" },
  ] } },
}, {
  id: "demo-fear", title: "Индекс страха и жадности", source: "Демо", url: "", summary: "",
  published_at: demoTime, source_count: 1, status: "preview",
  analysis: { edition: FEAR, edition_details: {
    crypto: { value: 32, source: "Демо", observed_at: demoTime },
    vix: { value: 18.42, source: "Демо", observed_date: "2026-12-11" },
  } },
}];

function SentimentScale({ score }: { score: number }) {
  const { index } = scoreBand(score);
  return <div className="sentiment-scale" aria-hidden="true">
    {[0, 1, 2, 3, 4].map(position => <span key={position} data-active={position === index ? index : undefined}/>)}
  </div>;
}

function PulseMovement({ change }: { change: number | null }) {
  return <span className="brief-movement" data-direction={change == null || change === 0 ? undefined : change > 0 ? "up" : "down"}>
    {percentage(change)}
  </span>;
}

function MarketEdition({ story, details, selectAsset }: {
  story: NewsStory; details: EditionDetails; selectAsset: (symbol: string) => void;
}) {
  const { quotes, crypto, vix } = details;
  if (!quotes?.length && !crypto && !vix) return <p className="edition-summary">{story.summary}</p>;
  return <>
    {quotes?.length ? <div className="group-market-list">
      {quotes.map(quote => <button key={quote.ticker} onClick={() => selectAsset(quote.ticker)}>
        <span><b>{quote.ticker === "^GSPC" ? "S&P 500" : quote.label}</b>
          <small>{[details.source, dateOnly(quote.observed_date)].filter(Boolean).join(" · ")}</small></span>
        <span><b>{quote.value == null ? "—" : marketNumber.format(quote.value) + (quote.ticker === "^TNX" ? " %" : "")}</b>
          <small><PulseMovement change={quote.change_pct}/></small></span>
      </button>)}
    </div> : null}
    {crypto && <section className="sentiment-reading" aria-label="Крипторынок">
      <span className="brief-label">Крипторынок</span>
      <div className="sentiment-value"><strong>{crypto.value}</strong><span> / 100</span></div>
      <span>{scoreBand(crypto.value).label}</span>
      <SentimentScale score={crypto.value}/>
      <div className="sentiment-endpoints"><span>Страх</span><span>Жадность</span></div>
      <small>{[crypto.source, formatEditionTime(crypto.observed_at ?? "")].filter(Boolean).join(" · ")}</small>
    </section>}
    {vix && <div className="sentiment-vix">
      <span><b>VIX</b><small>{["Волатильность акций США", vix.source, dateOnly(vix.observed_date)].filter(Boolean).join(" · ")}</small></span>
      <strong>{marketNumber.format(vix.value)}</strong>
    </div>}
    {story.summary && <details className="original-edition"><summary>Выпуск в Telegram</summary>
      <p className="edition-summary">{story.summary}</p></details>}
  </>;
}

function EditionCard({ story, selectAsset }: { story: NewsStory; selectAsset: (symbol: string) => void }) {
  const details = getDetails(story);
  const marketEdition = story.analysis?.edition === PULSE || story.analysis?.edition === FEAR;
  const rawLinks = story.analysis?.edition_links;
  const links: URL[] = Array.isArray(rawLinks) ? rawLinks.flatMap(value => {
    try {
      const url = new URL(value);
      return ["https:", "http:"].includes(url.protocol) ? [url] : [];
    } catch { return []; }
  }) : [];
  const symbols = affectedSymbols(story);
  return <article className="group-edition">
    <time dateTime={story.published_at}>Публикация · {formatEditionTime(story.published_at)}</time>
    {!marketEdition && <h3>{story.title}</h3>}
    {marketEdition ? <MarketEdition story={story} details={details} selectAsset={selectAsset}/> :
      details.sectors?.length ? <div className="heatmap">{details.sectors.map(sector => <button
        key={sector.symbol} className={`heat heat--${sector.change_pct > 0 ? "up" : sector.change_pct < 0 ? "down" : "mild"}`}
        onClick={() => selectAsset(sector.symbol)}><b>{sector.label}</b><span>{percentage(sector.change_pct)}</span></button>)}</div>
        : <p className="edition-summary">{story.summary}</p>}
    {symbols.length > 0 && <div className="ticker-row">{symbols.map(symbol =>
      <button key={symbol} className="ticker-link" onClick={() => selectAsset(symbol)}>{symbol}<ChevronRight size={12}/></button>)}</div>}
    {links.length > 0 && <details className="edition-sources"><summary>Источники · {links.length}</summary>
      {links.map(link => <a key={link.href} className="event-more" href={link.href} target="_blank" rel="noopener noreferrer">
        {link.hostname}<ChevronRight size={16}/></a>)}
    </details>}
  </article>;
}

export function GroupOverview({ initData, onOpen, preview }: {
  initData: string; onOpen: (edition: string) => void; preview: boolean;
}) {
  const [stories, setStories] = useState<NewsStory[]>([]);
  useEffect(() => {
    if (!initData || preview) return;
    let inFlight: AbortController | undefined;
    const load = () => {
      if (inFlight || document.hidden) return;
      const request = new AbortController();
      inFlight = request;
      getGroupEditions(initData, request.signal).then(result => {
        if (!request.signal.aborted) setStories(result.stories);
      }).catch(() => {}).finally(() => { if (inFlight === request) inFlight = undefined; });
    };
    load();
    const timer = window.setInterval(load, 120_000);
    document.addEventListener("visibilitychange", load);
    return () => { inFlight?.abort(); window.clearInterval(timer); document.removeEventListener("visibilitychange", load); };
  }, [initData, preview]);
  const visible = preview ? demoEditions : stories;
  const pulse = visible.find(item => item.analysis?.edition === PULSE);
  const fear = visible.find(item => item.analysis?.edition === FEAR);
  const pulseDetails = getDetails(pulse);
  const benchmark = pulseDetails.quotes?.find(row => row.ticker === "^GSPC" && row.value != null);
  const crypto = getDetails(fear).crypto;
  return <div className="group-overview" aria-label="Пульс и настроение рынка">
    <button className="market-brief" onClick={() => onOpen(PULSE)}>
      <span className="brief-heading"><b>Пульс рынка</b><ChevronRight size={15}/></span>
      <span className="brief-label">S&P 500</span>
      <strong className="brief-value">{benchmark ? marketNumber.format(benchmark.value!) : "—"}</strong>
      <span className="brief-note">{benchmark ? <PulseMovement change={benchmark.change_pct}/> : "Последний выпуск"}</span>
      <small>{benchmark ? [pulseDetails.source, dateOnly(benchmark.observed_date)].filter(Boolean).join(" · ")
        : pulse ? formatEditionTime(pulse.published_at) : "Нет данных"}</small>
    </button>
    <button className="market-brief" onClick={() => onOpen(FEAR)}>
      <span className="brief-heading"><b>Страх и жадность</b><ChevronRight size={15}/></span>
      <span className="brief-label">Крипторынок</span>
      <strong className="brief-value">{crypto?.value ?? "—"}{crypto && <span> / 100</span>}</strong>
      <span className="brief-note">{crypto ? scoreBand(crypto.value).label : "Последний выпуск"}</span>
      {crypto && <SentimentScale score={crypto.value}/>}
      <small>{crypto ? [crypto.source, formatEditionTime(crypto.observed_at ?? "")].filter(Boolean).join(" · ")
        : fear ? formatEditionTime(fear.published_at) : "Нет данных"}</small>
    </button>
  </div>;
}

export function GroupEditionsScreen({ initData, initialEdition, preview, selectAsset, onBack, backLabel }: {
  initData: string; initialEdition: string; preview: boolean;
  selectAsset: (symbol: string) => void; onBack: () => void; backLabel: string;
}) {
  const [edition, setEdition] = useState(initialEdition);
  const [catalog, setCatalog] = useState<GroupEdition[]>([]);
  const [stories, setStories] = useState<NewsStory[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [retry, setRetry] = useState(0);
  const paging = useRef<AbortController | null>(null);
  const selectEdition = (id: string) => {
    if (id === edition) return;
    setStories([]);
    setCursor(null);
    setStatus("loading");
    setEdition(id);
  };
  useEffect(() => {
    if (preview || !initData) return;
    const controller = new AbortController();
    getGroupEditions(initData, controller.signal, edition).then(result => {
      if (controller.signal.aborted) return;
      setCatalog(result.editions);
      setStories(result.stories);
      setCursor(result.next_cursor);
      setStatus("ready");
    }).catch(() => { if (!controller.signal.aborted) setStatus("error"); });
    return () => { controller.abort(); paging.current?.abort(); paging.current = null; };
  }, [initData, edition, preview, retry]);
  const older = async () => {
    if (!cursor || paging.current) return;
    const request = new AbortController();
    paging.current = request;
    setStatus("loading");
    try {
      const result = await getGroupEditions(initData, request.signal, edition, cursor);
      if (request.signal.aborted) return;
      setStories(current => [...current, ...result.stories.filter(story => !current.some(row => row.id === story.id))]);
      setCursor(result.next_cursor);
      setStatus("ready");
    } catch {
      if (!request.signal.aborted) setStatus("error");
    } finally {
      if (paging.current === request) paging.current = null;
    }
  };
  const visible = preview ? demoEditions.filter(story => story.analysis?.edition === edition) : stories;
  const title = edition === PULSE ? "Пульс рынка" : edition === FEAR ? "Страх и жадность" : "Публикации группы";
  const groups = [...new Set(catalog.map(item => item.group))];
  return <section className="group-editions">
    <button className="text-action" onClick={onBack}>‹ {backLabel}</button>
    <h1>{title}</h1>
    {catalog.length > 0 && <label className="group-edition-picker">Рубрика
      <select value={edition} onChange={event => selectEdition(event.target.value)}>
        {groups.map(group => <optgroup key={group} label={group}>
          {catalog.filter(item => item.group === group).map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </optgroup>)}
      </select>
    </label>}
    {visible.map(story => <EditionCard key={story.id} story={story} selectAsset={selectAsset}/>)}
    {preview ? (!visible.length && <p className="empty-state">Архив группы доступен при открытии из Telegram.</p>) :
      status === "loading" ? <p className="empty-state" role="status">Загружаем выпуски…</p> :
      status === "error" ? <button className="text-action" onClick={() => {
        if (stories.length) void older();
        else { setStatus("loading"); setRetry(value => value + 1); }
      }}>Повторить загрузку</button> :
      !stories.length ? <p className="empty-state">В архиве пока нет публикаций этой рубрики.</p> : null}
    {cursor && status === "ready" && <button className="text-action" onClick={() => void older()}>Показать более ранние выпуски</button>}
  </section>;
}
