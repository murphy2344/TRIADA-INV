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
