import { formatMetricValue } from '@/app/monitor/dashboards/shared/utils/format';
import type { MetricUnit } from '@/app/monitor/dashboards/shared/types';
import type { EsMetricId } from '../queries';
import { ES_HINT, type EsHint } from './copy';
import {
  aggregateClusterHealth,
  alignSamples,
  capabilityFromSamples,
  collectionFace,
  collectionLabel,
  freshNumbers,
  freshWindowSeconds,
  healthLabel,
  healthTone,
  heapBand,
  isEsSourceTime,
  type AlignedSample,
  type CollectionFace,
  type EsFormat,
  type FreshNumber,
  type HealthCode
} from './model';
import { clockText, foldNodeNames } from './names';
import {
  newestEvalTime,
  type InstantOutcome,
  type InstantPoint,
  type RangeLine,
  type RangeOutcome
} from './wire';

export type { EsFormat } from './model';
export type { EsHint } from './copy';

export type EsTabId = 'overview' | 'jvm' | 'disk' | 'queues';
export const ES_MISSING = '--';
export type CardStatus = 'loading' | 'error' | 'empty' | 'value';
export type EsTone = 'success' | 'warning' | 'fail';

export interface EsBag {
  pending: boolean;
  hasInstance: boolean;
  nowSeconds: number;
  freshSeconds: number;
  instant: Record<string, InstantOutcome>;
  range: Record<string, RangeOutcome>;
  alertCount: number | null;
  alertPending: boolean;
}

export interface EsKpi {
  id: string;
  title: string;
  unit: string;
  hint: EsHint;
  status: CardStatus;
  value: string;
  note: string;
  tone?: EsTone;
  dot?: 'green' | 'yellow' | 'red';
  emptyText: string;
  opensAlerts?: boolean;
  /** 最忙节点那张卡上的单节点折线。 */
  spark?: EsSeries;
  sparkUnit?: MetricUnit;
  sparkBounds?: { min: number; max: number };
}

export interface EsFocusReading {
  text: string;
  node?: string;
}

export interface EsFocus {
  id: string;
  title: string;
  hint: EsHint;
  status: CardStatus;
  primary: string;
  node?: string;
  readings: EsFocusReading[];
  tone?: EsTone;
  emptyText: string;
  action: string;
  target: 'jvm' | 'disk' | 'queues';
  series: EsSeries[];
  metricUnit: MetricUnit;
  curve: 'linear' | 'step';
  valueBounds?: { min: number; max: number };
  references?: number[];
  integerAxis?: boolean;
}

export interface EsRankRow {
  id: string;
  label: string;
  fullName: string;
  value: number | null;
  text: string;
  stale: boolean;
  sourceClock: string;
  tone?: EsTone;
}

export interface EsRank {
  id: string;
  title: string;
  unit: string;
  hint: EsHint;
  status: CardStatus;
  emptyText: string;
  rows: EsRankRow[];
  allZero: boolean;
  full: number;
  single: boolean;
}

export interface EsSeries {
  id: string;
  label: string;
  fullName: string;
  points: Array<{ time: number; value: number | null }>;
}

export interface EsTrend {
  id: string;
  title: string;
  unit: string;
  metricUnit: MetricUnit;
  hint: EsHint;
  status: CardStatus;
  emptyText: string;
  series: EsSeries[];
  curve: 'linear' | 'step';
  kind: 'line' | 'bar';
  stacked?: boolean;
  valueBounds?: { min: number; max: number };
  references?: number[];
  integerAxis?: boolean;
  zeroOverlay?: string;
  legend: 'node' | 'fixed' | 'hidden';
}

export interface EsPair {
  id: string;
  section: string;
  trend: EsTrend;
  rank: EsRank;
}

export interface EsView {
  pending: boolean;
  healthLabel: string;
  healthTone: 'green' | 'yellow' | 'red' | 'unknown';
  collectionLabel: string;
  /** 从节点名识别出的角色。没有可识别角色时为空。 */
  roles: string[];
  tabs: Array<{ id: EsTabId; title: string }>;
  kpis: EsKpi[];
  focuses: EsFocus[];
  httpOpen: EsTrend;
  httpRate: EsTrend;
  pairs: Record<'jvm' | 'disk' | 'queues', EsPair[]>;
  retry: () => void;
}

const NODE_ROLES = [
  ['master', '主节点'],
  ['data', '数据节点'],
  ['ingest', '摄取节点'],
  ['coordinating', '协调节点'],
  ['ml', '机器学习']
] as const;

/** 节点名里的角色词。采集没有单独的角色字段，只认名字里写明的角色。 */
export const elasticsearchNodeRoles = (names: readonly string[]): string[] => {
  const tokens = new Set(names.flatMap((name) => name.toLowerCase().split(/[^a-z]+/).filter(Boolean)));
  return NODE_ROLES.filter(([token]) => tokens.has(token)).map(([, label]) => label);
};

const NO_RETRY = () => undefined;

const BYTE_SCALE = [
  { unit: 'TiB', size: 1024 ** 4 },
  { unit: 'GiB', size: 1024 ** 3 },
  { unit: 'MiB', size: 1024 ** 2 },
  { unit: 'KiB', size: 1024 },
  { unit: 'B', size: 1 }
] as const;

const RATE_SCALE = [
  { unit: 'TiB/s', size: 1024 ** 4 },
  { unit: 'GiB/s', size: 1024 ** 3 },
  { unit: 'MiB/s', size: 1024 ** 2 },
  { unit: 'KiB/s', size: 1024 },
  { unit: 'B/s', size: 1 }
] as const;

const metricUnitOf = (format: EsFormat): MetricUnit => {
  if (format === 'bytes') return 'bytes';
  if (format === 'byteps') return 'byteps';
  if (format === 'cps') return 'cps';
  if (format === 'msps') return 'msps';
  if (format === 'counts') return 'counts';
  return 'percent';
};

