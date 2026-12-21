import { useCallback, useEffect, useRef, useState } from "react";
import { getNews, waitForNews, type NewsStory } from "./api";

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
  const current = useRef({ stories: demo, cursor: null as string | null, revision: "" });
  const queuedRefresh = useRef(false);
  const inFlight = useRef<AbortController | null>(null);

  const request = useCallback(async function loadPage(older = false) {
    if (!active || (older && !current.current.cursor)) return;
    if (inFlight.current) {
      if (!older) queuedRefresh.current = true;
      return;
    }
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
        revision: older ? previous.revision : result.revision ?? "",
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
      if (inFlight.current === controller) {
        inFlight.current = null;
        if (queuedRefresh.current) {
          queuedRefresh.current = false;
          if (!document.hidden) void loadPage();
        }
      }
    }
  }, [active, initData]);

  useEffect(() => {
    if (!active) return;
    let connection: AbortController | null = null;
    let retryTimer: number | undefined;
    const stop = () => {
      connection?.abort();
      connection = null;
      window.clearTimeout(retryTimer);
    };
    const start = () => {
      if (document.hidden || connection) return;
      const link = new AbortController();
      connection = link;
      const follow = async () => {
        await request();
        let cursor = current.current.revision;
        let reconciledAt = Date.now();
        try {
          while (!link.signal.aborted) {
            const update = await waitForNews(initData, cursor, link.signal);
            if (link.signal.aborted) return;
            cursor = update.revision;
            if (update.changed || Date.now() - reconciledAt >= 45_000) {
              await request();
              reconciledAt = Date.now();
            }
          }
        } catch {
          if (!link.signal.aborted) {
            connection = null;
            retryTimer = window.setTimeout(start, 12_000);
          }
        }
      };
      void follow();
    };
    const refreshVisible = () => {
      if (document.hidden) stop();
      else {
        window.clearTimeout(retryTimer);
        start();
      }
    };
    start();
    window.addEventListener("online", refreshVisible);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => {
      stop();
      window.removeEventListener("online", refreshVisible);
      document.removeEventListener("visibilitychange", refreshVisible);
      queuedRefresh.current = false;
      inFlight.current?.abort();
      inFlight.current = null;
    };
  }, [active, initData, request]);

  return { stories, cursor, status, paging, refresh: request };
}
