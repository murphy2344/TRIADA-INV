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

export async function createSession(
  initData: string,
  signal?: AbortSignal,
): Promise<SessionUser> {
  const response = await fetch("/api/miniapp/session", {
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