const tidy = (text: string) => text.replace(/\.0$/, '');

export const readingParts = (value: number, format: EsFormat, anchor = value): { text: string; unit: string } => {
  if (!Number.isFinite(value)) return { text: '—', unit: '' };
  if (format === 'counts') {
    const shown = Math.abs(value - Math.round(value)) < 0.05 ? Math.round(value) : value;
    if (shown === 0) return { text: '0', unit: '' };
    const formatted = formatMetricValue(shown, 'counts');
    return { text: formatted.value, unit: formatted.unit };
  }
  if (format === 'bytes' || format === 'byteps') {
    const table = format === 'bytes' ? BYTE_SCALE : RATE_SCALE;
    const basis = Math.max(Math.abs(anchor), Math.abs(value));
    const step = table.find((item) => basis >= item.size) ?? table[table.length - 1];
    if (value === 0) return { text: '0', unit: step.unit };
    const scaled = value / step.size;
    const text = Math.abs(scaled) >= 100 ? scaled.toFixed(0) : tidy(scaled.toFixed(1));
    return { text, unit: step.unit };
  }
  if (value === 0) {
    if (format === 'percent') return { text: '0', unit: '%' };
    if (format === 'msps') return { text: '0', unit: 'ms/s' };
    return { text: '0', unit: '/秒' };
  }
  const formatted = formatMetricValue(value, metricUnitOf(format));
  const unit = formatted.unit === '/s' ? '/秒' : formatted.unit;
  return { text: tidy(formatted.value), unit };
};

export const axisNumber = (value: number, integer = false): string => {
  if (!Number.isFinite(value)) return '';
  if (integer) return String(Math.max(0, Math.round(value)));
  const abs = Math.abs(value);
  if (abs >= 100 || Number.isInteger(value)) return tidy(value.toFixed(abs >= 100 ? 0 : 1));
  if (abs >= 10) return tidy(value.toFixed(1));
  return value.toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
};

const okInstant = (outcome: InstantOutcome | undefined): InstantPoint[] => (
  outcome?.kind === 'ok' ? outcome.series : []
);

const okRange = (outcome: RangeOutcome | undefined): RangeLine[] => (
  outcome?.kind === 'ok' ? outcome.series : []
);

type QueryState = 'loading' | 'error' | 'ok';

const instantState = (bag: EsBag, key: string): QueryState => {
  if (bag.pending) return 'loading';
  const outcome = bag.instant[key];
  if (!outcome || outcome.kind === 'loading') return 'loading';
  if (outcome.kind === 'error') return 'error';
  return 'ok';
};

const rangeState = (bag: EsBag, key: string): QueryState => {
  if (bag.pending) return 'loading';
  const outcome = bag.range[key];
  if (!outcome || outcome.kind === 'loading') return 'loading';
  if (outcome.kind === 'error') return 'error';
  return 'ok';
};

const combine = (...states: QueryState[]): CardStatus => {
  if (states.some((state) => state === 'loading')) return 'loading';
  if (states.some((state) => state === 'error')) return 'error';
  return 'value';
};

type CapabilityState = 'loading' | 'error' | 'absent' | 'present';

const metricCapability = (bag: EsBag, id: EsMetricId): CapabilityState => {
  if (bag.pending) return 'loading';
  const outcome = bag.instant[`cap:${id}`];
  if (!outcome) return 'absent';
  if (outcome.kind === 'loading') return 'loading';
  if (outcome.kind === 'error') return 'error';
  return capabilityFromSamples(outcome.series.map((series) => series.sample), bag.nowSeconds);
};

const tabVisible = (bag: EsBag, ids: readonly EsMetricId[]): boolean => {
  if (bag.pending) return true;
  return ids.some((id) => {
    const state = metricCapability(bag, id);
    return state === 'present' || state === 'error' || state === 'loading';
  });
};

const alignedGauge = (bag: EsBag, id: EsMetricId): AlignedSample[] => (
  alignSamples(okInstant(bag.instant[`val:${id}`]), okInstant(bag.instant[`src:${id}`]))
);

interface NodePoint {
  label: string;
  value: number;
  sourceTime: number | null;
  stale: boolean;
}

const collapseFresh = (rows: readonly FreshNumber[], how: 'max' | 'min'): FreshNumber[] => {
  const by = new Map<string, FreshNumber>();
  rows.forEach((row) => {
    const key = row.label || '';
    if (!key) return;
    const prev = by.get(key);
    if (!prev) {
      by.set(key, row);
      return;
    }
    const better = how === 'max' ? row.value > prev.value : row.value < prev.value;
    if (better || (row.value === prev.value && row.sourceTime > prev.sourceTime)) by.set(key, row);
  });
  return [...by.values()];
};

const gaugeNodes = (bag: EsBag, id: EsMetricId, how: 'max' | 'min'): NodePoint[] => {
  const aligned = alignedGauge(bag, id);
  const fresh = collapseFresh(freshNumbers(aligned, bag.nowSeconds, bag.freshSeconds), how);
  const freshNames = new Set(fresh.map((row) => row.label).filter(Boolean));
  const stale = new Map<string, { value: number | null; sourceTime: number | null }>();
  aligned.forEach((row) => {
    const name = row.labels.node_name;
    if (!name || freshNames.has(name)) return;
    const prev = stale.get(name);
    if (!prev || ((row.sourceTime ?? 0) > (prev.sourceTime ?? 0))) {
      stale.set(name, { value: row.value, sourceTime: row.sourceTime });
    }
  });
  return [
    ...fresh.map((row) => ({
      label: row.label || '',
      value: row.value,
      sourceTime: row.sourceTime,
      stale: false
    })),
    ...[...stale.entries()].map(([label, row]) => ({
      label,
      value: row.value ?? 0,
      sourceTime: row.sourceTime,
      stale: true
    }))
  ].filter((row) => row.label);
};

