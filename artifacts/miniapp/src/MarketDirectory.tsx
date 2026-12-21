import { Price, Skeleton } from "./Motion";
import { follow, latest, type Ticks } from "./live";
import { InstrumentLogo } from "./InstrumentLogo";
import { useEffect, useState } from "react";
import { ArrowDownRight, ArrowUpRight, ChevronLeft, ChevronRight, Search, Star } from "lucide-react";
import { getMarket, searchInstruments, type LiveQuote, type Instrument, type InstrumentCategory } from "./api";
import { formatQuote } from "./marketFormat";

type Category = InstrumentCategory;
type Filter = "all" | Category | "saved";

const instruments: (Instrument & { aliases: string })[] = [
  { symbol: "BTC-USD", name: "Bitcoin", category: "crypto", aliases: "BTC биткоин биткойн" },
  { symbol: "ETH-USD", name: "Ethereum", category: "crypto", aliases: "ETH эфириум эфир" },
  { symbol: "SOL-USD", name: "Solana", category: "crypto", aliases: "SOL солана" },
  { symbol: "AAPL", name: "Apple", category: "stocks", aliases: "эпл айфон" },
  { symbol: "NVDA", name: "NVIDIA", category: "stocks", aliases: "нвидиа нвидия" },
  { symbol: "TSLA", name: "Tesla", category: "stocks", aliases: "тесла" },
  { symbol: "MSFT", name: "Microsoft", category: "stocks", aliases: "майкрософт" },
  { symbol: "GOOGL", name: "Alphabet", category: "stocks", aliases: "Google гугл алфабет" },
  { symbol: "ANT", name: "Anthropic", exchange: "Nasdaq", category: "stocks", aliases: "антропик энтропик анфропик Claude клод NASDAQ:ANT" },
  { symbol: "AMZN", name: "Amazon", category: "stocks", aliases: "амазон" },
  { symbol: "SPY", name: "SPDR S&P 500", category: "funds", aliases: "ETF снп индекс" },
  { symbol: "QQQ", name: "Invesco Nasdaq-100", category: "funds", aliases: "ETF насдак индекс" },
  { symbol: "GLD", name: "SPDR Gold Shares", category: "funds", aliases: "ETF золото gold" },
  { symbol: "^GSPC", name: "S&P 500", category: "indices", aliases: "SPX SP500 S&P500 снп 500 индекс США" },
  { symbol: "^STI", name: "Straits Times Index", category: "indices", aliases: "SGX Сингапур индекс STI" },
  { symbol: "^NZ50", name: "S&P/NZX 50 Gross", category: "indices", aliases: "NZX Новая Зеландия NZ50" },
  { symbol: "^NDX", name: "Nasdaq-100", category: "indices", aliases: "NDX насдак" },
  { symbol: "^IXIC", name: "Nasdaq Composite", category: "indices", aliases: "насдак" },
  { symbol: "^DJI", name: "Dow Jones", category: "indices", aliases: "Доу Джонс" },
  { symbol: "^VIX", name: "CBOE Volatility Index", category: "indices", aliases: "индекс волатильности" },
  { symbol: "^RUT", name: "Russell 2000", category: "indices", aliases: "рассел" },
  { symbol: "^TNX", name: "Доходность 10-летних облигаций США", category: "indices", aliases: "US10Y" },
  { symbol: "EURUSD=X", name: "EUR/USD", category: "forex", aliases: "евро доллар EURUSD" },
  { symbol: "GBPUSD=X", name: "GBP/USD", category: "forex", aliases: "фунт доллар GBPUSD" },
  { symbol: "JPY=X", name: "USD/JPY", category: "forex", aliases: "доллар иена USDJPY" },
  { symbol: "GC=F", name: "Золото", category: "futures", aliases: "Gold XAU" },
  { symbol: "SI=F", name: "Серебро", category: "futures", aliases: "Silver XAG" },
  { symbol: "CL=F", name: "Нефть WTI", category: "futures", aliases: "Oil" },
  { symbol: "BZ=F", name: "Нефть Brent", category: "futures", aliases: "Oil" },
  { symbol: "ES=F", name: "E-mini S&P 500", category: "futures", aliases: "ES SPX SP500 S&P500" },
  { symbol: "NQ=F", name: "E-mini Nasdaq-100", category: "futures", aliases: "NQ" },
  ...extra("stocks", "AMD:Advanced Micro Devices|AVGO:Broadcom|META:Meta Platforms|NFLX:Netflix|ORCL:Oracle|CRM:Salesforce|ADBE:Adobe|INTC:Intel|JPM:JPMorgan Chase|BAC:Bank of America|GS:Goldman Sachs|V:Visa|MA:Mastercard|WMT:Walmart|COST:Costco|KO:Coca-Cola|PEP:PepsiCo|JNJ:Johnson & Johnson|LLY:Eli Lilly|XOM:Exxon Mobil|CVX:Chevron|CAT:Caterpillar|BA:Boeing|DIS:Disney|PLTR:Palantir|COIN:Coinbase"),
  ...extra("funds", "VOO:Vanguard S&P 500 ETF|IVV:iShares Core S&P 500 ETF|VTI:Vanguard Total Stock Market ETF|VT:Vanguard Total World Stock ETF|IWM:iShares Russell 2000 ETF|DIA:SPDR Dow Jones ETF|EEM:iShares Emerging Markets ETF|TLT:iShares 20+ Year Treasury Bond ETF|BND:Vanguard Total Bond Market ETF|XLK:Technology Select Sector SPDR|XLF:Financial Select Sector SPDR|XLE:Energy Select Sector SPDR|XLV:Health Care Select Sector SPDR|SLV:iShares Silver Trust|IBIT:iShares Bitcoin Trust"),
  ...extra("crypto", "XRP-USD:XRP|BNB-USD:BNB|ADA-USD:Cardano|DOGE-USD:Dogecoin|AVAX-USD:Avalanche|LINK-USD:Chainlink|TON-USD:Toncoin|TRX-USD:TRON"),
];

