export interface TelegramWebApp {
  initData: string;
  initDataUnsafe?: {
    start_param?: string;
    user?: { first_name?: string; username?: string };
  };
  ready(): void;
  expand(): void;
  setHeaderColor?(color: string): void;
  setBackgroundColor?(color: string): void;
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

export function initialiseTelegram(): TelegramWebApp | undefined {
  const webApp = window.Telegram?.WebApp;
  webApp?.setHeaderColor?.("#08090b");
  webApp?.setBackgroundColor?.("#08090b");
  webApp?.ready();
  webApp?.expand();
  return webApp;
}

export function readLaunchTarget(webApp?: TelegramWebApp): string | null {
  const query = new URLSearchParams(window.location.search);
  return webApp?.initDataUnsafe?.start_param ?? query.get("target") ?? query.get("tgWebAppStartParam");
}
