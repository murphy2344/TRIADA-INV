import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries, ColorType, createChart, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  type IPriceLine, type ISeriesApi, type UTCTimestamp,
} from "lightweight-charts";
import type { AssetDetail, PriceBar } from "./api";
import { formatQuote } from "./marketFormat";
import { chartPeriods } from "./PriceChart";

const barDate = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeZone: "UTC" });
const barTime = new Intl.DateTimeFormat("ru-RU", { timeStyle: "short", timeZone: "UTC" });
const precision = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 8 });
const compact = new Intl.NumberFormat("ru-RU", { notation: "compact" });
const up = "#8bc5ac";
const down = "#e68e91";

type ChartPoint = PriceBar & { stamp: UTCTimestamp };
function normalizeBars(bars: PriceBar[]) {
  const valid = new Map<number, ChartPoint>();
  for (const bar of bars) {
    const stamp = Math.floor(Date.parse(bar.time) / 1000) as UTCTimestamp;
    if (Number.isFinite(stamp) && Number.isFinite(bar.close)) valid.set(stamp, { ...bar, stamp });
  }
  return [...valid.values()].sort((a, b) => a.stamp - b.stamp);
}

function hasCandle(bar: ChartPoint): bar is ChartPoint & { open: number; high: number; low: number } {
  const { open, high, low, close } = bar;
  return open != null && high != null && low != null && [open, high, low].every(Number.isFinite)
    && high >= Math.max(open, close) && low <= Math.min(open, close);
}

