import type { LineBarChartData } from '@/app/ops-analysis/utils/chartDataTransform';
import { referenceLineColor, type ChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';

/** Stable id of the silent series that carries reference and threshold marks. */
export const REFERENCE_GUIDE_SERIES_ID = 'ops-reference-guide';

export const isReferenceGuideSeriesId = (id: string | undefined): boolean =>
  id === REFERENCE_GUIDE_SERIES_ID
  || (typeof id === 'string' && id.startsWith(`${REFERENCE_GUIDE_SERIES_ID}:`));

export function withoutReferenceGuideSeries<T extends { id?: string }>(
  series: readonly T[],
): T[] {
  return series.filter((item) => !isReferenceGuideSeriesId(item.id));
}

/**
 * Structural slice of the option comBar / comLine already build.
 * yAxis is the left axis object. dataZoom is not on this type,
 * so the painter cannot replace brush zoom.
 * The painter is the only writer of series.stack, the guide series, and yAxis.min / yAxis.max.
 */
export interface BarLineGuideSeries {
  id?: string;
  name?: string;
  type?: string;
  data?: unknown[];
  stack?: string;
  yAxisIndex?: number;
  silent?: boolean;
  legendHoverLink?: boolean;
  symbol?: string;
  tooltip?: { show?: boolean };
  lineStyle?: { opacity?: number; width?: number; color?: string };
  itemStyle?: { opacity?: number; color?: string };
  emphasis?: { disabled?: boolean };
  markLine?: unknown;
}

export interface BarLineGuideAxis {
  type?: string;
  min?: number;
  max?: number;
}

export interface BarLineGuideOption {
  series: BarLineGuideSeries[];
  yAxis: BarLineGuideAxis;
  /** Composed charts pass every value axis. Index 0 is the left axis. */
  yAxes?: BarLineGuideAxis[];
}

export interface BarLineAxisReferenceLines {
  readonly yAxisIndex?: number;
  /** Appended only when this line's name collides with an earlier line. */
  readonly mergeTitle?: string;
  readonly lines: readonly { readonly name: string; readonly value: number; readonly color?: string }[];
  readonly thresholdColors?: readonly { readonly value?: unknown; readonly color?: string }[];
}

export interface BarLineGuideInput {
  readonly chart: 'bar' | 'line';
  readonly display: ChartDisplay;
  readonly data: LineBarChartData;
  readonly thresholdColors?: readonly { readonly value?: unknown; readonly color?: string }[] | undefined;
  readonly scale: (designPx: number) => number;
  readonly scaleFloat: (designPx: number) => number;
  /**
   * When set, replaces the chart-wide stack. Undefined deletes stack.
   * Aligned with the series array before guide series are appended.
   */
  readonly seriesStack?: ReadonlyArray<string | undefined>;
  /** Used only together with seriesStack. Absent means the single display list on axis 0. */
  readonly axisReferenceLines?: readonly BarLineAxisReferenceLines[];
}

interface GuideMark {
  yAxis: number;
  lineStyle: {
    color: string;
    type: 'dashed';
    width: number;
  };
  label: {
    show: true;
    position: 'insideEndTop' | 'insideEndBottom';
    distance: number;
    formatter: string;
    color: string;
    fontSize: number;
  };
}

const finiteCell = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value);

const plottedExtent = (
  data: LineBarChartData,
  stacked: boolean,
): { min: number; max: number } | undefined => {
  if (!stacked) {
    let seen = false;
    let extentMin = 0;
    let extentMax = 0;
    const add = (value: number | null | undefined) => {
      if (!finiteCell(value)) return;
      if (!seen) {
        seen = true;
        extentMin = value;
        extentMax = value;
        return;
      }
      if (value < extentMin) extentMin = value;
      if (value > extentMax) extentMax = value;
    };
    data.values?.forEach(add);
    data.series?.forEach((series) => series.data.forEach(add));
    if (!seen) return undefined;
    return { min: extentMin, max: extentMax };
  }

  let length = Math.max(data.categories.length, data.values?.length ?? 0);
  (data.series ?? []).forEach((series) => {
    if (series.data.length > length) length = series.data.length;
  });
  let seen = false;
  let anyNegative = false;
  let extentMax = 0;
  let extentMin = 0;
  for (let index = 0; index < length; index += 1) {
    let positive = 0;
    let negative = 0;
    const add = (value: number | null | undefined) => {
      if (!finiteCell(value)) return;
      seen = true;
      if (value > 0) positive += value;
      else if (value < 0) negative += value;
    };
    add(data.values?.[index]);
    data.series?.forEach((series) => add(series.data[index]));
    if (positive > extentMax) extentMax = positive;
    if (negative < extentMin) extentMin = negative;
    if (negative < 0) anyNegative = true;
  }
  if (!seen) return undefined;
  return {
    min: anyNegative ? extentMin : 0,
    max: extentMax,
  };
};

