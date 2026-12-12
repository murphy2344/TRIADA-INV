type SectorTile = { label: string; symbol?: string | null; change?: number | null };
type WeightedTile = SectorTile & { weight: number };
type Rect = { x: number; y: number; width: number; height: number };
type PlacedTile = WeightedTile & Rect;

const percent = new Intl.NumberFormat("ru-RU", {
  signDisplay: "exceptZero", minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const colors = {
  up: ["#202e29", "#233b30", "#284938", "#2c5742"],
  down: ["#30272a", "#3b2a30", "#492f37", "#57343e"],
};

function layout(tiles: WeightedTile[], rect: Rect): PlacedTile[] {
  if (tiles.length <= 1) return tiles.map(tile => ({ ...tile, ...rect }));
  const total = tiles.reduce((sum, tile) => sum + tile.weight, 0);
  let split = 1;
  let weight = tiles[0].weight;
  while (split < tiles.length - 1 && weight + tiles[split].weight / 2 < total / 2) {
    weight += tiles[split].weight;
    split += 1;
  }

  const { x, y, width, height } = rect;
  const fraction = weight / total;
  if (width >= height) {
    const nextWidth = width * fraction;
    return [
      ...layout(tiles.slice(0, split), { x, y, width: nextWidth, height }),
      ...layout(tiles.slice(split), { x: x + nextWidth, y, width: width - nextWidth, height }),
    ];
  }
  const nextHeight = height * fraction;
  return [
    ...layout(tiles.slice(0, split), { x, y, width, height: nextHeight }),
    ...layout(tiles.slice(split), { x, y: y + nextHeight, width, height: height - nextHeight }),
  ];
}

export function SectorHeatmap({ sectors, onSelect }: {
  sectors: SectorTile[]; onSelect: (symbol: string) => void;
}) {
  if (!sectors.length) return <p className="empty-state">Данные по секторам пока недоступны.</p>;
  const readings = sectors.map(sector => ({
    ...sector, change: Number.isFinite(sector.change) ? sector.change : null,
  }));
  const max = Math.max(...readings.map(sector => Math.abs(sector.change ?? 0)));
  const tiles = readings
    .map(sector => ({ ...sector, weight: 1 + (max ? 2 * Math.abs(sector.change ?? 0) / max : 0) }))
    .sort((a, b) => b.weight - a.weight);
  const height = tiles.length <= 4 ? 0.6 : 1.1;

  return <figure className="sector-mosaic" aria-label="Тепловая карта секторов">
    <div className="sector-mosaic-grid" style={{ aspectRatio: 1 / height }}>
      {layout(tiles, { x: 0, y: 0, width: 1, height }).map(tile => {
        const { symbol, label, change } = tile;
        const direction = change == null || change === 0 ? "flat" : change > 0 ? "up" : "down";
        const intensity = Math.min(3, Math.floor(4 * Math.abs(change ?? 0) / (max || 1)));
        const value = change == null ? "—" : percent.format(change) + "%";
        const Tag = symbol ? "button" : "div";
        return <Tag className="sector-mosaic-tile" key={symbol ?? label}
          data-direction={direction}
          aria-label={`${label}${symbol ? ` (${symbol})` : ""}, ${change == null ? "нет данных" : value}`}
          title={label}
          onClick={symbol ? () => onSelect(symbol) : undefined}
          style={{
            left: `${tile.x * 100}%`, top: `${tile.y / height * 100}%`,
            width: `calc(${tile.width * 100}% - 3px)`, height: `calc(${tile.height / height * 100}% - 3px)`,
            backgroundColor: direction === "flat" ? "#222326" : colors[direction][intensity],
          }}>
          <strong>{symbol ?? label}</strong>
          <span>{value}</span>
          {symbol && <small>{label}</small>}
        </Tag>;
      })}
    </div>
    <figcaption className="sector-mosaic-caption">
      <span><i data-direction="down"/>Падение</span>
      <span><i data-direction="flat"/>Без изменений</span>
      <span><i data-direction="up"/>Рост</span>
      <p>Чем сильнее изменение, тем крупнее плитка. Серый с тире означает, что данных нет.</p>
    </figcaption>
  </figure>;
}