/** 集群级分片计数。Telegraf cluster_health 只有集群名 name，没有 node_name，不能按节点丢掉。 */
const clusterCountRows = (bag: EsBag, id: EsMetricId): NodePoint[] => {
  const aligned = alignedGauge(bag, id);
  const by = new Map<string, NodePoint>();
  aligned.forEach((row) => {
    if (row.value == null || !Number.isFinite(row.value)) return;
    const label = row.labels.node_name || row.labels.name || '集群';
    const source = row.sourceTime;
    const fresh = source != null
      && isEsSourceTime(source, bag.nowSeconds)
      && bag.nowSeconds - source <= bag.freshSeconds;
    const next: NodePoint = {
      label,
      value: row.value,
      sourceTime: source,
      stale: !fresh
    };
    const prev = by.get(label);
    if (!prev) {
      by.set(label, next);
      return;
    }
    if (prev.stale && !next.stale) {
      by.set(label, next);
      return;
    }
    if (prev.stale !== next.stale) return;
    if (next.value > prev.value || (next.value === prev.value && (next.sourceTime ?? 0) > (prev.sourceTime ?? 0))) {
      by.set(label, next);
    }
  });
  return [...by.values()];
};

const sortNodes = (rows: readonly NodePoint[], direction: 'desc' | 'asc'): NodePoint[] => {
  const live = rows.filter((row) => !row.stale);
  const stale = rows.filter((row) => row.stale);
  live.sort((left, right) => {
    const byValue = direction === 'desc' ? right.value - left.value : left.value - right.value;
    return byValue || left.label.localeCompare(right.label);
  });
  stale.sort((left, right) => left.label.localeCompare(right.label));
  return [...live, ...stale];
};

const cpuNodes = (bag: EsBag): NodePoint[] => {
  const by = new Map<string, { value: number; time: number }>();
  okRange(bag.range.cpuRateNodes).forEach((line) => {
    const label = line.labels.node_name || '';
    if (!label) return;
    let last: { time: number; value: number } | null = null;
    line.points.forEach((point) => {
      if (!finitePoint(point.value)) return;
      if (!last || point.time >= last.time) last = { time: point.time, value: point.value };
    });
    if (!last) return;
    const prev = by.get(label);
    if (!prev || last.value > prev.value) by.set(label, last);
  });
  return [...by.entries()].map(([label, point]) => ({
    label,
    value: point.value,
    sourceTime: point.time,
    stale: false
  }));
};

const namesOf = (labels: readonly string[]) => foldNodeNames(labels);

const showNode = (count: number) => count > 1;

const kpi = (
  partial: Omit<EsKpi, 'status' | 'value' | 'note' | 'emptyText'> & {
    status: CardStatus;
    value?: string;
    note?: string;
    emptyText?: string;
  }
): EsKpi => ({
  value: '',
  note: '',
  emptyText: '暂无数据',
  ...partial
});

const rankRows = (
  rows: readonly NodePoint[],
  format: EsFormat,
  toneFor?: (value: number) => EsTone | undefined
): { rows: EsRankRow[]; unit: string; full: number; allZero: boolean; single: boolean } => {
  const live = rows.filter((row) => !row.stale);
  const anchor = live.reduce((best, row) => Math.max(best, Math.abs(row.value)), 0);
  const unit = live.length ? readingParts(anchor || live[0].value, format, anchor || live[0].value).unit : readingParts(0, format).unit;
  const mapped = rows.map((row) => {
    const parts = readingParts(row.value, format, anchor || row.value);
    return {
      id: row.label,
      label: '',
      fullName: row.label,
      value: row.stale ? null : row.value,
      text: row.stale ? '—' : parts.text,
      stale: row.stale,
      sourceClock: clockText(row.sourceTime, true),
      tone: !row.stale && toneFor ? toneFor(row.value) : undefined
    } satisfies EsRankRow;
  });
  const folded = namesOf(mapped.map((row) => row.fullName));
  mapped.forEach((row) => {
    row.label = folded.get(row.fullName) || row.fullName;
  });
  const full = format === 'percent' ? Math.max(100, anchor) : Math.max(anchor, 0);
  return {
    rows: mapped,
    unit,
    full,
    allZero: live.length > 0 && live.every((row) => row.value === 0),
    single: live.length === 1
  };
};

const finitePoint = (value: number | null | undefined): value is number => (
  typeof value === 'number' && Number.isFinite(value)
);

/** 同一节点多条序列按时间取较大值。空点保持 null，不补 0。 */
const seriesFrom = (lines: readonly RangeLine[], labels: readonly string[]): EsSeries[] => {
  const order: string[] = [];
  const grouped = new Map<string, Map<number, number | null>>();
  lines.forEach((line, index) => {
    const fullName = line.labels.node_name || labels[index] || '集群';
    if (!grouped.has(fullName)) {
      grouped.set(fullName, new Map());
      order.push(fullName);
    }
    const bucket = grouped.get(fullName);
    if (!bucket) return;
    line.points.forEach((point) => {
      if (!bucket.has(point.time)) {
        bucket.set(point.time, finitePoint(point.value) ? point.value : null);
        return;
      }
      const prev = bucket.get(point.time);
      if (!finitePoint(point.value)) return;
      bucket.set(point.time, finitePoint(prev) ? Math.max(prev, point.value) : point.value);
    });
  });
  const folded = namesOf(order);
  return order.map((fullName) => {
    const bucket = grouped.get(fullName) ?? new Map<number, number | null>();
    const points = [...bucket.entries()]
      .sort((left, right) => left[0] - right[0])
      .map(([time, value]) => ({ time, value }));
    return {
      id: fullName,
      label: folded.get(fullName) || fullName,
      fullName,
      points
    };
  });
};

const lastFinitePoint = (
  points: readonly { time: number; value: number | null }[]
): { time: number; value: number } | null => {
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const point = points[index];
    if (point && finitePoint(point.value)) return { time: point.time, value: point.value };
  }
  return null;
};