const guideMark = (
  value: number,
  color: string,
  formatter: string,
  position: GuideMark['label']['position'],
  input: BarLineGuideInput,
): GuideMark => ({
  yAxis: value,
  lineStyle: {
    color,
    type: 'dashed',
    width: input.scaleFloat(1.5),
  },
  label: {
    show: true,
    position,
    distance: input.scale(4),
    formatter,
    color,
    fontSize: input.scale(10),
  },
});

/**
 * A line above the data becomes the axis max, so it sits on the top edge.
 * The name goes under the stroke, inside the plot. Padding the axis past the
 * value draws a second split line above the guide.
 */
const referenceLabelPosition = (
  value: number,
  extent: { min: number; max: number } | undefined,
  lines: readonly { readonly value: number }[],
): GuideMark['label']['position'] => {
  if (extent) return value > extent.max ? 'insideEndBottom' : 'insideEndTop';
  const highest = Math.max(...lines.map((line) => line.value));
  return value >= highest ? 'insideEndBottom' : 'insideEndTop';
};

const thresholdMarks = (input: BarLineGuideInput): GuideMark[] => {
  const marks: GuideMark[] = [];
  (input.thresholdColors ?? []).forEach((threshold) => {
    const value = Number(threshold.value);
    if (!Number.isFinite(value) || value === 0) return;
    marks.push(guideMark(value, threshold.color ?? '', String(value), 'insideEndTop', input));
  });
  return marks;
};

const clearAxisEnds = (option: BarLineGuideOption): void => {
  if (!option.yAxis) return;
  delete option.yAxis.min;
  delete option.yAxis.max;
};

const applyValueAxis = (
  option: BarLineGuideOption,
  lines: readonly { readonly value: number }[],
  extent: { min: number; max: number } | undefined,
): void => {
  if (!option.yAxis || lines.length === 0) {
    clearAxisEnds(option);
    return;
  }
  const inside = extent !== undefined && lines.every(
    (line) => line.value >= extent.min && line.value <= extent.max,
  );
  if (inside) {
    clearAxisEnds(option);
    return;
  }
  if (!extent) {
    const values = lines.map((line) => line.value);
    option.yAxis.min = Math.min(...values);
    option.yAxis.max = Math.max(...values);
    return;
  }
  const below = lines.filter((line) => line.value < extent.min).map((line) => line.value);
  const above = lines.filter((line) => line.value > extent.max).map((line) => line.value);
  if (below.length > 0) option.yAxis.min = Math.min(...below);
  else delete option.yAxis.min;
  if (above.length > 0) option.yAxis.max = Math.max(...above);
  else delete option.yAxis.max;
};

const dropGuideSeries = (series: BarLineGuideSeries[]): void => {
  for (let index = series.length - 1; index >= 0; index -= 1) {
    if (isReferenceGuideSeriesId(series[index]?.id)) series.splice(index, 1);
  }
};

const guideSeriesId = (axisIndex: number): string => (
  axisIndex <= 0 ? REFERENCE_GUIDE_SERIES_ID : `${REFERENCE_GUIDE_SERIES_ID}:${axisIndex}`
);

const readSeriesPoint = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (value && typeof value === 'object' && 'value' in value) {
    const inner = (value as { value?: unknown }).value;
    if (typeof inner === 'number' && Number.isFinite(inner)) return inner;
  }
  return null;
};

/**
 * Stack sums stay inside one stack name. A line is not added into a bar stack,
 * even when its value equals that stack's total.
 */
