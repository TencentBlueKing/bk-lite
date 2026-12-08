import type { TimeValuesProps } from '@/app/monitor/types';
import { formatMetricValue } from '../../../shared/utils/format';
import {
  containerNames,
  gaugeReading,
  probeCapability,
  samplesForContainer,
  type GaugeReading,
  type Probe
} from './reading';
import {
  batchNow,
  connectWithinQueryStep,
  type InstantSample,
  type NamedPoint,
  type NamedSeries,
  type StatusSeries
} from './samples';
import { plottedWithPins } from './trend-session';

export const DOCKER_EMPTY = '--';

export type CardPhase = 'ready' | 'error' | 'empty';

export interface CountCard {
  phase: CardPhase;
  text: string;
  sub: string;
}

export interface FocusModel {
  phase: CardPhase;
  name: string;
  figure: string;
  sub: string;
  points: NamedPoint[];
  emptyText: string;
}

export interface CompositionModel {
  phase: CardPhase;
  running: number | null;
  stopped: number | null;
  allRunning: boolean;
}

export interface RankRow {
  name: string;
  primary: number | null;
  secondary: number | null;
  text: string;
  stale: boolean;
  sourceSec: number | null;
}

export const DOCKER_CONTAINER_STATUSES = [
  'running',
  'exited',
  'paused',
  'restarting',
  'created',
  'removing',
  'dead'
] as const;

export const containerStatusLabel = (status: string): string => {
  switch (status) {
    case 'running': return '运行中';
    case 'exited': return '已停止';
    case 'paused': return '已暂停';
    case 'restarting': return '重启中';
    case 'created': return '已创建';
    case 'removing': return '移除中';
    case 'dead': return '异常终止';
    default: return status;
  }
};

export interface InventoryRow {
  name: string;
  status: string;
  cpu: number | null;
  memPercent: number | null;
  memBytes: number | null;
  netRx: number | null;
  netTx: number | null;
  diskRead: number | null;
  diskWrite: number | null;
  restarts: number | null;
  stale: boolean;
  sourceSec: number | null;
}

export interface PointsProbe {
  kind: 'ok' | 'error';
  points: readonly NamedPoint[];
}

export interface SeriesProbe {
  kind: 'ok' | 'error';
  series: readonly NamedSeries[];
}

export interface StatusSeriesProbe {
  kind: 'ok' | 'error';
  series: readonly StatusSeries[];
}

export interface DockerProView {
  containersVisible: boolean;
  containersUncertain: boolean;
  running: CountCard;
  stopped: CountCard;
  total: CountCard;
  composition: CompositionModel;
  focusCpu: FocusModel;
  focusMem: FocusModel;
  runningPoints: NamedPoint[];
  stoppedPoints: NamedPoint[];
  countPhase: CardPhase;
  netRx: NamedPoint[];
  netTx: NamedPoint[];
  netPhase: CardPhase;
  cpuSeries: NamedSeries[];
  cpuPhase: CardPhase;
  cpuCandidates: RankRow[];
  memPercentSeries: NamedSeries[];
  memPercentPhase: CardPhase;
  memBytesSeries: NamedSeries[];
  memBytesPhase: CardPhase;
  /** 每个容器一条收发合计线，避免收、发各画一条拧在一起。 */
  netTotalSeries: NamedSeries[];
  netTotalPhase: CardPhase;
  diskTotalSeries: NamedSeries[];
  diskTotalPhase: CardPhase;
  memPercentRank: RankRow[];
  memBytesRank: RankRow[];
  netRank: RankRow[];
  diskRank: RankRow[];
  rankPhase: {
    memPercent: CardPhase;
    memBytes: CardPhase;
    net: CardPhase;
    disk: CardPhase;
  };
  inventory: InventoryRow[];
  inventoryPhase: CardPhase;
  /** 清单没有行时的空态。窗口里没有任何样本用「暂无数据」，确认运行数为 0 才说没有运行中的容器。 */
  inventoryEmptyText: string;
  stoppedCount: number | null;
}

export interface DockerProInput {
  hasInstance: boolean;
  freshSec: number;
  windowStart: number | null;
  windowEnd: number | null;
  /** 本次范围查询的步长（秒）。用来区分正常步长和真断采。 */
  stepSeconds?: number;
  /** 「最近读数」对照的当前时刻（秒）。缺省用调用时的现在。 */
  clockNowSec?: number;
  /** 把 ISO 时间格式化到仪表盘时区。缺省用本地时区。 */
  formatClock?: (iso: string, pattern: string) => string;
  runningValue: Probe;
  runningTime: Probe;
  runningCapability: Probe;
  stoppedValue: Probe;
  stoppedTime: Probe;
  stoppedCapability: Probe;
  totalValue: Probe;
  totalTime: Probe;
  totalCapability: Probe;
  cpuValue: Probe;
  cpuTime: Probe;
  cpuCapability: Probe;
  cpuChart: SeriesProbe;
  memPercentValue: Probe;
  memPercentTime: Probe;
  memPercentCapability: Probe;
  memPercentChart: SeriesProbe;
  memBytesValue: Probe;
  memBytesTime: Probe;
  memBytesCapability: Probe;
  memBytesChart: SeriesProbe;
  restartValue: Probe;
  restartTime: Probe;
  restartChart: SeriesProbe;
  runningChart: PointsProbe;
  stoppedChart: PointsProbe;
  netRxChart: PointsProbe;
  netTxChart: PointsProbe;
  netRxValue: Probe;
  netTxValue: Probe;
  netRxSeries: SeriesProbe;
  netTxSeries: SeriesProbe;
  diskReadValue: Probe;
  diskWriteValue: Probe;
  diskReadSeries: SeriesProbe;
  diskWriteSeries: SeriesProbe;
  statusSeries: StatusSeriesProbe;
}

