import type { NewsStory, PersonalOverview } from "./api";

export function assetSymbol(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const symbol = value.trim().toUpperCase();
  if (["NULL", "NONE", "NAN", "UNDEFINED"].includes(symbol)) return null;
  return /^(?=.*[A-Z0-9])[A-Z0-9.^=-]{1,15}$/.test(symbol) ? symbol : null;
}

export function launchAsset(target: string | null) {
  return assetSymbol(target?.match(/^(?:asset|chart|alert)_(.+)$/)?.[1]);
}

// Only for editorial links. A proxy fund is not an alias for its index.
const aliases = new Map([["BTC", "BTC-USD"], ["ETH", "ETH-USD"], ["BRK.B", "BRK-B"], ["BRK.A", "BRK-A"]]);
function newsKey(value: unknown) {
  const symbol = assetSymbol(value);
  return symbol && (aliases.get(symbol) ?? symbol);
}

export function affectedSymbols(story: NewsStory) {
  const values = story.analysis?.affected_assets;
  const affected = Array.isArray(values) ? values : [];
  return [...new Set([story.analysis?.ticker, ...affected].map(newsKey).filter((value): value is string => value != null))];
}

export function personalNewsMatches(story: NewsStory, overview: PersonalOverview | null) {
  const primary = newsKey(story.analysis?.ticker);
  const positions = new Set(overview?.portfolio.map(position => newsKey(position.ticker)));
  const watchlist = new Set(overview?.watchlist.map(newsKey));
  return affectedSymbols(story).flatMap(symbol => {
    const held = positions.has(symbol);
    const watched = watchlist.has(symbol);
    return held || watched ? [{ symbol, held, watched, primary: symbol === primary }] : [];
  });
}

export type NewsFilter = "all" | "watchlist" | "portfolio";

export function filterStories(stories: NewsStory[], filter: NewsFilter, overview: PersonalOverview | null) {
  if (filter === "all") return stories;
  return stories.filter(story => personalNewsMatches(story, overview).some(match =>
    filter === "portfolio" ? match.held : match.watched));
}
