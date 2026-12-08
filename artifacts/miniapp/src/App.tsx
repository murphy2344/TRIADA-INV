import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  BrainCircuit,
  BriefcaseBusiness,
  ChevronRight,
  CircleAlert,
  Clock3,
  Globe2,
  Home,
  LineChart,
  Newspaper,
  Search,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  UserRound,
  Zap,
} from "lucide-react";
import { initialiseTelegram, readLaunchTarget } from "./telegram";
import {
  createSession,
  getPersonalOverview,
  type PersonalOverview,
  type SessionUser,
} from "./api";

type PrimaryScreen = "home" | "markets" | "news" | "portfolio" | "ai";
type Screen = PrimaryScreen | "analytics" | "alerts" | "history";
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
  news: "News Intelligence",
  portfolio: "Портфель",
  ai: "AI Lab",
  analytics: "Market Analytics",
  alerts: "Алерты",
  history: "Track Record",
};

function parseLaunchTarget(target: string | null): Screen {
  if (!target) return "home";
  if (target.startsWith("asset_") || target.startsWith("chart_")) return "markets";
  if (target.startsWith("news_")) return "news";
  if (target.startsWith("track_")) return "history";
  return "home";
}

function TriangleLogo() {
  return <span className="triangle-logo" aria-label="TRIADA" />;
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

function Sparkline({ negative = false }: { negative?: boolean }) {
  const path = negative
    ? "M2 8 C18 4,25 9,39 12 S61 10,75 17 S96 18,118 25"
    : "M2 24 C15 20,26 26,39 17 S61 20,73 11 S96 14,118 4";
  return (
    <svg className="sparkline" viewBox="0 0 120 30" role="img" aria-label={negative ? "Снижение" : "Рост"}>
      <path d={path} className={negative ? "line-red" : "line-green"} />
    </svg>
  );
}

function MarketChart() {
  return (
    <div className="market-chart" aria-label="Демонстрационный график рынка">
      <div className="chart-grid" />
      <svg viewBox="0 0 360 150" preserveAspectRatio="none">
        <defs>
          <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#30d158" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#30d158" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path className="area" d="M0 126 C24 113 31 119 48 101 S76 111 92 88 S122 97 142 75 S175 81 194 59 S220 72 240 45 S276 53 294 29 S330 39 360 12 L360 150 L0 150 Z" />
        <path className="main-line" d="M0 126 C24 113 31 119 48 101 S76 111 92 88 S122 97 142 75 S175 81 194 59 S220 72 240 45 S276 53 294 29 S330 39 360 12" />
      </svg>
      <span className="chart-label chart-label--high">6 842</span>
      <span className="chart-label chart-label--low">6 755</span>
    </div>
  );
}

function HomeScreen({ open, overview }: { open: (screen: Screen) => void; overview: PersonalOverview | null }) {
  const liveWatchlist = overview?.watchlist ?? [];
  return (
    <>
      <section className="hero">
        <div>
          <span className="eyebrow"><span className="status-dot" /> США · сессия открыта</span>
          <h1>Рынок сегодня</h1>
          <p>Технологический сектор поддерживает рост, риск умеренный.</p>
        </div>
        <div className="risk-orb"><span>62</span><small>RISK</small></div>
      </section>

      <div className="quote-strip">
        {quotes.map((quote) => (
          <button className="quote-card" key={quote.symbol} onClick={() => open("markets")}>
            <div className="quote-top"><span className="symbol">{quote.symbol}</span><Change tone={quote.tone}>{quote.change}</Change></div>
            <strong>{quote.price}</strong>
            <small>{quote.name}</small>
            <Sparkline negative={quote.tone === "negative"} />
          </button>
        ))}
      </div>

      <section className="panel chart-panel">
        <div className="chart-heading">
          <div><span className="eyebrow">MARKET PERFORMANCE</span><strong>S&P 500</strong></div>
          <Change tone="positive"><TrendingUp size={14} /> +0.64%</Change>
        </div>
        <MarketChart />
        <div className="periods">{["1Д", "1Н", "1М", "3М", "1Г", "ВСЁ"].map((period, index) => <button className={index === 0 ? "active" : ""} key={period}>{period}</button>)}</div>
        <div className="data-footnote"><Clock3 size={12} /> Демо · данные для проверки интерфейса</div>
      </section>

      <section className="panel intelligence-card">
        <div className="agent-icon athena"><ShieldCheck size={19} /></div>
        <div className="intelligence-copy">
          <div className="agent-line"><span>ATHENA</span><span className="confidence">Уверенность 76%</span></div>
          <h3>Рынок сохраняет восходящий импульс</h3>
          <p>Ширина роста улучшается, но концентрация в мегакэпах остаётся ключевым риском. Следите за доходностями облигаций.</p>
          <div className="signal-row"><span>Настроение <b>позитивное</b></span><span>Режим <b>risk-on</b></span></div>
        </div>
      </section>

      <div className="shortcut-grid">
        <button className="shortcut" onClick={() => open("analytics")}><span className="shortcut-icon"><BarChart3 size={20} /></span><span><b>Аналитика</b><small>Секторы и heatmap</small></span><ChevronRight size={17} /></button>
        <button className="shortcut" onClick={() => open("alerts")}><span className="shortcut-icon"><Bell size={20} /></span><span><b>Алерты</b><small>3 активных правила</small></span><ChevronRight size={17} /></button>
      </div>

      <section>
        <SectionHeader title="Watchlist" action={<button className="text-action" onClick={() => open("markets")}>Все активы</button>} />
        <div className="list-panel">
          {liveWatchlist.length > 0 ? liveWatchlist.slice(0, 5).map((ticker) => (
            <button className="asset-row" key={ticker} onClick={() => open("markets")}>
              <span className="asset-logo">{ticker.slice(0, 1)}</span>
              <span className="asset-name"><b>{ticker}</b><small>Ваш watchlist</small></span>
              <span className="asset-price"><b>—</b><Change tone="neutral">Котировка не загружена</Change></span>
            </button>
          )) : [{ s: "AAPL", n: "Apple", p: "$284.31", c: "+1.18%", up: true }, { s: "NVDA", n: "NVIDIA", p: "$191.44", c: "+2.06%", up: true }, { s: "TSLA", n: "Tesla", p: "$446.10", c: "−0.72%", up: false }].map((item) => (
            <button className="asset-row" key={item.s} onClick={() => open("markets")}>
              <span className="asset-logo">{item.s.slice(0, 1)}</span>
              <span className="asset-name"><b>{item.s}</b><small>{item.n}</small></span>
              <Sparkline negative={!item.up} />
              <span className="asset-price"><b>{item.p}</b><Change tone={item.up ? "positive" : "negative"}>{item.c}</Change></span>
            </button>
          ))}
        </div>
      </section>

      <section>
        <SectionHeader title="Global News Radar" action={<button className="text-action" onClick={() => open("news")}>Все новости</button>} />
        <div className="news-card" onClick={() => open("news")} role="button" tabIndex={0}>
          <div className="news-meta"><span className="impact impact--high">ВЫСОКОЕ ВЛИЯНИЕ</span><span>12 мин</span></div>
          <h3>Доходности облигаций снижаются после данных по инфляции</h3>
          <p>Событие влияет на технологический сектор, доллар и золото.</p>
          <div className="ticker-row"><span>NDX</span><span>DXY</span><span>GC</span><span className="source">Reuters · demo</span></div>
        </div>
      </section>
    </>
  );
}

function MarketsScreen() {
  return (
    <>
      <label className="search-box"><Search size={18} /><input aria-label="Поиск актива" placeholder="Тикер, компания или актив" /></label>
      <section className="asset-hero">
        <div className="asset-title"><span className="asset-logo asset-logo--large">A</span><div><h1>Apple</h1><p>AAPL · NASDAQ · USD</p></div></div>
        <button className="round-action"><Bell size={19} /></button>
        <div className="asset-quote"><strong>$284.31</strong><Change tone="positive"><TrendingUp size={15} /> +$3.31 · 1.18%</Change></div>
        <p className="freshness"><Clock3 size={13} /> Демо-данные интерфейса · не рыночная котировка</p>
      </section>
      <section className="panel chart-panel asset-chart"><MarketChart /><div className="periods">{["1Д", "1Н", "1М", "3М", "1Г", "ВСЁ"].map((p, i) => <button className={i === 1 ? "active" : ""} key={p}>{p}</button>)}</div></section>
      <div className="metric-grid">
        {[['Капитализация', '$4.23T'], ['P/E', '38.6'], ['52 недели', '$164–288'], ['Объём', '48.2M']].map(([label, value]) => <div className="metric" key={label}><small>{label}</small><strong>{value}</strong></div>)}
      </div>
      <section className="panel thesis-card"><span className="eyebrow">INVESTMENT CONTEXT</span><h3>Качество бизнеса высокое, оценка напряжённая</h3><div className="thesis-line"><span><Target size={16} /> Катализатор</span><p>Рост сервисной выручки и обновление продуктового цикла.</p></div><div className="thesis-line"><span><CircleAlert size={16} /> Риск</span><p>Сжатие мультипликатора при росте долгосрочных ставок.</p></div></section>
      <div className="tab-bar"><button className="active">Обзор</button><button>Тех.</button><button>Фундаментал</button><button>Peers</button></div>
    </>
  );
}

function NewsScreen() {
  const stories = [
    { impact: "КРИТИЧЕСКОЕ", tone: "high", time: "12 мин", title: "Инфляция замедляется сильнее ожиданий", body: "Рынок переоценивает траекторию ставок. Позитивно для duration-активов, давление на доллар.", tickers: ["NDX", "TLT", "DXY"] },
    { impact: "СРЕДНЕЕ", tone: "medium", time: "34 мин", title: "Полупроводниковый сектор расширяет рост", body: "Спрос на AI-инфраструктуру остаётся основным катализатором, оценки повышают риск волатильности.", tickers: ["NVDA", "AMD", "SOXX"] },
    { impact: "НАБЛЮДЕНИЕ", tone: "low", time: "1 ч", title: "Нефть стабилизируется перед данными по запасам", body: "Баланс предложения и спроса пока не даёт подтверждённого направленного сигнала.", tickers: ["CL", "XLE"] },
  ];
  return <><div className="filter-row"><button className="active">Для вас</button><button>Рынки</button><button>Watchlist</button><button>Портфель</button></div><div className="event-timeline">{stories.map((story) => <article className="event-card" key={story.title}><div className="timeline-dot" /><div className="news-meta"><span className={`impact impact--${story.tone}`}>{story.impact}</span><span>{story.time}</span></div><h2>{story.title}</h2><p>{story.body}</p><div className="ticker-row">{story.tickers.map(t => <span key={t}>{t}</span>)}<span className="source">Источник · demo</span></div><button className="event-more">Механизм влияния <ChevronRight size={16} /></button></article>)}</div></>;
}

function PortfolioScreen({ overview }: { overview: PersonalOverview | null }) {
  if (overview) {
    return <><section className="portfolio-total"><span className="eyebrow">ВАШ ПОРТФЕЛЬ</span><h1>{overview.portfolio.length}</h1><p>позиций · данные Neon/Failover storage</p></section><section><SectionHeader title="Позиции" /><div className="list-panel">{overview.portfolio.length === 0 ? <div className="empty-state">Портфель пока пуст</div> : overview.portfolio.map(x => <div className="asset-row" key={x.ticker}><span className="asset-logo">{x.ticker[0]}</span><span className="asset-name"><b>{x.ticker}</b><small>{x.quantity} шт.</small></span><span className="asset-price"><b>${Number(x.avg_price).toFixed(2)}</b><Change tone="neutral">средняя цена</Change></span></div>)}</div></section><section className="panel explainer"><Clock3 size={20}/><div><b>Текущая оценка появится после подключения quotes API</b><p>TRIADA не подставляет среднюю цену вместо рыночной и не показывает выдуманный P&amp;L.</p></div></section></>;
  }
  return <><section className="portfolio-total"><span className="eyebrow">СТОИМОСТЬ ПОРТФЕЛЯ</span><h1>$24 680.42</h1><Change tone="positive"><TrendingUp size={15} /> +$1 284.10 · 5.49%</Change><p>Демонстрационный портфель</p></section><section className="panel allocation"><SectionHeader title="Распределение" /><div className="allocation-bar"><span style={{ width: '48%' }} /><span style={{ width: '29%' }} /><span style={{ width: '15%' }} /><span style={{ width: '8%' }} /></div><div className="legend"><span><i className="blue" />Технологии 48%</span><span><i className="purple" />ETF 29%</span><span><i className="gold" />Золото 15%</span><span><i className="grey" />Cash 8%</span></div></section><section><SectionHeader title="Позиции" /><div className="list-panel">{[{s:'AAPL',n:'12 акций',p:'$3 411.72',c:'+8.4%',up:true},{s:'NVDA',n:'18 акций',p:'$3 445.92',c:'+12.6%',up:true},{s:'TLT',n:'26 акций',p:'$2 348.84',c:'−2.1%',up:false}].map(x => <div className="asset-row" key={x.s}><span className="asset-logo">{x.s[0]}</span><span className="asset-name"><b>{x.s}</b><small>{x.n}</small></span><span className="asset-price"><b>{x.p}</b><Change tone={x.up?'positive':'negative'}>{x.c}</Change></span></div>)}</div></section><section className="panel risk-card"><div><span className="eyebrow">PORTFOLIO RISK</span><h3>Умеренный</h3><p>Технологии формируют почти половину экспозиции.</p></div><div className="risk-score">58<small>/100</small></div></section></>;
}

function AiScreen({ open }: { open: (screen: Screen) => void }) {
  const agents = [{name:'Apollo',role:'Первичный анализ',icon:Activity,cls:'apollo'},{name:'Athena',role:'Критик и риск',icon:ShieldCheck,cls:'athena'},{name:'Hermes',role:'Синтез и доставка',icon:Zap,cls:'hermes'}];
  return <><section className="ai-hero"><div className="ai-mark"><Sparkles size={26} /></div><span className="eyebrow">TRIADA AI COUNCIL</span><h1>Исследуйте рынок глубже</h1><p>Факты, контраргументы, сценарии и риски в одном аналитическом процессе.</p></section><div className="agent-grid">{agents.map(({name,role,icon:Icon,cls}) => <div className="agent-card" key={name}><span className={`agent-icon ${cls}`}><Icon size={20} /></span><b>{name}</b><small>{role}</small></div>)}</div><section className="research-box"><textarea aria-label="Запрос к AI Lab" placeholder="Например: разберите влияние снижения ставок на мой портфель…" /><button><Bot size={18} /> Начать исследование</button></section><section className="panel recent-research"><SectionHeader title="Последние исследования" /><div className="research-row"><span className="research-icon"><Globe2 size={18}/></span><span><b>Сценарии для технологического сектора</b><small>Сегодня · 3 источника</small></span><ChevronRight size={17}/></div><button className="research-row" onClick={() => open("history")}><span className="research-icon"><Target size={18}/></span><span><b>Track Record рекомендаций</b><small>История и методология</small></span><ChevronRight size={17}/></button></section></>;
}

function AnalyticsScreen() {
  const sectors = [{n:'Technology',v:'+1.8',c:'hot'},{n:'Communication',v:'+1.2',c:'up'},{n:'Financials',v:'+0.5',c:'mild'},{n:'Healthcare',v:'−0.2',c:'down'},{n:'Energy',v:'−1.1',c:'cold'},{n:'Utilities',v:'−0.4',c:'down'}];
  return <><section className="panel"><span className="eyebrow">SECTOR HEATMAP</span><div className="heatmap">{sectors.map(s=><div className={`heat heat--${s.c}`} key={s.n}><b>{s.n}</b><span>{s.v}%</span></div>)}</div><div className="data-footnote"><Clock3 size={12}/> Демо-данные интерфейса</div></section><div className="metric-grid">{[['Breadth','68%'],['VIX','14.8'],['Fear & Greed','64'],['Regime','Risk-on']].map(([l,v])=><div className="metric" key={l}><small>{l}</small><strong>{v}</strong></div>)}</div></>;
}

function AlertsScreen({ overview }: { overview: PersonalOverview | null }) {
  const alerts = overview?.alerts;
  return <><button className="primary-button"><Bell size={18}/> Создать алерт</button><div className="list-panel alerts-list">{alerts ? (alerts.length === 0 ? <div className="empty-state">Активных алертов нет</div> : alerts.map(a=><div className="alert-row" key={a.id}><span className="alert-symbol"><Bell size={17}/></span><span><b>{a.ticker} · {a.alert_type}</b><small>{a.target_price != null ? `${a.direction === 'above' ? 'Выше' : 'Ниже'} $${a.target_price}` : 'Smart alert'}</small></span><span className="toggle active" aria-label="Активен" /></div>)) : [{title:'AAPL выше $290',sub:'Цена · Однократно'},{title:'NVDA: резкое изменение',sub:'Smart alert · Всегда'},{title:'Новости по ставке ФРС',sub:'Событие · Высокая важность'}].map(a=><div className="alert-row" key={a.title}><span className="alert-symbol"><Bell size={17}/></span><span><b>{a.title}</b><small>{a.sub}</small></span><span className="toggle active" aria-label="Активен" /></div>)}</div><section className="panel explainer"><ShieldCheck size={20}/><div><b>Каждый алерт объясняет причину</b><p>Уведомление придёт в Telegram с источником, временем и условием срабатывания.</p></div></section></>;
}

function HistoryScreen() {
  return <><section className="track-summary"><div><span className="eyebrow">ПРОВЕРЕННЫЕ СИГНАЛЫ</span><strong>61.3%</strong><small>103 верных · 65 неверных</small></div><div><span className="eyebrow">ОЖИДАЮТ ОЦЕНКИ</span><strong>217</strong><small>не включены в точность</small></div></section><p className="method-note">Исторический срез 12–16 ноября 2026 года. Небольшая методологически неполная выборка — не доказательство прогнозного преимущества.</p><div className="filter-row"><button className="active">Все</button><button>Открытые</button><button>Проверенные</button></div><div className="track-list">{[{s:'AAPL',d:'LONG',r:'+2.4%',state:'Верно',up:true},{s:'DXY',d:'SHORT',r:'−0.8%',state:'Неверно',up:false},{s:'NVDA',d:'LONG',r:'—',state:'Открыта',up:null}].map(x=><div className="track-row" key={x.s}><span className="asset-logo">{x.s[0]}</span><span><b>{x.s} · {x.d}</b><small>Горизонт и исходный контекст сохранены</small></span><span className="asset-price"><b>{x.r}</b><Change tone={x.up===null?'neutral':x.up?'positive':'negative'}>{x.state}</Change></span></div>)}</div></>;
}

function LockedScreen({ invalid = false }: { invalid?: boolean }) {
  return <main className="locked"><TriangleLogo/><h1>{invalid ? "Не удалось подтвердить сессию" : "Откройте TRIADA-INV в Telegram"}</h1><p>{invalid ? "Закройте Mini App и откройте его заново через бота TRIADA-INV." : "Авторизация и доступ к персональным данным выполняются только через защищённый запуск Mini App."}</p><ShieldCheck size={22}/></main>;
}

function LoadingScreen() {
  return <main className="locked"><TriangleLogo/><h1>Проверяем защищённую сессию</h1><p>Telegram initData подтверждается на сервере TRIADA-INV.</p><span className="loading-ring" /></main>;
}

function App() {
  const webApp = useMemo(() => initialiseTelegram(), []);
  const preview = import.meta.env.DEV || new URLSearchParams(window.location.search).get("preview") === "1";
  const demoData = true;
  const [screen, setScreen] = useState<Screen>(() => parseLaunchTarget(readLaunchTarget(webApp)));
  const [sessionUser, setSessionUser] = useState<SessionUser | null>(null);
  const [overview, setOverview] = useState<PersonalOverview | null>(null);
  const [authStatus, setAuthStatus] = useState<"loading" | "ready" | "failed">(
    preview ? "ready" : "loading",
  );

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
        getPersonalOverview(webApp.initData, controller.signal)
          .then(setOverview)
          .catch((error: unknown) => {
            if (error instanceof DOMException && error.name === "AbortError") return;
            setOverview(null);
          });
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setAuthStatus("failed");
      });
    return () => controller.abort();
  }, [preview, webApp]);

  useEffect(() => { window.scrollTo({ top: 0, behavior: "smooth" }); }, [screen]);

  if (!webApp?.initData && !preview) return <LockedScreen />;
  if (authStatus === "loading") return <LoadingScreen />;
  if (authStatus === "failed") return <LockedScreen invalid />;

  const open = (next: Screen) => setScreen(next);
  const primary = nav.some(item => item.id === screen) ? screen as PrimaryScreen : null;
  const name = sessionUser?.first_name;

  return (
    <div className="app-shell">
      {demoData && <div className="demo-banner">ДЕМО-РЕЖИМ · ЦИФРЫ НЕ ЯВЛЯЮТСЯ РЫНОЧНЫМИ ДАННЫМИ</div>}
      <header className="topbar">
        <button className="brand" onClick={() => open("home")}><TriangleLogo/><span>TRIADA<small>INV</small></span></button>
        <span className="screen-title">{screenTitles[screen]}</span>
        <div className="top-actions"><button onClick={() => open("alerts")} aria-label="Алерты"><Bell size={19}/><i /></button><button aria-label="Профиль">{name ? name[0].toUpperCase() : <UserRound size={18}/>}</button></div>
      </header>
      <main className="content">
        {screen === "home" && <HomeScreen open={open} overview={overview}/>}
        {screen === "markets" && <MarketsScreen/>}
        {screen === "news" && <NewsScreen/>}
        {screen === "portfolio" && <PortfolioScreen overview={overview}/>}
        {screen === "ai" && <AiScreen open={open}/>}
        {screen === "analytics" && <AnalyticsScreen/>}
        {screen === "alerts" && <AlertsScreen overview={overview}/>}
        {screen === "history" && <HistoryScreen/>}
      </main>
      <nav className="bottom-nav" aria-label="Основная навигация">{nav.map(({id,label,icon:Icon})=><button className={primary===id?'active':''} onClick={()=>open(id)} key={id}><Icon size={20}/><span>{label}</span></button>)}</nav>
    </div>
  );
}

export default App;