const BYTE_STEPS = [
  { bytes: 'GiB', rate: 'GiB/s', div: 1024 ** 3 },
  { bytes: 'MiB', rate: 'MiB/s', div: 1024 ** 2 },
  { bytes: 'KiB', rate: 'KiB/s', div: 1024 },
  { bytes: 'Bytes', rate: 'Bytes/s', div: 1 }
] as const;

const localClock = (iso: string, pattern: string): string => {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (value: number) => String(value).padStart(2, '0');
  const token: Record<string, string> = {
    YYYY: String(date.getFullYear()),
    MM: pad(date.getMonth() + 1),
    DD: pad(date.getDate()),
    HH: pad(date.getHours()),
    mm: pad(date.getMinutes())
  };
  return pattern.replace(/YYYY|MM|DD|HH|mm/g, (part) => token[part] ?? part);
};

/**
 * 当天只写钟点，跨天补月日，跨年补年份。format 走仪表盘时区，缺省用本地时区。
 */
export const readingClock = (
  sec: number,
  nowSec: number,
  format: (iso: string, pattern: string) => string = localClock
): string => {
  if (!Number.isFinite(sec) || !Number.isFinite(nowSec)) return '';
  const iso = new Date(sec * 1000).toISOString();
  const nowIso = new Date(nowSec * 1000).toISOString();
  const day = format(iso, 'YYYY-MM-DD');
  const today = format(nowIso, 'YYYY-MM-DD');
  if (!day || day === 'Invalid Date' || !today || today === 'Invalid Date') return '';
  const pattern = day.slice(0, 4) !== today.slice(0, 4)
    ? 'YYYY-MM-DD HH:mm'
    : day !== today
      ? 'MM-DD HH:mm'
      : 'HH:mm';
  const formatted = format(iso, pattern);
  if (!formatted || formatted === 'Invalid Date') return '';
  return formatted;
};

export const hourMinute = (sec: number, nowSec = Date.now() / 1000): string => (
  readingClock(sec, nowSec)
);

export const integerText = (value: number): string => (
  Number.isFinite(value) ? String(Math.round(value)) : DOCKER_EMPTY
);

export const percentNumber = (value: number): string => {
  if (!Number.isFinite(value)) return DOCKER_EMPTY;
  if (Math.abs(value - Math.round(value)) < 1e-6) return String(Math.round(value));
  return value.toFixed(1);
};

/** 清单 CPU 列始终一位小数，避免同一列里 0 和 0.0 混排。 */
export const cpuPercentNumber = (value: number): string => {
  if (!Number.isFinite(value)) return DOCKER_EMPTY;
  return value.toFixed(1);
};

export const percentText = (value: number): string => {
  const text = percentNumber(value);
  return text === DOCKER_EMPTY ? text : `${text}%`;
};

export const lastFinite = (points: readonly NamedPoint[]): number | null => {
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const value = points[index]?.value;
    if (typeof value === 'number' && Number.isFinite(value)) return value;
  }
  return null;
};

export const peakPoint = (points: readonly NamedPoint[]): NamedPoint | null => {
  let best: NamedPoint | null = null;
  points.forEach((point) => {
    if (typeof point.value !== 'number' || !Number.isFinite(point.value)) return;
    if (!best || (best.value ?? Number.NEGATIVE_INFINITY) < point.value) best = point;
  });
  return best;
};

export const byteScale = (peak: number, rate: boolean) => {
  const safe = Number.isFinite(peak) && peak > 0 ? peak : 0;
  const step = BYTE_STEPS.find((item) => safe >= item.div) ?? BYTE_STEPS[BYTE_STEPS.length - 1];
  return {
    unit: rate ? step.rate : step.bytes,
    format: (value: number) => {
      if (!Number.isFinite(value)) return DOCKER_EMPTY;
      const scaled = value / step.div;
      if (step.div === 1) return String(Math.round(scaled));
      if (scaled >= 100) return scaled.toFixed(0);
      if (scaled >= 10) return scaled.toFixed(1);
      const text = scaled.toFixed(2);
      return text.replace(/0+$/, '').replace(/\.$/, '');
    }
  };
};

export const rateText = (value: number): string => {
  if (!Number.isFinite(value)) return DOCKER_EMPTY;
  const formatted = formatMetricValue(value, 'byteps');
  return formatted.unit ? `${formatted.value} ${formatted.unit}` : formatted.value;
};

