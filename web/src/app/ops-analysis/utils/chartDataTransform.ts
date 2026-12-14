import dayjs from 'dayjs';
import { formatOpsDisplayTime } from '@/app/ops-analysis/utils/dateTime';
import { getStoredTimezone, normalizeTimezone } from '@/utils/userPreferences';
import {
  chartLinkFields,
  chartLinkTime,
  type ChartLinkPoint,
} from '@/app/ops-analysis/utils/interactionLink';
import {
  activeOverlayFields,
  hasExplicitLineBarMapping,
  implicitNameValueSeriesMapping,
  lineBarCellIsEmpty,
  lineBarValueFieldsParse,
  planLineBarMapping,
  planOverlayMapping,
  seriesLabelForField,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  UNFILLED_CATEGORY_LABEL,
  coerceTopNNumericValue,
  isUnfilledCategoryValue,
  unwrapTopNData,
} from '@/app/ops-analysis/utils/topNData';
import {
  chartFieldMissingMessage,
  resolveChartBinding,
} from '@/app/ops-analysis/utils/chartFieldContract';

export interface ChartDataItem {
  name: string;
  /** 展示文案。饼图 name 在有身份字段时用身份，避免同名扇区被合并。 */
  label?: string;
  value: number;
  __link?: ChartLinkPoint;
}

export interface SeriesDataItem {
  /** 稳定系列键。同名的主系列和叠加系列靠它分开。 */
  id?: string;
  name: string;
  data: Array<number | null>;
  points?: ChartLinkPoint[];
  /** 同一查询里的叠加系列。缺省表示主系列。 */
  overlay?: true;
}

export interface LineBarChartData {
  categories: string[];
  values?: Array<number | null>;
  series?: SeriesDataItem[];
  points?: ChartLinkPoint[];
}

export interface PieScalarField {
  field: string;
  label?: string;
}

export interface ChartFieldMapping {
  dimensionField?: string;
  valueField?: string;
  /** 多选数值。有值时优先于 valueField。 */
  valueFields?: string[];
  /** 按取值拆系列。与两个及以上数值字段不能同时使用。 */
  seriesField?: string;
  /** 叠加数值列。可以和主图数值重复，不能是分类字段。 */
  overlayFields?: string[];
  /** 叠加自己的系列字段。缺席表示不按系列拆。 */
  overlaySeriesField?: string;
  /** 仅转换时使用，不入库。数值字段 key → 图例名。 */
  fieldLabels?: Record<string, string>;
  pieScalarFields?: PieScalarField[];
}

export const toPieFieldMapping = (config?: {
  dimensionField?: string;
  valueField?: string;
  pieScalarFields?: PieScalarField[];
}): ChartFieldMapping => ({
  dimensionField: config?.dimensionField,
  valueField: config?.valueField,
  pieScalarFields: config?.pieScalarFields,
});

export type PieChartData = ChartDataItem[];

const DECIMAL_NUMBER_PATTERN =
  /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;

/** 只有年-月，没有日。`2024-01` 不能被补成 `2024-01-01`。 */
const MONTH_GRAIN = /^(\d{4})[-/](\d{1,2})$/;

const monthGrainLabel = (value: string): string | null => {
  const match = value.trim().match(MONTH_GRAIN);
  if (!match) return null;
  const month = Number(match[2]);
  if (!Number.isInteger(month) || month < 1 || month > 12) return null;
  return `${match[1]}-${String(month).padStart(2, '0')}`;
};

const parseFiniteDecimal = (value: unknown): number => {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : Number.NaN;
  }

  if (typeof value !== 'string') {
    return Number.NaN;
  }

  const normalizedValue = value.trim();
  if (!DECIMAL_NUMBER_PATTERN.test(normalizedValue)) {
    return Number.NaN;
  }

  const numericValue = Number(normalizedValue);
  return Number.isFinite(numericValue) ? numericValue : Number.NaN;
};

const isPlainRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const hasExplicitFieldMapping = (mapping?: ChartFieldMapping) =>
  Boolean(mapping?.dimensionField?.trim() || mapping?.valueField?.trim());

const scalarPieFields = (mapping?: ChartFieldMapping): PieScalarField[] => {
  const fields = (mapping?.pieScalarFields || [])
    .map((item) => ({
      field: String(item?.field || '').trim(),
      label: String(item?.label || '').trim(),
    }))
    .filter((item) => item.field);
  return fields.length >= 2 ? fields : [];
};

const TIME_LABEL_CACHE_LIMIT = 8192;
const timeLabelCache = new Map<string, string>();

export class ChartDataTransformer {
  static formatCategoryValue(value: any): string {
    if (value === undefined || value === null) return '';
    return String(value);
  }

  private static isUnixTimestampLike(value: any): boolean {
    if (typeof value === 'string' && !/^\d+(\.\d+)?$/.test(value.trim())) {
      return false;
    }

    const numericValue = Number(value);
    if (!Number.isFinite(numericValue)) {
      return false;
    }

    const secondsValue = numericValue > 9999999999 ? numericValue / 1000 : numericValue;

    return secondsValue >= 946684800 && secondsValue <= 4102444800;
  }

