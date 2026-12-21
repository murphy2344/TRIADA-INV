import { useState } from "react";

// The local files are unmodified copies from the same pinned catalogs.
const bundled = new Set("NVDA MSTR GOOG TSLA AAPL MSFT NFLX AMD ANT AMZN".split(" "));
function sources(symbol: string) {
  const coin = /^([A-Z0-9]{2,10})-USD$/.exec(symbol)?.[1].toLowerCase();
  if (coin) return [["btc", "eth", "sol"].includes(coin)
    ? `/logos/${coin}.svg`
    : `https://cdn.jsdelivr.net/npm/cryptocurrency-icons@0.18.1/svg/color/${coin}.svg`];
  if (!/^[A-Z]{1,6}$/.test(symbol)) return [];
  const key = symbol === "GOOGL" ? "GOOG" : symbol;
  return [bundled.has(key) ? `/logos/${key}.webp`
    : `https://cdn.jsdelivr.net/npm/us-stock-logos@1.0.1/dist/webp/${key}.webp`,
    `https://logoapi.sh/ticker/${key}.svg?fallback=404`];
}
export function InstrumentLogo({ symbol, size = 36 }: { symbol: string; size?: number }) {
  return <Logo key={symbol} symbol={symbol} size={size}/>;
}
function Logo({ symbol, size }: { symbol: string; size: number }) {
  const [index, setIndex] = useState(0);
  const src = sources(symbol)[index];
  return <span aria-hidden="true" className="instrument-logo" style={{ width: size, height: size }}>
    {src ? <img key={src} src={src} alt="" decoding="async" referrerPolicy="no-referrer"
      onError={() => setIndex(index + 1)}/> : <span>{symbol.replace(/^\^|=.+$|-USD$/g, "").slice(0, 4)}</span>}
  </span>;
}