export const bytesText = (value: number): string => {
  if (!Number.isFinite(value)) return DOCKER_EMPTY;
  const formatted = formatMetricValue(value, 'bytes');
  return formatted.unit ? `${formatted.value} ${formatted.unit}` : formatted.value;
};

/** 容器签始终保留。没有子实例时签内走现有空态，重点关注的「查看容器」才能切过去。 */
export const showDockerContainersTab = (
  phase: 'loading' | 'ready',
  visible: boolean,
  uncertain: boolean
) => {
  void phase;
  void visible;
  void uncertain;
  return true;
};

/** 当前时间窗里时间最晚的一个非空点。点序不要求已排好。 */
export const latestWindowPoint = (points: readonly NamedPoint[]): NamedPoint | null => {
  let best: NamedPoint | null = null;
  points.forEach((point) => {
    if (typeof point.value !== 'number' || !Number.isFinite(point.value)) return;
    if (!best || point.time >= best.time) best = point;
  });
  return best;
};

export const latestWindowValue = (points: readonly NamedPoint[]): number | null => (
  latestWindowPoint(points)?.value ?? null
);

/** 折线和右侧排行共用：按窗口最新非空值降序，没有读数的排到最后。 */
export const rankCpuSeries = (series: readonly NamedSeries[]): NamedSeries[] => (
  [...series].sort((left, right) => {
    const leftValue = latestWindowValue(left.points);
    const rightValue = latestWindowValue(right.points);
    if ((leftValue == null) !== (rightValue == null)) return leftValue == null ? 1 : -1;
    const delta = (rightValue ?? 0) - (leftValue ?? 0);
    if (delta !== 0) return delta;
    return left.name.localeCompare(right.name, 'zh');
  })
);

export const cpuRankRows = (series: readonly NamedSeries[]): RankRow[] => (
  rankCpuSeries(series).map((item) => {
    const latest = latestWindowValue(item.points);
    return {
      name: item.name,
      primary: latest,
      secondary: null,
      text: latest == null ? '—' : percentText(latest),
      stale: latest == null,
      sourceSec: null
    };
  })
);

/** 窗口内有读数的容器，按最新读数从高到低。趋势和右侧排行共用这个顺序。 */
export const rankedCpuNames = (series: readonly NamedSeries[]): string[] => (
  rankCpuSeries(series)
    .filter((item) => latestWindowValue(item.points) != null)
    .map((item) => item.name)
);

/** 默认 Top5。`pinned` 是钉选集合：并入趋势，超额先挤未钉选里最低的自动 Top。 */
export const plottedCpuNames = (
  series: readonly NamedSeries[],
  pinned: ReadonlySet<string> = new Set()
): string[] => plottedWithPins(rankedCpuNames(series), pinned);

const finiteSample = (value: number | null | undefined): number | null => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

const alignRateTolerance = (stepSeconds: number) => Math.max(Math.floor(stepSeconds / 2), 5);

const sumAlignedPoint = (
  time: number,
  left: number | null | undefined,
  right: number | null | undefined
): NamedPoint => {
  const leftValue = finiteSample(left);
  const rightValue = finiteSample(right);
  if (leftValue == null && rightValue == null) return { time, value: null };
  return { time, value: (leftValue ?? 0) + (rightValue ?? 0) };
};

/** 错开不超过半个步长的左右点合成一个时间戳再相加。两侧都空保持缺口，不补 0。 */
export const combineContainerRates = (
  left: readonly NamedSeries[],
  right: readonly NamedSeries[],
  stepSeconds = 0
): NamedSeries[] => {
  const tolerance = alignRateTolerance(stepSeconds);
  const paired = new Map<string, { left?: NamedSeries; right?: NamedSeries }>();
  left.forEach((item) => {
    paired.set(item.name, { ...(paired.get(item.name) ?? {}), left: item });
  });
  right.forEach((item) => {
    paired.set(item.name, { ...(paired.get(item.name) ?? {}), right: item });
  });
  return [...paired.entries()].map(([name, pair]) => {
    const leftPoints = [...(pair.left?.points ?? [])].sort((one, other) => one.time - other.time);
    const rightPoints = [...(pair.right?.points ?? [])].sort((one, other) => one.time - other.time);
    const usedRight = new Array<boolean>(rightPoints.length).fill(false);
    const nearestRight = (time: number) => {
      let best = -1;
      let bestDelta = Infinity;
      rightPoints.forEach((point, index) => {
        if (usedRight[index]) return;
        const delta = Math.abs(point.time - time);
        if (delta <= tolerance && delta < bestDelta) {
          best = index;
          bestDelta = delta;
        }
      });
      if (best >= 0) usedRight[best] = true;
      return best;
    };
    const points: NamedPoint[] = [];
    leftPoints.forEach((point) => {
      const match = nearestRight(point.time);
      const other = match >= 0 ? rightPoints[match] : undefined;
      const time = other && other.time < point.time ? other.time : point.time;
      points.push(sumAlignedPoint(time, point.value, other?.value));
    });
    rightPoints.forEach((point, index) => {
      if (usedRight[index]) return;
      points.push(sumAlignedPoint(point.time, null, point.value));
    });
    points.sort((one, other) => one.time - other.time);
    return { name, points };
  });
};

