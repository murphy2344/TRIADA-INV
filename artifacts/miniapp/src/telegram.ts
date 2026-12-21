export interface TelegramWebApp {
  initData: string;
  initDataUnsafe?: {
    start_param?: string;
    user?: { first_name?: string; username?: string };
  };
  BackButton?: { show(): void; hide(): void; onClick(fn: () => void): void; offClick(fn: () => void): void };
  ready(): void;
  expand(): void;
  isFullscreen?: boolean;
  isVersionAtLeast?(version: string): boolean;
  requestFullscreen?(): void;
  exitFullscreen?(): void;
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
  webApp?.setHeaderColor?.("#000000");
  webApp?.setBackgroundColor?.("#000000");
  webApp?.ready();
  webApp?.expand();
  return webApp;
}

export function readLaunchTarget(webApp?: TelegramWebApp): string | null {
  const query = new URLSearchParams(window.location.search);
  return webApp?.initDataUnsafe?.start_param ?? query.get("target") ?? query.get("tgWebAppStartParam");
}
