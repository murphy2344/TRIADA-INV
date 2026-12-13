import { ChevronRight } from "lucide-react";
import { SectorHeatmap } from "./SectorHeatmap";
import { assetSymbol } from "./marketJourney";

const sections: Record<string, string> = {
  "US INDICES": "Индексы США", INTERNATIONAL: "Мировые индексы", CRYPTO: "Криптовалюты",
  COMMODITIES: "Сырьё", CURRENCIES: "Валюты", YIELDS: "Доходности", "VOLATILITY & YIELDS": "Волатильность и доходности",
  "TOP GAINERS": "Лидеры роста", "TOP LOSERS": "Лидеры падения",
  "BREAKOUTS (пробой + объем)": "Пробои", "До открытия (BMO)": "До открытия",
  "После закрытия (AMC)": "После закрытия",
  Monday: "Понедельник", Tuesday: "Вторник", Wednesday: "Среда", Thursday: "Четверг",
  Friday: "Пятница", Saturday: "Суббота", Sunday: "Воскресенье",
};
const instruments: Record<string, string> = {
  "S&P 500": "^GSPC", Nasdaq: "^IXIC", "Dow Jones": "^DJI", "Russell 2000": "^RUT",
  "FTSE 100": "^FTSE", DAX: "^GDAXI", Nikkei: "^N225", Shanghai: "000001.SS",
  Bitcoin: "BTC-USD", Ethereum: "ETH-USD", Gold: "GC=F", "WTI Oil": "CL=F",
};
const sectors: Record<string, [string, string]> = {
  XLK: ["Технологии", "Technology"], XLC: ["Коммуникации", "Communication Services"],
  XLE: ["Энергетика", "Energy"], XLRE: ["Недвижимость", "Real Estate"], XLV: ["Здравоохранение", "Healthcare"],
  XLI: ["Промышленность", "Industrials"], XLP: ["Товары первой необходимости", "Consumer Staples"],
  XLF: ["Финансы", "Financials"], XLY: ["Потребительские товары", "Consumer Discretionary"],
  XLB: ["Материалы", "Materials"], XLU: ["Коммунальные услуги", "Utilities"],
};
export function sectorLabel(symbol: string, fallback: string) {
  return sectors[symbol]?.[0] ?? fallback;
}

const legacySectors: Record<string, string> = { "Потреб. (защитн.)": "XLP", "Потреб. (циклич.)": "XLY", "Коммунальные": "XLU" };
const percent = new Intl.NumberFormat("ru-RU", { signDisplay: "exceptZero", maximumFractionDigits: 2 });
const numbers = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });

type Row = { label: string; symbol?: string | null; value?: string; change?: number; week?: number; note?: string };
type Block = { heading?: string; rows: Row[]; lines: string[] };

const stripDecoration = (line: string) => line
  .replace(/[\p{Extended_Pictographic}\p{Regional_Indicator}\uFE0F\u200D]/gu, "")
  .replace(/^\s*(?:[•·₿]|\d+\.)\s*/u, "").trim();

function localValue(value: string) {
  const match = value.match(/^(\$)?([+−-]?[\d,]+(?:\.\d+)?)(%)?$/);
  if (!match) return value;
  const number = Number(match[2].replaceAll(",", "").replace("−", "-"));
  return Number.isFinite(number) ? numbers.format(number) + (match[1] ? " $" : match[3] ?? "") : value;
}