export default function ChartTerminal({ ticker, asset, period, loading, onPeriod, onClose }: {
  ticker: string; asset: AssetDetail | null; period: string; loading: boolean;
  onPeriod: (period: string) => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const surface = useRef<HTMLDivElement>(null);
  const main = useRef<ISeriesApi<"Candlestick"> | ISeriesApi<"Line"> | null>(null);
  const indicator = useRef<ISeriesApi<"Line"> | null>(null);
  const [picked, setPicked] = useState<ChartPoint>();
  const [study, setStudy] = useState(false);
  const [draft, setDraft] = useState("");
  const storageKey = `triada:chart-levels:v1:${ticker}`;
  const [levels, setLevels] = useState<number[]>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
      return Array.isArray(saved) ? saved.filter((value): value is number =>
        typeof value === "number" && Number.isFinite(value) && value > 0).slice(0, 12) : [];
    } catch { return []; }
  });
  const [localOnly, setLocalOnly] = useState(false);
  const bars = useMemo(() => normalizeBars(loading ? [] : asset?.bars ?? []), [asset?.bars, loading]);
  const intraday = bars[0]?.time.length > 10;
  const recent = picked ?? bars.at(-1);
  const minTick = bars.length && Math.abs(bars.at(-1)!.close) < 1 ? 0.00000001 : 0.01;

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const app = window.Telegram?.WebApp;
    const enter = app && !app.isFullscreen && app.isVersionAtLeast?.("8.0") && app.requestFullscreen;
    if (enter) { try { app.requestFullscreen?.(); } catch { /* The in-app dialog still fills the viewport. */ } }
    return () => {
      if (enter) { try { app.exitFullscreen?.(); } catch { /* Older clients can keep the in-app view. */ } }
      document.body.style.overflow = previousOverflow;
      node.close();
    };
  }, []);

  useEffect(() => {
    const node = surface.current;
    setPicked(undefined);
    if (!node || bars.length < 2) return;
    const chart = createChart(node, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#0b0c0e" }, textColor: "#a9afb8", attributionLogo: true },
      localization: { locale: "ru-RU", priceFormatter: (value: number) => precision.format(value) },
      grid: { vertLines: { color: "#1d2025" }, horzLines: { color: "#1d2025" } },
      rightPriceScale: { borderColor: "#24272c", scaleMargins: { top: .1, bottom: .24 } },
      timeScale: { borderColor: "#24272c", timeVisible: intraday, secondsVisible: false, rightOffset: 3 },
      crosshair: { mode: CrosshairMode.Normal },
      handleScale: { pinch: true, mouseWheel: true, axisPressedMouseMove: true },
      handleScroll: { pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
    });
    const candleBars = bars.filter(hasCandle);
    const priceFormat = { precision: minTick === .01 ? 2 : 8, minMove: minTick };
    if (candleBars.length >= 2 && candleBars.length === bars.length) {
      const candles = chart.addSeries(CandlestickSeries, { upColor: up, downColor: down,
        wickUpColor: up, wickDownColor: down, borderVisible: false, priceFormat });
      candles.setData(candleBars.map(({ stamp: time, open, high, low, close }) => ({ time, open, high, low, close })));
      main.current = candles;
    } else {
      const line = chart.addSeries(LineSeries, { color: up, lineWidth: 2, priceFormat });
      line.setData(bars.map(({ stamp: time, close: value }) => ({ time, value })));
      main.current = line;
    }
    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "", priceFormat: { type: "volume" },
      lastValueVisible: false, priceLineVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: .82, bottom: 0 } });
    volume.setData(bars.flatMap(bar => bar.volume != null && Number.isFinite(bar.volume) && bar.volume >= 0
      ? [{ time: bar.stamp, value: bar.volume, color: bar.open == null || bar.close >= bar.open ? "#355a4b" : "#643d42" }] : []));
    const average = chart.addSeries(LineSeries, { color: "#cfaf76", lineWidth: 1, visible: false,
      lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
    average.setData(bars.slice(19).map((bar, i) => ({ time: bar.stamp,
      value: bars.slice(i, i + 20).reduce((sum, item) => sum + item.close, 0) / 20 })));
    indicator.current = average;
    const points = new Map(bars.map(bar => [bar.stamp, bar]));
    chart.subscribeCrosshairMove(event => setPicked(typeof event.time === "number" ? points.get(event.time) : undefined));
    chart.timeScale().fitContent();
    return () => { main.current = null; indicator.current = null; chart.remove(); };
  }, [bars, intraday, minTick]);

  useEffect(() => {
    indicator.current?.applyOptions({ visible: study });
  }, [bars, study]);

  useEffect(() => {
    const series = main.current;
    if (!series) return;
    const lines: IPriceLine[] = levels.map(price => series.createPriceLine({
      price, color: "#cfaf76", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true,
    }));
    return () => { if (main.current === series) lines.forEach(line => series.removePriceLine(line)); };
  }, [bars, levels]);

  const parsed = Number(draft.replace(",", "."));
  const canAdd = Number.isFinite(parsed) && parsed > 0 && !levels.includes(parsed) && levels.length < 12;
  function save(next: number[]) {
    setLevels(next);
    try { localStorage.setItem(storageKey, JSON.stringify(next)); }
    catch { setLocalOnly(true); }
  }

  return <dialog ref={dialog} className="chart-workspace" aria-labelledby="chart-terminal-title"
    onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className="chart-workspace-header">
      <div><h2 id="chart-terminal-title">{ticker}</h2><small>{[asset?.source, asset?.interval, intraday && "UTC"].filter(Boolean).join(" · ")}</small></div>
      <strong>{formatQuote(asset?.price, ticker, asset?.currency)}</strong>
      <button type="button" className="text-action" onClick={onClose}>Готово</button>
    </header>
    <div className="terminal-chart-periods chart-workspace-periods" aria-label="Период терминала">
      {chartPeriods.map(([label, id]) => <button key={id} type="button" aria-pressed={period === id}
        onClick={() => { if (id !== period) { setPicked(undefined); onPeriod(id); } }}>{label}</button>)}
    </div>
    <div className="chart-workspace-readout">
      {recent && <><time dateTime={recent.time}>{barDate.format(recent.stamp * 1000)}{intraday && ` · ${barTime.format(recent.stamp * 1000)}`}</time>
        <span>{[["Откр.", recent.open], ["Макс.", recent.high], ["Мин.", recent.low], ["Закр.", recent.close]]
          .flatMap(([label, value]) => typeof value === "number" ? [`${label} ${precision.format(value)}`] : []).join(" · ")}
          {recent.volume != null && ` · Объём ${compact.format(recent.volume)}`}</span></>}
    </div>
    <div className="chart-workspace-plot">
      <div ref={surface} className="chart-workspace-surface" aria-label={`Интерактивный график ${ticker}`}/>
      {bars.length < 2 && <p role="status">{loading ? "Загружаем выбранный период…" : "Нет истории за выбранный период."}</p>}
    </div>
    {asset?.chart_note && !loading && <small className="chart-workspace-note">{asset.chart_note}</small>}
    <div className="chart-workspace-tools">
      <button type="button" aria-pressed={study} disabled={bars.length < 20} onClick={() => setStudy(value => !value)}>SMA 20</button>
      <details>
        <summary>Уровни{levels.length > 0 && ` · ${levels.length}`}</summary>
        <div className="chart-workspace-levels">
          <form onSubmit={event => { event.preventDefault(); if (canAdd) { save([...levels, parsed]); setDraft(""); } }}>
            <input inputMode="decimal" aria-label="Цена уровня" placeholder={recent ? String(recent.close) : "Цена"} value={draft} onChange={event => setDraft(event.target.value)}/>
            <button type="submit" disabled={!canAdd}>Добавить</button>
          </form>
          {levels.map(level => <button key={level} type="button" onClick={() => save(levels.filter(item => item !== level))}
            aria-label={`Удалить уровень ${precision.format(level)}`}>{precision.format(level)} ×</button>)}
          <small>{localOnly ? "Уровни доступны до закрытия графика." : "Уровни сохраняются на этом устройстве."}</small>
        </div>
      </details>
      <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a>
    </div>
  </dialog>;
}
