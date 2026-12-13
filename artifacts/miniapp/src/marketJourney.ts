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

export function personalNewsMatches(story: NewsStory, overview: PersonalOverview | null) {
  const primary = assetSymbol(story.analysis?.ticker);
  const positions = new Set(overview?.portfolio.map(position => assetSymbol(position.ticker)));
  const watchlist = new Set(overview?.watchlist.map(assetSymbol));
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
