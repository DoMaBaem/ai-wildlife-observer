const EMA_ALPHA = 0.15;

export class LiveSensorHistory {
  constructor(keys, limit) {
    this.keys = keys;
    this.limit = limit;
    this.rows = [];
    // The EMA just before the retained window lets late samples update every following point.
    this.priorEma = {};
    this.priorTime = null;
  }

  merge(incoming) {
    const byTime = new Map(this.rows.map((row) => [row.sampled_at, row]));
    const previousSize = byTime.size;
    for (const row of incoming) {
      const time = row?.sampled_at;
      if (time && (!this.priorTime || time > this.priorTime)) byTime.set(time, row);
    }
    if (byTime.size === previousSize) return false;

    const ordered = [...byTime.values()].sort((a, b) => a.sampled_at.localeCompare(b.sampled_at));
    const ema = {...this.priorEma};
    const keepFrom = Math.max(0, ordered.length - this.limit);
    this.rows = [];
    for (const [index, row] of ordered.entries()) {
      const smoothed = {};
      for (const key of this.keys) {
        const value = row[key];
        if (value != null) ema[key] = ema[key] == null ? value : EMA_ALPHA * value + (1 - EMA_ALPHA) * ema[key];
        smoothed[key] = value == null ? null : ema[key];
      }
      if (index === keepFrom - 1) {
        this.priorTime = row.sampled_at;
        this.priorEma = {...ema};
      }
      if (index >= keepFrom) this.rows.push({...row, smoothed});
    }
    return true;
  }
}
