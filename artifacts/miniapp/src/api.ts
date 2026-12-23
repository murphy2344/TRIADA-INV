export interface SessionUser {
  id: number;
  first_name: string;
  last_name?: string;
  username?: string;
  language_code?: string;
  is_premium?: boolean;
}

interface SessionResponse {
  ok: boolean;
  user?: SessionUser;
  error?: string;
}

const API_BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "");

function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export interface PortfolioPosition {
  ticker: string;
  quantity: number;
  avg_price: number;
}

export interface UserAlert {
  id: number;
  ticker: string;
  alert_type: string;
  target_price?: number | null;
  direction?: string | null;
  params?: Record<string, unknown>;
}

export interface PersonalOverview {
  as_of: string;
  portfolio: PortfolioPosition[];
  watchlist: string[];
  alerts: UserAlert[];
  truncated: { portfolio: boolean; watchlist: boolean; alerts: boolean };
}

export interface LiveQuote {
  symbol: string;
  price: number;
  change_pct: number | null;
  day_change_pct?: number | null;
  history: number[];
  observed_at?: string | null;
  currency?: string;
  source?: string;
}

export interface AssetDetail extends LiveQuote {
  bars?: PriceBar[];
  interval?: string;
  chart_note?: string;
  session?: {
    date: string; close: number; previous_close: number | null;
    open: number | null; high: number | null; low: number | null; volume: number | null;
  } | null;
  average_volume?: number | null;
  eps?: number | null;
  name: string;
  exchange: string;
  currency: string;
  instrument_type?: string;
  market_cap: number | null;
  trailing_pe: number | null;
  forward_pe: number | null;
  fifty_two_week_low: number | null;
  fifty_two_week_high: number | null;
  volume: number | null;
  sector: string;
  industry: string;
  beta: number | null;
  recommendation: string;
  target_mean_price: number | null;
}

export interface PriceBar {
  time: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number;
  volume: number | null;
}

export interface NewsStory {
  id: string;
  title: string;
  source: string;
  url: string;
  summary: string;
  published_at: string;
  delivered_at?: string;
  source_count: number;
  status: string;
  analysis?: Record<string, unknown> | null;
}

export interface SectorPerformance {
  symbol: string;
  name: string;
  price: number;
  change_pct: number;
  week_change_pct?: number | null;
  observed_at?: string | null;
  source?: string | null;
  observation_kind?: "daily_bar" | "fallback_quote";
  observation_status?: "available" | "stale" | "unknown";
  last_completed_session?: string | null;
}

export interface TrackRecordItem {
  id: number;
  ticker: string;
  subject: string;
  recommendation: string;
  quality?: "review" | "expired" | "scored" | "pending";
  quote_end?: string | null;
  quote_identity?: string | null;
  price_at_post?: number | null;
  price_after?: number | null;
  pnl_percent?: number | null;
  max_drawdown_percent?: number | null;
  checked: boolean;
  correct?: boolean | null;
  confidence?: number | null;
  source: string;
  horizon_hours?: number | null;
  posted_at: string;
  evaluated_at?: string | null;
  category: string;
  benchmark_symbol?: string | null;
  benchmark_start?: string | null;
  benchmark_pnl_percent?: number | null;
  matched_excess_percent?: number | null;
  round_trip_cost_bps?: number | null;
  net_pnl_percent?: number | null;
}

export interface TrackRecordData {
  stats: { total: number; correct: number; accuracy_pct: number | null; avg_pnl: number; recorded: number; pending: number; legacy?: number; excluded?: number;
    evidence?: { median_net: number | null; positive: number; n: number; stress: number | null; groups: {label: string; n: number; hit: number; net_count: number; net: number | null}[] };
    net_count?: number; avg_net_pct?: number | null; benchmark_count?: number; avg_excess_pct?: number | null;
    calibration?: { range: string; count: number; mean_confidence_pct: number; hit_rate_pct: number }[];
  };
  categories: Array<{ category: string; count: number; correct: number; accuracy_pct: number; avg_pnl: number }>;
  records: TrackRecordItem[];
}

async function apiRequest<T>(path: string, initData: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Telegram-Init-Data", initData);
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(apiUrl(path), { ...init, headers, credentials: "same-origin" });
  const payload = await response.json() as T & { ok?: boolean; error?: string };
  if (!response.ok || payload.ok === false) throw new Error(payload.error ?? "miniapp_request_failed");
  return payload;
}

