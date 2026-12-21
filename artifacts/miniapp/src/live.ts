import { useEffect, useState } from "react";
import { getTicks, type LiveQuote } from "./api";

// Schedule after completion. Never accumulate slow network requests or poll hidden tabs.
export function follow(delay: number, load: (signal: AbortSignal) => Promise<unknown>, initial = 0) {
  let timer: number;
  let active: AbortController | null = null;
  let stopped = false;
  const run = async () => {
    window.clearTimeout(timer);
    if (active || stopped || document.hidden || !navigator.onLine) return;
    const controller = new AbortController();
    active = controller;
    const timeout = window.setTimeout(() => controller.abort(), 25000);
    try { await load(controller.signal); }
    catch { /* Retain the last confirmed snapshot on transient errors. */ }
    finally {
      window.clearTimeout(timeout);
      if (active === controller) {
        active = null;
        if (!stopped) timer = window.setTimeout(run, delay);
      }
    }
  };
  const pause = () => {
    window.clearTimeout(timer);
    active?.abort();
    active = null;
  };
  const resume = () => document.hidden ? pause() : void run();
  timer = window.setTimeout(run, initial);
  document.addEventListener("visibilitychange", resume);
  window.addEventListener("online", resume);
  return () => {
    stopped = true;
    pause();
    document.removeEventListener("visibilitychange", resume);
    window.removeEventListener("online", resume);
  };
}

export type Ticks = Record<string, LiveQuote>;
export function useTicks(initData: string, symbols: string[]) {
  const [ticks, setTicks] = useState<Ticks>({});
  const key = Array.from(new Set(symbols.filter(s => /^[A-Z0-9^][A-Z0-9.^=-]{0,14}$/.test(s)))).slice(0, 32).join(",");
  useEffect(() => {
    if (!initData || !key) return;
    let expiry: number;
    const stop = follow(3000, async signal => {
      const result = await getTicks(initData, key, signal);
      if (signal.aborted) return;
      window.clearTimeout(expiry);
      expiry = window.setTimeout(() => setTicks({}), 30000);
      const next = Object.fromEntries(result.ticks.map(t => [t.symbol, { ...t, history: [], change_pct: null }]));
      setTicks(old => JSON.stringify(old) === JSON.stringify(next) ? old : next);
    }, 250);
    return () => { stop(); window.clearTimeout(expiry); setTicks({}); };
  }, [initData, key]);
  return ticks;
}

export function latest<T extends LiveQuote>(snapshot: T, ticks: Ticks): T {
  const tick = ticks[snapshot.symbol];
  if (!tick?.observed_at || (snapshot.observed_at && Date.parse(snapshot.observed_at) >= Date.parse(tick.observed_at))) return snapshot;
  const base = snapshot.history[0];
  const change = snapshot.change_pct != null && base > 0 ? (tick.price / base - 1) * 100 : null;
  return { ...snapshot, price: tick.price, observed_at: tick.observed_at, source: tick.source,
    change_pct: change, day_change_pct: tick.day_change_pct ?? null };
}
