import { Price, Skeleton } from "./Motion";
import { follow } from "./live";
import { EdgeBack } from "./EdgeBack";
import FuturesChart, { futuresContract } from "./FuturesChart";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries, ColorType, createChart, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  PriceScaleMode, type IChartApi, type ISeriesApi, type UTCTimestamp,
} from "lightweight-charts";
import { ChevronLeft, Home, RotateCcw, Ruler, SlidersHorizontal } from "lucide-react";
import { ema, macd, rsi, sma } from "./chartStudies";
import { getChartHistory, type AssetDetail, type PriceBar } from "./api";
import { chartPeriods } from "./PriceChart";
import { formatQuote } from "./marketFormat";


const barDate = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeZone: "UTC" });
const barTime = new Intl.DateTimeFormat("ru-RU", { timeStyle: "short", timeZone: "UTC" });
const twoDecimals = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const precision = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 8 });
const compact = new Intl.NumberFormat("ru-RU", { notation: "compact" });
const signedPercent = new Intl.NumberFormat("ru-RU", {
  style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
});
const signedPrice = new Intl.NumberFormat("ru-RU", {
  maximumFractionDigits: 8, signDisplay: "exceptZero",
});
const up = "#8bc5ac";
const down = "#e68e91";

type ChartPoint = PriceBar & { stamp: UTCTimestamp };
type Measurement = { start?: ChartPoint; end?: ChartPoint };
type Oscillator = "" | "rsi" | "macd";

function fitChart(chart: IChartApi, count: number, period: string) {
  chart.priceScale("right").applyOptions({ autoScale: true });
  const scale = chart.timeScale();
  if (period) scale.fitContent();
  else scale.setVisibleLogicalRange({ from: Math.max(-1, count - 61), to: count + 2 });
}
function normalizeBars(bars: PriceBar[]) {
  const valid = new Map<number, ChartPoint>();
  for (const bar of bars) {
    const stamp = Math.floor(Date.parse(bar.time) / 1000) as UTCTimestamp;
    if (Number.isFinite(stamp) && Number.isFinite(bar.close)) valid.set(stamp, { ...bar, stamp });
  }
  return [...valid.values()].sort((a, b) => a.stamp - b.stamp);
}

function studyPoints(values: Array<number | null>, bars: ChartPoint[]) {
  return values.flatMap((value, i) => value === null ? [] : [{ time: bars[i].stamp, value }]);
}

function hasCandle(bar: ChartPoint): bar is ChartPoint & { open: number; high: number; low: number } {
  const { open, high, low, close } = bar;
  return open != null && high != null && low != null && [open, high, low].every(Number.isFinite)
    && high >= Math.max(open, close) && low <= Math.min(open, close);
}

const intervals = [["5m", "5 мин"], ["15m", "15 мин"], ["30m", "30 мин"],
  ["1h", "1 ч"], ["1d", "1 д"], ["1wk", "1 нед"]] as const;
const intervalNames = new Map<string, string>([...intervals, ["1m", "1 мин"], ["60m", "1 ч"]]);
const periodIntervals: Record<string, string> = {
  "1d": "5m", "5d": "30m", "1mo": "1d", "3mo": "1d", "6mo": "1d",
  ytd: "1d", "1y": "1d", "2y": "1wk", "5y": "1wk", "10y": "1wk",
};
const demoPeriodBars: Record<string, number> = {
  "1d": 78, "5d": 65, "1mo": 21, "3mo": 63, "6mo": 126,
  "1y": 252, "2y": 104, "5y": 260, "10y": 520,
};
type History = Awaited<ReturnType<typeof getChartHistory>>;

