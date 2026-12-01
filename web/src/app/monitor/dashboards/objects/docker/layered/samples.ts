export interface InstantSample {
  labels: Readonly<Record<string, string>>;
  evalSec: number;
  sample: number;
}

export interface NamedPoint {
  time: number;
  /** 断点保持 null。不要把空样本收成 0。 */
  value: number | null;
}

export interface NamedSeries {
  name: string;
  points: NamedPoint[];
}

const isRecord = (value: unknown): value is Record<string, unknown> => (
  typeof value === 'object' && value !== null && !Array.isArray(value)
);

const finiteNumber = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
};

const resultRows = (payload: unknown): unknown[] => {
  if (!isRecord(payload)) return [];
  const data = isRecord(payload.data) ? payload.data : payload;
  if (Array.isArray(data.result)) return data.result;
  if (isRecord(data.data) && Array.isArray(data.data.result)) return data.data.result;
  return [];
};

const labelMap = (metric: unknown): Record<string, string> => {
  if (!isRecord(metric)) return {};
  const labels: Record<string, string> = {};
  Object.entries(metric).forEach(([key, value]) => {
    if (typeof value === 'string') {
      labels[key] = value;
      return;
    }
    const numeric = finiteNumber(value);
    if (numeric != null) labels[key] = String(numeric);
  });
  return labels;
};

const pair = (raw: unknown): { evalSec: number; sample: number } | null => {
  if (!Array.isArray(raw) || raw.length < 2) return null;
  const evalSec = finiteNumber(raw[0]);
  const sample = finiteNumber(raw[1]);
  if (evalSec == null || sample == null) return null;
  return { evalSec, sample };
};

/** 范围点保留空样本。null 不是 0，非法文本仍然丢掉。 */
const rangePoint = (raw: unknown): NamedPoint | null => {
  if (!Array.isArray(raw) || raw.length < 2) return null;
  const time = finiteNumber(raw[0]);
  if (time == null) return null;
  if (raw[1] == null) return { time, value: null };
  const value = finiteNumber(raw[1]);
  if (value == null) return null;
  return { time, value };
};

const preferPoint = (previous: number | null | undefined, next: number | null): number | null => {
  if (typeof previous !== 'number') return next;
  if (typeof next !== 'number') return previous;
  return Math.max(previous, next);
};

/** 即时查询的 value[0] 是求值时刻，value[1] 是样本。源时间查询的样本本身就是 Unix 秒。 */
export const readInstantSamples = (payload: unknown): InstantSample[] => {
  const samples: InstantSample[] = [];
  resultRows(payload).forEach((row) => {
    if (!isRecord(row)) return;
    const parsed = pair(row.value);
    if (!parsed) return;
    samples.push({
      labels: labelMap(row.metric),
      evalSec: parsed.evalSec,
      sample: parsed.sample
    });
  });
  return samples;
};

export const readNamedSeries = (payload: unknown, label: string): NamedSeries[] => {
  const byName = new Map<string, Map<number, number | null>>();
  resultRows(payload).forEach((row) => {
    if (!isRecord(row)) return;
    const name = labelMap(row.metric)[label]?.trim();
    if (!name) return;
    const values = Array.isArray(row.values) ? row.values : (row.value != null ? [row.value] : []);
    const points = byName.get(name) ?? new Map<number, number | null>();
    values.forEach((item) => {
      const parsed = rangePoint(item);
      if (!parsed) return;
      points.set(parsed.time, preferPoint(points.get(parsed.time), parsed.value));
    });
    byName.set(name, points);
  });
  return Array.from(byName, ([name, points]) => ({
    name,
    points: Array.from(points, ([time, value]) => ({ time, value })).sort((left, right) => left.time - right.time)
  }));
};

/** 没有容器名的合计序列，收成一条时间线。空点仍是 null。 */
export const readPoints = (payload: unknown): NamedPoint[] => {
  const byTime = new Map<number, number | null>();
  resultRows(payload).forEach((row) => {
    if (!isRecord(row)) return;
    const values = Array.isArray(row.values) ? row.values : (row.value != null ? [row.value] : []);
    values.forEach((item) => {
      const parsed = rangePoint(item);
      if (!parsed) return;
      const previous = byTime.get(parsed.time);
      if (typeof previous !== 'number') {
        byTime.set(parsed.time, parsed.value);
        return;
      }
      if (typeof parsed.value !== 'number') return;
      byTime.set(parsed.time, previous + parsed.value);
    });
  });
  return Array.from(byTime, ([time, value]) => ({ time, value })).sort((left, right) => left.time - right.time);
};

export const batchNow = (groups: readonly (readonly InstantSample[])[]): number | null => {
  let now: number | null = null;
  for (const group of groups) {
    for (const sample of group) {
      if (!Number.isFinite(sample.evalSec)) continue;
      now = now == null ? sample.evalSec : Math.max(now, sample.evalSec);
    }
  }
  return now;
};