function extra(category: Category, list: string): (Instrument & { aliases: string })[] {
  return list.split("|").map(entry => {
    const [symbol, name] = entry.split(":");
    return { symbol, name, category, aliases: "" };
  });
}

const categories: { id: Filter; label: string }[] = [
  { id: "all", label: "Все" }, { id: "crypto", label: "Крипто" },
  { id: "stocks", label: "Акции" }, { id: "funds", label: "Фонды" },
  { id: "indices", label: "Индексы" }, { id: "forex", label: "Валюты" },
  { id: "futures", label: "Фьючерсы" },
  { id: "saved", label: "Избранное" },
];
export const findInstrument = (symbol: string) => instruments.find(item => item.symbol === symbol);

const overview = ["BTC-USD", "ETH-USD", "SOL-USD", "AAPL", "NVDA", "TSLA", "SPY", "QQQ", "GLD"];
const percent = new Intl.NumberFormat("ru-RU", {
  style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 2,
});
function dailyChange(quote?: LiveQuote) {
  return quote?.day_change_pct ?? quote?.change_pct;
}

function PriceChange({ value }: { value?: number | null }) {
  if (value == null) return <small>—</small>;
  return <small className={value > 0 ? "directory-gain" : value < 0 ? "directory-loss" : ""}>
    {percent.format(value / 100)}
  </small>;
}

export type DirectoryState = { query: string; filter: Filter; offset: number; decliners: boolean };