function demoHistory(asset: AssetDetail | null, interval: string, period: string): History {
  const minutes = { "5m": 5, "15m": 15, "30m": 30, "1h": 60, "1d": 1440, "1wk": 10080 }[interval] ?? 5;
  const price = asset?.price ?? 100;
  const intraday = minutes < 1440;
  const sessionBars = intraday ? Math.floor(390 / minutes) : 1;
  const end = Date.UTC(2026, 11, 11, 14, 30);
  const elapsedDays = (end - Date.UTC(2026, 0, 1)) / 86_400_000;
  const count = period === "ytd" ? Math.round(elapsedDays * 5 / 7)
    : demoPeriodBars[period] ?? Math.min(280, Math.max(75, 4 * sessionBars));
  const closeAt = (i: number) => price * (1 + (.35 * Math.sin(i / 9) + .7 * Math.cos(i / 27) + i / count - 1) / 100);
  const bars = Array.from({ length: count }, (_, i) => {
    const remaining = count - i - 1;
    const stamp = new Date(end - (intraday
      ? (Math.floor(remaining / sessionBars) * 1440 - (sessionBars - 1 - remaining % sessionBars) * minutes)
      : minutes === 1440 ? (remaining + 2 * Math.floor((remaining + 2) / 5)) * minutes : remaining * minutes) * 60_000).toISOString();
    const open = closeAt(i - 1), close = closeAt(i);
    return { time: intraday ? stamp : stamp.slice(0, 10), open, close,
      high: Math.max(open, close) + price * .0008, low: Math.min(open, close) - price * .0007, volume: 30_000 + i % 17 * 4200 };
  });
  return { bars, interval, source: "Демо" };
}