/** 左图候选直接跟右图排行走，避免合计线的最后一个点把纯读容器挤出趋势。 */
export const rankedRateNames = (
  rows: readonly RankRow[],
  series: readonly NamedSeries[]
): string[] => {
  const known = new Set(series.map((item) => item.name));
  return rows
    .filter((row) => !row.stale && known.has(row.name))
    .map((row) => row.name);
};

/** 默认 Top5。`pinned` 并入同一排行顺序，硬顶 8，不挤钉选。 */
export const rankTrendNames = (
  rows: readonly RankRow[],
  series: readonly NamedSeries[],
  pinned: ReadonlySet<string> = new Set()
): string[] => plottedWithPins(rankedRateNames(rows, series), pinned);

/** 同一轮刷新只算一次起止，避免每条范围查询各自取现在。 */
export const pinDockerQueryWindow = (
  timeValues: TimeValuesProps,
  nowMs = Date.now()
): TimeValuesProps => {
  if (timeValues.originValue) {
    const end = nowMs;
    const start = end - timeValues.originValue * 60 * 1000;
    return { ...timeValues, originValue: null, timeRange: [start, end] };
  }
  const start = timeValues.timeRange?.[0];
  const end = timeValues.timeRange?.[1];
  if (typeof start !== 'number' || typeof end !== 'number' || !Number.isFinite(start) || !Number.isFinite(end)) {
    return timeValues;
  }
  return { ...timeValues, originValue: null, timeRange: [start, end] };
};

const countCard = (
  value: Probe,
  time: Probe,
  reading: GaugeReading
): CountCard => {
  if (value.kind === 'error' || time.kind === 'error') return { phase: 'error', text: '', sub: '' };
  if (reading.kind === 'fresh') {
    return { phase: 'ready', text: integerText(reading.value), sub: '' };
  }
  return { phase: 'empty', text: DOCKER_EMPTY, sub: '' };
};

const freshValue = (reading: GaugeReading): number | null => (
  reading.kind === 'fresh' ? reading.value : null
);

const pointsOf = (series: readonly NamedSeries[], name: string): NamedPoint[] => (
  series.find((item) => item.name === name)?.points ?? []
);

const dualText = (leftLabel: string, left: number | null, rightLabel: string, right: number | null): string => {
  const leftText = left == null ? '—' : rateText(left);
  const rightText = right == null ? '—' : rateText(right);
  return `${leftLabel} ${leftText} · ${rightLabel} ${rightText}`;
};

const bySum = (rows: RankRow[]): RankRow[] => (
  [...rows].sort((left, right) => {
    if (left.stale !== right.stale) return left.stale ? 1 : -1;
    const leftSum = (left.primary ?? 0) + (left.secondary ?? 0);
    const rightSum = (right.primary ?? 0) + (right.secondary ?? 0);
    if (leftSum !== rightSum) return rightSum - leftSum;
    return left.name.localeCompare(right.name, 'zh');
  })
);

const byPrimary = (rows: RankRow[]): RankRow[] => (
  [...rows].sort((left, right) => {
    if (left.stale !== right.stale) return left.stale ? 1 : -1;
    const leftValue = left.primary ?? Number.NEGATIVE_INFINITY;
    const rightValue = right.primary ?? Number.NEGATIVE_INFINITY;
    if (leftValue !== rightValue) return rightValue - leftValue;
    return left.name.localeCompare(right.name, 'zh');
  })
);

const instantOf = (probe: Probe, name: string): InstantSample[] => (
  samplesForContainer(probe.samples, name)
);

export const emptyProbe = (): Probe => ({ kind: 'ok', samples: [] });
export const emptyPoints = (): PointsProbe => ({ kind: 'ok', points: [] });
export const emptySeries = (): SeriesProbe => ({ kind: 'ok', series: [] });
export const emptyStatus = (): StatusSeriesProbe => ({ kind: 'ok', series: [] });

/**
 * 有上报状态就用最晚的那条。完全没有状态序列时，只有真正的资源读数才算运行中。
 * 0 和空都不算。状态序列已经存在、只是这个容器没有点时，也不再猜成运行中。
 */
export const resolveContainerStatus = (
  reported: string | null,
  meaningfulResource: boolean,
  statusAvailable: boolean
): string => {
  if (reported) return reported;
  if (!statusAvailable && meaningfulResource) return 'running';
  return 'exited';
};

/** 窗口里同一容器出现过多种状态时，取时间最晚的那条。没有状态序列则交给调用方推断。 */
export const latestContainerStatus = (
  series: readonly StatusSeries[],
  name: string
): string | null => {
  let best: { status: string; time: number } | null = null;
  series.forEach((item) => {
    if (item.name !== name) return;
    const point = latestWindowPoint(item.points);
    if (!point) return;
    if (!best || point.time >= best.time) best = { status: item.status, time: point.time };
  });
  return best?.status ?? null;
};