const composedAxisExtent = (
  series: readonly BarLineGuideSeries[],
  axisIndex: number,
): { min: number; max: number } | undefined => {
  const onAxis = series.filter((item) => (
    !isReferenceGuideSeriesId(item.id) && (item.yAxisIndex ?? 0) === axisIndex
  ));
  let length = 0;
  onAxis.forEach((item) => {
    const size = item.data?.length ?? 0;
    if (size > length) length = size;
  });

  const groups = new Map<string, { posMax: number; negMin: number; seen: boolean; negative: boolean }>();
  const loose: number[] = [];
  for (let index = 0; index < length; index += 1) {
    const sums = new Map<string, { positive: number; negative: number; seen: boolean }>();
    onAxis.forEach((item) => {
      const value = readSeriesPoint(item.data?.[index]);
      if (value === null) return;
      const stack = item.type === 'line' ? undefined : item.stack;
      if (!stack) {
        loose.push(value);
        return;
      }
      const bucket = sums.get(stack) ?? { positive: 0, negative: 0, seen: false };
      bucket.seen = true;
      if (value > 0) bucket.positive += value;
      else if (value < 0) bucket.negative += value;
      sums.set(stack, bucket);
    });
    sums.forEach((bucket, name) => {
      const group = groups.get(name) ?? { posMax: 0, negMin: 0, seen: false, negative: false };
      group.seen = true;
      if (bucket.positive > group.posMax) group.posMax = bucket.positive;
      if (bucket.negative < group.negMin) group.negMin = bucket.negative;
      if (bucket.negative < 0) group.negative = true;
      groups.set(name, group);
    });
  }

  let seen = false;
  let extentMin = 0;
  let extentMax = 0;
  const add = (min: number, max: number) => {
    if (!seen) {
      seen = true;
      extentMin = min;
      extentMax = max;
      return;
    }
    if (min < extentMin) extentMin = min;
    if (max > extentMax) extentMax = max;
  };
  groups.forEach((group) => {
    if (!group.seen) return;
    add(group.negative ? group.negMin : 0, group.posMax);
  });
  loose.forEach((value) => add(value, value));
  return seen ? { min: extentMin, max: extentMax } : undefined;
};

const applyAxisEnds = (
  axis: BarLineGuideAxis | undefined,
  lines: readonly { readonly value: number }[],
  extent: { min: number; max: number } | undefined,
): void => {
  if (!axis || lines.length === 0) {
    if (!axis) return;
    delete axis.min;
    delete axis.max;
    return;
  }
  const inside = extent !== undefined && lines.every(
    (line) => line.value >= extent.min && line.value <= extent.max,
  );
  if (inside) {
    delete axis.min;
    delete axis.max;
    return;
  }
  if (!extent) {
    const values = lines.map((line) => line.value);
    axis.min = Math.min(...values);
    axis.max = Math.max(...values);
    return;
  }
  const below = lines.filter((line) => line.value < extent.min).map((line) => line.value);
  const above = lines.filter((line) => line.value > extent.max).map((line) => line.value);
  if (below.length > 0) axis.min = Math.min(...below);
  else delete axis.min;
  if (above.length > 0) axis.max = Math.max(...above);
  else delete axis.max;
};

const staggerLabelPositions = (
  lines: readonly { readonly value: number }[],
  extent: { min: number; max: number } | undefined,
): Array<GuideMark['label']['position']> => {
  const positions = lines.map((line) => referenceLabelPosition(line.value, extent, lines));
  const span = extent ? Math.abs(extent.max - extent.min) : 0;
  const close = (left: number, right: number) => (
    left === right || (span > 0 && Math.abs(left - right) <= span * 0.02)
  );
  for (let index = 1; index < lines.length; index += 1) {
    for (let earlier = index - 1; earlier >= 0; earlier -= 1) {
      if (!close(lines[index].value, lines[earlier].value)) continue;
      positions[index] = positions[earlier] === 'insideEndTop' ? 'insideEndBottom' : 'insideEndTop';
      break;
    }
  }
  return positions;
};

interface LabeledGuideLine {
  yAxisIndex: number;
  value: number;
  color?: string;
  label: string;
}

const labelReferenceLines = (
  groups: readonly BarLineAxisReferenceLines[],
): Map<number, LabeledGuideLine[]> => {
  const counts = new Map<string, number>();
  groups.forEach((group) => {
    group.lines.forEach((line) => {
      counts.set(line.name, (counts.get(line.name) ?? 0) + 1);
    });
  });
  const byAxis = new Map<number, LabeledGuideLine[]>();
  groups.forEach((group) => {
    const yAxisIndex = group.yAxisIndex ?? 0;
    const lines = byAxis.get(yAxisIndex) ?? [];
    const title = group.mergeTitle?.trim();
    group.lines.forEach((line) => {
      const collided = (counts.get(line.name) ?? 0) > 1;
      lines.push({
        yAxisIndex,
        value: line.value,
        color: line.color,
        label: collided && title ? `${line.name} (${title})` : line.name,
      });
    });
    byAxis.set(yAxisIndex, lines);
  });
  return byAxis;
};