export function MarketDirectory({ ticks, onSymbols, memory, initData, preview, active, saved, canSave, onFavorite, onSelect, onAnalytics }: {
  ticks: Ticks;
  onSymbols: (symbols: string) => void;
  memory: { current: DirectoryState | null };
  initData: string;
  preview: boolean;
  active: boolean;
  saved: string[];
  canSave: boolean;
  onFavorite: (symbol: string, saved: boolean) => Promise<void>;
  onSelect: (symbol: string) => void;
  onAnalytics: () => void;
}) {
  const [query, setQuery] = useState(memory.current?.query ?? "");
  const [filter, setFilter] = useState<Filter>(memory.current?.filter ?? "all");
  const [offset, setOffset] = useState(memory.current?.offset ?? 0);
  const [decliners, setDecliners] = useState(memory.current?.decliners ?? false);
  useEffect(() => {
    memory.current = { query, filter, offset, decliners };
  }, [memory, query, filter, offset, decliners]);
  const [quotes, setQuotes] = useState<Record<string, LiveQuote>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [discovery, setDiscovery] = useState<{ key: string; items: Instrument[]; failed?: boolean }>({ key: "", items: [] });
  const term = query.trim().replace(/\s+/g, " ").toLocaleUpperCase("ru");
  const discoveryKey = `${filter}:${term}`;
  const matching = instruments.filter(item => {
    const matchesCategory = filter === "all" || filter === item.category || (filter === "saved" && saved.includes(item.symbol));
    return matchesCategory && `${item.symbol} ${item.name} ${item.aliases}`.toLocaleUpperCase("ru").includes(term);
  });
  const otherFavorites = filter === "saved"
    ? saved.filter(symbol => !instruments.some(item => item.symbol === symbol) && symbol.includes(term)) : [];
  const results = [
    ...matching,
    ...otherFavorites.map(symbol => ({ symbol, name: symbol, category: null })),
    ...(discovery.key === discoveryKey && filter !== "saved"
      ? discovery.items.filter(item => !matching.some(local => local.symbol === item.symbol)) : []),
  ];
  if (term) results.sort((a, b) => Number(b.symbol === term) - Number(a.symbol === term));
  if (!term && filter === "all") {
    results.sort((a, b) => Number(overview.includes(b.symbol)) - Number(overview.includes(a.symbol)));
  }
  const visible = results.slice(offset, offset + 9);
  const requested = !term && filter === "all" && offset === 0
    ? overview.join(",") : visible.map(item => item.symbol).join(",");
  useEffect(() => { if (active) onSymbols(requested); }, [active, requested, onSymbols]);
  const searching = term.length >= 2 && !preview && filter !== "saved" && discovery.key !== discoveryKey;
  const currentQuote = (symbol: string) => quotes[symbol] ? latest(quotes[symbol], ticks) : ticks[symbol];
  const leaders = overview.flatMap(symbol => {
    const change = dailyChange(currentQuote(symbol));
    return change != null && (decliners ? change < 0 : change > 0) ? [{ symbol, change }] : [];
  }).sort((a, b) => decliners ? a.change - b.change : b.change - a.change).slice(0, 4);

  useEffect(() => {
    if (preview || !active || term.length < 2 || filter === "saved") return;
    return follow(900_000, async signal => {
      try {
        const result = await searchInstruments(initData, term, filter === "all" ? "" : filter, signal);
        if (!signal.aborted) setDiscovery({ key: discoveryKey, items: result.instruments });
      } catch {
        if (!signal.aborted) setDiscovery(old => ({ key: discoveryKey, items: old.key === discoveryKey ? old.items : [], failed: true }));
      }
    }, 350);
  }, [active, discoveryKey, filter, initData, preview, term]);

  useEffect(() => {
    if (preview || !active || !requested) return;
    return follow(180_000, async signal => {
      const result = await getMarket(initData, requested.split(","), "1d", signal, "catalog");
      if (!signal.aborted) setQuotes(current => ({ ...current, ...Object.fromEntries(result.quotes.map(quote => [quote.symbol, quote])) }));
    }, 350);
  }, [active, initData, preview, requested]);

  async function toggle(symbol: string) {
    setBusy(true);
    setError("");
    try { await onFavorite(symbol, !saved.includes(symbol)); }
    catch { setError("Не удалось обновить избранное. Попробуйте ещё раз."); }
    finally { setBusy(false); }
  }

  return <div className="market-directory">
    <h1>Рынки</h1>
    <label className="directory-search">
      <Search size={20} aria-hidden="true" />
      <input type="search" placeholder="Например, Tesla или BTC" aria-label="Поиск актива" maxLength={60}
        value={query} onChange={event => { setQuery(event.target.value); setOffset(0); }} />
    </label>
    <div className="directory-filters" aria-label="Категории активов">
      {categories.map(category => <button key={category.id} aria-pressed={filter === category.id}
        onClick={() => { setFilter(category.id); setOffset(0); }}>{category.label}</button>)}
    </div>
    {!term && filter === "all" && <section className="directory-leaders">
      <div className="directory-heading"><h2>Движение за день</h2><button className="text-action" onClick={onAnalytics}>Карта секторов <ChevronRight size={14}/></button></div>
      <div className="directory-filters">
        <button aria-pressed={!decliners} onClick={() => setDecliners(false)}><ArrowUpRight size={16}/> Рост</button>
        <button aria-pressed={decliners} onClick={() => setDecliners(true)}><ArrowDownRight size={16}/> Падение</button>
      </div>
      {leaders.length ? <div className="directory-leader-grid">{leaders.map(item => <button key={item.symbol}
        onClick={() => onSelect(item.symbol)}><InstrumentLogo symbol={item.symbol} size={44}/><b>{item.symbol.replace("-USD", "")}</b><PriceChange value={item.change}/></button>)}</div>
        : <p className="directory-note">Лидеры появятся, когда доступны дневные изменения.</p>}
      <p className="directory-note">Среди активов в обзоре TRIADA</p>
    </section>}
    <section className="directory-results" aria-label="Результаты поиска">
      <h2>{term ? "Результаты поиска" : filter === "saved" ? "Избранное" : "Каталог активов"}</h2>
      {error && <p role="alert" className="directory-note">{error}</p>}
      {visible.map(item => {
        const quote = currentQuote(item.symbol);
        const favorite = saved.includes(item.symbol);
        const label = categories.find(category => category.id === item.category)?.label;
        return <div key={item.symbol} className="directory-row">
          <button className="directory-open" onClick={() => onSelect(item.symbol)}>
            <InstrumentLogo symbol={item.symbol} size={35}/>
            <span className="directory-name"><b>{item.name}</b><small>{item.symbol}{label && ` · ${label}`}{ "exchange" in item && item.exchange ? ` · ${item.exchange}` : ""}</small></span>
            <span className="directory-price"><b><Price>{formatQuote(quote?.price, item.symbol, quote?.currency)}</Price></b><PriceChange value={dailyChange(quote)}/></span>
          </button>
          <button className="directory-star" disabled={busy || !canSave} aria-pressed={favorite}
            aria-label={`Избранное: ${item.symbol}`} onClick={() => void toggle(item.symbol)}>
            <Star size={19} fill={favorite ? "currentColor" : "none"}/>
          </button>
        </div>;
      })}
      {!visible.length && !searching && <p className="directory-note" role="status">{filter === "saved" && !term ? "Добавьте актив звёздочкой в каталоге." : "В каталоге совпадений нет."}</p>}
      {searching && !visible.length && <Skeleton label="Ищем у поставщика данных"/>}
      {discovery.key === discoveryKey && discovery.failed && <p className="directory-note">Внешний поиск временно недоступен. Показаны совпадения из каталога TRIADA.</p>}
      {term && filter === "all" && !searching && !results.length && /^[A-Z0-9][A-Z0-9.^=-]{0,14}$/.test(term) &&
        <button className="text-action directory-direct" onClick={() => onSelect(term)}>Открыть тикер {term} <ChevronRight size={16}/></button>}
      {results.length > 9 && <div className="directory-pagination">
        <button className="text-action" disabled={!offset} onClick={() => setOffset(value => value - 9)}><ChevronLeft size={16}/>Назад</button>
        <span aria-live="polite">{offset + 1}–{Math.min(offset + 9, results.length)} из {results.length}</span>
        <button className="text-action" disabled={offset + 9 >= results.length} onClick={() => setOffset(value => value + 9)}>Далее<ChevronRight size={16}/></button>
      </div>}
    </section>
  </div>;
}