  static shouldFormatAsTimeDimension(values: any[]): boolean {
    const normalizedValues = values.filter(
      (value) => value !== undefined && value !== null && value !== ''
    );

    if (normalizedValues.length === 0) {
      return false;
    }

    const validCount = normalizedValues.filter((value) => {
      if (typeof value === 'number') {
        return this.isUnixTimestampLike(value);
      }

      if (typeof value === 'string') {
        const trimmed = value.trim();
        if (!trimmed) return false;

        if (this.isUnixTimestampLike(trimmed)) {
          return true;
        }

        const hasExplicitDateMarkers = /[-/:T\s]/.test(trimmed);
        if (!hasExplicitDateMarkers) return false;

        // 必须以数字开头才可能是日期/时间，排除 "node-1"、"host-a" 等带连字符的普通标签
        // （dayjs 宽松解析会把这类字符串误判为合法日期）
        if (!/^\d/.test(trimmed)) return false;

        return dayjs(trimmed).isValid();
      }

      return false;
    }).length;

    return validCount > 0 && validCount === normalizedValues.length;
  }

  static formatDimensionValue(value: any, shouldFormatAsTime: boolean): string {
    return shouldFormatAsTime
      ? this.formatTimeValue(value)
      : this.formatCategoryValue(value);
  }

  static isStructurallyEmpty(rawData: any): boolean {
    if (!rawData) return true;
    if (Array.isArray(rawData)) return rawData.length === 0;
    if (typeof rawData === 'object') {
      const values = Object.values(rawData);
      if (values.length === 0) return true;
      return values.every((value) => Array.isArray(value) && value.length === 0);
    }
    return false;
  }

  private static dataToMap(
    data: any[],
    shouldFormatAsTime: boolean
  ): { [key: string]: number } {
    const map: { [key: string]: number } = {};
    if (data.length === 0) return map;
    if (typeof data[0] === 'object' && !Array.isArray(data[0]) && 'name' in data[0] && 'value' in data[0]) {
      data.forEach((item: any) => {
        map[this.formatDimensionValue(item.name, shouldFormatAsTime)] = parseFloat(item.value) || 0;
      });
    } else if (Array.isArray(data[0]) && data[0].length >= 2) {
      data.forEach((item: any[]) => {
        map[this.formatDimensionValue(item[0], shouldFormatAsTime)] = parseFloat(item[1]) || 0;
      });
    }
    return map;
  }

  private static linkPoint(input: {
    seriesName?: string;
    dimension?: unknown;
    dimensionKey?: string;
    isTime?: boolean;
    numeric: number | null;
    raw?: unknown;
    row?: unknown;
  }): ChartLinkPoint {
    const time = chartLinkTime(input.dimension, Boolean(input.isTime));
    const fields = chartLinkFields(input.row);
    const text = typeof input.numeric === 'number' && Number.isFinite(input.numeric)
      ? String(input.numeric)
      : typeof input.raw === 'string'
        ? input.raw
        : '';
    return {
      ...(input.seriesName ? { seriesName: input.seriesName } : {}),
      ...(time ? { time } : {}),
      ...(!time && input.dimensionKey ? { axisField: input.dimensionKey } : {}),
      ...(typeof input.numeric === 'number' && Number.isFinite(input.numeric)
        ? { numeric: input.numeric }
        : {}),
      ...(text ? { text } : {}),
      ...(input.raw !== undefined ? { raw: input.raw } : {}),
      ...(fields ? { fields } : {}),
    };
  }

  private static pointsForRows(
    rows: any[],
    shouldFormatAsTime: boolean,
    read: (row: any) => { dimension: unknown; raw: unknown; numeric: number | null },
    seriesName?: string,
    dimensionKey?: string,
  ): ChartLinkPoint[] {
    return rows.map((row) => {
      const item = read(row);
      return this.linkPoint({
        seriesName,
        dimension: item.dimension,
        dimensionKey,
        isTime: shouldFormatAsTime,
        numeric: item.numeric,
        raw: item.raw,
        row: Array.isArray(row)
          ? (!shouldFormatAsTime && dimensionKey
            ? { [dimensionKey]: item.dimension }
            : undefined)
          : row,
      });
    });
  }