function readRow(line: string, edition: string) {
  const quote = line.match(/^(.+?):\s*(\$?[+-]?[\d,.]+%?)\s*\(([+−-]?[\d.]+)%\)$/);
  if (quote && ["MARKET_SNAPSHOT", "GLOBAL_LEADERS", "SCREENER_TOP_MOVERS"].includes(edition)) {
    const [, label, value, change] = quote;
    return { label, value: localValue(value), change: Number(change.replace("−", "-")),
      symbol: edition === "MARKET_SNAPSHOT" ? instruments[label] : assetSymbol(label) };
  }
  const yieldReading = line.match(/^(.+?):\s*([\d,.]+%)$/);
  if (yieldReading && edition === "MARKET_SNAPSHOT") {
    return { label: yieldReading[1], value: localValue(yieldReading[2]) };
  }
  const breakout = line.match(/^([A-Z][A-Z.\d-]*) @ (\$[\d,.]+) \(([+-]?[\d.]+)%\)$/);
  if (breakout && edition === "SCREENER_BREAKOUTS") {
    return { label: breakout[1], symbol: assetSymbol(breakout[1]), value: localValue(breakout[2]), change: Number(breakout[3]) };
  }
  const result = line.match(/^([A-Z][A-Z.\d-]*): факт (\S+) vs прогноз (\S+)(?: \(([+-]?[\d.]+)%\))?$/);
  if (result && edition === "EARNINGS_RECENT") {
    return { label: result[1], symbol: assetSymbol(result[1]),
      note: `Факт ${localValue(result[2])} · прогноз ${localValue(result[3])}`,
      change: result[4] === undefined ? undefined : Number(result[4]) };
  }
  const sector = line.match(/^(.+?)(?: \((XL[A-Z]+)\))?:\s*([+-]?[\d.]+)%(?:\s*\|\s*Неделя:\s*([+-]?[\d.]+)%)?$/);
  if (sector && ["SECTOR_HEATMAP", "SECTOR_PERFORMANCE"].includes(edition)) {
    const [, name, ticker, day, week] = sector;
    const symbol = ticker || legacySectors[name] || Object.keys(sectors).find(key => sectors[key].includes(name));
    return { label: symbol ? sectorLabel(symbol, name) : name, symbol, change: Number(day),
      week: week === undefined ? undefined : Number(week) };
  }
  const earnings = line.match(/^([A-Z][A-Z.\d-]*)(?:\s+—\s+(\d{2}\.\d{2})|\s+\(([^)]+)\)|$)$/);
  if (earnings && edition.startsWith("EARNINGS_")) {
    return { label: earnings[1], symbol: assetSymbol(earnings[1]), value: earnings[2] || undefined, note: earnings[3] };
  }
  return null;
}

