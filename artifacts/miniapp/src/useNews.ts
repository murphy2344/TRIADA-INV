import { useCallback, useEffect, useRef, useState } from "react";
import { getNews, type NewsStory } from "./api";

function unique(stories: NewsStory[]) {
  const seen = new Set<string>();
  return stories.filter(story => {
    if (seen.has(story.id)) return false;
    seen.add(story.id);
    return true;
  });
}

export function useNews(initData: string, active: boolean, demo: NewsStory[]) {
  const [stories, setStories] = useState<NewsStory[]>(demo);
  const [cursor, setCursor] = useState<string | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">(demo.length ? "ready" : "loading");
  const [paging, setPaging] = useState<"idle" | "loading" | "error">("idle");
  const current = useRef({ stories: demo, cursor: null as string | null });
  const inFlight = useRef<AbortController | null>(null);

  const request = useCallback(async (older = false) => {
    if (!active || inFlight.current || (older && !current.current.cursor)) return;
    const controller = new AbortController();
    inFlight.current = controller;
    if (older) setPaging("loading");
    try {
      const result = await getNews(initData, controller.signal, older ? current.current.cursor ?? undefined : undefined);
      if (controller.signal.aborted) return;
      const previous = current.current;
      // Preserve already loaded pages only when their beginning overlaps the new page.
      // A large gap resets the cursor so intervening stories can still be fetched.
      const oldFirst = previous.stories[0]?.id;
      const overlapsBeginning = Boolean(oldFirst && result.stories.some(story => story.id === oldFirst));
      const next = {
        stories: older ? unique([...previous.stories, ...result.stories])
          : overlapsBeginning ? unique([...result.stories, ...previous.stories]) : result.stories,
        cursor: !older && overlapsBeginning ? previous.cursor : result.next_cursor ?? null,
      };
      current.current = next;
      setStories(next.stories);
      setCursor(next.cursor);
      setStatus("ready");
      setPaging("idle");
    } catch {
      if (!controller.signal.aborted) {
        if (older) setPaging("error");
        else if (!current.current.stories.length) setStatus("error");
      }
    } finally {
      if (inFlight.current === controller) inFlight.current = null;
    }
  }, [active, initData]);

  useEffect(() => {
    if (!active) return;
    void request();
    const refresh = () => { if (!document.hidden) void request(); };
    document.addEventListener("visibilitychange", refresh);
    const interval = window.setInterval(refresh, 120_000);
    return () => {
      document.removeEventListener("visibilitychange", refresh);
      window.clearInterval(interval);
      inFlight.current?.abort();
      inFlight.current = null;
    };
  }, [active, request]);

  return { stories, cursor, status, paging, refresh: request };
}
