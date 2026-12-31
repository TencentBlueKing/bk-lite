import { createUniqueColorGenerator } from '@/utils/chartStyle';
import { isJsonArray } from '@/utils/jsonArray';
import { APPOINT_METRIC_IDS } from '@/app/monitor/constants';
import type { ListItem, MetricItem } from './types';

export const generateUniqueRandomColor = createUniqueColorGenerator();
export const isStringArray = isJsonArray;

export const getEnumValue = (metric: MetricItem, id: number | string) => {
  const { unit: input = '', name } = metric || {};
  if (!id && id !== 0) return '--';
  if (isStringArray(input)) {
    return (
      JSON.parse(input).find((item: ListItem) => item.id === id)?.name || id
    );
  }
  return Number.isNaN(+id) || APPOINT_METRIC_IDS.includes(name)
    ? id
    : (+id).toFixed(2);
};

export const getEnumColor = (metric: MetricItem, id: number | string) => {
  const { unit: input = '' } = metric || {};
  if (isStringArray(input)) {
    return (
      JSON.parse(input).find((item: ListItem) => item.id === +id)?.color || ''
    );
  }
  return '';
};

export type {
  ChartData,
  Dimension,
  GapInterval,
  ListItem,
  MetricItem,
  TableDataItem,
  ThresholdField,
} from './types';

export {
  GAP_INTERVAL_AREA_STYLE,
  buildGapDetectionParams,
  normalizeGapIntervals,
  mergeGapIntervalsForDisplay,
  deriveFinitePointGapIntervals,
  deriveVisibleGapIntervalsFromChartData,
  getChartDataWithGapBreaks,
  expandGapIntervalsToChartPoints,
  getRenderedGapIntervals,
  attachGapIntervals,
} from './gap-intervals';
export type { GapBreakThreshold } from './gap-intervals';

export { APPOINT_METRIC_IDS };
