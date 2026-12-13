export function Sparkline({ values }: { values: number[] }) {
  const clean = values.filter(Number.isFinite);
  if (clean.length < 2) return null;
  const min = Math.min(...clean), span = Math.max(...clean) - min;
  const negative = clean.at(-1)! < clean[0];
  const points = clean.map((value, index) => {
    const x = 1 + index / (clean.length - 1) * 118;
    const y = span ? 25 - (value - min) / span * 20 : 15;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  return <svg className="sparkline" viewBox="0 0 120 30" preserveAspectRatio="none" aria-hidden="true">
    <polyline points={points} className={negative ? "line-red" : "line-green"}/>
  </svg>;
}