const sumPoints = (
  lines: readonly EsSeries[]
): Array<{ time: number; value: number | null }> => {
  const bucket = new Map<number, number | null>();
  lines.forEach((line) => {
    line.points.forEach((point) => {
      if (!bucket.has(point.time)) {
        bucket.set(point.time, finitePoint(point.value) ? point.value : null);
        return;
      }
      const prev = bucket.get(point.time);
      if (!finitePoint(point.value)) return;
      bucket.set(point.time, finitePoint(prev) ? prev + point.value : point.value);
    });
  });
  return [...bucket.entries()]
    .sort((left, right) => left[0] - right[0])
    .map(([time, value]) => ({ time, value }));
};

const nodesFromSeries = (series: readonly EsSeries[]): NodePoint[] => series.flatMap((item) => {
  const last = lastFinitePoint(item.points);
  if (!last) return [];
  return [{ label: item.fullName, value: last.value, sourceTime: last.time, stale: false }];
});

const blankTrend = (
  id: string,
  title: string,
  hint: EsHint,
  metricUnit: MetricUnit,
  curve: EsTrend['curve'],
  kind: EsTrend['kind']
): EsTrend => ({
  id,
  title,
  unit: '',
  metricUnit,
  hint,
  status: 'loading',
  emptyText: '暂无数据',
  series: [],
  curve,
  kind,
  legend: 'hidden'
});

const heapTone = (value: number): EsTone => {
  const band = heapBand(value);
  if (band === '充足') return 'success';
  if (band === '接近') return 'warning';
  return 'fail';
};

const countText = (value: number | null): string => {
  if (value == null || !Number.isFinite(value)) return ES_MISSING;
  const parts = readingParts(value, 'counts');
  return parts.unit ? `${parts.text} ${parts.unit}` : parts.text;
};

export const wallClockSeconds = (instants: Record<string, InstantOutcome>, fallbackNow: number): number => {
  const samples: InstantPoint[] = [];
  Object.values(instants).forEach((outcome) => {
    if (outcome.kind === 'ok') samples.push(...outcome.series);
  });
  return newestEvalTime(samples) ?? fallbackNow;
};