export async function createSession(
  initData: string,
  signal?: AbortSignal,
): Promise<SessionUser> {
  const response = await fetch(apiUrl("/api/miniapp/session"), {
    method: "POST",
    headers: { "X-Telegram-Init-Data": initData },
    credentials: "same-origin",
    signal,
  });
  const payload = (await response.json()) as SessionResponse;
  if (!response.ok || !payload.ok || !payload.user) {
    throw new Error(payload.error ?? "miniapp_auth_failed");
  }
  return payload.user;
}

export async function getPersonalOverview(
  initData: string,
  signal?: AbortSignal,
): Promise<PersonalOverview> {
  const response = await fetch(apiUrl("/api/miniapp/overview"), {
    headers: { "X-Telegram-Init-Data": initData },
    credentials: "same-origin",
    signal,
  });
  const payload = (await response.json()) as PersonalOverview & {
    ok: boolean;
    error?: string;
  };
  if (!response.ok || !payload.ok) {
    throw new Error(payload.error ?? "miniapp_overview_failed");
  }
  return payload;
}

export async function getMarket(initData: string, symbols: string[] = [], period = "5d", signal?: AbortSignal, view?: "catalog") {
  const params = new URLSearchParams({ period });
  if (symbols.length) params.set("symbols", symbols.join(","));
  if (view) params.set("view", view);
  return apiRequest<{ ok: true; as_of: string; quotes: LiveQuote[] }>(`/api/miniapp/market?${params}`, initData, { signal });
}

export function updateWatchlist(initData: string, ticker: string, saved: boolean) {
  return apiRequest<{ ok: true; ticker: string; saved: boolean }>("/api/miniapp/watchlist", initData, {
    method: "POST", body: JSON.stringify({ ticker, saved }),
  });
}

export type InstrumentCategory = "crypto" | "stocks" | "funds" | "indices" | "forex" | "futures";
export type Instrument = { symbol: string; name: string; category: InstrumentCategory; exchange?: string };
export type TerminalSection = "context" | "technical" | "reports" | "peers" | "analysts" | "calendar";
export type Filing = { form: string; filed: string; period: string; url: string };
export type Statement = Filing & {
  annual: boolean;
  currency: string;
  revenue: number | null;
  net_income: number | null;
  gross_profit?: number | null;
  operating_income?: number | null;
  eps: number | null;
};
export interface TerminalData {
  source?: string | null;
  observed_at?: string;
  currency?: string | null;
  ratings?: boolean;
  metrics?: Record<string, number | null>;
  earnings?: { date: string; estimate: number | null; actual: number | null; surprise_pct: number | null }[];
  filings?: Filing[];
  statements?: Statement[];
  peers?: { symbol: string; name: string; pe_ratio: number | null }[];
  events?: { date: string; name: string; source?: string }[];
  benchmark?: string;
  gauges?: string[];
  funds?: string[];
  quotes?: LiveQuote[];
}

export function searchInstruments(initData: string, query: string, category: InstrumentCategory | "", signal: AbortSignal) {
  const params = new URLSearchParams({ q: query, category });
  return apiRequest<{ instruments: Instrument[] }>(`/api/miniapp/instruments?${params}`, initData, { signal });
}

export function getTerminalSection(initData: string, ticker: string, section: TerminalSection, signal: AbortSignal) {
  return apiRequest<TerminalData>(`/api/miniapp/terminal/${section}/${encodeURIComponent(ticker)}`, initData, { signal });
}

export function getChartHistory(initData: string, ticker: string, interval: string, period: string, signal: AbortSignal) {
  const params = new URLSearchParams({ interval });
  if (period) params.set("period", period);
  return apiRequest<{ bars: PriceBar[]; interval: string; source: string | null }>(
    `/api/miniapp/chart-history/${encodeURIComponent(ticker)}?${params}`, initData, { signal },
  );
}

export async function getAsset(initData: string, ticker: string, period = "1mo", signal?: AbortSignal) {
  return apiRequest<{ ok: true; as_of: string; asset: AssetDetail }>(`/api/miniapp/asset/${encodeURIComponent(ticker)}?period=${encodeURIComponent(period)}`, initData, { signal });
}

