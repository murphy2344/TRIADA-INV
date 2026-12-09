import { useEffect, useState } from "react";
import logo from "./triada-logo.jpeg";

const MINIMUM_VISIBLE_MS = 1_500;
const EXIT_MS = 420;

export function SessionSplash({ ready, onComplete }: {
  ready: boolean;
  onComplete: (complete: boolean) => void;
}) {
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [leaving, setLeaving] = useState(false);

  function start() {
    setStartedAt(current => current ?? performance.now());
  }

  useEffect(() => {
    if (!ready || startedAt === null) return;
    const remaining = Math.max(0, MINIMUM_VISIBLE_MS - (performance.now() - startedAt));
    const timer = window.setTimeout(() => setLeaving(true), remaining);
    return () => window.clearTimeout(timer);
  }, [ready, startedAt]);

  useEffect(() => {
    if (!leaving) return;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(() => onComplete(true), reducedMotion ? 0 : EXIT_MS);
    return () => window.clearTimeout(timer);
  }, [leaving, onComplete]);

  return (
    <main className="session-splash" aria-busy={!ready} aria-label="TRIADA INVESTING">
      <div className={leaving ? "session-splash-stage is-leaving" : "session-splash-stage"}
        style={{ transitionDuration: `${EXIT_MS}ms` }}>
        <div className={startedAt === null ? "session-splash-mark" : "session-splash-mark is-visible"}>
          <img src={logo} alt="TRIADA INVESTING" width="200" height="200"
            fetchPriority="high" onLoad={start} onError={start} />
        </div>
      </div>
    </main>
  );
}