export const compareInventoryRows = (left: InventoryRow, right: InventoryRow): number => {
  const leftRunning = left.status === 'running' ? 0 : 1;
  const rightRunning = right.status === 'running' ? 0 : 1;
  if (leftRunning !== rightRunning) return leftRunning - rightRunning;
  const leftCpu = left.cpu == null ? Number.NEGATIVE_INFINITY : left.cpu;
  const rightCpu = right.cpu == null ? Number.NEGATIVE_INFINITY : right.cpu;
  if (leftCpu !== rightCpu) return rightCpu - leftCpu;
  return left.name.localeCompare(right.name, 'zh');
};
export const okProbe = (samples: readonly InstantSample[]): Probe => ({ kind: 'ok', samples });

export const buildDockerProView = (input: DockerProInput): DockerProView => {
  const now = batchNow([
    input.runningValue.samples,
    input.runningTime.samples,
    input.stoppedValue.samples,
    input.stoppedTime.samples,
    input.totalValue.samples,
    input.totalTime.samples,
    input.cpuValue.samples,
    input.cpuTime.samples,
    input.memPercentValue.samples,
    input.memPercentTime.samples,
    input.memBytesValue.samples,
    input.memBytesTime.samples,
    input.restartValue.samples,
    input.restartTime.samples,
    input.netRxValue.samples,
    input.netTxValue.samples,
    input.diskReadValue.samples,
    input.diskWriteValue.samples
  ]);
  const freshSec = input.freshSec;
  const readGauge = (values: Probe, times: Probe, name?: string) => gaugeReading(
    name ? instantOf(values, name) : values.samples,
    name ? instantOf(times, name) : times.samples,
    now,
    freshSec
  );
  const runningReading = readGauge(input.runningValue, input.runningTime);
  const stoppedReading = readGauge(input.stoppedValue, input.stoppedTime);
  const totalReading = readGauge(input.totalValue, input.totalTime);
  const cpuCap = probeCapability(input.cpuCapability);
  const memPercentCap = probeCapability(input.memPercentCapability);
  const memBytesCap = probeCapability(input.memBytesCapability);
  const names = containerNames([
    input.cpuValue.samples,
    input.memPercentValue.samples,
    input.memBytesValue.samples,
    input.restartValue.samples,
    input.netRxValue.samples,
    input.netTxValue.samples,
    input.diskReadValue.samples,
    input.diskWriteValue.samples
  ]);
  input.cpuChart.series.forEach((item) => {
    if (!names.includes(item.name)) names.push(item.name);
  });
  input.memPercentChart.series.forEach((item) => {
    if (!names.includes(item.name)) names.push(item.name);
  });

  const stepSeconds = input.stepSeconds ?? 0;
  const shapePoints = (points: readonly NamedPoint[]) => (
    connectWithinQueryStep(points, stepSeconds, input.windowEnd)
  );
  const shapeSeries = (series: readonly NamedSeries[]): NamedSeries[] => (
    series.map((item) => ({ ...item, points: shapePoints(item.points) }))
  );
  const runningPoints = input.runningChart.kind === 'error' ? [] : shapePoints(input.runningChart.points);
  const stoppedPoints = input.stoppedChart.kind === 'error' ? [] : shapePoints(input.stoppedChart.points);
  const netRx = input.netRxChart.kind === 'error' ? [] : shapePoints(input.netRxChart.points);
  const netTx = input.netTxChart.kind === 'error' ? [] : shapePoints(input.netTxChart.points);
  const namedSeries = (probe: SeriesProbe): NamedSeries[] => (
    probe.kind === 'error' ? [] : shapeSeries(probe.series)
  );
  const cpuSeries = namedSeries(input.cpuChart);
  const memSeries = namedSeries(input.memPercentChart);
  const memBytesSeries = namedSeries(input.memBytesChart);
  const restartSeries = namedSeries(input.restartChart);
  const netRxSeries = namedSeries(input.netRxSeries);
  const netTxSeries = namedSeries(input.netTxSeries);
  const diskReadSeries = namedSeries(input.diskReadSeries);
  const diskWriteSeries = namedSeries(input.diskWriteSeries);
  const netTotalSeries = combineContainerRates(netRxSeries, netTxSeries, stepSeconds);
  const diskTotalSeries = combineContainerRates(diskReadSeries, diskWriteSeries, stepSeconds);
  [memBytesSeries, restartSeries, netRxSeries, netTxSeries, diskReadSeries, diskWriteSeries]
    .forEach((series) => {
      series.forEach((item) => {
        if (item.name && !names.includes(item.name)) names.push(item.name);
      });
    });
  const resourceNames = [...names];
  const statusSeries = input.statusSeries.kind === 'error' ? [] : input.statusSeries.series;
  statusSeries.forEach((item) => {
    if (item.name && !names.includes(item.name)) names.push(item.name);
  });
  const runningLatest = latestWindowPoint(runningPoints);
  const stoppedLatest = latestWindowPoint(stoppedPoints);
  const confirmedNoRunning = runningLatest?.value === 0
    || (runningReading.kind === 'fresh' && runningReading.value === 0);
  const emptyContainers = '这台主机上没有运行中的容器';

  const focusOf = (
    series: readonly NamedSeries[],
    pick: () => { name: string; figure: string; sub: string } | null
  ): FocusModel => {
    const chosen = pick();
    if (!chosen) {
      return {
        phase: 'empty',
        name: '',
        figure: '暂无数据',
        sub: '',
        points: [],
        emptyText: confirmedNoRunning ? emptyContainers : '暂无数据'
      };
    }
    return {
      phase: 'ready',
      name: chosen.name,
      figure: chosen.figure,
      sub: chosen.sub,
      points: pointsOf(series, chosen.name),
      emptyText: '暂无数据'
    };
  };

  const rangedOrFresh = (rangeValue: number | null, fresh: number | null) => (
    rangeValue != null ? rangeValue : fresh
  );
  const instantNumber = (probe: Probe, name: string): number | null => {
    if (probe.kind === 'error') return null;
    const sample = instantOf(probe, name)[0]?.sample;
    return typeof sample === 'number' && Number.isFinite(sample) ? sample : null;
  };
  const gaugeValue = (series: readonly NamedSeries[], values: Probe, times: Probe, name: string) => (
    rangedOrFresh(latestWindowValue(pointsOf(series, name)), freshValue(readGauge(values, times, name)))
  );
  const rateValue = (series: readonly NamedSeries[], probe: Probe, name: string) => (
    rangedOrFresh(latestWindowValue(pointsOf(series, name)), instantNumber(probe, name))
  );
  const meaningfulResource = (name: string) => [
    gaugeValue(cpuSeries, input.cpuValue, input.cpuTime, name),
    gaugeValue(memSeries, input.memPercentValue, input.memPercentTime, name),
    gaugeValue(memBytesSeries, input.memBytesValue, input.memBytesTime, name),
    rateValue(netRxSeries, input.netRxValue, name),
    rateValue(netTxSeries, input.netTxValue, name),
    rateValue(diskReadSeries, input.diskReadValue, name),
    rateValue(diskWriteSeries, input.diskWriteValue, name)
  ].some((value) => typeof value === 'number' && value !== 0);
  const statusAvailable = input.statusSeries.kind === 'ok' && statusSeries.length > 0;
  const statusOf = (name: string) => resolveContainerStatus(
    latestContainerStatus(statusSeries, name),
    meaningfulResource(name),
    statusAvailable
  );
  const rankNames = resourceNames.filter((name) => statusOf(name) === 'running' || meaningfulResource(name));
  const cpuRows = rankNames.map((name) => {
    const reading = readGauge(input.cpuValue, input.cpuTime, name);
    const value = rangedOrFresh(latestWindowValue(pointsOf(cpuSeries, name)), freshValue(reading));
    return {
      name,
      primary: value,
      secondary: null,
      text: value == null ? '—' : percentText(value),
      stale: value == null,
      sourceSec: reading.kind === 'missing' ? null : reading.sourceSec
    } satisfies RankRow;
  });
  const rankedCpu = cpuRows.filter((row) => !row.stale);
  const bestCpu = [...rankedCpu].sort((left, right) => (right.primary ?? 0) - (left.primary ?? 0))[0];
  const focusCpu = input.cpuValue.kind === 'error' && input.cpuChart.kind === 'error'
    ? { phase: 'error' as const, name: '', figure: '', sub: '', points: [], emptyText: '' }
    : focusOf(cpuSeries, () => {
      if (!bestCpu || bestCpu.primary == null) return null;
      return { name: bestCpu.name, figure: percentText(bestCpu.primary), sub: '' };
    });

  const memRows = rankNames.map((name) => {
    const reading = readGauge(input.memPercentValue, input.memPercentTime, name);
    const bytes = readGauge(input.memBytesValue, input.memBytesTime, name);
    const value = rangedOrFresh(latestWindowValue(pointsOf(memSeries, name)), freshValue(reading));
    return {
      name,
      percent: value,
      bytes: freshValue(bytes),
      sourceSec: reading.kind === 'missing' ? null : reading.sourceSec,
      stale: value == null
    };
  });
  const bestMem = [...memRows].filter((row) => !row.stale)
    .sort((left, right) => (right.percent ?? 0) - (left.percent ?? 0))[0];
  const focusMem = input.memPercentValue.kind === 'error' && input.memPercentChart.kind === 'error'
    ? { phase: 'error' as const, name: '', figure: '', sub: '', points: [], emptyText: '' }
    : focusOf(memSeries, () => {
      if (!bestMem || bestMem.percent == null) return null;
      const used = bestMem.bytes == null ? '' : `已用 ${bytesText(bestMem.bytes)}`;
      return { name: bestMem.name, figure: percentText(bestMem.percent), sub: used };
    });

  const runningNow = rangedOrFresh(runningLatest?.value ?? null, freshValue(runningReading));
  const stoppedNow = rangedOrFresh(stoppedLatest?.value ?? null, freshValue(stoppedReading));
  const totalFromRange = runningLatest?.value != null && stoppedLatest?.value != null
    ? runningLatest.value + stoppedLatest.value
    : null;
  const totalNow = rangedOrFresh(totalFromRange, freshValue(totalReading));
  const composition: CompositionModel = (
    input.runningValue.kind === 'error' && input.runningChart.kind === 'error'
  ) || (
    input.stoppedValue.kind === 'error' && input.stoppedChart.kind === 'error'
  )
    ? { phase: 'error', running: null, stopped: null, allRunning: false }
    : runningNow == null || stoppedNow == null || totalNow == null || totalNow <= 0
      ? { phase: 'empty', running: null, stopped: null, allRunning: false }
      : {
        phase: 'ready',
        running: runningNow,
        stopped: stoppedNow,
        allRunning: stoppedNow === 0 && runningNow > 0
      };

  const countFromRange = (
    chart: PointsProbe,
    latest: NamedPoint | null,
    valueProbe: Probe,
    timeProbe: Probe,
    reading: GaugeReading
  ): CountCard => {
    if (latest && typeof latest.value === 'number') {
      return {
        phase: 'ready',
        text: integerText(latest.value),
        sub: ''
      };
    }
    if (chart.kind === 'error' && (valueProbe.kind === 'error' || timeProbe.kind === 'error')) {
      return { phase: 'error', text: '', sub: '' };
    }
    return countCard(valueProbe, timeProbe, reading);
  };
  const runningCard = countFromRange(
    input.runningChart,
    runningLatest,
    input.runningValue,
    input.runningTime,
    runningReading
  );
  const stoppedCard = countFromRange(
    input.stoppedChart,
    stoppedLatest,
    input.stoppedValue,
    input.stoppedTime,
    stoppedReading
  );
  const totalCard: CountCard = totalFromRange != null && runningLatest && stoppedLatest
    ? {
      phase: 'ready',
      text: integerText(totalFromRange),
      sub: ''
    }
    : countCard(input.totalValue, input.totalTime, totalReading);
  const hasNumber = (points: readonly NamedPoint[]) => points.some((point) => typeof point.value === 'number');
  const countPhase: CardPhase = hasNumber(runningPoints) || hasNumber(stoppedPoints)
    ? 'ready'
    : (input.runningChart.kind === 'error' || input.stoppedChart.kind === 'error' ? 'error' : 'empty');
  const netPhase: CardPhase = hasNumber(netRx) || hasNumber(netTx)
    ? 'ready'
    : (input.netRxChart.kind === 'error' || input.netTxChart.kind === 'error' ? 'error' : 'empty');

  /** 窗口内最后一个非空点优先。过期的即时读数不能把空窗口填成数字。 */
  const rangedGauge = (series: readonly NamedSeries[], name: string, fresh: number | null) => (
    rangedOrFresh(latestWindowValue(pointsOf(series, name)), fresh)
  );
  const rangedRate = (series: readonly NamedSeries[], probe: Probe, name: string) => (
    rangedOrFresh(latestWindowValue(pointsOf(series, name)), instantNumber(probe, name))
  );

  const netRank = bySum(rankNames.map((name) => {
    const left = rangedRate(netRxSeries, input.netRxValue, name);
    const right = rangedRate(netTxSeries, input.netTxValue, name);
    const stale = left == null && right == null;
    return {
      name,
      primary: left,
      secondary: right,
      text: stale ? '—' : dualText('收', left, '发', right),
      stale,
      sourceSec: latestWindowPoint(pointsOf(netRxSeries, name))?.time
        ?? latestWindowPoint(pointsOf(netTxSeries, name))?.time
        ?? null
    };
  }));
  const diskRank = bySum(rankNames.map((name) => {
    const left = rangedRate(diskReadSeries, input.diskReadValue, name);
    const right = rangedRate(diskWriteSeries, input.diskWriteValue, name);
    const stale = left == null && right == null;
    return {
      name,
      primary: left,
      secondary: right,
      text: stale ? '—' : dualText('读', left, '写', right),
      stale,
      sourceSec: latestWindowPoint(pointsOf(diskReadSeries, name))?.time
        ?? latestWindowPoint(pointsOf(diskWriteSeries, name))?.time
        ?? null
    };
  }));
  const memPercentRank = byPrimary(memRows.map((row) => ({
    name: row.name,
    primary: row.percent,
    secondary: null,
    text: row.percent == null ? '—' : percentText(row.percent),
    stale: row.stale,
    sourceSec: row.sourceSec
  })));
  const memBytesRank = byPrimary(rankNames.map((name) => {
    const reading = readGauge(input.memBytesValue, input.memBytesTime, name);
    const value = rangedGauge(memBytesSeries, name, freshValue(reading));
    const point = latestWindowPoint(pointsOf(memBytesSeries, name));
    return {
      name,
      primary: value,
      secondary: null,
      text: value == null ? '—' : bytesText(value),
      stale: value == null,
      sourceSec: point?.time ?? (reading.kind === 'missing' ? null : reading.sourceSec)
    };
  }));

  const inventory = names.map((name) => {
    const cpu = readGauge(input.cpuValue, input.cpuTime, name);
    const memPercent = readGauge(input.memPercentValue, input.memPercentTime, name);
    const memBytes = readGauge(input.memBytesValue, input.memBytesTime, name);
    const restarts = readGauge(input.restartValue, input.restartTime, name);
    const cpuValue = rangedGauge(cpuSeries, name, freshValue(cpu));
    const memPercentValue = rangedGauge(memSeries, name, freshValue(memPercent));
    const memBytesValue = rangedGauge(memBytesSeries, name, freshValue(memBytes));
    const restartValue = rangedGauge(restartSeries, name, freshValue(restarts));
    const source = latestWindowPoint(pointsOf(cpuSeries, name))
      ?? latestWindowPoint(pointsOf(memSeries, name))
      ?? latestWindowPoint(pointsOf(memBytesSeries, name))
      ?? latestWindowPoint(pointsOf(restartSeries, name));
    const gauge = [cpu, memPercent, memBytes, restarts].find((item) => item.kind !== 'missing');
    const status = statusOf(name);
    const visible = status === 'running';
    return {
      name,
      status,
      cpu: visible ? cpuValue : null,
      memPercent: visible ? memPercentValue : null,
      memBytes: visible ? memBytesValue : null,
      netRx: visible ? rangedRate(netRxSeries, input.netRxValue, name) : null,
      netTx: visible ? rangedRate(netTxSeries, input.netTxValue, name) : null,
      diskRead: visible ? rangedRate(diskReadSeries, input.diskReadValue, name) : null,
      diskWrite: visible ? rangedRate(diskWriteSeries, input.diskWriteValue, name) : null,
      restarts: visible ? restartValue : null,
      stale: !visible || cpuValue == null,
      sourceSec: source?.time ?? (gauge ? gauge.sourceSec : null)
    } satisfies InventoryRow;
  }).sort(compareInventoryRows);

  const resourceErrors = [
    input.cpuValue,
    input.memPercentValue,
    input.memBytesValue,
    input.netRxValue,
    input.diskReadValue,
    input.restartValue
  ].every((probe) => probe.kind === 'error');

  return {
    containersVisible: cpuCap === true || memPercentCap === true || memBytesCap === true,
    containersUncertain: input.cpuCapability.kind === 'error'
      || input.memPercentCapability.kind === 'error'
      || input.memBytesCapability.kind === 'error',
    running: runningCard,
    stopped: stoppedCard,
    total: totalCard,
    composition,
    focusCpu,
    focusMem,
    runningPoints,
    stoppedPoints,
    countPhase: countPhase === 'error' ? 'error' : (runningPoints.length || stoppedPoints.length ? 'ready' : 'empty'),
    netRx,
    netTx,
    netPhase: netPhase === 'error' ? 'error' : (netRx.length || netTx.length ? 'ready' : 'empty'),
    cpuSeries,
    cpuPhase: input.cpuChart.kind === 'error' ? 'error' : (cpuSeries.length ? 'ready' : 'empty'),
    cpuCandidates: cpuRankRows(cpuSeries).filter((row) => rankNames.includes(row.name)),
    memPercentSeries: memSeries,
    memPercentPhase: input.memPercentChart.kind === 'error' ? 'error' : (memSeries.length ? 'ready' : 'empty'),
    memBytesSeries,
    memBytesPhase: input.memBytesChart.kind === 'error' ? 'error' : (memBytesSeries.length ? 'ready' : 'empty'),
    netTotalSeries,
    netTotalPhase: input.netRxSeries.kind === 'error' && input.netTxSeries.kind === 'error'
      ? 'error'
      : (netTotalSeries.length ? 'ready' : 'empty'),
    diskTotalSeries,
    diskTotalPhase: input.diskReadSeries.kind === 'error' && input.diskWriteSeries.kind === 'error'
      ? 'error'
      : (diskTotalSeries.length ? 'ready' : 'empty'),
    memPercentRank,
    memBytesRank,
    netRank,
    diskRank,
    rankPhase: {
      memPercent: input.memPercentValue.kind === 'error' && input.memPercentChart.kind === 'error'
        ? 'error'
        : (memPercentRank.some((row) => !row.stale) ? 'ready' : 'empty'),
      memBytes: input.memBytesValue.kind === 'error' && input.memBytesChart.kind === 'error'
        ? 'error'
        : (memBytesRank.some((row) => !row.stale) ? 'ready' : 'empty'),
      net: input.netRxSeries.kind === 'error' && input.netTxSeries.kind === 'error'
        && (input.netRxValue.kind === 'error' || input.netTxValue.kind === 'error')
        ? 'error'
        : (netRank.some((row) => !row.stale) ? 'ready' : 'empty'),
      disk: input.diskReadSeries.kind === 'error' && input.diskWriteSeries.kind === 'error'
        && (input.diskReadValue.kind === 'error' || input.diskWriteValue.kind === 'error')
        ? 'error'
        : (diskRank.some((row) => !row.stale) ? 'ready' : 'empty')
    },
    inventory,
    inventoryPhase: resourceErrors ? 'error' : (inventory.length ? 'ready' : 'empty'),
    inventoryEmptyText: confirmedNoRunning ? emptyContainers : '暂无数据',
    stoppedCount: stoppedNow
  };
};
