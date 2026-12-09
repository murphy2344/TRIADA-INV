import type { NewsStory, PersonalOverview } from "./api";

export function assetSymbol(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const symbol = value.trim().toUpperCase();
  return /^(?=.*[A-Z0-9])[A-Z0-9.^=-]{1,15}$/.test(symbol) ? symbol : null;
}

export function launchAsset(target: string | null) {
  return assetSymbol(target?.match(/^(?:asset|chart|alert)_(.+)$/)?.[1]);
}

export function affectedSymbols(story: NewsStory) {
  const values = story.analysis?.affected_assets;
  const affected = Array.isArray(values) ? values : [];
  return [...new Set([story.analysis?.ticker, ...affected].map(assetSymbol).filter((value): value is string => value != null))];
}

export type NewsFilter = "all" | "watchlist" | "portfolio";

export function filterStories(stories: NewsStory[], filter: NewsFilter, overview: PersonalOverview | null) {
  if (filter === "all") return stories;
  const items = filter === "watchlist" ? overview?.watchlist : overview?.portfolio.map(position => position.ticker);
  const symbols = new Set((items ?? []).map(assetSymbol));
  return stories.filter(story => affectedSymbols(story).some(symbol => symbols.has(symbol)));
}
