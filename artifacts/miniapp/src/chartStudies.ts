export function sma(values: number[], period: number): Array<number | null> {
  let total = 0;
  return values.map((value, index) => {
    total += value;
    if (index >= period) total -= values[index - period];
    return index >= period - 1 ? total / period : null;
  });
}

export function ema(values: number[], period: number): Array<number | null> {
  let seed = 0;
  let previous: number | null = null;
  const weight = 2 / (period + 1);
  return values.map((value, index) => {
    if (previous !== null) {
      previous += (value - previous) * weight;
      return previous;
    }
    seed += value;
    if (index === period - 1) previous = seed / period;
    return previous;
  });
}

export function rsi(values: number[], period: number): Array<number | null> {
  let gain = 0;
  let loss = 0;
  return values.map((value, index) => {
    if (index === 0) return null;
    const change = value - values[index - 1];
    const up = Math.max(0, change);
    const down = Math.max(0, -change);
    if (index <= period) {
      gain += up / period;
      loss += down / period;
    } else {
      gain += (up - gain) / period;
      loss += (down - loss) / period;
    }
    if (index < period) return null;
    if (loss === 0) return gain === 0 ? 50 : 100;
    return 100 - 100 / (1 + gain / loss);
  });
}

export function macd(values: number[]) {
  const fast = ema(values, 12);
  const slow = ema(values, 26);
  const lines = slow.slice(25).map((value, i) => fast[i + 25]! - value!);
  const signal = ema(lines, 9);
  return { lines, signal, histogram: signal.map((value, i) => value === null ? null : lines[i] - value) };
}