const pushGuideSeries = (
  option: BarLineGuideOption,
  axisIndex: number,
  marks: GuideMark[],
): void => {
  if (marks.length === 0) return;
  option.series.push({
    id: guideSeriesId(axisIndex),
    name: '',
    type: 'line',
    data: [],
    yAxisIndex: axisIndex,
    silent: true,
    legendHoverLink: false,
    symbol: 'none',
    tooltip: { show: false },
    lineStyle: { opacity: 0, width: 0 },
    itemStyle: { opacity: 0 },
    emphasis: { disabled: true },
    markLine: {
      silent: true,
      symbol: 'none',
      data: marks,
    },
  });
};

const applySeriesStackGuides = (
  option: BarLineGuideOption,
  input: BarLineGuideInput,
): void => {
  dropGuideSeries(option.series);
  const stacks = input.seriesStack ?? [];
  option.series.forEach((series, index) => {
    const stack = stacks[index];
    if (typeof stack === 'string' && stack !== '') series.stack = stack;
    else delete series.stack;
    delete series.markLine;
  });

  const groups = input.axisReferenceLines ?? [{
    yAxisIndex: 0,
    lines: input.display.referenceLines ?? [],
    thresholdColors: input.thresholdColors,
  }];
  const labeled = labelReferenceLines(groups);
  const thresholds = new Map<number, GuideMark[]>();
  groups.forEach((group) => {
    const axisIndex = group.yAxisIndex ?? 0;
    const marks = thresholds.get(axisIndex) ?? [];
    marks.push(...(group.thresholdColors
      ? group.thresholdColors.flatMap((threshold) => {
        const value = Number(threshold.value);
        if (!Number.isFinite(value) || value === 0) return [];
        return [guideMark(value, threshold.color ?? '', String(value), 'insideEndTop', input)];
      })
      : []));
    thresholds.set(axisIndex, marks);
  });

  const axes = option.yAxes && option.yAxes.length > 0 ? option.yAxes : [option.yAxis];
  const lastAxis = Math.max(
    axes.length - 1,
    ...labeled.keys(),
    ...thresholds.keys(),
    0,
  );
  for (let axisIndex = 0; axisIndex <= lastAxis; axisIndex += 1) {
    const lines = labeled.get(axisIndex) ?? [];
    const extent = lines.length > 0 ? composedAxisExtent(option.series, axisIndex) : undefined;
    const positions = staggerLabelPositions(lines, extent);
    const marks = [
      ...(thresholds.get(axisIndex) ?? []),
      ...lines.map((line, index) => guideMark(
        line.value,
        line.color ?? referenceLineColor(),
        line.label,
        positions[index] ?? 'insideEndTop',
        input,
      )),
    ];
    if (option.series.length > 0) pushGuideSeries(option, axisIndex, marks);
    applyAxisEnds(axes[axisIndex], lines, extent);
  }
};

/**
 * Mutates `option` in place. A second call with the same input leaves the same stack,
 * the same guide series, and the same min/max.
 * With no stack, no reference lines, and no drawable thresholds, data points are not scanned.
 * Marks live on a silent series bound to the left axis, so legend toggles and a right
 * axis on the first series do not move or hide them.
 */
export function applyBarLineGuides(option: BarLineGuideOption, input: BarLineGuideInput): void {
  if (input.seriesStack) {
    applySeriesStackGuides(option, input);
    return;
  }
  dropGuideSeries(option.series);
  const stack = input.chart === 'bar' && input.display.stackBars === true;
  option.series.forEach((series) => {
    if (stack) series.stack = 'total';
    else delete series.stack;
    delete series.markLine;
  });

  const lines = input.display.referenceLines ?? [];
  const thresholds = thresholdMarks(input);
  if (!stack && lines.length === 0 && thresholds.length === 0) {
    clearAxisEnds(option);
    return;
  }

  const extent = lines.length > 0
    ? plottedExtent(input.data, input.chart === 'bar' && input.display.stackBars === true)
    : undefined;
  if (option.series.length > 0 && (lines.length > 0 || thresholds.length > 0)) {
    option.series.push({
      id: REFERENCE_GUIDE_SERIES_ID,
      name: '',
      type: 'line',
      data: [],
      yAxisIndex: 0,
      silent: true,
      legendHoverLink: false,
      symbol: 'none',
      tooltip: { show: false },
      lineStyle: { opacity: 0, width: 0 },
      itemStyle: { opacity: 0 },
      emphasis: { disabled: true },
      markLine: {
        silent: true,
        symbol: 'none',
        data: [
          ...thresholds,
          ...lines.map((line) => guideMark(
            line.value,
            line.color ?? referenceLineColor(),
            line.name,
            referenceLabelPosition(line.value, extent, lines),
            input,
          )),
        ],
      },
    });
  }

  applyValueAxis(option, lines, extent);
}
