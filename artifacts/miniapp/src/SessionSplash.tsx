import { useEffect, useState } from "react";
import logo from "./triada-logo.jpeg";

const MINIMUM_VISIBLE_MS = 850;
const EXIT_MS = 310;

export function SessionSplash({ ready, onComplete }: {
  ready: boolean;
  onComplete: (complete: boolean) => void;
}) {
  const [startedAt] = useState(() => performance.now());
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (!ready) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      onComplete(true);
      return;
    }
    const wait = Math.max(0, MINIMUM_VISIBLE_MS - (performance.now() - startedAt));
    const fade = window.setTimeout(() => setLeaving(true), wait);
    const finish = window.setTimeout(() => onComplete(true), wait + EXIT_MS);
    return () => {
      window.clearTimeout(fade);
      window.clearTimeout(finish);
    };
  }, [ready, startedAt, onComplete]);

  return (
    <main className="session-splash" aria-busy={!ready} aria-label="TRIADA INVESTING">
      <div className={leaving ? "session-splash-stage is-leaving" : "session-splash-stage"}
        style={{ transitionDuration: `${EXIT_MS}ms` }} aria-hidden="true">
        <img src={logo} alt="" width="216" height="216" fetchPriority="high" />
        <div className="session-splash-name">TRIADA<span>INVESTING</span></div>
      </div>
    </main>
  );
}
