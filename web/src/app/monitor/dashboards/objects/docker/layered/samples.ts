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

export interface StatusSeries {
  name: string;
  status: string;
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

/**
 * tlast_over_time 的样本值是最后一条原始点的时间，求值时刻对所有状态都一样。
 * 用样本值当时间，粗步长的范围查询漏掉的短序列也能比出先后。
 */
export const statusSeriesFromInstant = (samples: readonly InstantSample[]): StatusSeries[] => {
  const grouped = new Map<string, StatusSeries>();
  samples.forEach((sample) => {
    const name = sample.labels.container_name?.trim();
    const status = sample.labels.container_status?.trim();
    if (!name || !status || !Number.isFinite(sample.sample)) return;
    const key = `${name}\u0000${status}`;
    const existing = grouped.get(key);
    if (existing && existing.points[0] != null && existing.points[0].time > sample.sample) return;
    grouped.set(key, {
      name,
      status,
      points: [{ time: sample.sample, value: sample.sample }]
    });
  });
  return [...grouped.values()];
};

/** 同一容器的不同 container_status 各自成序列，后面按最后一个实点决定当前状态。 */
export const readStatusSeries = (payload: unknown): StatusSeries[] => {
  const grouped = new Map<string, { name: string; status: string; points: Map<number, number | null> }>();
  resultRows(payload).forEach((row) => {
    if (!isRecord(row)) return;
    const labels = labelMap(row.metric);
    const name = labels.container_name?.trim();
    const status = labels.container_status?.trim();
    if (!name || !status) return;
    const key = `${name}\u0000${status}`;
    const bucket = grouped.get(key) ?? { name, status, points: new Map<number, number | null>() };
    const values = Array.isArray(row.values) ? row.values : (row.value != null ? [row.value] : []);
    values.forEach((item) => {
      const parsed = rangePoint(item);
      if (!parsed) return;
      bucket.points.set(parsed.time, preferPoint(bucket.points.get(parsed.time), parsed.value));
    });
    grouped.set(key, bucket);
  });
  return Array.from(grouped.values(), (bucket) => ({
    name: bucket.name,
    status: bucket.status,
    points: Array.from(bucket.points, ([time, value]) => ({ time, value })).sort((left, right) => left.time - right.time)
  }));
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

const medianStep = (times: readonly number[]): number => {
  const deltas: number[] = [];
  for (let index = 1; index < times.length; index += 1) {
    const delta = times[index] - times[index - 1];
    if (delta > 0) deltas.push(delta);
  }
  if (!deltas.length) return 0;
  deltas.sort((left, right) => left - right);
  return deltas[Math.floor((deltas.length - 1) / 2)];
};

/**
 * 查询步长下的正常相邻点保持相连。只有跨过至少两个步长的断采才插入一个 null。
 * 空窗没有任何实点时返回空数组，不补 0。
 */
export const connectWithinQueryStep = (
  points: readonly NamedPoint[],
  stepSeconds = 0,
  windowEnd: number | null = null
): NamedPoint[] => {
  const finite = points
    .filter((point) => (
      Number.isFinite(point.time)
      && typeof point.value === 'number'
      && Number.isFinite(point.value)
    ))
    .map((point) => ({ time: point.time, value: point.value }))
    .sort((left, right) => left.time - right.time);
  if (!finite.length) return [];
  const step = stepSeconds > 0 ? stepSeconds : medianStep(finite.map((point) => point.time));
  const threshold = step > 0 ? step * 2 : Number.POSITIVE_INFINITY;
  const shaped: NamedPoint[] = [];
  finite.forEach((point, index) => {
    if (index > 0) {
      const previous = finite[index - 1];
      if (point.time - previous.time >= threshold) {
        shaped.push({
          time: previous.time + (point.time - previous.time) / 2,
          value: null
        });
      }
    }
    shaped.push(point);
  });
  const last = finite[finite.length - 1];
  if (windowEnd != null && Number.isFinite(windowEnd) && windowEnd - last.time >= threshold) {
    shaped.push({
      time: last.time + (windowEnd - last.time) / 2,
      value: null
    });
  }
  return shaped;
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
