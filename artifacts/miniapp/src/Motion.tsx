import { memo } from "react";

// Only the confirmed value is ever displayed, including during transitions.
export const Price = memo(function Price({ children }: { children: string }) {
  return <span className="price-update" key={children}>{children}</span>;
});

export function Skeleton({ label, chart = false }: { label: string; chart?: boolean }) {
  return <div role="status" aria-label={label} className={chart ? "skeleton skeleton-chart" : "skeleton"}>
    <i/><i/><i/>
  </div>;
}