export function getNews(initData: string, signal?: AbortSignal, before?: string) {
  const params = new URLSearchParams({ order: "delivered" });
  if (before) params.set("before", before);
  return apiRequest<{ as_of: string; stories: NewsStory[]; next_cursor?: string | null; revision?: string }>(
    `/api/miniapp/news?${params}`, initData, { signal },
  );
}

export function waitForNews(initData: string, since: string, signal: AbortSignal) {
  return apiRequest<{ revision: string; changed: boolean }>(
    `/api/miniapp/news/updates?since=${encodeURIComponent(since)}`, initData, { signal },
  );
}

export interface GroupEdition {
  id: string;
  group: string;
  title: string;
}

export function getGroupEditions(initData: string, signal?: AbortSignal, edition?: string, before?: string) {
  const params = new URLSearchParams();
  if (edition) params.set("edition", edition);
  if (before) params.set("before", before);
  const query = params.size ? `?${params}` : "";
  return apiRequest<{ stories: NewsStory[]; editions: GroupEdition[]; next_cursor: string | null }>(
    `/api/miniapp/group-editions${query}`, initData, { signal },
  );
}


export type ExchangeSession = {
  open: string;
  close: string;
  break_start: string | null;
  break_end: string | null;
};
export type ExchangeWindows = {
  code: string;
  name: string;
  symbol: string;
  sessions: ExchangeSession[];
};

export function getExchangeSessions(initData: string, signal: AbortSignal) {
  return apiRequest<{ exchanges: ExchangeWindows[] }>("/api/miniapp/exchange-sessions", initData, { signal });
}

export async function getAnalytics(initData: string, signal?: AbortSignal) {
  return apiRequest<{ ok: true; as_of: string; sectors: SectorPerformance[] }>("/api/miniapp/analytics", initData, { signal });
}

export async function getTrackRecord(initData: string, signal?: AbortSignal) {
  return apiRequest<{ ok: true; as_of: string } & TrackRecordData>("/api/miniapp/track-record", initData, { signal });
}

export async function runResearch(initData: string, signal?: AbortSignal) {
  return apiRequest<{ ok: true; as_of: string; query: string; ideas?: Array<Record<string, unknown>>; analyzed?: number; error?: string }>("/api/miniapp/research", initData, { method: "POST", body: "{}", signal });
}

export async function createAlert(initData: string, ticker: string, targetPrice: number, direction: "above" | "below") {
  return apiRequest<{ ok: true; alerts: UserAlert[] }>("/api/miniapp/alerts", initData, { method: "POST", body: JSON.stringify({ ticker, target_price: targetPrice, direction }) });
}

export async function deleteAlert(initData: string, alertId: number) {
  return apiRequest<{ ok: true; alerts: UserAlert[] }>(`/api/miniapp/alerts/${alertId}`, initData, { method: "DELETE" });
}

export type MarketMoodData = {
  label: string;
  date: string | null;
  spy: { change_pct: number } | null;
  vix: { change_pct: number } | null;
  sectors: { rising: number; falling: number; total: number };
};

export type ValuedPosition = {
  ticker: string;
  quantity: number;
  average: number;
  currency: string | null;
  price: number | null;
  observed_at?: string | null;
  value_usd: number | null;
  fx: { rate: number; date: string | null } | null;
};

export function getMarketMood(initData: string, signal: AbortSignal) {
  return apiRequest<MarketMoodData>("/api/miniapp/market-mood", initData, { signal });
}

export async function getPortfolioValuation(initData: string, signal: AbortSignal) {
  const positions: ValuedPosition[] = [];
  let total = 0;
  do {
    const page = await apiRequest<{ positions: ValuedPosition[]; total_positions: number }>(
      `/api/miniapp/portfolio-valuation?offset=${positions.length}`, initData, { signal },
    );
    total = page.total_positions;
    if (!page.positions.length) break;
    positions.push(...page.positions);
  } while (positions.length < total);
  return { positions, total };
}


export function sendPilotEvent(initData: string, event: "enrol" | "visit" | "leave" | "value" | "pay", response = "") {
  return apiRequest<{ ok: true }>("/api/miniapp/pilot", initData, {
    method: "POST", body: JSON.stringify({ event, response }),
  });
}

export function getTicks(initData: string, symbols: string, signal: AbortSignal) {
  return apiRequest<{ ticks: Pick<LiveQuote, "symbol" | "price" | "observed_at" | "source" | "day_change_pct">[] }>(
    `/api/miniapp/ticks?${new URLSearchParams({ symbols })}`, initData, { signal });
}