function blocksFor(body: string, edition: string, title: string) {
  const blocks: Block[] = [];
  let block: Block = { rows: [], lines: [] };
  const push = () => {
    if (block.rows.length || block.lines.length) blocks.push(block);
    block = { rows: [], lines: [] };
  };
  for (const raw of body.split(/\r?\n/)) {
    const line = stripDecoration(raw);
    if (!line) {
      if (block.lines.length) push();
      continue;
    }
    if (/^(?:#[\p{L}\d_]+\s*)+$/u.test(line) || line.toLowerCase() === title.toLowerCase()
      || /^(?:(?:MARKET PULSE|SECTOR PERFORMANCE)\s+—\s+\d|SCREENER:\s*\w+$|ОБНОВЛЕНО:|СКОРО ОТЧЁТНОСТЬ$|EARNINGS (?:TODAY|THIS WEEK)$|ПОЗИЦИИ КРУПНЫХ ИГРОКОВ \(COT\)$)/i.test(line)) continue;
    const heading = line.endsWith(":") ? line.slice(0, -1) : "";
    if (heading && (sections[heading] || ["Сегодня", "Ротация секторов", "Настроение"].includes(heading))) {
      push();
      block.heading = sections[heading] ?? heading;
      continue;
    }
    if (edition === "SCREENER_BREAKOUTS" && block.rows.length && /^(Объем|Пробил):/.test(line)) {
      const row = block.rows.at(-1)!;
      row.note = [row.note, line].filter(Boolean).join(" · ");
      continue;
    }
    const row = readRow(line, edition);
    if (row) {
      if (block.lines.length) push();
      block.rows.push(row);
      continue;
    }
    if (block.rows.length) push();
    block.lines.push(line);
  }
  push();
  return blocks;
}

function Change({ value }: { value?: number }) {
  return <span className="brief-movement" data-direction={value ? value > 0 ? "up" : "down" : undefined}>
    {value === undefined ? "—" : percent.format(value) + "%"}
  </span>;
}

function readSignalRows(body: string): Row[] {
  const clean = body.replace(/[\p{Extended_Pictographic}\uFE0F]/gu, "");
  const pattern = /([A-Z^][A-Z0-9.^=-]{0,14})\s+—\s+(Лонг|Шорт|Нейтрально)\s*·\s*горизонт (\d+) ч\s+Цена входа:\s*([\d,.]+)\s*→\s*итог:\s*([\d,.]+)\s*\(доходность по направлению:\s*([+−-]?[\d.]+)%\)/giu;
  return Array.from(clean.matchAll(pattern), ([, label, side, horizon, entry, exit, change]) => ({
    label, symbol: assetSymbol(label), note: `${side} · ${horizon} ч`,
    value: `${localValue(entry)} → ${localValue(exit)}`, change: Number(change.replace("−", "-")),
  }));
}

export function EditionReport({ body, edition, title, onSelect, heatmap, symbols }: {
  body: string; edition: string; title: string; onSelect: (symbol: string) => void; heatmap?: Row[]; symbols?: string[];
}) {
  const signals = edition === "TRACK_RECORD";
  const signalRows = signals ? readSignalRows(body).filter(row => !symbols || (row.symbol && symbols.includes(row.symbol))) : [];
  const blocks = signals
    ? [{ rows: signalRows, lines: signalRows.length ? [] : ["Подробности сверки недоступны."] }]
    : heatmap?.length ? [{ rows: heatmap, lines: [] }] : blocksFor(body, edition, title);
  const cot = edition === "COT_REPORT";
  return <div className="edition-report">{blocks.map((block, index) => {
    const week = block.rows.some(row => row.week !== undefined);
    const heat = edition === "SECTOR_HEATMAP" && block.rows.length > 0;
    const [contract, net, positions] = block.lines;
    const exposure = cot ? net?.match(/нетто:\s*([+-]?[\d,]+)\s+контрактов/i) : undefined;
    const pair = exposure && positions?.match(/лонг:\s*([\d,]+)\s*\/\s*шорт:\s*([\d,]+)/i);
    const netNumber = exposure ? Number(exposure[1].replaceAll(",", "")) : 0;
    return <section className="edition-block" key={index}>
      {block.heading && <h4>{block.heading}</h4>}
      {heat ? <SectorHeatmap sectors={block.rows} onSelect={onSelect}/> : block.rows.length > 0 && <div className={`edition-data${signals ? " edition-data--signals" : ""}${week ? " edition-data--weekly" : ""}`}>
        {week && <div className="edition-data-row edition-data-labels"><span>Сектор</span><span>День</span><span>Неделя</span></div>}
        {block.rows.map((row, i) => <div className="edition-data-row" key={i}>
          <span>{row.symbol ? <button className="edition-asset" onClick={() => onSelect(row.symbol!)}>{row.label}<ChevronRight size={13}/></button> : <b>{row.label}</b>}
            {row.symbol && row.symbol !== row.label && !row.symbol.startsWith("^") && <small>{row.symbol}</small>}
            {row.note && <small>{row.note}</small>}</span>
          {row.value && <strong>{row.value}</strong>}
          {(row.change !== undefined || week) && <Change value={row.change}/>}
          {week && <Change value={row.week}/>}
        </div>)}
      </div>}
      {exposure ? <div className="edition-contract">
        <h4>{contract}</h4>
        <dl><div><dt>Нетто</dt><dd className="brief-movement" data-direction={netNumber ? netNumber > 0 ? "up" : "down" : undefined}>{percent.format(netNumber)}</dd></div>
          {pair && <><div><dt>Лонг</dt><dd>{localValue(pair[1])}</dd></div><div><dt>Шорт</dt><dd>{localValue(pair[2])}</dd></div></>}</dl>
        {block.lines.slice(pair ? 3 : 2).map((line, i) => <p key={i}>{line}</p>)}
      </div> : block.lines.length > 0 && <div className="edition-prose">{block.lines.map((line, i) => <p key={i}>{line}</p>)}</div>}
    </section>;
  })}</div>;
}