export default function ChartTerminal({ ticker, asset, initData, preview, onHome, onClose }: {
  ticker: string; asset: AssetDetail | null; initData: string; preview: boolean;
  onHome: () => void; onClose: () => void;
}) {
  const [interval, setInterval] = useState("5m");
  const [period, setPeriod] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [remote, setRemote] = useState<{ interval: string; period: string; attempt: number; data: History | null }>();
  useEffect(() => {
    if (preview) return;
    return follow(30_000, async signal => {
      try {
        const data = await getChartHistory(initData, ticker, interval, period, signal);
        if (!signal.aborted) setRemote(old => old?.interval === interval && old.period === period && old.attempt === attempt
          && JSON.stringify(old.data) === JSON.stringify(data) ? old : { interval, period, attempt, data });
      } catch {
        if (!signal.aborted) setRemote(old => old?.interval === interval && old.period === period && old.attempt === attempt
          ? old : { interval, period, attempt, data: null });
      }
    });
  }, [attempt, initData, interval, period, preview, ticker]);
  const demo = useMemo(() => preview ? demoHistory(asset, interval, period) : null, [asset, interval, period, preview]);
  const response = remote?.interval === interval && remote.period === period && remote.attempt === attempt ? remote : undefined;
  const history = demo ?? response?.data;
  const loading = !preview && !response;
  const fallbackChart = !preview && !loading && Boolean(futuresContract(ticker));
  const error = !preview && response?.data === null;
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<{ key: string; range: import("lightweight-charts").LogicalRange | null } | null>(null);
  const surface = useRef<HTMLDivElement>(null);
  const plot = useRef<{
    chart: IChartApi;
    candles: ISeriesApi<"Candlestick"> | null;
    line: ISeriesApi<"Line">;
    volume: ISeriesApi<"Histogram">;
    smaLine: ISeriesApi<"Line">;
    emaLine: ISeriesApi<"Line">;
    ruler: ISeriesApi<"Line">;
  } | null>(null);
  const [picked, setPicked] = useState<ChartPoint>();
  const [chartType, setChartType] = useState<"candles" | "line">("candles");
  const [showVolume, setShowVolume] = useState(true);
  const [showSma, setShowSma] = useState(false);
  const [showEma, setShowEma] = useState(false);
  const [logScale, setLogScale] = useState(false);
  const [oscillator, setOscillator] = useState<Oscillator>("");
  const [measurement, setMeasurement] = useState<Measurement | null>(null);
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
  const bars = useMemo(() => normalizeBars(history?.bars ?? []), [history?.bars]);
  const candleBars = useMemo(() => bars.filter(hasCandle), [bars]);
  const canShowCandles = bars.length >= 2 && candleBars.length === bars.length;
  const hasVolume = bars.some(bar => bar.volume != null && Number.isFinite(bar.volume) && bar.volume >= 0);
  const canUseLog = bars.length >= 2 && bars.every(bar => bar.close > 0 && (bar.low ?? bar.close) > 0);
  const intraday = Boolean(bars[0] && bars[0].time.length > 10);
  const closes = useMemo(() => bars.map(bar => bar.close), [bars]);
  const studies = useMemo(() => ({
    sma: sma(closes, 20), ema: ema(closes, 20), rsi: rsi(closes, 14), macd: macd(closes),
  }), [closes]);
  const byTime = useMemo(() => new Map(bars.map(bar => [bar.stamp, bar])), [bars]);
  const start = measurement?.start && byTime.get(measurement.start.stamp);
  const end = measurement?.end && byTime.get(measurement.end.stamp);
  const delta = start && end ? end.close - start.close : null;
  const distance = start && end ? Math.abs(bars.indexOf(end) - bars.indexOf(start)) : 0;
  const recent = (picked && byTime.get(picked.stamp)) ?? bars.at(-1);
  const recentIndex = recent ? bars.indexOf(recent) : -1;
  const studyReadout = [
    { label: "SMA 20", value: showSma ? studies.sma[recentIndex] : null, color: "sma" },
    { label: "EMA 20", value: showEma ? studies.ema[recentIndex] : null, color: "ema" },
    { label: "RSI 14", value: oscillator === "rsi" ? studies.rsi[recentIndex] : null, color: "rsi" },
    { label: "MACD", value: oscillator === "macd" && bars.length >= 34 ? studies.macd.lines[recentIndex - 25] : null, color: "ema" },
    { label: "Сигнал", value: oscillator === "macd" ? studies.macd.signal[recentIndex - 25] : null, color: "sma" },
  ].filter(item => item.value != null);
  const minTick = bars.length && Math.abs(bars.at(-1)!.close) < 1 ? 0.00000001 : 0.01;

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
      node.close();
    };
  }, []);

  const chartKey = [ticker, interval, period, canShowCandles, intraday, minTick, bars.length >= 2].join(":");
  const pointsRef = useRef(byTime);
  const previous = useRef<ChartPoint[]>([]);
  useEffect(() => {
    const node = surface.current;
    setPicked(undefined);
    setMeasurement(current => current ? {} : null);
    if (!node || bars.length < 2) return;
    const chart = createChart(node, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#0b0c0e" }, textColor: "#a9afb8", attributionLogo: true },
      localization: { locale: "ru-RU", priceFormatter: (value: number) => precision.format(value) },
      grid: { vertLines: { color: "#1d2025" }, horzLines: { color: "#1d2025" } },
      rightPriceScale: { borderColor: "#24272c", scaleMargins: { top: .1, bottom: .24 } },
      timeScale: { borderColor: "#24272c", timeVisible: intraday, secondsVisible: false, rightOffsetPixels: 12 },
      crosshair: { mode: CrosshairMode.Normal },
      handleScale: { pinch: true, mouseWheel: true, axisPressedMouseMove: true },
      handleScroll: { pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
    });
    const priceFormat = { precision: minTick === .01 ? 2 : 8, minMove: minTick };
    const candles = canShowCandles ? chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false, priceFormat,
    }) : null;
    candles?.setData(candleBars.map(({ stamp: time, open, high, low, close }) => ({ time, open, high, low, close })));
    const line = chart.addSeries(LineSeries, { color: up, lineWidth: 2, priceFormat, visible: !candles });
    line.setData(bars.map(({ stamp: time, close: value }) => ({ time, value })));
    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "", priceFormat: { type: "volume" },
      lastValueVisible: false, priceLineVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: .82, bottom: 0 } });
    volume.setData(bars.flatMap(bar => bar.volume != null && Number.isFinite(bar.volume) && bar.volume >= 0
      ? [{ time: bar.stamp, value: bar.volume, color: bar.open == null || bar.close >= bar.open ? "#355a4b" : "#643d42" }] : []));
    const overlayOptions = { visible: false, lastValueVisible: false, priceLineVisible: false,
      crosshairMarkerVisible: false, lineWidth: 1 as const };
    const smaLine = chart.addSeries(LineSeries, { ...overlayOptions, color: "#cfaf76" });
    const emaLine = chart.addSeries(LineSeries, { ...overlayOptions, color: "#84ade8" });
    const ruler = chart.addSeries(LineSeries, {
      ...overlayOptions, color: "#d8dee8", lineStyle: LineStyle.Dashed, pointMarkersVisible: true,
    });

    smaLine.setData(studyPoints(studies.sma, bars));
    emaLine.setData(studyPoints(studies.ema, bars));
    plot.current = { chart, candles, line, volume, smaLine, emaLine, ruler };
    pointsRef.current = byTime;
    previous.current = bars;
    let cursorFrame: number | undefined;
    let pending: ChartPoint | undefined;
    chart.subscribeCrosshairMove(event => {
      pending = typeof event.time === "number" ? pointsRef.current.get(event.time) : undefined;
      if (cursorFrame !== undefined) return;
      cursorFrame = requestAnimationFrame(() => {
        cursorFrame = undefined;
        setPicked(pending);
      });
    });
    chart.subscribeClick(event => {
      const point = typeof event.time === "number" ? pointsRef.current.get(event.time) : undefined;
      if (!point) return;
      setMeasurement(current => {
        if (!current) return null;
        if (!current.start || current.end) return { start: point };
        return current.start.stamp === point.stamp ? current : { start: current.start, end: point };
      });
    });
    const key = [ticker, interval, period].join(":");
    const saved = viewport.current;
    if (saved?.key === key && saved.range) chart.timeScale().setVisibleLogicalRange(saved.range);
    else fitChart(chart, bars.length, period);
    return () => {
      viewport.current = { key, range: chart.timeScale().getVisibleLogicalRange() };
      if (cursorFrame !== undefined) cancelAnimationFrame(cursorFrame);
      plot.current = null;
      chart.remove();
    };
  }, [chartKey]);

  // A new quote must not replace the chart, cursor, or the user's zoom.
  useEffect(() => {
    const current = plot.current;
    const old = previous.current;
    pointsRef.current = byTime;
    if (!current || old === bars) return;
    previous.current = bars;
    const tailOnly = old.length >= 2 && bars.length >= old.length &&
      old.at(-1)?.stamp === bars[old.length - 1].stamp &&
      old.slice(0, -1).every((a, i) => {
        const b = bars[i];
        return a.stamp === b.stamp && a.close === b.close && a.open === b.open &&
          a.low === b.low && a.high === b.high && a.volume === b.volume;
      });
    const tail = tailOnly ? bars.slice(old.length - 1) : bars;
    if (tailOnly) {
      for (const bar of tail) {
        const { stamp: time, close } = bar;
        if (hasCandle(bar)) current.candles?.update({ time, open: bar.open, high: bar.high, low: bar.low, close });
        current.line.update({ time, value: close });
      }
    } else {
      current.candles?.setData(candleBars.map(({ stamp: time, open, high, low, close }) => ({ time, open, high, low, close })));
      current.line.setData(bars.map(({ stamp: time, close: value }) => ({ time, value })));
    }
    const volumes = (rows: ChartPoint[]) => rows.flatMap(bar =>
      bar.volume != null && Number.isFinite(bar.volume) && bar.volume >= 0
        ? [{ time: bar.stamp, value: bar.volume, color: bar.open == null || bar.close >= bar.open ? "#355a4b" : "#643d42" }] : []);
    if (tailOnly && volumes(tail).length === tail.length) volumes(tail).forEach(item => current.volume.update(item));
    else current.volume.setData(volumes(bars));
    for (const [series, values] of [[current.smaLine, studies.sma], [current.emaLine, studies.ema]] as const) {
      if (tailOnly) studyPoints(values.slice(old.length - 1), tail).forEach(item => series.update(item));
      else series.setData(studyPoints(values, bars));
    }
  }, [bars, byTime, studies, candleBars]);

  useEffect(() => {
    const current = plot.current;
    if (!current) return;
    const showCandles = chartType === "candles" && canShowCandles;
    current.candles?.applyOptions({ visible: showCandles });
    current.line.applyOptions({ visible: !showCandles });
    current.volume.applyOptions({ visible: showVolume });
    current.smaLine.applyOptions({ visible: showSma });
    current.emaLine.applyOptions({ visible: showEma });
    current.chart.priceScale("right").applyOptions({
      mode: logScale && canUseLog ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      scaleMargins: { top: .1, bottom: showVolume && hasVolume ? .23 : .12 },
    });
  }, [bars, canShowCandles, canUseLog, chartType, hasVolume, logScale, showEma, showSma, showVolume]);

  const writeStudy = useRef<((data: typeof studies, rows: ChartPoint[]) => void) | null>(null);
  const ready = bars.length >= (oscillator === "rsi" ? 15 : 34);
  useEffect(() => {
    const current = plot.current;
    if (!current || !oscillator || !ready) return;
    const { chart } = current;
    const decoration = { priceLineVisible: false, lastValueVisible: false };
    const lineOptions = { ...decoration, lineWidth: 1 as const };
    const pane = chart.addPane();
    pane.setHeight(90);
    if (oscillator === "rsi") {
      const study = pane.addSeries(LineSeries, {
        ...lineOptions, color: "#a6baf2",
        autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
      });
      writeStudy.current = (data, rows) => study.setData(studyPoints(data.rsi, rows));
      for (const price of [30, 70]) {
        study.createPriceLine({ price, color: "#666e83", lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false });
      }
    } else {
      const barsSeries = pane.addSeries(HistogramSeries, decoration);
      const macdLine = pane.addSeries(LineSeries, { ...lineOptions, color: "#84ade8" });
      const signalLine = pane.addSeries(LineSeries, { ...lineOptions, color: "#cfaf76" });
      writeStudy.current = (data, rows) => {
        const points = rows.slice(25);
        const { lines, signal, histogram } = data.macd;
        barsSeries.setData(studyPoints(histogram, points).map(point => ({
          ...point, color: point.value >= 0 ? "#355a4b" : "#643d42",
        })));
        macdLine.setData(studyPoints(lines, points));
        signalLine.setData(studyPoints(signal, points));
      };
    }
    return () => {
      writeStudy.current = null;
      if (plot.current === current) chart.removePane(pane.paneIndex());
    };
  }, [chartKey, oscillator, ready]);

  useEffect(() => { writeStudy.current?.(studies, bars); }, [chartKey, oscillator, bars, studies]);

  useEffect(() => {
    const ruler = plot.current?.ruler;
    if (!ruler) return;
    const points = start && bars.includes(start) ? [start] : [];
    if (end && bars.includes(end)) points.push(end);
    ruler.setData(points.sort((a, b) => a.stamp - b.stamp).map(bar => ({ time: bar.stamp, value: bar.close })));
    ruler.applyOptions({ visible: points.length > 0 });
  }, [bars, start, end]);

  useEffect(() => {
    const current = plot.current;
    if (!current) return;
    const series = chartType === "candles" && current.candles ? current.candles : current.line;
    const lines = levels.map(price => series.createPriceLine({
      price, color: "#cfaf76", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true,
    }));
    return () => { if (plot.current === current) lines.forEach(line => series.removePriceLine(line)); };
  }, [chartKey, chartType, levels]);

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
      <button type="button" className="chart-workspace-icon" aria-label="К активу" title="К активу" onClick={onClose}>
        <ChevronLeft size={23} strokeWidth={1.7} aria-hidden="true"/>
      </button>
      <div><h2 id="chart-terminal-title">{ticker}</h2><small>{[
        history?.source, history && intervalNames.get(history.interval), intraday && "UTC",
      ].filter(Boolean).join(" · ")}</small></div>
      <strong><Price>{formatQuote(asset?.observed_at && Date.parse(asset.observed_at) >= (bars.at(-1)?.stamp ?? 0) * 1000 ? asset.price : bars.at(-1)?.close ?? asset?.price, ticker, asset?.currency)}</Price></strong>
      <button type="button" className="chart-workspace-icon" aria-label="На главную" title="На главную" onClick={onHome}>
        <Home size={19} strokeWidth={1.6} aria-hidden="true"/>
      </button>
    </header>
    <div className="chart-workspace-controls">
      <label className="chart-workspace-range">Период
        <select value={period} onChange={event => {
          const next = event.target.value;
          setPicked(undefined);
          setPeriod(next);
          if (next) setInterval(periodIntervals[next]);
        }}>
          <option value="">По интервалу</option>
          {chartPeriods.map(([label, id]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <label className="chart-workspace-range">Свеча
        <select value={interval} onChange={event => {
          setPicked(undefined);
          setPeriod("");
          setInterval(event.target.value);
        }}>
          {intervals.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
    </div>
    <div className="chart-workspace-readout">
      {measurement
        ? <span role="status">{delta !== null && start
          ? `${signedPrice.format(delta)}${start.close !== 0 ? ` · ${signedPercent.format(delta / start.close)}` : ""} · Баров: ${distance}`
          : start ? "Выбери вторую свечу" : "Выбери первую свечу"}<span className="chart-workspace-basis"> · По закрытиям</span></span>
        : recent && <><time dateTime={recent.time}>{barDate.format(recent.stamp * 1000)}{intraday && ` · ${barTime.format(recent.stamp * 1000)}`}</time>
          <span>{[["Откр.", recent.open], ["Макс.", recent.high], ["Мин.", recent.low], ["Закр.", recent.close]]
            .flatMap(([label, value]) => typeof value === "number" ? [`${label} ${precision.format(value)}`] : []).join(" · ")}
            {recent.volume != null && ` · Объём ${compact.format(recent.volume)}`}</span></>}
      {!measurement && studyReadout.length > 0 && <div className="chart-workspace-studies">
        {studyReadout.map(({ label, value, color }) => <span key={label}>
          <i className="chart-workspace-study-key" data-color={color} aria-hidden="true"/>
          {label} {(Math.abs(value!) >= 1 || color === "rsi" ? twoDecimals : precision).format(value!)}
        </span>)}
      </div>}
    </div>
    <div className="chart-workspace-plot">
      <div ref={surface} className="chart-workspace-surface" aria-label={`Интерактивный график ${ticker}`}/>
      {bars.length < 2 && fallbackChart && <FuturesChart ticker={ticker}/>}
      {loading && <Skeleton chart label="Загружаем историю"/>}
      {bars.length < 2 && !fallbackChart && !loading && <p role="status">{error ? "Источник временно недоступен." : "Недостаточно свечей для графика."}
        {!loading && !preview && <button className="text-action" onClick={() => setAttempt(value => value + 1)}>Повторить</button>}</p>}
    </div>
    <small className="chart-workspace-note">{bars.length > 0 && `${barDate.format(bars[0].stamp * 1000)} — ${barDate.format(bars.at(-1)!.stamp * 1000)} · свечей: ${bars.length}`}
      {history && history.interval !== interval && " · Резервный интервал"}</small>
    <footer className="chart-workspace-tools">
      <button type="button" aria-pressed={measurement !== null} disabled={bars.length < 2}
        onClick={() => setMeasurement(current => current ? null : {})}>
        <Ruler size={17} aria-hidden="true"/> Замер
      </button>
      <details>
        <summary><SlidersHorizontal size={17} aria-hidden="true"/> Инструменты</summary>
        <div className="chart-workspace-panel">
          <label>График
            <select value={canShowCandles ? chartType : "line"}
              onChange={event => setChartType(event.target.value === "line" ? "line" : "candles")}>
              <option value="candles" disabled={!canShowCandles}>Свечи</option>
              <option value="line">Линия</option>
            </select>
          </label>
          <label>Объём
            <input type="checkbox" checked={showVolume && hasVolume} disabled={!hasVolume}
              onChange={event => setShowVolume(event.target.checked)}/>
          </label>
          <label>Логарифмическая шкала
            <input type="checkbox" checked={logScale && canUseLog} disabled={!canUseLog}
              onChange={event => setLogScale(event.target.checked)}/>
          </label>
          <label>SMA 20 <span className="chart-workspace-study-key" data-color="sma"/>
            <input type="checkbox" checked={showSma && bars.length >= 20} disabled={bars.length < 20}
              onChange={event => setShowSma(event.target.checked)}/>
          </label>
          <label>EMA 20 <span className="chart-workspace-study-key" data-color="ema"/>
            <input type="checkbox" checked={showEma && bars.length >= 20} disabled={bars.length < 20}
              onChange={event => setShowEma(event.target.checked)}/>
          </label>
          <label>Осциллятор
            <select value={bars.length >= (oscillator === "macd" ? 34 : 15) ? oscillator : ""}
              onChange={event => setOscillator(event.target.value as Oscillator)}>
              <option value="">Без индикатора</option>
              <option value="rsi" disabled={bars.length < 15}>RSI 14</option>
              <option value="macd" disabled={bars.length < 34}>MACD 12/26/9</option>
            </select>
          </label>
          <form onSubmit={event => { event.preventDefault(); if (canAdd) { save([...levels, parsed]); setDraft(""); } }}>
            <input inputMode="decimal" aria-label="Цена горизонтального уровня" placeholder="Цена уровня"
              value={draft} onChange={event => setDraft(event.target.value)}/>
            <button type="submit" disabled={!canAdd}>Добавить</button>
          </form>
          {levels.length > 0 && <div className="chart-workspace-levels">
            {levels.map(level => <button key={level} type="button" onClick={() => save(levels.filter(item => item !== level))}
              aria-label={`Удалить уровень ${precision.format(level)}`}>{precision.format(level)} ×</button>)}
          </div>}
          {localOnly && <small>Уровни доступны до закрытия графика.</small>}
        </div>
      </details>
      <button type="button" className="chart-workspace-reset" aria-label="Сбросить масштаб" title="Сбросить масштаб"
        disabled={bars.length < 2} onClick={() => { if (plot.current) fitChart(plot.current.chart, bars.length, period); }}>
        <RotateCcw size={17} aria-hidden="true"/>
      </button>
    </footer>
    <EdgeBack back={onClose}/>
  </dialog>;
}
