import { Skeleton } from "./Motion";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { AssetDetail, PriceBar } from "./api";

export const chartPeriods = [
  ["1 день", "1d"], ["1 нед", "5d"], ["1 мес", "1mo"], ["3 мес", "3mo"],
  ["6 мес", "6mo"], ["С начала года", "ytd"], ["1 год", "1y"], ["2 года", "2y"],
  ["5 лет", "5y"], ["10 лет", "10y"],
];
const price = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });
const compact = new Intl.NumberFormat("ru-RU", { notation: "compact", maximumFractionDigits: 2 });
const utcDate = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", dateStyle: "medium" });
const utcTime = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", hour: "2-digit", minute: "2-digit" });
const axisDate = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", day: "numeric", month: "short" });
const deltaFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4, signDisplay: "exceptZero" });
const percentFormat = new Intl.NumberFormat("ru-RU", { style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero" });
const EMPTY: PriceBar[] = [];
const show = (value?: number | null) => value == null ? "—" : price.format(value);
const volumeLabel = (value?: number | null) => value == null ? "—" : compact.format(value);

function average(bars: PriceBar[], end: number, window: number) {
  if (end + 1 < window) return null;
  return bars.slice(end + 1 - window, end + 1).reduce((sum, bar) => sum + bar.close, 0) / window;
}

function dateLabel(value: string) {
  const date = new Date(value);
  return value.length === 10 ? utcDate.format(date) : `${utcDate.format(date)} · ${utcTime.format(date)} UTC`;
}

const RIGHT = 70;
const LEFT = 8;

function draw(canvas: HTMLCanvasElement, bars: PriceBar[], mode: "line" | "candles", study: boolean,
  points: number[], baseline?: number | null) {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = width * pixelRatio;
  canvas.height = height * pixelRatio;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(pixelRatio, pixelRatio);

  const top = 12;
  const right = width - RIGHT;
  const hasVolume = bars.some(bar => (bar.volume ?? 0) > 0);
  const bottom = height - (hasVolume ? 54 : 31);
  const range = bars.flatMap(bar => mode === "candles" ? [bar.low ?? bar.close, bar.high ?? bar.close] : [bar.close]);
  const min = Math.min(...range), max = Math.max(...range);
  const pad = (max - min) * .06 || Math.abs(max) * .002 || 1;
  const low = min - pad, high = max + pad;
  const x = (index: number) => LEFT + index / Math.max(1, bars.length - 1) * (right - LEFT);
  const y = (value: number) => top + (high - value) / (high - low) * (bottom - top);
  function line(x1: number, y1: number, x2: number, y2: number) {
    ctx!.beginPath(); ctx!.moveTo(x1, y1); ctx!.lineTo(x2, y2); ctx!.stroke();
  }
  ctx.font = "11px system-ui, sans-serif";
  ctx.textBaseline = "middle";
  ctx.strokeStyle = "rgba(255,255,255,.09)";
  ctx.fillStyle = "#aaaab0";
  for (let step = 0; step <= 4; step++) {
    const level = high - (high - low) * step / 4;
    line(LEFT, y(level), right, y(level));
    ctx.fillText(price.format(level), right + 7, y(level), RIGHT - 9);
  }
  const tickCount = Math.min(width > 475 ? 6 : 4, bars.length);
  for (let step = 0; step < tickCount; step++) {
    const index = Math.round(step * (bars.length - 1) / Math.max(1, tickCount - 1));
    const date = new Date(bars[index].time);
    const text = bars[index].time.length > 10 && bars[0].time.slice(0, 10) === bars.at(-1)?.time.slice(0, 10)
      ? utcTime.format(date) : axisDate.format(date);
    ctx.textAlign = step === 0 ? "left" : step === tickCount - 1 ? "right" : "center";
    ctx.fillText(text, x(index), bottom + 14);
  }
  ctx.textAlign = "left";
  if (baseline != null && baseline >= low && baseline <= high) {
    ctx.strokeStyle = "#8492a2";
    ctx.setLineDash([4, 4]);
    line(LEFT, y(baseline), right, y(baseline));
    ctx.setLineDash([]);
  }
  const end = bars.at(-1)!.close;
  const trend = end >= (baseline ?? bars[0].close) ? "#65d4a0" : "#f27f86";
  const barWidth = Math.max(1, Math.min(9, (right - LEFT) / bars.length * .55));
  if (mode === "line") {
    const path = new Path2D();
    bars.forEach((bar, index) => index ? path.lineTo(x(index), y(bar.close)) : path.moveTo(x(index), y(bar.close)));
    const area = new Path2D(path);
    area.lineTo(right, bottom); area.lineTo(LEFT, bottom); area.closePath();
    const fill = ctx.createLinearGradient(0, top, 0, bottom);
    fill.addColorStop(0, `${trend}29`);
    fill.addColorStop(1, `${trend}03`);
    ctx.fillStyle = fill; ctx.fill(area);
    ctx.strokeStyle = trend; ctx.lineWidth = 2; ctx.lineJoin = "miter"; ctx.stroke(path);
  } else {
    bars.forEach((bar, index) => {
      if (bar.open == null || bar.high == null || bar.low == null) return;
      ctx.strokeStyle = ctx.fillStyle = bar.close >= bar.open ? "#65d4a0" : "#f27f86";
      line(x(index), y(bar.high), x(index), y(bar.low));
      ctx.fillRect(x(index) - barWidth / 2, Math.min(y(bar.open), y(bar.close)), barWidth,
        Math.max(1, Math.abs(y(bar.open) - y(bar.close))));
    });
  }
  if (study) {
    ctx.beginPath(); ctx.lineWidth = 1.2; ctx.strokeStyle = "#ddbc88";
    bars.forEach((_bar, index) => {
      const value = average(bars, index, 20);
      if (value != null) index === 19 ? ctx!.moveTo(x(index), y(value)) : ctx!.lineTo(x(index), y(value));
    });
    ctx.stroke();
  }
  if (hasVolume) {
    const maxVolume = Math.max(...bars.map(bar => bar.volume ?? 0));
    for (const [index, bar] of bars.entries()) {
      const height = (bar.volume ?? 0) / maxVolume * 18;
      ctx.fillStyle = bar.open != null && bar.close < bar.open ? "#ac6376" : "#608894";
      ctx.fillRect(x(index) - barWidth / 2, bottom + 46 - height, barWidth, height);
    }
  }
  ctx.lineWidth = 1;
  for (const index of new Set(points)) {
    ctx.strokeStyle = "#e1ecf5"; ctx.fillStyle = "#e1ecf5";
    line(x(index), top, x(index), bottom);
    ctx.beginPath(); ctx.arc(x(index), y(bars[index].close), 3, 0, Math.PI * 2); ctx.fill();
  }
}

export function PriceChart({ asset, period, loading, onPeriod }: {
  asset: AssetDetail | null; period: string; loading: boolean; onPeriod: (period: string) => void;
}) {
  const bars = asset?.bars ?? EMPTY;
  const canvas = useRef<HTMLCanvasElement>(null);
  const pointers = useRef(new Map<number, number>());
  const [picked, setPicked] = useState<number[]>([]);
  const [mode, setMode] = useState<"line" | "candles">("line");
  const [study, setStudy] = useState(false);
  useEffect(() => {
    if (!canvas.current || bars.length < 2 || loading) return;
    const node = canvas.current;
      const redraw = () => draw(node, bars, mode, study, picked, period === "1d" && asset?.interval !== "1d" ? asset?.session?.previous_close : null);
    redraw();
    const observer = new ResizeObserver(redraw);
    observer.observe(node);
    return () => observer.disconnect();
  }, [asset?.interval, asset?.session?.previous_close, bars, loading, mode, period, picked, study]);

  function scrub(event: PointerEvent<HTMLCanvasElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const position = (event.clientX - rect.left - LEFT) / Math.max(1, rect.width - RIGHT - LEFT);
    const index = Math.max(0, Math.min(bars.length - 1, Math.round(position * (bars.length - 1))));
    if (pointers.current.get(event.pointerId) === index) return;
    pointers.current.set(event.pointerId, index);
    setPicked([...pointers.current.values()].slice(0, 2).sort((a, b) => a - b));
  }
  const first = bars[picked[0]], second = bars[picked[1]];
  const candleAvailable = bars.some(bar => bar.open != null && bar.high != null && bar.low != null);

  return <section className="panel terminal-chart" aria-label="График инструмента">
    <div className="terminal-chart-periods" aria-label="Период графика">
      {chartPeriods.map(([label, id]) => <button key={id} onClick={() => onPeriod(id)} aria-pressed={period === id}>{label}</button>)}
    </div>
    {bars.length > 1 && <div className="terminal-chart-tools">
      <button disabled={!candleAvailable} aria-pressed={mode === "candles"} onClick={() => setMode(mode === "line" ? "candles" : "line")}>Свечи</button>
      <button disabled={bars.length < 20} aria-pressed={study} onClick={() => setStudy(value => !value)}>SMA 20</button>
      {bars.length > 1 && <small>{asset?.interval} · {bars[0].time.length > 10 ? "UTC" : "даты торгов"}</small>}
    </div>}
    {asset?.chart_note && <p className="terminal-chart-note" role="status">{asset.chart_note}</p>}
    {loading ? <Skeleton chart label="Загружаем выбранный период"/> : bars.length > 1 ? <>
      <canvas ref={canvas} className="terminal-price-canvas" tabIndex={0} role="slider" aria-label="Выбор бара графика"
        aria-valuemin={1} aria-valuemax={bars.length} aria-valuenow={(picked[0] ?? bars.length - 1) + 1}
        aria-valuetext={first ? `${dateLabel(first.time)}, закрытие ${show(first.close)}` : undefined}
        onPointerDown={event => {
          if (pointers.current.size >= 2) return;
          event.currentTarget.setPointerCapture(event.pointerId); scrub(event);
        }}
        onPointerMove={event => { if (pointers.current.has(event.pointerId)) scrub(event); }}
        onLostPointerCapture={event => { pointers.current.delete(event.pointerId); }}
        onPointerCancel={event => { pointers.current.delete(event.pointerId); }}
        onKeyDown={event => {
          if (event.key === "Escape") { setPicked([]); return; }
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const current = picked[0] ?? bars.length - 1;
          const next = event.key === "Home" ? 0 : event.key === "End" ? bars.length - 1 :
            Math.max(0, Math.min(bars.length - 1, current + (event.key === "ArrowRight" ? 1 : -1)));
          setPicked([next]);
        }} />
      <div className="terminal-chart-readout">
        {second && first ? <><b>{dateLabel(first.time)} → {dateLabel(second.time)}</b>
          <span>{deltaFormat.format(second.close - first.close)}{first.close !== 0 ? ` · ${percentFormat.format(second.close / first.close - 1)}` : ""}</span></>
        : first ? <><b>{dateLabel(first.time)}</b><span>О {show(first.open)} · В {show(first.high)} · Н {show(first.low)} · З {show(first.close)} · Объём {volumeLabel(first.volume)}</span></>
        : <small>Коснись графика для цены, двумя пальцами можно сравнить два бара.</small>}
        {first && <button onClick={() => setPicked([])} aria-label="Сбросить выбор бара">×</button>}
      </div>
    </> : <p className="terminal-chart-empty" role="status">Для этого периода нет истории котировок.</p>}
  </section>;
}

export function SessionDetails({ asset, isIndex }: { asset: AssetDetail; isIndex: boolean }) {
  const session = asset.session;
  const columns = [
    [["Открытие", show(session?.open)], ["Макс.", show(session?.high)], ["Мин.", show(session?.low)]],
    [["Пред. закр.", show(session?.previous_close)], ["Объём", volumeLabel(session?.volume)], ["Ср. объём", volumeLabel(asset.average_volume)]],
    [["52 нед. макс.", show(asset.fifty_two_week_high)], ["52 нед. мин.", show(asset.fifty_two_week_low)],
      ...(!isIndex ? [["Капитализация", volumeLabel(asset.market_cap)]] : [])],
    ...(!isIndex ? [[["P/E", show(asset.trailing_pe)], ["EPS", show(asset.eps)]]] : []),
  ];
  const visible = columns.filter(column => column.some(([, value]) => value !== "—"));
  if (!visible.length) return null;
  return <section className="panel terminal-session" aria-label="Показатели инструмента">
    <div className="terminal-session-heading"><h3>Торговая сессия</h3>{session && <small>{utcDate.format(new Date(session.date))}</small>}</div>
    <div className="terminal-session-columns">{visible.map((column, i) => <dl key={i}>
      {column.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>)}</div>
  </section>;
}
