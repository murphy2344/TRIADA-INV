const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

export function quoteCurrency(ticker: string, currency?: string | null) {
  if (ticker.startsWith("^")) return "";
  if (currency && /^[A-Z]{3}$/.test(currency)) return currency;
  const pair = ticker.match(/-([A-Z]{3})$|([A-Z]{3})=X$/);
  if (pair) return pair[1] ?? pair[2];
  return /^[A-Z][A-Z0-9]*(?:-[A-Z])?$/.test(ticker) ? "USD" : "";
}

export function formatQuote(value: number | null | undefined, ticker: string, currency?: string | null) {
  if (value == null) return "—";
  if (ticker.startsWith("^")) return `${number.format(value)} ${ticker === "^TNX" ? "%" : "п."}`;
  const code = quoteCurrency(ticker, currency);
  return new Intl.NumberFormat("ru-RU", {
    ...(code ? { style: "currency", currency: code } : {}),
    maximumFractionDigits: Math.abs(value) < 10 ? 4 : 2,
  }).format(value);
}
