import { useEffect, useState } from "react";
import { ArrowDownRight, ArrowUpRight, ChevronRight, Search, Star } from "lucide-react";
import { getMarket, type LiveQuote } from "./api";

type Category = "crypto" | "stocks" | "funds";
type Filter = "all" | Category | "saved";
type Instrument = { symbol: string; name: string; category: Category; aliases: string };

const instruments: Instrument[] = [
  { symbol: "BTC-USD", name: "Bitcoin", category: "crypto", aliases: "BTC биткоин биткойн" },
  { symbol: "ETH-USD", name: "Ethereum", category: "crypto", aliases: "ETH эфириум эфир" },
  { symbol: "SOL-USD", name: "Solana", category: "crypto", aliases: "SOL солана" },
  { symbol: "AAPL", name: "Apple", category: "stocks", aliases: "эпл айфон" },
  { symbol: "NVDA", name: "NVIDIA", category: "stocks", aliases: "нвидиа нвидия" },
  { symbol: "TSLA", name: "Tesla", category: "stocks", aliases: "тесла" },
  { symbol: "MSFT", name: "Microsoft", category: "stocks", aliases: "майкрософт" },
  { symbol: "GOOGL", name: "Alphabet", category: "stocks", aliases: "Google гугл алфабет" },
  { symbol: "AMZN", name: "Amazon", category: "stocks", aliases: "амазон" },
  { symbol: "SPY", name: "SPDR S&P 500", category: "funds", aliases: "ETF снп индекс" },
  { symbol: "QQQ", name: "Invesco Nasdaq-100", category: "funds", aliases: "ETF насдак индекс" },
  { symbol: "GLD", name: "SPDR Gold Shares", category: "funds", aliases: "ETF золото gold" },
];

const categories: { id: Filter; label: string }[] = [
  { id: "all", label: "Все" }, { id: "crypto", label: "Крипто" },
  { id: "stocks", label: "Акции" }, { id: "funds", label: "Фонды" },
  { id: "saved", label: "Избранное" },
];
const overview = ["BTC-USD", "ETH-USD", "SOL-USD", "AAPL", "NVDA", "TSLA", "SPY", "QQQ", "GLD"];
const percent = new Intl.NumberFormat("ru-RU", {
  style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 2,
});
const dollars = new Intl.NumberFormat("ru-RU", {
  style: "currency", currency: "USD", maximumFractionDigits: 4,
});
const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });

function dailyChange(quote?: LiveQuote) {
  return quote?.day_change_pct ?? quote?.change_pct;
}

function PriceChange({ value }: { value?: number | null }) {
  if (value == null) return <small>—</small>;
  return <small className={value > 0 ? "directory-gain" : value < 0 ? "directory-loss" : ""}>
    {percent.format(value / 100)}
  </small>;
}

export function MarketDirectory({ initData, preview, active, saved, canSave, onFavorite, onSelect, onAnalytics }: {
  initData: string;
  preview: boolean;
  active: boolean;
  saved: string[];
  canSave: boolean;
  onFavorite: (symbol: string, saved: boolean) => Promise<void>;
  onSelect: (symbol: string) => void;
  onAnalytics: () => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [offset, setOffset] = useState(0);
  const [decliners, setDecliners] = useState(false);
  const [quotes, setQuotes] = useState<Record<string, LiveQuote>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const term = query.trim().toLocaleUpperCase("ru");
  const matching = instruments.filter(item => {
    const matchesCategory = filter === "all" || filter === item.category || (filter === "saved" && saved.includes(item.symbol));
    return matchesCategory && `${item.symbol} ${item.name} ${item.aliases}`.toLocaleUpperCase("ru").includes(term);
  });
  const otherFavorites = filter === "saved"
    ? saved.filter(symbol => !instruments.some(item => item.symbol === symbol) && symbol.includes(term)) : [];
  const results = [...matching, ...otherFavorites.map(symbol => ({ symbol, name: symbol, category: null }))];
  if (!term && filter === "all") {
    results.sort((a, b) => Number(overview.includes(b.symbol)) - Number(overview.includes(a.symbol)));
  }
  const visible = results.slice(offset, offset + 9);
  const requested = !term && filter === "all" && offset === 0
    ? overview.join(",") : visible.map(item => item.symbol).join(",");
  const leaders = overview.flatMap(symbol => {
    const change = dailyChange(quotes[symbol]);
    return change != null && (decliners ? change < 0 : change > 0) ? [{ symbol, change }] : [];
  }).sort((a, b) => decliners ? a.change - b.change : b.change - a.change).slice(0, 4);

  useEffect(() => {
    if (preview || !active || !requested) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      getMarket(initData, requested.split(","), "1d", controller.signal, "catalog").then(result => {
        if (controller.signal.aborted) return;
        setQuotes(current => ({ ...current, ...Object.fromEntries(result.quotes.map(quote => [quote.symbol, quote])) }));
      }).catch(() => undefined);
    }, 350);
    return () => { window.clearTimeout(timer); controller.abort(); };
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
        onClick={() => onSelect(item.symbol)}><b>{item.symbol.replace("-USD", "")}</b><PriceChange value={item.change}/></button>)}</div>
        : <p className="directory-note">Лидеры появятся, когда доступны дневные изменения.</p>}
      <p className="directory-note">Среди активов в обзоре TRIADA</p>
    </section>}
    <section className="directory-results" aria-label="Результаты поиска">
      <h2>{term ? "Результаты поиска" : filter === "saved" ? "Избранное" : "Каталог активов"}</h2>
      {error && <p role="alert" className="directory-note">{error}</p>}
      {visible.map(item => {
        const quote = quotes[item.symbol];
        const favorite = saved.includes(item.symbol);
        const label = categories.find(category => category.id === item.category)?.label;
        return <div key={item.symbol} className="directory-row">
          <button className="directory-open" onClick={() => onSelect(item.symbol)}>
            <span className={`directory-mark directory-mark--${item.category ?? "saved"}`}>{item.symbol.slice(0, 2)}</span>
            <span className="directory-name"><b>{item.name}</b><small>{item.symbol}{label && ` · ${label}`}</small></span>
            <span className="directory-price"><b>{quote ? (item.category ? dollars : decimal).format(quote.price) : "—"}</b><PriceChange value={dailyChange(quote)}/></span>
          </button>
          <button className="directory-star" disabled={busy || !canSave} aria-pressed={favorite}
            aria-label={`Избранное: ${item.symbol}`} onClick={() => void toggle(item.symbol)}>
            <Star size={19} fill={favorite ? "currentColor" : "none"}/>
          </button>
        </div>;
      })}
      {!visible.length && <p className="directory-note" role="status">{filter === "saved" && !term ? "Добавьте актив звёздочкой в каталоге." : "В каталоге совпадений нет."}</p>}
      {term && filter === "all" && !matching.length && /^[A-Z0-9][A-Z0-9.^=-]{0,14}$/.test(term) &&
        <button className="text-action directory-direct" onClick={() => onSelect(term)}>Открыть тикер {term} <ChevronRight size={16}/></button>}
      {results.length > 9 && <div className="directory-pagination">
        <button className="text-action" disabled={!offset} onClick={() => setOffset(value => value - 9)}>Назад</button>
        <span>{offset + 1}–{Math.min(offset + 9, results.length)} из {results.length}</span>
        <button className="text-action" disabled={offset + 9 >= results.length} onClick={() => setOffset(value => value + 9)}>Далее</button>
      </div>}
    </section>
  </div>;
}
