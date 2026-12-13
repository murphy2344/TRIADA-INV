import { useEffect, useState } from "react";
import { getExchangeSessions, type ExchangeWindows } from "./api";

const timeLabel = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const dateLabel = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short" });
const dayMs = 86_400_000;

function localTime(at: number) {
  return `${dateLabel.format(at)} ${timeLabel.format(at)}`;
}

function previewWindows(): ExchangeWindows[] {
  const today = new Date();
  today.setUTCHours(0, 0, 0, 0);
  const schedules = [
    { code: "XNZE", name: "Новая Зеландия", symbol: "^NZ50", open: -3, close: 3.75 },
    { code: "XTKS", name: "Токио", symbol: "^N225", open: 0, close: 6.5, pause: [2.5, 3.5] },
    { code: "XSES", name: "Сингапур", symbol: "^STI", open: 1, close: 9, pause: [4, 5] },
    { code: "XLON", name: "Лондон", symbol: "^FTSE", open: 8, close: 16.5 },
    { code: "XNYS", name: "Нью-Йорк", symbol: "^GSPC", open: 14.5, close: 21 },
  ];
  return schedules.map(({ code, name, symbol, open, close, pause }) => ({
    code, name, symbol,
    sessions: Array.from({ length: 10 }, (_, offset) => new Date(+today + (offset - 1) * dayMs))
      .filter(day => day.getUTCDay() !== 0 && day.getUTCDay() !== 6)
      .map(day => {
        const at = (hours: number) => new Date(+day + hours * 3_600_000).toISOString();
        return { open: at(open), close: at(close), break_start: pause ? at(pause[0]) : null, break_end: pause ? at(pause[1]) : null };
      }),
  }));
}

export function useExchangeWindows(initData: string, active: boolean, preview: boolean) {
  const [exchanges, setExchanges] = useState<ExchangeWindows[] | null>(() => preview ? previewWindows() : null);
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
      }).catch(() => {
        if (!request.signal.aborted) setExchanges([]);
      });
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
    if (!Number.isFinite(open) || !Number.isFinite(close) || now >= close) continue;
    if (now < open) return { state: "closed", status: "Закрыта", detail: `Открытие ${localTime(open)}`, next: open };
    const breakEnd = Date.parse(session.break_end ?? "");
    if (now >= Date.parse(session.break_start ?? "") && now < breakEnd) {
      return { state: "break", status: "Перерыв", detail: `До ${timeLabel.format(breakEnd)}`, next: breakEnd };
    }
    return { state: "open", status: "Открыта", detail: `Закрытие в ${timeLabel.format(close)}`, next: Infinity };
  }
  return { state: "unknown", status: "Нет расписания", detail: "", next: Infinity };
}

export function tradingGaps(exchanges: ExchangeWindows[], now: number, end = now + dayMs) {
  const periods = exchanges.flatMap(exchange => exchange.sessions.flatMap(session => {
    const open = Date.parse(session.open), close = Date.parse(session.close);
    const startBreak = Date.parse(session.break_start ?? ""), endBreak = Date.parse(session.break_end ?? "");
    if (!(open < close && open < end && close > now)) return [];
    return open < startBreak && startBreak < endBreak && endBreak < close
      ? [[open, startBreak], [endBreak, close]] : [[open, close]];
  })).sort(([left], [right]) => left - right);
  const gaps: { start: number; end: number }[] = [];
  let coveredThrough = now;
  for (const [open, close] of periods) {
    if (close <= coveredThrough || open >= end) continue;
    if (open > coveredThrough) gaps.push({ start: coveredThrough, end: open });
    coveredThrough = Math.min(end, close);
  }
  if (coveredThrough < end) gaps.push({ start: coveredThrough, end });
  return gaps;
}

export function MarketSessions({ exchanges, onSelect }: {
  exchanges: ExchangeWindows[] | null;
  onSelect: (ticker: string) => void;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!exchanges?.length) return;
    const refresh = () => setNow(Date.now());
    refresh();
    const timer = window.setInterval(refresh, 15_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [exchanges]);
  const rows = (exchanges ?? []).map(exchange => ({ exchange, ...statusFor(exchange, now) }));
  const open = rows.filter(row => row.state === "open");
  const next = rows.reduce<typeof rows[number] | undefined>((best, row) =>
    Number.isFinite(row.next) && (!best || row.next < best.next) ? row : best, undefined);
  const complete = rows.length > 0 && rows.every(row => row.state !== "unknown");
  const gaps = complete && exchanges ? tradingGaps(exchanges, now) : [];
  return <section className="market-sessions" aria-label="Торговые сессии">
    <header><h2>Торговые сессии</h2><small>Время устройства</small></header>
    <div className="session-overview" role="status">
      <b>{exchanges === null ? "Загружаем расписание…" : open.length > 0
        ? `Открыты · ${open.map(row => row.exchange.name).join(", ")}`
        : complete ? "Сейчас нет открытых сессий" : "Расписание недоступно"}</b>
      {next && <small>{next.state === "break" ? "Возобновление" : "Ближайшее открытие"} · {next.exchange.name}, {localTime(next.next)}</small>}
    </div>
    {rows.map(({ exchange, state, status, detail }) =>
      <button key={exchange.code} className={`session-row session-row--${state}`} onClick={() => onSelect(exchange.symbol)}>
        <span className="session-dot" aria-hidden="true"/><b>{exchange.name}</b>
        <span className="session-row-status"><strong>{status}</strong>{detail && <small>{detail}</small>}</span>
      </button>)}
    {complete && <details className="session-gaps">
      <summary>Паузы в ближайшие 24 часа{gaps.length > 0 ? ` · ${gaps.length}` : ""}</summary>
      {gaps.length ? <ul>{gaps.map(gap => <li key={gap.start}>{gap.start === now ? "Сейчас" : localTime(gap.start)} — {localTime(gap.end)}</li>)}</ul>
        : <p>Хотя бы одна отслеживаемая биржа открыта в течение всего периода.</p>}
      <p>Основные сессии рынка акций пяти площадок по расписанию.</p>
    </details>}
  </section>;
}
