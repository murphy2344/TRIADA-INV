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

function EditionCard({ story, selectAsset }: { story: NewsStory; selectAsset: (symbol: string) => void }) {
  const details = story.analysis?.edition_details as EditionDetails | undefined;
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
    <h3>{story.title}</h3>
    {details?.quotes?.length ? <>
      <div className="group-market-list">{details.quotes.map(quote =>
        <button key={quote.ticker} onClick={() => selectAsset(quote.ticker)}>
          <span>{quote.label}<small>{quote.observed_date ?? "Нет данных"} · {details.source}</small></span>
          <span>{quote.value == null ? "—" : marketNumber.format(quote.value) + (quote.ticker === "^TNX" ? " %" : "")}
            <small>{percentage(quote.change_pct)}</small></span>
        </button>)}</div>
    </> : <>
      {(details?.crypto || details?.vix) && <dl className="group-indices">
        {details.crypto && <div><dt>Крипто Fear &amp; Greed</dt>
          <dd>{details.crypto.value}/100</dd><small>{details.crypto.source} · {formatEditionTime(details.crypto.observed_at ?? "")}</small>
        </div>}
        {details.vix && <div><dt>VIX · акции США</dt>
          <dd>{marketNumber.format(details.vix.value)}</dd><small>{details.vix.source} · {details.vix.observed_date}</small>
        </div>}
      </dl>}
      {details?.sectors?.length ? <div className="heatmap">{details.sectors.map(sector => <button
        key={sector.symbol} className={`heat heat--${sector.change_pct > 0 ? "up" : sector.change_pct < 0 ? "down" : "mild"}`}
        onClick={() => selectAsset(sector.symbol)}><b>{sector.label}</b><span>{percentage(sector.change_pct)}</span></button>)}</div>
        : <p className="edition-summary">{story.summary}</p>}
    </>}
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
  const pulse = stories.find(item => item.analysis?.edition === "MARKET_PULSE");
  const fear = stories.find(item => item.analysis?.edition === "FEAR_GREED");
  const spy = (pulse?.analysis?.edition_details as EditionDetails | undefined)?.quotes?.find(row => row.ticker === "^GSPC");
  const crypto = (fear?.analysis?.edition_details as EditionDetails | undefined)?.crypto;
  return <div className="group-overview">
    <button onClick={() => onOpen("MARKET_PULSE")}><span><b>Пульс рынка</b>
      <small>{spy && spy.value != null ? `S&P 500 ${percentage(spy.change_pct)} · ${spy.observed_date ?? ""}` :
        pulse ? `Выпуск · ${formatEditionTime(pulse.published_at)}` : "Индексы, доллар и сырьё"}</small></span><ChevronRight size={17}/></button>
    <button onClick={() => onOpen("FEAR_GREED")}><span><b>Индекс страха и жадности</b>
      <small>{crypto ? `Крипто ${crypto.value}/100 · ${crypto.source} · ${formatEditionTime(crypto.observed_at ?? "")}` :
        fear ? `Выпуск · ${formatEditionTime(fear.published_at)}` : "Криптоиндекс и VIX"}</small></span><ChevronRight size={17}/></button>
  </div>;
}

export function GroupEditionsScreen({ initData, initialEdition, preview, selectAsset, returnToNews }: {
  initData: string; initialEdition: string; preview: boolean;
  selectAsset: (symbol: string) => void; returnToNews: () => void;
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
  const groups = [...new Set(catalog.map(item => item.group))];
  return <section className="group-editions">
    <button className="text-action" onClick={returnToNews}>‹ К новостям</button>
    <h1>Публикации группы</h1>
    {catalog.length > 0 && <label className="group-edition-picker">Рубрика
      <select value={edition} onChange={event => selectEdition(event.target.value)}>
        {groups.map(group => <optgroup key={group} label={group}>
          {catalog.filter(item => item.group === group).map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </optgroup>)}
      </select>
    </label>}
    {stories.map(story => <EditionCard key={story.id} story={story} selectAsset={selectAsset}/>)}
    {preview ? <p className="empty-state">Архив группы доступен при открытии из Telegram.</p> :
      status === "loading" ? <p className="empty-state" role="status">Загружаем выпуски…</p> :
      status === "error" ? <button className="text-action" onClick={() => {
        if (stories.length) void older();
        else { setStatus("loading"); setRetry(value => value + 1); }
      }}>Повторить загрузку</button> :
      !stories.length ? <p className="empty-state">В архиве пока нет публикаций этой рубрики.</p> : null}
    {cursor && status === "ready" && <button className="text-action" onClick={() => void older()}>Показать более ранние выпуски</button>}
  </section>;
}
