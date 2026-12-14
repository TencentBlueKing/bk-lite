import dayjs from 'dayjs';

import {
  ChartDataTransformer,
  type LineBarChartData,
  type SeriesDataItem,
} from '@/app/ops-analysis/utils/chartDataTransform';
import type { ChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';

export interface ComposedAlignSource {
  data: LineBarChartData;
  role: 'line' | 'bar';
  display?: ChartDisplay;
}

export interface ComposedAlignInput {
  initiator: ComposedAlignSource;
  partner: ComposedAlignSource;
}

export type ComposedAlignResult =
  | {
    kind: 'aligned';
    categories: string[];
    initiator: LineBarChartData;
    partner: LineBarChartData;
  }
  | { kind: 'no-overlap' };

const finiteCell = (value: number | null | undefined): number | null => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

/** 与 presentBar 的分类求和相同，只看这一路自己的格子。 */
const finiteCategorySum = (chart: LineBarChartData, index: number): number | null => {
  let sum = 0;
  let seen = false;
  const add = (value: number | null | undefined) => {
    const finite = finiteCell(value);
    if (finite === null) return;
    sum += finite;
    seen = true;
  };
  add(chart.values?.[index]);
  chart.series?.forEach((series) => add(series.data[index]));
  return seen ? sum : null;
};

const uniqueLabels = (labels: readonly string[]): string[] => {
  const seen = new Set<string>();
  const result: string[] = [];
  labels.forEach((label) => {
    if (seen.has(label)) return;
    seen.add(label);
    result.push(label);
  });
  return result;
};

const labelIndex = (labels: readonly string[]): Map<string, number> => {
  const map = new Map<string, number>();
  labels.forEach((label, index) => {
    if (!map.has(label)) map.set(label, index);
  });
  return map;
};

const hasOverlap = (left: readonly string[], right: readonly string[]): boolean => {
  const names = new Set(left);
  return right.some((label) => names.has(label));
};

/**
 * null 表示这一路的类目都留在轴上。
 * 有条数限制的柱状图只贡献名额内的类目；名额外、且只属于这一路的类目稍后丢掉。
 */
const keptLabels = (
  chart: LineBarChartData,
  role: 'line' | 'bar',
  display: ChartDisplay | undefined,
): Set<string> | null => {
  const kept = keptCategoryIndexes(chart, role, display);
  if (!kept) return null;
  const labels = new Set<string>();
  chart.categories.forEach((label, index) => {
    if (kept.has(index)) labels.add(label);
  });
  return labels;
};

const staysOnAxis = (
  label: string,
  onInitiator: boolean,
  onPartner: boolean,
  initiatorKept: Set<string> | null,
  partnerKept: Set<string> | null,
): boolean => {
  if (onInitiator && onPartner) return true;
  if (onInitiator) return initiatorKept === null || initiatorKept.has(label);
  if (onPartner) return partnerKept === null || partnerKept.has(label);
  return false;
};

const orderCategories = (initiator: readonly string[], partner: readonly string[]): string[] => {
  const initiatorLabels = uniqueLabels(initiator);
  const partnerLabels = uniqueLabels(partner);
  const union = uniqueLabels([...initiatorLabels, ...partnerLabels]);
  if (!ChartDataTransformer.shouldFormatAsTimeDimension(union)) {
    return union;
  }
  return union
    .map((label, index) => ({
      label,
      index,
      time: dayjs(label).valueOf(),
    }))
    .sort((left, right) => left.time - right.time || left.index - right.index)
    .map((item) => item.label);
};

const keptCategoryIndexes = (
  chart: LineBarChartData,
  role: 'line' | 'bar',
  display: ChartDisplay | undefined,
): Set<number> | null => {
  if (role !== 'bar' || !display?.displayLimit) return null;
  if (ChartDataTransformer.shouldFormatAsTimeDimension(chart.categories)) return null;
  const limit = display.displayLimit;
  if (limit >= chart.categories.length) return null;
  const order = chart.categories.map((_, index) => index);
  if (display.sortByValue === true) {
    order.sort((left, right) => {
      const leftSum = finiteCategorySum(chart, left);
      const rightSum = finiteCategorySum(chart, right);
      if (leftSum === null && rightSum === null) return left - right;
      if (leftSum === null) return 1;
      if (rightSum === null) return -1;
      if (leftSum !== rightSum) return rightSum - leftSum;
      return left - right;
    });
  }
  return new Set(order.slice(0, limit));
};

const cellAt = (
  index: number | undefined,
  read: (index: number) => number | null | undefined,
  kept: Set<number> | null,
): number | null => {
  if (index === undefined) return null;
  if (kept && !kept.has(index)) return null;
  return finiteCell(read(index));
};

const projectSource = (
  chart: LineBarChartData,
  categories: readonly string[],
  role: 'line' | 'bar',
  display: ChartDisplay | undefined,
): LineBarChartData => {
  const indexes = labelIndex(chart.categories);
  const kept = keptCategoryIndexes(chart, role, display);
  const next: LineBarChartData = { categories: [...categories] };
  if (chart.values) {
    next.values = categories.map((label) => cellAt(
      indexes.get(label),
      (index) => chart.values?.[index],
      kept,
    ));
  }
  if (chart.series) {
    next.series = chart.series.map((series) => {
      const aligned: SeriesDataItem = {
        name: series.name,
        data: categories.map((label) => cellAt(
          indexes.get(label),
          (index) => series.data[index],
          kept,
        )),
        ...(series.points
          ? {
            points: categories.map((label) => {
              const index = indexes.get(label);
              if (index === undefined || (kept && !kept.has(index))) return {};
              return series.points?.[index] ?? {};
            }),
          }
          : {}),
      };
      return aligned;
    });
  }
  return next;
};

/**
 * 用 transformToLineBarData 已经格式化的分类文案对齐。
 * 对不上的格子留 null，不用 0 填。横轴不按 sortByValue 重排，也不调用 presentBar。
 */
export const alignComposedCategories = (
  input: ComposedAlignInput,
): ComposedAlignResult => {
  const initiatorLabels = input.initiator.data.categories;
  const partnerLabels = input.partner.data.categories;
  if (!hasOverlap(initiatorLabels, partnerLabels)) {
    return { kind: 'no-overlap' };
  }
  const initiatorKept = keptLabels(
    input.initiator.data,
    input.initiator.role,
    input.initiator.display,
  );
  const partnerKept = keptLabels(
    input.partner.data,
    input.partner.role,
    input.partner.display,
  );
  const initiatorHas = new Set(initiatorLabels);
  const partnerHas = new Set(partnerLabels);
  const categories = orderCategories(initiatorLabels, partnerLabels).filter((label) => (
    staysOnAxis(label, initiatorHas.has(label), partnerHas.has(label), initiatorKept, partnerKept)
  ));
  return {
    kind: 'aligned',
    categories,
    initiator: projectSource(
      input.initiator.data,
      categories,
      input.initiator.role,
      input.initiator.display,
    ),
    partner: projectSource(
      input.partner.data,
      categories,
      input.partner.role,
      input.partner.display,
    ),
  };
};