  private static dataToPointMap(
    data: any[],
    shouldFormatAsTime: boolean,
    seriesName: string,
  ): Record<string, ChartLinkPoint> {
    const map: Record<string, ChartLinkPoint> = {};
    if (data.length === 0) return map;
    if (typeof data[0] === 'object' && !Array.isArray(data[0]) && 'name' in data[0] && 'value' in data[0]) {
      data.forEach((item: any) => {
        const key = this.formatDimensionValue(item.name, shouldFormatAsTime);
        map[key] = this.linkPoint({
          seriesName,
          dimension: item.name,
          dimensionKey: 'name',
          isTime: shouldFormatAsTime,
          numeric: Number.isFinite(parseFloat(item.value)) ? parseFloat(item.value) : null,
          raw: item.value,
          row: item,
        });
      });
    } else if (Array.isArray(data[0]) && data[0].length >= 2) {
      data.forEach((item: any[]) => {
        const key = this.formatDimensionValue(item[0], shouldFormatAsTime);
        const numeric = Number.isFinite(parseFloat(item[1])) ? parseFloat(item[1]) : null;
        map[key] = this.linkPoint({
          seriesName,
          dimension: item[0],
          dimensionKey: 'name',
          isTime: shouldFormatAsTime,
          numeric,
          raw: item[1],
          row: shouldFormatAsTime ? undefined : { name: item[0] },
        });
      });
    }
    return map;
  }

  static formatTimeValue(value: any): string {
    const cacheKey = this.timeLabelCacheKey(value);
    if (cacheKey) {
      const cached = timeLabelCache.get(cacheKey);
      if (cached !== undefined) return cached;
    }
    const label = this.formatTimeValueUncached(value);
    if (cacheKey) {
      if (timeLabelCache.size >= TIME_LABEL_CACHE_LIMIT) {
        timeLabelCache.clear();
      }
      timeLabelCache.set(cacheKey, label);
    }
    return label;
  }