export const assembleElasticsearch = (bag: EsBag): EsView => {
  const healthCap = metricCapability(bag, 'health');
  const healthQuery = instantState(bag, 'val:health');
  const healthSamples = alignedGauge(bag, 'health');
  const health = healthQuery === 'ok'
    ? aggregateClusterHealth(healthSamples, bag.nowSeconds, bag.freshSeconds)
    : null;
  const healthCode: HealthCode | null = health?.kind === 'value' ? health.code : null;
  const successTimes = okInstant(bag.instant['src:health']).map((series) => series.sample);
  const collection: CollectionFace = bag.pending
    ? { kind: 'unknown' }
    : collectionFace({
      hasInstance: bag.hasInstance,
      successTimes,
      failTimes: [],
      nowSeconds: bag.nowSeconds,
      freshSeconds: bag.freshSeconds
    });

  const heapRows = sortNodes(gaugeNodes(bag, 'heap', 'max'), 'desc');
  const diskRows = sortNodes(gaugeNodes(bag, 'disk', 'min'), 'asc');
  const fdRows = sortNodes(gaugeNodes(bag, 'fd', 'max'), 'desc');
  const deletedRows = sortNodes(gaugeNodes(bag, 'deleted', 'max'), 'desc');
  const asShardCount = (rows: readonly NodePoint[]): NodePoint[] => rows.map((row) => ({
    ...row,
    value: Math.round(row.value)
  }));
  const unassignedRows = asShardCount(clusterCountRows(bag, 'unassigned'));
  const primaryRows = asShardCount(clusterCountRows(bag, 'primary'));
  const writeRows = sortNodes(gaugeNodes(bag, 'writeQueue', 'max'), 'desc');
  const searchRows = sortNodes(gaugeNodes(bag, 'searchQueue', 'max'), 'desc');
  const cpu = sortNodes(cpuNodes(bag), 'desc');
  const cpuState = rangeState(bag, 'cpuRateNodes');

  const live = (rows: readonly NodePoint[]) => rows.filter((row) => !row.stale);
  const tightest = (rows: readonly NodePoint[]) => live(rows)[0] ?? null;
  const noteName = (row: NodePoint | null, rows: readonly NodePoint[]) => (
    row && showNode(rows.length) ? `节点 ${namesOf(rows.map((item) => item.label)).get(row.label) || row.label}` : ''
  );

  const gaugeKpi = (
    id: string,
    title: string,
    hint: EsHint,
    metric: EsMetricId,
    rows: readonly NodePoint[],
    format: EsFormat,
    pick: NodePoint | null,
    note: string,
    tone?: EsTone
  ): EsKpi => {
    const status = combine(instantState(bag, `val:${metric}`), instantState(bag, `src:${metric}`));
    if (status !== 'value') {
      return kpi({ id, title, unit: readingParts(0, format).unit, hint, status, emptyText: '暂无数据' });
    }
    const cap = metricCapability(bag, metric);
    if (!pick) {
      if (cap === 'absent') {
        return kpi({
          id,
          title,
          unit: readingParts(0, format).unit,
          hint,
          status: 'empty',
          emptyText: '尚未接入采集'
        });
      }
      return kpi({
        id,
        title,
        unit: readingParts(0, format).unit,
        hint,
        status: 'value',
        value: ES_MISSING,
        note: ''
      });
    }
    const parts = readingParts(pick.value, format, Math.max(...live(rows).map((row) => Math.abs(row.value)), Math.abs(pick.value)));
    return kpi({
      id,
      title,
      unit: parts.unit,
      hint,
      status: 'value',
      value: parts.text,
      note,
      tone
    });
  };

  const healthCard = (): EsKpi => {
    const status = combine(healthQuery, instantState(bag, 'src:health'));
    if (status !== 'value') return kpi({ id: 'health', title: '集群健康', unit: '', hint: ES_HINT.health, status });
    if (healthCap === 'absent') {
      return kpi({ id: 'health', title: '集群健康', unit: '', hint: ES_HINT.health, status: 'empty', emptyText: '尚未接入采集' });
    }
    if (!healthCode) {
      return kpi({
        id: 'health',
        title: '集群健康',
        unit: '',
        hint: ES_HINT.health,
        status: 'value',
        value: ES_MISSING,
        note: ''
      });
    }
    return kpi({
      id: 'health',
      title: '集群健康',
      unit: '',
      hint: ES_HINT.health,
      status: 'value',
      value: healthLabel(healthCode),
      note: '',
      tone: healthCode === 1 ? 'success' : healthCode === 2 ? 'warning' : 'fail'
    });
  };

  const countKpi = (
    id: string,
    title: string,
    hint: EsHint,
    metric: EsMetricId,
    rows: readonly NodePoint[]
  ): EsKpi => {
    const pick = live(rows).reduce<NodePoint | null>(
      (best, row) => (!best || row.value > best.value ? row : best),
      null
    );
    const card = gaugeKpi(id, title, hint, metric, rows, 'counts', pick, '');
    if (card.status === 'value' && pick && pick.value > 0 && id === 'unassigned') card.tone = 'fail';
    return card;
  };

  const heapPick = tightest(heapRows);
  const diskPick = tightest(diskRows);
  const fdPick = tightest(fdRows);
  const cpuPick = tightest(cpu);
  const cpuAllZero = live(cpu).length > 0 && live(cpu).every((row) => row.value === 0);
  const cpuCard = (): EsKpi => {
    if (cpuState !== 'ok') {
      return kpi({ id: 'cpu', title: '进程 CPU', unit: '%', hint: ES_HINT.cpu, status: cpuState === 'error' ? 'error' : 'loading' });
    }
    if (!cpuPick) {
      const cap = metricCapability(bag, 'cpu');
      return kpi({
        id: 'cpu',
        title: '进程 CPU',
        unit: '%',
        hint: ES_HINT.cpu,
        status: 'empty',
        emptyText: cap === 'absent' ? '尚未接入采集' : '暂无数据'
      });
    }
    const parts = readingParts(cpuPick.value, 'percent');
    return kpi({
      id: 'cpu',
      title: '进程 CPU',
      unit: '%',
      hint: ES_HINT.cpu,
      status: 'value',
      value: parts.text,
      note: cpuAllZero ? '各节点均为 0' : noteName(cpuPick, cpu)
    });
  };

  const alertCard = (): EsKpi => {
    if (bag.alertPending || bag.pending) {
      return kpi({ id: 'alerts', title: '告警数量', unit: '', hint: ES_HINT.alerts, status: 'loading', opensAlerts: true });
    }
    if (bag.alertCount == null) {
      return kpi({ id: 'alerts', title: '告警数量', unit: '', hint: ES_HINT.alerts, status: 'empty', emptyText: '暂无数据', opensAlerts: true });
    }
    const count = Math.max(0, Math.round(bag.alertCount));
    return kpi({
      id: 'alerts',
      title: '告警数量',
      unit: '',
      hint: ES_HINT.alerts,
      status: 'value',
      value: String(count),
      note: '',
      tone: count > 0 ? 'fail' : 'success',
      opensAlerts: true
    });
  };

  const kpis = [
    healthCard(),
    countKpi('unassigned', '未分配分片', ES_HINT.unassigned, 'unassigned', unassignedRows),
    countKpi('primary', '活跃主分片', ES_HINT.primary, 'primary', primaryRows),
    alertCard(),
    gaugeKpi('heap', 'JVM 堆使用率', ES_HINT.heap, 'heap', heapRows, 'percent', heapPick, noteName(heapPick, heapRows), heapPick ? heapTone(heapPick.value) : undefined),
    cpuCard(),
    gaugeKpi('disk', '节点可用磁盘', ES_HINT.disk, 'disk', diskRows, 'bytes', diskPick, noteName(diskPick, diskRows)),
    gaugeKpi('fd', '打开文件描述符', ES_HINT.fd, 'fd', fdRows, 'counts', fdPick, noteName(fdPick, fdRows))
  ];

  const trendOf = (
    id: string,
    title: string,
    hint: EsHint,
    key: string,
    format: EsFormat,
    curve: EsTrend['curve'],
    kind: EsTrend['kind'],
    caps: CapabilityState,
    labels: readonly string[] = [],
    extra: Partial<EsTrend> = {}
  ): EsTrend => {
    const status = rangeState(bag, key);
    const series = status === 'ok' ? seriesFrom(okRange(bag.range[key]), labels) : [];
    let anchor = 0;
    series.forEach((item) => {
      item.points.forEach((point) => {
        if (finitePoint(point.value)) anchor = Math.max(anchor, Math.abs(point.value));
      });
    });
    const unit = readingParts(anchor, format).unit;
    const plotted = series.some((item) => item.points.some((point) => finitePoint(point.value)));
    if (status !== 'ok') {
      return { ...blankTrend(id, title, hint, metricUnitOf(format), curve, kind), status: status === 'error' ? 'error' : 'loading', legend: 'hidden', ...extra };
    }
    if (!plotted) {
      return {
        ...blankTrend(id, title, hint, metricUnitOf(format), curve, kind),
        status: 'empty',
        unit,
        emptyText: caps === 'absent' ? '尚未接入采集' : '暂无数据',
        legend: 'hidden',
        ...extra
      };
    }
    const allZero = series.every((item) => {
      const values = item.points.map((point) => point.value).filter(finitePoint);
      return values.length > 0 && values.every((value) => value === 0);
    });
    return {
      id,
      title,
      unit,
      metricUnit: metricUnitOf(format),
      hint,
      status: 'value',
      emptyText: '暂无数据',
      series,
      curve,
      kind,
      legend: 'node',
      zeroOverlay: kind === 'bar' && allZero ? '这段时间没有触发' : undefined,
      ...extra
    };
  };

  const httpOpen = trendOf('http-open', 'HTTP 当前连接', ES_HINT.httpOpen, 'httpOpenAgg', 'counts', 'step', 'line', metricCapability(bag, 'httpOpen'), ['当前连接'], { integerAxis: true, legend: 'hidden' });
  const httpRate = trendOf('http-rate', 'HTTP 新建连接速率', ES_HINT.httpRate, 'httpRateAgg', 'cps', 'linear', 'line', metricCapability(bag, 'httpOpened'), ['新建连接'], { legend: 'hidden' });
  const heapTrend = trendOf('heap-nodes', 'JVM 堆使用率', ES_HINT.heapNodes, 'heapNodes', 'percent', 'linear', 'line', metricCapability(bag, 'heap'), [], {
    valueBounds: { min: 0, max: 100 },
    references: [75, 85],
    unit: '%'
  });
  const cpuTrend = trendOf('cpu-nodes', '进程 CPU', ES_HINT.cpuRank, 'cpuRateNodes', 'percent', 'linear', 'line', metricCapability(bag, 'cpuMillis'));
  const gcTrend = trendOf('gc-nodes', '年轻代 GC 耗时', ES_HINT.gc, 'gcNodes', 'msps', 'linear', 'line', metricCapability(bag, 'gc'));
  const diskTrend = trendOf('disk-nodes', '节点可用磁盘', ES_HINT.diskRank, 'diskNodes', 'bytes', 'linear', 'line', metricCapability(bag, 'disk'));
  const writeTrend = trendOf('write-nodes', '节点磁盘写入速率', ES_HINT.write, 'writeNodes', 'byteps', 'linear', 'line', metricCapability(bag, 'write'));
  const fdTrend = trendOf('fd-nodes', '打开文件描述符', ES_HINT.fdRank, 'fdNodes', 'counts', 'linear', 'line', metricCapability(bag, 'fd'), [], { integerAxis: true });
  const pinSpark = (id: string, trend: EsTrend, pick: NodePoint | null) => {
    const card = kpis.find((item) => item.id === id);
    if (!card || card.status !== 'value' || !pick || trend.status !== 'value') return;
    const short = namesOf([pick.label]).get(pick.label) || pick.label;
    const line = trend.series.find((item) => (
      item.id === pick.label || item.fullName === pick.label || item.label === short
    ));
    if (!line) return;
    card.spark = line;
    card.sparkUnit = trend.metricUnit;
    card.sparkBounds = trend.valueBounds;
  };
  pinSpark('cpu', cpuTrend, cpuPick);
  pinSpark('disk', diskTrend, diskPick);
  pinSpark('fd', fdTrend, fdPick);
  const deletedTrend = trendOf('deleted-nodes', '未合并删除文档', ES_HINT.deletedRank, 'deletedNodes', 'counts', 'linear', 'line', metricCapability(bag, 'deleted'), [], { integerAxis: true });
  const writeQueueTrend = trendOf('write-queue-nodes', '写入', ES_HINT.queueTrend, 'writeQueueNodes', 'counts', 'step', 'line', metricCapability(bag, 'writeQueue'), [], { integerAxis: true });
  const searchQueueTrend = trendOf('search-queue-nodes', '搜索', ES_HINT.queueTrend, 'searchQueueNodes', 'counts', 'step', 'line', metricCapability(bag, 'searchQueue'), [], { integerAxis: true });
  const unassignedTrend = trendOf('unassigned-trend', '未分配分片', ES_HINT.unassigned, 'unassignedTrend', 'counts', 'step', 'line', metricCapability(bag, 'unassigned'), ['未分配分片'], { integerAxis: true, legend: 'hidden' });

  const breakerLabels = ['Fielddata', '请求', '父级'] as const;
  const breakerKeys = ['breakerFieldStep', 'breakerRequestStep', 'breakerParentStep'] as const;
  const breakerFailed = breakerKeys.some((key) => rangeState(bag, key) === 'error');
  const breakerLoading = breakerKeys.some((key) => rangeState(bag, key) === 'loading');
  const breakerSeries = breakerLabels.map((label, index) => {
    const key = breakerKeys[index];
    const lines = rangeState(bag, key) === 'ok' ? seriesFrom(okRange(bag.range[key]), [label]) : [];
    return {
      id: label,
      label,
      fullName: label,
      points: sumPoints(lines)
    };
  });
  const breakerPlotted = breakerSeries.some((item) => item.points.some((point) => finitePoint(point.value)));
  const breakerAllZero = breakerPlotted && breakerSeries.every((item) => {
    const values = item.points.map((point) => point.value).filter(finitePoint);
    return values.length === 0 || values.every((value) => value === 0);
  });
  const breakerTrend: EsTrend = {
    ...blankTrend('breaker-trend', '熔断触发', ES_HINT.breakerTrend, 'counts', 'linear', 'bar'),
    status: breakerFailed ? 'error' : breakerLoading ? 'loading' : breakerPlotted ? 'value' : 'empty',
    emptyText: metricCapability(bag, 'breakerField') === 'absent' ? '尚未接入采集' : '暂无数据',
    series: breakerSeries,
    legend: 'fixed',
    stacked: true,
    integerAxis: true,
    zeroOverlay: breakerAllZero ? '这段时间没有触发' : undefined
  };

  const rankOf = (
    id: string,
    title: string,
    hint: EsHint,
    rows: readonly NodePoint[],
    format: EsFormat,
    state: CardStatus,
    toneFor?: (value: number) => EsTone | undefined
  ): EsRank => {
    const built = rankRows(rows, format, toneFor);
    return {
      id,
      title,
      unit: built.unit,
      hint,
      status: state,
      emptyText: '暂无数据',
      rows: built.rows,
      allZero: built.allZero,
      full: built.full,
      single: built.single
    };
  };

  const gaugeRankState = (metric: EsMetricId, rows: readonly NodePoint[]): CardStatus => {
    const state = combine(instantState(bag, `val:${metric}`), instantState(bag, `src:${metric}`));
    if (state !== 'value') return state;
    if (!rows.length) return metricCapability(bag, metric) === 'absent' ? 'empty' : 'empty';
    return 'value';
  };
  const seriesRankState = (key: string, rows: readonly NodePoint[]): CardStatus => {
    const state = rangeState(bag, key);
    if (state !== 'ok') return state === 'error' ? 'error' : 'loading';
    return rows.length ? 'value' : 'empty';
  };

  const gcRankRows = sortNodes(nodesFromSeries(gcTrend.series), 'desc');
  const writeRankRows = sortNodes(nodesFromSeries(writeTrend.series), 'desc');
  const writeQueueRankRows = sortNodes(nodesFromSeries(writeQueueTrend.series), 'desc');
  const searchQueueRankRows = sortNodes(nodesFromSeries(searchQueueTrend.series), 'desc');
  const breakerTotals = new Map<string, number>();
  (['breakerFieldNodes', 'breakerRequestNodes', 'breakerParentNodes'] as const).forEach((key) => {
    okInstant(bag.instant[key]).forEach((series) => {
      const name = series.labels.node_name || '';
      if (!name || !finitePoint(series.sample)) return;
      breakerTotals.set(name, (breakerTotals.get(name) ?? 0) + series.sample);
    });
  });
  const breakerRankRows = sortNodes(
    [...breakerTotals.entries()].map(([label, value]) => ({
      label,
      value,
      sourceTime: null,
      stale: false
    })),
    'desc'
  );
  const breakerRankState = (): CardStatus => {
    const states = (['breakerFieldNodes', 'breakerRequestNodes', 'breakerParentNodes'] as const)
      .map((key) => instantState(bag, key));
    const state = combine(...states);
    if (state !== 'value') return state;
    return breakerRankRows.length ? 'value' : 'empty';
  };

  const cpuRankState: CardStatus = cpuState === 'ok' ? (cpu.length ? 'value' : 'empty') : cpuState === 'error' ? 'error' : 'loading';
  const pairs: EsView['pairs'] = {
    jvm: [
      {
        id: 'heap',
        section: 'JVM 堆',
        trend: heapTrend,
        rank: rankOf('heap-rank', 'JVM 堆使用率排行', ES_HINT.heapNodes, heapRows, 'percent', gaugeRankState('heap', heapRows), heapTone)
      },
      {
        id: 'cpu',
        section: 'CPU',
        trend: cpuTrend,
        rank: rankOf('cpu-rank', '进程 CPU 排行', ES_HINT.cpuRank, cpu, 'percent', cpuRankState)
      },
      {
        id: 'gc',
        section: 'GC',
        trend: gcTrend,
        rank: rankOf('gc-rank', '年轻代 GC 耗时排行', ES_HINT.gc, gcRankRows, 'msps', seriesRankState('gcNodes', gcRankRows))
      }
    ],
    disk: [
      {
        id: 'disk',
        section: '可用磁盘',
        trend: diskTrend,
        rank: rankOf('disk-rank', '节点可用磁盘排行', ES_HINT.diskRank, diskRows, 'bytes', gaugeRankState('disk', diskRows))
      },
      {
        id: 'write',
        section: '磁盘写入',
        trend: writeTrend,
        rank: rankOf('write-rank', '节点磁盘写入速率排行', ES_HINT.write, writeRankRows, 'byteps', seriesRankState('writeNodes', writeRankRows))
      },
      {
        id: 'fd',
        section: '文件描述符',
        trend: fdTrend,
        rank: rankOf('fd-rank', '打开文件描述符排行', ES_HINT.fdRank, fdRows, 'counts', gaugeRankState('fd', fdRows))
      },
      {
        id: 'deleted',
        section: '删除文档',
        trend: deletedTrend,
        rank: rankOf('deleted-rank', '未合并删除文档排行', ES_HINT.deletedRank, deletedRows, 'counts', gaugeRankState('deleted', deletedRows))
      }
    ],
    queues: [
      {
        id: 'write-queue',
        section: '写入',
        trend: writeQueueTrend,
        rank: rankOf('write-queue-rank', '写入排队排行', ES_HINT.queueTrend, writeQueueRankRows, 'counts', seriesRankState('writeQueueNodes', writeQueueRankRows))
      },
      {
        id: 'search-queue',
        section: '搜索',
        trend: searchQueueTrend,
        rank: rankOf('search-queue-rank', '搜索排队排行', ES_HINT.queueTrend, searchQueueRankRows, 'counts', seriesRankState('searchQueueNodes', searchQueueRankRows))
      },
      {
        id: 'breakers',
        section: '熔断',
        trend: breakerTrend,
        rank: rankOf('breaker-rank', '熔断触发排行', ES_HINT.breakers, breakerRankRows, 'counts', breakerRankState())
      }
    ]
  };

  const focusStatus = (states: QueryState[]): CardStatus => combine(...states);
  const clusterPick = (rows: readonly NodePoint[]) => live(rows).reduce<NodePoint | null>(
    (best, row) => (!best || row.value > best.value ? row : best),
    null
  );
  const unassignedPick = clusterPick(unassignedRows);
  const primaryPick = clusterPick(primaryRows);
  const writePick = live(writeRows)[0] ?? null;
  const searchPick = live(searchRows)[0] ?? null;
  const shortOf = (name: string | undefined, peers: readonly string[]) => (
    name ? (namesOf(peers).get(name) || name) : undefined
  );
  const focusLine = (trend: EsTrend, node: string | undefined, label: string | undefined): EsSeries | null => {
    if (!node || !label) return null;
    const found = trend.series.find((item) => item.fullName === node || item.id === node);
    if (!found) return { id: node, label, fullName: node, points: [] };
    return { ...found, label };
  };

  const shardFocus = (): EsFocus => {
    const status = focusStatus([
      healthQuery,
      instantState(bag, 'val:unassigned'),
      instantState(bag, 'val:primary'),
      rangeState(bag, 'unassignedTrend')
    ]);
    return {
      id: 'shards',
      title: '分片分配',
      hint: ES_HINT.shards,
      status,
      emptyText: '暂无数据',
      action: '查看节点',
      target: 'disk',
      tone: healthCode === 1 ? 'success' : healthCode === 2 ? 'warning' : healthCode === 3 ? 'fail' : undefined,
      primary: status === 'value' ? (healthCode ? healthLabel(healthCode) : ES_MISSING) : '',
      readings: status === 'value'
        ? [{ text: `未分配 ${countText(unassignedPick?.value ?? null)} · 活跃主分片 ${countText(primaryPick?.value ?? null)}` }]
        : [],
      series: status === 'value'
        ? unassignedTrend.series.map((item) => ({ ...item, label: '未分配分片', fullName: '未分配分片' }))
        : [],
      metricUnit: 'counts',
      curve: 'step',
      integerAxis: true
    };
  };

  const pressureFocus = (): EsFocus => {
    const status = focusStatus([
      instantState(bag, 'val:heap'),
      instantState(bag, 'src:heap'),
      rangeState(bag, 'heapNodes')
    ]);
    const node = shortOf(heapPick?.label, heapRows.map((row) => row.label));
    const parts = heapPick ? readingParts(heapPick.value, 'percent') : null;
    const line = focusLine(heapTrend, heapPick?.label, node);
    return {
      id: 'pressure',
      title: 'JVM 内存压力',
      hint: ES_HINT.pressure,
      status,
      emptyText: '暂无数据',
      action: '查看节点',
      target: 'jvm',
      tone: heapPick ? heapTone(heapPick.value) : undefined,
      primary: status === 'value' ? (parts ? parts.text : ES_MISSING) : '',
      node: status === 'value' ? node : undefined,
      readings: [],
      series: line ? [line] : [],
      metricUnit: 'percent',
      curve: 'linear',
      valueBounds: { min: 0, max: 100 },
      references: [75, 85]
    };
  };

  const blockedFocus = (): EsFocus => {
    const status = focusStatus([
      instantState(bag, 'val:writeQueue'),
      instantState(bag, 'val:searchQueue'),
      rangeState(bag, 'writeQueueNodes'),
      rangeState(bag, 'searchQueueNodes')
    ]);
    const peers = [writePick?.label, searchPick?.label].filter((name): name is string => Boolean(name));
    const writeNode = shortOf(writePick?.label, peers);
    const searchNode = shortOf(searchPick?.label, peers);
    const lines = [
      focusLine(writeQueueTrend, writePick?.label, writeNode),
      focusLine(searchQueueTrend, searchPick?.label, searchNode)
    ].filter((item): item is EsSeries => item != null);
    return {
      id: 'blocked',
      title: '请求排队',
      hint: ES_HINT.blocked,
      status,
      emptyText: '暂无数据',
      action: '查看队列',
      target: 'queues',
      primary: '',
      readings: status === 'value'
        ? [
          { text: `写入排队 ${countText(writePick?.value ?? null)}`, node: writeNode },
          { text: `搜索排队 ${countText(searchPick?.value ?? null)}`, node: searchNode }
        ]
        : [],
      series: lines,
      metricUnit: 'counts',
      curve: 'step',
      integerAxis: true
    };
  };

  const tabDefs: Array<{ id: EsTabId; title: string; metrics: readonly EsMetricId[] }> = [
    { id: 'overview', title: '概览', metrics: ['health', 'unassigned', 'primary', 'heap', 'cpu', 'cpuMillis', 'disk', 'fd', 'httpOpen', 'httpOpened'] },
    { id: 'jvm', title: 'JVM 与 CPU', metrics: ['heap', 'cpu', 'cpuMillis', 'gc'] },
    { id: 'disk', title: '磁盘与文件', metrics: ['disk', 'write', 'fd', 'deleted'] },
    { id: 'queues', title: '队列与熔断', metrics: ['writeQueue', 'searchQueue', 'breakerField', 'breakerRequest', 'breakerParent'] }
  ];
  const tabs = (bag.pending ? tabDefs : tabDefs.filter((tab) => tabVisible(bag, tab.metrics)))
    .map((tab) => ({ id: tab.id, title: tab.title }));

  return {
    pending: bag.pending,
    healthLabel: bag.pending ? '' : healthLabel(healthCode),
    healthTone: bag.pending ? 'unknown' : healthTone(healthCode),
    collectionLabel: bag.pending ? '' : collectionLabel(collection.kind === 'unknown' && !bag.hasInstance ? { kind: 'not-attached' } : collection),
    roles: bag.pending ? [] : elasticsearchNodeRoles([
      ...heapRows,
      ...cpu,
      ...diskRows,
      ...fdRows
    ].map((row) => row.label)),
    tabs,
    kpis,
    focuses: [shardFocus(), pressureFocus(), blockedFocus()],
    httpOpen,
    httpRate,
    pairs,
    retry: NO_RETRY
  };
};

const emptyBag = (partial: Pick<EsBag, 'pending' | 'hasInstance' | 'nowSeconds' | 'freshSeconds' | 'alertCount' | 'alertPending'>): EsBag => ({
  ...partial,
  instant: {},
  range: {}
});

export const pendingElasticsearchView = (): EsView => assembleElasticsearch(emptyBag({
  pending: true,
  hasInstance: false,
  nowSeconds: 0,
  freshSeconds: freshWindowSeconds(null),
  alertCount: null,
  alertPending: true
}));
