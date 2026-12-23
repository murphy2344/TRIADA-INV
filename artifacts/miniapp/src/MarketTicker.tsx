import { Price } from "./Motion";
import { InstrumentLogo } from "./InstrumentLogo";
import { Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { LiveQuote } from "./api";
import { formatQuote } from "./marketFormat";
import { Sparkline } from "./Sparkline";

const speed = 20;
const handover = 3_000;
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const movement = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" });
// One catalog batch fits the market API's ten-symbol cap.
export const tickerExtraSymbols = [
  "AAPL", "ETH-USD", "GLD", "NVDA", "^N225",
  "MSFT", "SOL-USD", "TLT", "AMZN", "EURUSD=X",
];
export const tickerOrder = ["SPY", "AAPL", "BTC-USD", "QQQ", ...tickerExtraSymbols.slice(1)];
const knownUsd = new Set(tickerOrder.filter(symbol => !symbol.startsWith("^")));

export function MarketTicker({ quotes, onSelect }: {
  quotes: LiveQuote[]; onSelect: (symbol: string) => void;
}) {
  const valid = useMemo(() => quotes.filter(quote => Number.isFinite(quote.price)), [quotes]);
  const viewport = useRef<HTMLDivElement>(null);
  const primary = useRef<HTMLDivElement>(null);
  const cycleWidth = useRef(0);
  const pauseUntil = useRef(0);
  const [paused, setPaused] = useState(false);
  const [copies, setCopies] = useState(0);
  const [reducedMotion, setReducedMotion] = useState(false);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(preference.matches);
    update();
    preference.addEventListener("change", update);
    return () => preference.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const scroller = viewport.current;
    const track = primary.current;
    if (!scroller || !track) return;
    const measure = () => {
      cycleWidth.current = track.offsetWidth;
      setCopies(valid.length > 1 && cycleWidth.current ? Math.ceil(scroller.clientWidth / cycleWidth.current) : 0);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(scroller);
    observer.observe(track);
    return () => observer.disconnect();
  }, [valid.length]);

  useEffect(() => {
    const scroller = viewport.current;
    if (!scroller || !copies || paused || reducedMotion) return;
    let frame = 0;
    let previous = 0;
    let position = scroller.scrollLeft;
    let lastWrite = position;
    const tick = (now: number) => {
      const focus = document.activeElement;
      const keyboardFocus = scroller.contains(focus) && focus?.matches(":focus-visible");
      if (previous && !document.hidden && now >= pauseUntil.current && !keyboardFocus) {
        const current = scroller.scrollLeft;
        // Account for WebViews rounding scroll positions to whole pixels.
        if (Math.abs(current - lastWrite) > 1) position = current;
        const width = cycleWidth.current;
        if (width > 0) {
          position = (Math.max(0, position) + Math.min(now - previous, 40) * speed / 1000) % width;
          scroller.scrollLeft = position;
          lastWrite = position;
        }
      }
      previous = now;
      frame = requestAnimationFrame(tick);
    };
    const resume = () => {
      cancelAnimationFrame(frame);
      previous = 0;
      if (!document.hidden) frame = requestAnimationFrame(tick);
    };
    document.addEventListener("visibilitychange", resume);
    resume();
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [copies, paused, reducedMotion]);

  if (!valid.length) return null;
  const pauseForSwipe = () => { pauseUntil.current = performance.now() + handover; };

  const cells = (copy = false) => valid.map(quote => {
    const change = quote.change_pct ?? quote.day_change_pct;
    const label = quote.change_pct != null ? "5 дн." : "1 дн.";
    const currency = quote.currency ?? (knownUsd.has(quote.symbol) ? "USD" : undefined);
    const price = currency || quote.symbol.startsWith("^") ? formatQuote(quote.price, quote.symbol, currency) : number.format(quote.price);
    const observed = quote.observed_at && Number.isFinite(Date.parse(quote.observed_at))
      ? new Date(quote.observed_at).toLocaleString("ru-RU") : "";
    const detail = [quote.source, observed].filter(Boolean).join(" · ");
    return <button className="market-ticker-item" type="button" key={quote.symbol}
      tabIndex={copy ? -1 : undefined} onClick={() => onSelect(quote.symbol)} title={detail || undefined}>
      <span className="ticker-item-number">
        <b><InstrumentLogo symbol={quote.symbol} size={14}/>{quote.symbol}</b><strong><Price>{price}</Price></strong>
        <span className={`ticker-item-move ticker-item-move--${change == null || change === 0 ? "flat" : change > 0 ? "up" : "down"}`}>
          {change == null ? "—" : <>{movement.format(change)}% <small>{label}</small></>}
        </span>
      </span>
      <Sparkline values={quote.history}/>
    </button>;
  });

  return <section className="market-ticker" aria-label="Последние котировки">
    <div className="market-ticker-viewport" ref={viewport}
      onTouchStart={pauseForSwipe} onTouchMove={pauseForSwipe} onTouchEnd={pauseForSwipe}
      onPointerDown={pauseForSwipe} onWheel={pauseForSwipe}>
      <div className="market-ticker-track">
        <div className="market-ticker-group" ref={primary}>{cells()}</div>
        {!reducedMotion && Array.from({ length: copies }, (_, index) =>
          <div className="market-ticker-group" key={index} aria-hidden="true">{cells(true)}</div>)}
      </div>
    </div>
    {copies > 0 && !reducedMotion && <button className="market-ticker-motion" type="button"
      aria-label={paused ? "Возобновить прокрутку котировок" : "Приостановить прокрутку котировок"}
      onClick={() => { pauseUntil.current = 0; setPaused(current => !current); }}>
      {paused ? <Play size={14} aria-hidden="true"/> : <Pause size={14} aria-hidden="true"/>}
    </button>}
  </section>;
}