  private static timeLabelCacheKey(value: unknown): string | null {
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) return null;
      return `${normalizeTimezone(getStoredTimezone())}\0n:${value}`;
    }
    if (typeof value === 'string') {
      return `${normalizeTimezone(getStoredTimezone())}\0s:${value}`;
    }
    return null;
  }

  private static formatTimeValueUncached(value: any): string {
    if (typeof value === 'string') {
      const month = monthGrainLabel(value);
      if (month) return month;
    }
    let dateValue: any = null;

    if (typeof value === 'number') {
      dateValue = dayjs(this.isUnixTimestampLike(value) ? value * 1000 : value);
    } else if (typeof value === 'string') {
      if (this.isUnixTimestampLike(value)) {
        dateValue = dayjs(Number(value) * 1000);
      } else {
        const trimmed = value.trim();
        const hasExplicitDateMarkers = /[-/:T\s]/.test(trimmed);
        // 非日期标记、或不以数字开头（如 "node-1"）一律按原始类目返回，不当时间格式化
        if (!hasExplicitDateMarkers || !/^\d/.test(trimmed)) {
          return value;
        }
        dateValue = dayjs(value);
      }
    }

    if (dateValue && dateValue.isValid()) {
      // 午夜：日/月桶统一带年，避免跨年刻度撞名（如多个 01-01）
      if (dateValue.hour() === 0 && dateValue.minute() === 0 && dateValue.second() === 0) {
        return formatOpsDisplayTime(value, 'YYYY-MM-DD');
      }
      return formatOpsDisplayTime(value, 'MM-DD HH:mm');
    }

    return String(value);
  }

  static transformToLineBarData(
    rawData: any,
    mapping?: ChartFieldMapping,
  ): LineBarChartData {
    if (hasExplicitLineBarMapping(mapping)) {
      return this.transformMappedLineBar(rawData, mapping);
    }

    const implicit = implicitNameValueSeriesMapping(rawData);
    if (implicit) {
      return this.transformMappedLineBar(rawData, implicit);
    }

    if (!rawData) {
      return { categories: [], values: [] };
    }

    if (Array.isArray(rawData)) {
      if (rawData.length === 0) {
        return { categories: [], values: [] };
      }

      // [{name, count}] format
      if (rawData[0] && typeof rawData[0] === 'object' && 'name' in rawData[0] && 'count' in rawData[0]) {
        return {
          categories: rawData.map((item: any) => item.name),
          values: rawData.map((item: any) => item.count),
          points: this.pointsForRows(rawData, false, (item) => ({
            dimension: item.name,
            raw: item.count,
            numeric: Number.isFinite(Number(item.count)) ? Number(item.count) : null,
          }), undefined, 'name'),
        };
      }

      // [{name, value}] format
      if (rawData[0] && typeof rawData[0] === 'object' && !Array.isArray(rawData[0]) && 'name' in rawData[0] && 'value' in rawData[0]) {
        const shouldFormatAsTime = this.shouldFormatAsTimeDimension(
          rawData.map((item: any) => item.name)
        );
        return {
          categories: rawData.map((item: any) =>
            this.formatDimensionValue(item.name, shouldFormatAsTime)
          ),
          values: rawData.map((item: any) => parseFloat(item.value) || 0),
          points: this.pointsForRows(rawData, shouldFormatAsTime, (item) => ({
            dimension: item.name,
            raw: item.value,
            numeric: Number.isFinite(parseFloat(item.value)) ? parseFloat(item.value) : null,
          }), undefined, 'name'),
        };
      }

      // [[key, value], ...] format
      if (Array.isArray(rawData[0]) && rawData[0].length >= 2) {
        const shouldFormatAsTime = this.shouldFormatAsTimeDimension(
          rawData.map((item: any[]) => item[0])
        );
        return {
          categories: rawData.map((item: any[]) =>
            this.formatDimensionValue(item[0], shouldFormatAsTime)
          ),
          values: rawData.map((item: any[]) => item[1]),
          points: this.pointsForRows(rawData, shouldFormatAsTime, (item) => ({
            dimension: item[0],
            raw: item[1],
            numeric: Number.isFinite(parseFloat(item[1])) ? parseFloat(item[1]) : null,
          }), undefined, 'name'),
        };
      }

      return { categories: [], values: [] };
    }

    // Object-keyed multi-series: { seriesName: [[x,y], ...], ... }
    if (typeof rawData === 'object') {
      const keys = Object.keys(rawData);
      const isMultiSeries = keys.length > 0 && keys.every((k) => Array.isArray(rawData[k]));
      if (isMultiSeries) {
        const rawCategories: any[] = [];
        keys.forEach((k) => {
          rawData[k].forEach((item: any) => {
            if (Array.isArray(item) && item.length >= 2) {
              rawCategories.push(item[0]);
            } else if (item && typeof item === 'object' && 'name' in item) {
              rawCategories.push(item.name);
            }
          });
        });

        const shouldFormatAsTime = this.shouldFormatAsTimeDimension(rawCategories);
        const allCategoriesSet = new Set<string>();
        const categoryValue = new Map<string, unknown>();
        keys.forEach((k) => {
          rawData[k].forEach((item: any) => {
            const raw = Array.isArray(item) && item.length >= 2
              ? item[0]
              : item && typeof item === 'object' && 'name' in item
                ? item.name
                : undefined;
            if (raw === undefined) return;
            const key = this.formatDimensionValue(raw, shouldFormatAsTime);
            allCategoriesSet.add(key);
            if (!categoryValue.has(key)) categoryValue.set(key, raw);
          });
        });
        const categories = Array.from(allCategoriesSet).sort();
        const series = keys.map((k) => {
          const dataMap = this.dataToMap(rawData[k], shouldFormatAsTime);
          const pointMap = this.dataToPointMap(rawData[k], shouldFormatAsTime, k);
          return {
            name: k,
            data: categories.map((cat) => dataMap[cat] || 0),
            points: categories.map((cat) => pointMap[cat] ?? this.linkPoint({
              seriesName: k,
              dimension: categoryValue.get(cat),
              dimensionKey: 'name',
              isTime: shouldFormatAsTime,
              numeric: null,
              row: shouldFormatAsTime ? undefined : { name: categoryValue.get(cat) },
            })),
          };
        });
        return { categories, series };
      }
    }

    return { categories: [], values: [] };
  }

  private static transformMappedSingleSeries(
    rows: Array<Record<string, unknown>>,
    dimensionField: string,
    valueField: string,
  ): LineBarChartData {
    const dimensionValues = rows.map((row) => row[dimensionField]);
    const shouldFormatAsTime = this.shouldFormatAsTimeDimension(dimensionValues);
    if (shouldFormatAsTime) {
      return {
        categories: dimensionValues.map((value) =>
          this.formatDimensionValue(value, true),
        ),
        values: rows.map((row) => coerceTopNNumericValue(row[valueField])),
        points: rows.map((row) => this.linkPoint({
          dimension: row[dimensionField],
          dimensionKey: dimensionField || undefined,
          isTime: true,
          numeric: coerceTopNNumericValue(row[valueField]),
          raw: row[valueField],
          row,
        })),
      };
    }

    const categories: string[] = [];
    const values: Array<number | null> = [];
    const points: ChartLinkPoint[] = [];
    let unfilledAt = -1;
    rows.forEach((row) => {
      const raw = row[dimensionField];
      const text = this.formatCategoryValue(raw);
      const unfilled = !text;
      const label = text || UNFILLED_CATEGORY_LABEL;
      const numeric = coerceTopNNumericValue(row[valueField]);
      if (unfilled && unfilledAt >= 0) {
        const current = values[unfilledAt];
        values[unfilledAt] = current === null ? numeric : numeric === null ? current : current + numeric;
        if (points[unfilledAt] && typeof values[unfilledAt] === 'number') {
          points[unfilledAt].numeric = values[unfilledAt];
        }
        return;
      }
      if (unfilled) unfilledAt = categories.length;
      categories.push(label);
      values.push(numeric);
      points.push(this.linkPoint({
        seriesName: label,
        dimension: raw,
        dimensionKey: dimensionField || undefined,
        numeric,
        raw: row[valueField],
        row,
      }));
    });

    return { categories, values, points };
  }

  /**
   * 格子身份用原始分类值。轴文案可以丢掉年份和秒，不能因此把不同时间收成同一个点。
   */
  private static rawCategoryKey(value: unknown): string {
    if (value === null) return 'null';
    if (value === undefined) return 'undefined';
    const kind = typeof value;
    if (kind === 'string' || kind === 'number' || kind === 'boolean' || kind === 'bigint') {
      return `${kind}:${String(value)}`;
    }
    try {
      return `json:${JSON.stringify(value)}`;
    } catch {
      return `str:${String(value)}`;
    }
  }

  /**
   * 宽表 / 长表把行收成 (分类, 系列) 格子。
   * 同一原始分类和系列命中多行时留空，不覆盖也不求和。
   * seriesOrder 有值时按配置顺序出系列；否则按数据中第一次出现的顺序。
   */
  private static transformMappedPivotedSeries(
    rows: Array<Record<string, unknown>>,
    dimensionField: string,
    readContributions: (row: Record<string, unknown>) => Array<{
      id: string;
      name: string;
      raw: unknown;
    }>,
    seriesOrder: Array<{ id: string; name: string; overlay?: true }> | null,
  ): LineBarChartData {
    const shouldFormatAsTime = this.shouldFormatAsTimeDimension(
      rows.map((row) => row[dimensionField]),
    );
    const categorySlots: Array<{ key: string; label: string; raw: unknown }> = [];
    const seenCategories = new Set<string>();
    const slots = seriesOrder ? seriesOrder.map((slot) => ({ ...slot })) : [];
    const slotSeen = new Set(slots.map((slot) => slot.id));
    const hits = new Map<string, Map<string, {
      count: number;
      numeric: number | null;
      raw: unknown;
      row: Record<string, unknown>;
    }>>();

    rows.forEach((row) => {
      const rawDimension = row[dimensionField];
      const categoryKey = this.rawCategoryKey(rawDimension);
      if (!seenCategories.has(categoryKey)) {
        seenCategories.add(categoryKey);
        categorySlots.push({
          key: categoryKey,
          label: this.formatDimensionValue(rawDimension, shouldFormatAsTime),
          raw: rawDimension,
        });
      }
      readContributions(row).forEach((item) => {
        if (!slotSeen.has(item.id)) {
          slotSeen.add(item.id);
          slots.push({ id: item.id, name: item.name });
        }
        const bySeries = hits.get(categoryKey) ?? new Map();
        hits.set(categoryKey, bySeries);
        const existing = bySeries.get(item.id);
        if (!existing) {
          bySeries.set(item.id, {
            count: 1,
            numeric: coerceTopNNumericValue(item.raw),
            raw: item.raw,
            row,
          });
          return;
        }
        existing.count += 1;
      });
    });

    return {
      categories: categorySlots.map((category) => category.label),
      series: slots.map((slot) => {
        const data = categorySlots.map((category) => {
          const hit = hits.get(category.key)?.get(slot.id);
          if (!hit || hit.count !== 1) {
            return null;
          }
          return hit.numeric;
        });
        const points = categorySlots.map((category) => {
          const hit = hits.get(category.key)?.get(slot.id);
          if (!hit || hit.count !== 1) {
            return this.linkPoint({
              seriesName: slot.name,
              dimension: category.raw,
              dimensionKey: dimensionField || undefined,
              isTime: shouldFormatAsTime,
              numeric: null,
            });
          }
          return this.linkPoint({
            seriesName: slot.name,
            dimension: category.raw,
            dimensionKey: dimensionField || undefined,
            isTime: shouldFormatAsTime,
            numeric: hit.numeric,
            raw: hit.raw,
            row: hit.row,
          });
        });
        return slot.overlay
          ? { id: slot.id, name: slot.name, data, points, overlay: true as const }
          : { id: slot.id, name: slot.name, data, points };
      }),
    };
  }

  /**
   * 不拆系列的数值是分类上的读数，不是「分类 + 系列」格子。
   * 同一分类多行时，空单元格不算一次；非空数值都相同就用这个数，不同才留空。
   */
  /** 与 transformMappedSingleSeries 同一条轴：一行一个点，不因为分类重复就把读数留空。 */
  private static rowMeasureSeries(
    rows: Array<Record<string, unknown>>,
    dimensionField: string,
    valueField: string,
    labels: Record<string, string> | undefined,
    side: string,
  ): LineBarChartData {
    const chart = this.transformMappedSingleSeries(rows, dimensionField, valueField);
    const name = seriesLabelForField(valueField, labels);
    return {
      categories: chart.categories,
      series: [{
        id: `${side}:${valueField}`,
        name,
        data: chart.values ?? [],
        points: chart.points?.map((point) => ({ ...point, seriesName: name })),
      }],
    };
  }

  /** 另一边已按系列拆开时，这一侧按分类加总。空单元格不计入，全部为空则该点为空。 */
  private static repeatedCategoryMeasure(
    rows: Array<Record<string, unknown>>,
    dimensionField: string,
    valueField: string,
    name: string,
    id: string,
  ): LineBarChartData {
    const shouldFormatAsTime = this.shouldFormatAsTimeDimension(
      rows.map((row) => row[dimensionField]),
    );
    const categories: Array<{ key: string; label: string; raw: unknown }> = [];
    const seen = new Set<string>();
    const samples = new Map<string, Array<{
      numeric: number | null;
      raw: unknown;
      row: Record<string, unknown>;
    }>>();
    rows.forEach((row) => {
      const rawDimension = row[dimensionField];
      const key = this.rawCategoryKey(rawDimension);
      if (!seen.has(key)) {
        seen.add(key);
        categories.push({
          key,
          label: this.formatDimensionValue(rawDimension, shouldFormatAsTime),
          raw: rawDimension,
        });
      }
      const rawValue = row[valueField];
      if (lineBarCellIsEmpty(rawValue)) return;
      const list = samples.get(key) ?? [];
      list.push({
        numeric: coerceTopNNumericValue(rawValue),
        raw: rawValue,
        row,
      });
      samples.set(key, list);
    });
    const data = categories.map(({ key }) => {
      const numbers = (samples.get(key) ?? [])
        .map((item) => item.numeric)
        .filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
      if (numbers.length === 0) return null;
      return numbers.reduce((sum, value) => sum + value, 0);
    });
    const points = categories.map((category) => {
      const list = samples.get(category.key) ?? [];
      const first = list[0];
      const numeric = data[categories.indexOf(category)];
      return this.linkPoint({
        seriesName: name,
        dimension: category.raw,
        dimensionKey: dimensionField || undefined,
        isTime: shouldFormatAsTime,
        numeric,
        raw: first?.raw,
        row: first?.row,
      });
    });
    return {
      categories: categories.map((category) => category.label),
      series: [{ id, name, data, points }],
    };
  }

  private static chartFromPlan(
    rows: Array<Record<string, unknown>>,
    plan: Exclude<ReturnType<typeof planLineBarMapping>, { kind: 'none' | 'conflict' | 'incomplete' }>,
    labels: Record<string, string> | undefined,
    side: string,
  ): LineBarChartData {
    if (plan.kind === 'long') {
      return this.transformMappedPivotedSeries(
        rows,
        plan.dimensionField,
        (row) => {
          const name = this.formatCategoryValue(row[plan.seriesField]);
          return [{ id: `${side}:${name}`, name, raw: row[plan.valueField] }];
        },
        null,
      );
    }
    if (plan.kind === 'single' || plan.kind === 'legacy') {
      return this.repeatedCategoryMeasure(
        rows,
        plan.dimensionField,
        plan.valueField,
        seriesLabelForField(plan.valueField, labels),
        `${side}:${plan.valueField}`,
      );
    }
    const fields = plan.valueFields;
    const slots = fields.map((field) => ({
      id: `${side}:${field}`,
      name: seriesLabelForField(field, labels),
    }));
    return this.transformMappedPivotedSeries(
      rows,
      plan.dimensionField,
      (row) => slots.map((slot, index) => ({
        id: slot.id,
        name: slot.name,
        raw: row[fields[index]],
      })),
      slots,
    );
  }

  private static valueFieldsOf(
    plan: Exclude<ReturnType<typeof planLineBarMapping>, { kind: 'none' | 'conflict' | 'incomplete' | 'long' }>,
  ): string[] {
    if (plan.kind === 'wide') return plan.valueFields;
    return plan.valueField ? [plan.valueField] : [];
  }

  /**
   * 不拆系列的一侧。另一边也不拆时逐行画点；另一边按系列拆开时按分类加总。
   * 一个或多个数值字段都走这条，不因为多选就改成透视留空。
   */
  private static unsplitSideChart(
    rows: Array<Record<string, unknown>>,
    plan: Exclude<ReturnType<typeof planLineBarMapping>, { kind: 'none' | 'conflict' | 'incomplete' | 'long' }>,
    labels: Record<string, string> | undefined,
    side: string,
    mode: 'row' | 'sum',
  ): LineBarChartData {
    const fields = this.valueFieldsOf(plan);
    const charts = fields.map((field) => (
      mode === 'row'
        ? this.rowMeasureSeries(rows, plan.dimensionField, field, labels, side)
        : this.repeatedCategoryMeasure(
          rows,
          plan.dimensionField,
          field,
          seriesLabelForField(field, labels),
          `${side}:${field}`,
        )
    ));
    return {
      categories: charts[0]?.categories ?? [],
      series: charts.flatMap((chart) => chart.series ?? []),
    };
  }

  private static combineOverlayCharts(
    main: LineBarChartData,
    overlay: LineBarChartData,
  ): LineBarChartData {
    const aligned = main.categories.length === overlay.categories.length
      && main.categories.every((label, index) => label === overlay.categories[index]);
    const overlaySeries = (overlay.series ?? []).map((series) => {
      if (aligned) return { ...series, overlay: true as const };
      const indexByLabel = new Map(overlay.categories.map((label, index) => [label, index]));
      return {
        ...series,
        overlay: true as const,
        data: main.categories.map((label) => {
          const index = indexByLabel.get(label);
          return index == null ? null : series.data[index] ?? null;
        }),
      };
    });
    return {
      categories: main.categories,
      series: [
        ...(main.series ?? []),
        ...overlaySeries,
      ],
    };
  }

  private static transformMappedLineBar(
    rawData: unknown,
    mapping?: ChartFieldMapping,
  ): LineBarChartData {
    const plan = planLineBarMapping(mapping);
    if (plan.kind === 'none' || plan.kind === 'conflict' || plan.kind === 'incomplete') {
      return { categories: [], values: [] };
    }

    const rows = unwrapTopNData(rawData).filter(isPlainRecord);
    const overlayPlan = planOverlayMapping(mapping);
    if (
      overlayPlan.kind === 'legacy'
      || overlayPlan.kind === 'single'
      || overlayPlan.kind === 'wide'
      || overlayPlan.kind === 'long'
    ) {
      const mainLong = plan.kind === 'long';
      const overlayLong = overlayPlan.kind === 'long';
      return this.combineOverlayCharts(
        mainLong
          ? this.chartFromPlan(rows, plan, mapping?.fieldLabels, 'main')
          : this.unsplitSideChart(
            rows,
            plan,
            mapping?.fieldLabels,
            'main',
            overlayLong ? 'sum' : 'row',
          ),
        overlayLong
          ? this.chartFromPlan(rows, overlayPlan, mapping?.fieldLabels, 'overlay')
          : this.unsplitSideChart(
            rows,
            overlayPlan,
            mapping?.fieldLabels,
            'overlay',
            mainLong ? 'sum' : 'row',
          ),
      );
    }
    if (plan.kind === 'legacy' || plan.kind === 'single') {
      return this.transformMappedSingleSeries(rows, plan.dimensionField, plan.valueField);
    }

    if (plan.kind === 'wide') {
      const slots = plan.valueFields.map((field) => ({
        id: field,
        name: seriesLabelForField(field, mapping?.fieldLabels),
      }));
      return this.transformMappedPivotedSeries(
        rows,
        plan.dimensionField,
        (row) => slots.map((slot) => ({
          id: slot.id,
          name: slot.name,
          raw: row[slot.id],
        })),
        slots,
      );
    }

    return this.transformMappedPivotedSeries(
      rows,
      plan.dimensionField,
      (row) => {
        const name = this.formatCategoryValue(row[plan.seriesField]);
        return [{ id: name, name, raw: row[plan.valueField] }];
      },
      null,
    );
  }

  private static transformMappedPie(
    rawData: unknown,
    mapping?: ChartFieldMapping,
  ): PieChartData {
    const dimensionField = mapping?.dimensionField?.trim() || '';
    const valueField = mapping?.valueField?.trim() || '';
    const slices: PieChartData = [];

    unwrapTopNData(rawData).forEach((item) => {
      if (!isPlainRecord(item)) {
        return;
      }
      const value = coerceTopNNumericValue(item[valueField]);
      if (value === null) {
        return;
      }
      slices.push({
        name: this.formatCategoryValue(item[dimensionField]),
        value,
        __link: this.linkPoint({
          seriesName: this.formatCategoryValue(item[dimensionField]) || undefined,
          dimension: item[dimensionField],
          numeric: value,
          raw: item[valueField],
          row: item,
        }),
      });
    });

    return slices;
  }

  static transformToPieData(
    rawData: any,
    mapping?: ChartFieldMapping,
  ): PieChartData {
    const scalarFields = scalarPieFields(mapping);
    if (
      scalarFields.length >= 2
      && isPlainRecord(rawData)
      && !this.isMultiSeriesData(rawData)
    ) {
      return scalarFields.map((item) => {
        const raw = rawData[item.field];
        const missing = raw === null || raw === undefined || raw === '';
        const value = missing ? 0 : parseFiniteDecimal(raw);
        const name = item.label || item.field;
        return {
          name,
          value,
          __link: this.linkPoint({
            seriesName: name,
            dimension: item.field,
            numeric: Number.isFinite(value) ? value : null,
            raw,
            row: rawData,
          }),
        };
      });
    }

    if (hasExplicitFieldMapping(mapping)) {
      return this.transformMappedPie(rawData, mapping);
    }

    if (!rawData) return [];

    if (Array.isArray(rawData)) {
      if (rawData.length === 0) return [];

      // [{name, value}]
      if (typeof rawData[0] === 'object' && !Array.isArray(rawData[0]) && 'name' in rawData[0] && 'value' in rawData[0]) {
        return rawData.map((item: any) => ({
          name: this.formatCategoryValue(item.name),
          value: parseFiniteDecimal(item.value),
          __link: this.linkPoint({
            seriesName: this.formatCategoryValue(item.name) || undefined,
            dimension: item.name,
            numeric: parseFiniteDecimal(item.value),
            raw: item.value,
            row: item,
          }),
        }));
      }

      // [[key, value], ...]
      if (Array.isArray(rawData[0]) && rawData[0].length >= 2) {
        return rawData.map((item: any[]) => ({
          name: this.formatCategoryValue(item[0]),
          value: parseFiniteDecimal(item[1]),
          __link: this.linkPoint({
            seriesName: this.formatCategoryValue(item[0]) || undefined,
            dimension: item[0],
            numeric: parseFiniteDecimal(item[1]),
            raw: item[1],
          }),
        }));
      }

      // [{name, count}]
      if (typeof rawData[0] === 'object' && 'name' in rawData[0] && 'count' in rawData[0]) {
        return rawData.map((item: any) => ({
          name: item.name,
          value: parseFiniteDecimal(item.count),
          __link: this.linkPoint({
            seriesName: this.formatCategoryValue(item.name) || undefined,
            dimension: item.name,
            numeric: parseFiniteDecimal(item.count),
            raw: item.count,
            row: item,
          }),
        }));
      }
    }

    return [];
  }

  static isMultiSeriesData(rawData: any): boolean {
    if (!rawData || Array.isArray(rawData)) return false;
    if (typeof rawData === 'object') {
      const keys = Object.keys(rawData);
      return keys.length > 0 && keys.every((k) => Array.isArray(rawData[k]));
    }
    return false;
  }

  static hasValidData(data: LineBarChartData | PieChartData): boolean {
    if (Array.isArray(data)) {
      return data.length > 0;
    }
    return data.categories && data.categories.length > 0;
  }

  static validateLineBarData(
    rawData: any,
    errorMessage?: string,
    mapping?: ChartFieldMapping,
  ): { isValid: boolean; message?: string } {
    const plan = planLineBarMapping(mapping);
    if (plan.kind === 'conflict' || planOverlayMapping(mapping).kind === 'conflict') {
      return { isValid: false, message: 'dashboard.lineBarSeriesFieldConflict' };
    }
    const binding = resolveChartBinding(rawData, mapping);
    if (binding.source === 'explicit' && binding.missingField) {
      return { isValid: false, message: chartFieldMissingMessage(binding.missingField) };
    }
    if (this.isStructurallyEmpty(rawData)) {
      return { isValid: true };
    }

    try {
      const transformedData = this.transformToLineBarData(rawData, mapping);

      if (!transformedData.categories || transformedData.categories.length === 0) {
        return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
      }

      const overlay = activeOverlayFields(mapping);
      if (overlay.length > 0) {
        const overlayRows = unwrapTopNData(rawData).filter(isPlainRecord);
        if (!lineBarValueFieldsParse(overlayRows, overlay)) {
          return { isValid: false, message: 'dashboard.lineBarValueFieldNotNumeric' };
        }
      }

      if (plan.kind === 'legacy') {
        return { isValid: true };
      }

      if (plan.kind === 'single' || plan.kind === 'wide' || plan.kind === 'long') {
        const fields = plan.kind === 'wide' ? plan.valueFields : [plan.valueField];
        const rows = unwrapTopNData(rawData).filter(isPlainRecord);
        if (!lineBarValueFieldsParse(rows, fields)) {
          return { isValid: false, message: 'dashboard.lineBarValueFieldNotNumeric' };
        }
        return { isValid: true };
      }

      const hasValidData = transformedData.series
        ? transformedData.series.some(series =>
          series.data && series.data.length > 0 &&
          series.data.some(val => typeof val === 'number' && !isNaN(val))
        )
        : transformedData.values &&
        transformedData.values.some(val => typeof val === 'number' && !isNaN(val));

      if (!hasValidData) {
        return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
      }

      return { isValid: true };
    } catch {
      return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
    }
  }

  static validatePieData(
    rawData: any,
    errorMessage?: string,
    mapping?: ChartFieldMapping,
  ): { isValid: boolean; message?: string } {
    const binding = resolveChartBinding(rawData, mapping);
    if (binding.source === 'explicit' && binding.missingField) {
      return { isValid: false, message: chartFieldMissingMessage(binding.missingField) };
    }
    if (this.isStructurallyEmpty(rawData)) {
      return { isValid: true };
    }

    try {
      const transformedData = this.transformToPieData(rawData, mapping);

      if (
        hasExplicitFieldMapping(mapping)
        && (!transformedData || transformedData.length === 0)
        && unwrapTopNData(rawData).some(isPlainRecord)
      ) {
        return { isValid: true };
      }

      if (!transformedData || transformedData.length === 0) {
        return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
      }

      const hasValidValues = transformedData.every(item =>
        item &&
        typeof item.value === 'number' &&
        Number.isFinite(item.value) &&
        item.value >= 0
      );

      if (!hasValidValues) {
        return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
      }

      return { isValid: true };
    } catch {
      return { isValid: false, message: errorMessage || 'dashboard.dataFormatMismatch' };
    }
  }
}
