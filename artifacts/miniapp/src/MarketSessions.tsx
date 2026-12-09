import { useEffect, useState } from "react";
import { getExchangeSessions, type ExchangeWindows } from "./api";

const timeLabel = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const dateLabel = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short" });

function previewWindows(): ExchangeWindows[] {
  return [["XTKS", "Токио", "^N225", 0, 6.5], ["XLON", "Лондон", "^FTSE", 8, 16.5], ["XNYS", "Нью-Йорк", "^GSPC", 14.5, 21]]
    .map(([code, name, symbol, open, close]) => {
      const start = new Date();
      start.setUTCHours(0, 0, 0, 0);
      const at = (hours: number) => new Date(start.getTime() + hours * 3_600_000).toISOString();
      return { code: String(code), name: String(name), symbol: String(symbol), sessions: [
        { open: at(Number(open)), close: at(Number(close)), break_start: null, break_end: null },
        { open: at(Number(open) + 24), close: at(Number(close) + 24), break_start: null, break_end: null },
      ] };
    });
}

export function useExchangeWindows(initData: string, active: boolean, preview: boolean) {
  const [exchanges, setExchanges] = useState<ExchangeWindows[]>(() => preview ? previewWindows() : []);
  useEffect(() => {
    if (!active || preview) return;
    let controller: AbortController | undefined;
    function load() {
      if (document.hidden) return;
      controller?.abort();
      const request = new AbortController();
      controller = request;
      getExchangeSessions(initData, request.signal).then(result => {
        if (!request.signal.aborted) setExchanges(result.exchanges);
      }).catch(() => {});
    }
    load();
    document.addEventListener("visibilitychange", load);
    const timer = window.setInterval(load, 3_600_000);
    return () => {
      controller?.abort();
      document.removeEventListener("visibilitychange", load);
      window.clearInterval(timer);
    };
  }, [active, initData, preview]);
  return exchanges;
}

function statusFor(exchange: ExchangeWindows, now: number) {
  for (const session of exchange.sessions) {
    const open = Date.parse(session.open);
    const close = Date.parse(session.close);
    if (now >= close) continue;
    if (now < open) return {
      state: "closed",
      label: `Открытие · ${dateLabel.format(open)} ${timeLabel.format(open)}`,
    };
    const breakEnd = Date.parse(session.break_end ?? "");
    if (now >= Date.parse(session.break_start ?? "") && now < breakEnd) {
      return { state: "break", label: `Перерыв до ${timeLabel.format(breakEnd)}` };
    }
    return { state: "open", label: `Торгуется до ${timeLabel.format(close)}` };
  }
  return { state: "closed", label: "Расписание недоступно" };
}

export function MarketSessions({ exchanges, onSelect }: {
  exchanges: ExchangeWindows[];
  onSelect: (ticker: string) => void;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!exchanges.length) return;
    const refresh = () => setNow(Date.now());
    refresh();
    const timer = window.setInterval(refresh, 15_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [exchanges]);
  if (!exchanges.length) return null;
  return <section className="market-sessions" aria-label="Торговые сессии">
    <header><h2>Торговые сессии</h2><small>Время устройства</small></header>
    <div>{exchanges.map(exchange => {
      const status = statusFor(exchange, now);
      return <button key={exchange.code} className={`session-row session-row--${status.state}`} onClick={() => onSelect(exchange.symbol)}>
        <span className="session-dot" aria-hidden="true" /><b>{exchange.name}</b><span>{status.label}</span>
      </button>;
    })}</div>
  </section>;
}
