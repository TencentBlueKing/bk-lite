import type { ResponseFieldDefinition } from '@/app/ops-analysis/types/dataSource';
import {
  collectSampleFieldKeys,
  collectSampleRows,
  type WidgetFieldSelectOption,
} from '@/app/ops-analysis/components/widgetConfig/utils/chartFieldOptions';
import { coerceTopNNumericValue } from '@/app/ops-analysis/utils/topNData';

export interface LineBarFieldMappingInput {
  dimensionField?: string;
  valueField?: string;
  valueFields?: string[];
  seriesField?: string;
  overlayFields?: string[];
  /** 叠加按该字段取值拆系列。缺席表示叠加不拆系列。 */
  overlaySeriesField?: string;
  fieldLabels?: Record<string, string>;
}

export const trimLineBarField = (value?: string) => {
  const trimmed = value?.trim();
  return trimmed || '';
};

export const normalizeLineBarFieldList = (fields?: string[] | null): string[] => {
  const result: string[] = [];
  const seen = new Set<string>();
  (fields || []).forEach((field) => {
    const trimmed = trimLineBarField(typeof field === 'string' ? field : '');
    if (!trimmed || seen.has(trimmed)) {
      return;
    }
    seen.add(trimmed);
    result.push(trimmed);
  });
  return result;
};

export const resolveLineBarValueFields = (
  mapping?: LineBarFieldMappingInput,
): string[] => {
  const listed = normalizeLineBarFieldList(mapping?.valueFields);
  if (listed.length > 0) {
    return listed;
  }
  const single = trimLineBarField(mapping?.valueField);
  return single ? [single] : [];
};

export const hasExplicitLineBarMapping = (mapping?: LineBarFieldMappingInput) =>
  Boolean(
    trimLineBarField(mapping?.dimensionField)
    || trimLineBarField(mapping?.valueField)
    || normalizeLineBarFieldList(mapping?.valueFields).length
    || trimLineBarField(mapping?.seriesField),
  );

const isPlainRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const isObjectKeyedSeries = (value: unknown): boolean => {
  if (!isPlainRecord(value)) {
    return false;
  }
  const values = Object.values(value);
  return values.length > 0 && values.every(Array.isArray);
};

/**
 * 未映射长表：行上同时有 name/value/series，且 series 取值不止一个。
 * 对象键多系列保持原来的 {图例: [{name,value}]} 路径。
 */
export const implicitNameValueSeriesMapping = (
  rawData: unknown,
): LineBarFieldMappingInput | undefined => {
  if (isObjectKeyedSeries(rawData)) {
    return undefined;
  }
  const rows = collectSampleRows(rawData).filter(isPlainRecord);
  if (
    !rows.length
    || !rows.some((row) => 'name' in row)
    || !rows.some((row) => 'value' in row)
    || !rows.some((row) => 'series' in row)
  ) {
    return undefined;
  }
  const seriesValues = new Set(rows.map((row) => String(row.series ?? '')));
  if (seriesValues.size < 2) {
    return undefined;
  }
  return {
    dimensionField: 'name',
    valueField: 'value',
    valueFields: ['value'],
    seriesField: 'series',
  };
};

/**
 * 单值、仪表盘没选展示字段时的回填。
 * 只有一个数值字段才回填。多个数值字段留给用户选。
 */
export const defaultDisplayFields = (
  schema?: Array<{ key?: string; value_type?: string }>,
): string[] => {
  const numbers = (schema || []).flatMap((field) => {
    const key = trimLineBarField(field.key);
    return field.value_type === 'number' && key ? [key] : [];
  });
  return numbers.length === 1 ? numbers : [];
};

export type LineBarMappingPlan =
  | { kind: 'none' }
  | { kind: 'legacy'; dimensionField: string; valueField: string }
  | { kind: 'single'; dimensionField: string; valueField: string }
  | { kind: 'wide'; dimensionField: string; valueFields: string[] }
  | { kind: 'long'; dimensionField: string; valueField: string; seriesField: string }
  | { kind: 'conflict' }
  | { kind: 'incomplete' };

/**
 * valueFields / seriesField 走新三字段规则。
 * 只带 dimensionField / valueField 的旧配置保持逐行单系列。
 */
export const planLineBarMapping = (
  mapping?: LineBarFieldMappingInput,
): LineBarMappingPlan => {
  if (!hasExplicitLineBarMapping(mapping)) {
    return { kind: 'none' };
  }

  const usesNewFields = normalizeLineBarFieldList(mapping?.valueFields).length > 0
    || Boolean(trimLineBarField(mapping?.seriesField));
  const dimensionField = trimLineBarField(mapping?.dimensionField);
  const valueFields = resolveLineBarValueFields(mapping);
  const seriesField = trimLineBarField(mapping?.seriesField);

  if (!usesNewFields) {
    return {
      kind: 'legacy',
      dimensionField,
      valueField: valueFields[0] || '',
    };
  }

  if (!dimensionField || valueFields.length === 0) {
    return { kind: 'incomplete' };
  }
  if (valueFields.length >= 2 && seriesField) {
    return { kind: 'conflict' };
  }
  if (valueFields.length >= 2) {
    return { kind: 'wide', dimensionField, valueFields };
  }
  if (seriesField) {
    return {
      kind: 'long',
      dimensionField,
      valueField: valueFields[0],
      seriesField,
    };
  }
  return { kind: 'single', dimensionField, valueField: valueFields[0] };
};

export const lineBarCellIsEmpty = (value: unknown) =>
  value == null || (typeof value === 'string' && value.trim() === '');

export const lineBarValueFieldsParse = (
  rows: Array<Record<string, unknown>>,
  fields: string[],
) => fields.every((field) => rows.every((row) => (
  lineBarCellIsEmpty(row[field]) || coerceTopNNumericValue(row[field]) !== null
)));

export const seriesLabelForField = (
  field: string,
  labels?: Record<string, string>,
) => trimLineBarField(labels?.[field]) || field;

export const toLineBarFieldMapping = (
  config?: LineBarFieldMappingInput,
  schema?: Array<{ key?: string; title?: string }>,
): LineBarFieldMappingInput => {
  const fieldLabels: Record<string, string> = {};
  (schema || []).forEach((field) => {
    const key = trimLineBarField(field.key);
    const title = trimLineBarField(field.title);
    if (key && title && title !== key) {
      fieldLabels[key] = title;
    }
  });
  return {
    dimensionField: config?.dimensionField,
    valueField: config?.valueField,
    valueFields: config?.valueFields,
    seriesField: config?.seriesField,
    overlayFields: config?.overlayFields,
    overlaySeriesField: config?.overlaySeriesField,
    ...(Object.keys(fieldLabels).length > 0 ? { fieldLabels } : {}),
  };
};

export const buildLineBarValueFieldOptions = (
  schemaFields: ResponseFieldDefinition[] = [],
  options: WidgetFieldSelectOption[],
): WidgetFieldSelectOption[] => {
  const schemaKeys = new Set(
    schemaFields.map((field) => field.key.trim()).filter(Boolean),
  );
  const numberKeys = new Set(
    schemaFields
      .filter((field) => field.value_type === 'number')
      .map((field) => field.key.trim())
      .filter(Boolean),
  );
  if (numberKeys.size === 0) {
    return options;
  }
  return options.filter((option) => (
    numberKeys.has(option.value) || !schemaKeys.has(option.value)
  ));
};

const columnLooksNumeric = (
  key: string,
  valueType: string | undefined,
  rows: Array<Record<string, unknown>>,
) => {
  if (valueType === 'number') {
    return true;
  }
  if (valueType) {
    return false;
  }
  const present = rows
    .map((row) => row[key])
    .filter((value) => !lineBarCellIsEmpty(value));
  return present.length > 0
    && present.every((value) => coerceTopNNumericValue(value) !== null);
};

/** 字段名启发式，仅供测试和内部调用。配置界面不提供「恢复推荐」。 */
export const recommendLineBarFields = (
  fields: Array<{ key?: string; value_type?: string }> = [],
  sample?: unknown,
): { dimensionField?: string; valueFields: string[] } => {
  const rows = collectSampleRows(sample).filter(isPlainRecord);
  const keys: string[] = [];
  const seen = new Set<string>();
  const types = new Map<string, string>();
  const push = (key?: string, valueType?: string) => {
    const trimmed = trimLineBarField(key);
    if (!trimmed || seen.has(trimmed)) {
      return;
    }
    seen.add(trimmed);
    keys.push(trimmed);
    if (valueType) {
      types.set(trimmed, valueType);
    }
  };
  fields.forEach((field) => push(field.key, field.value_type));
  collectSampleFieldKeys(sample).forEach((key) => push(key));

  const nameKey = keys.find((key) => key.toLowerCase() === 'name');
  const valueKey = keys.find((key) => key.toLowerCase() === 'value');
  if (nameKey && valueKey && nameKey !== valueKey) {
    return { dimensionField: nameKey, valueFields: [valueKey] };
  }

  const numeric = (key: string) => columnLooksNumeric(key, types.get(key), rows);
  return {
    dimensionField: keys.find((key) => !numeric(key)),
    valueFields: keys.some(numeric) ? [keys.find(numeric) as string] : [],
  };
};

export interface LineBarFormFields {
  dimensionField?: string;
  valueField?: string;
  valueFields?: string[];
  seriesField?: string;
  overlayFields?: string[];
  overlaySeriesField?: string;
  overlayRightAxis?: boolean;
  overlayUnit?: string;
  overlayUnitId?: string;
  overlayConversionFactor?: number;
  overlayDecimalPlaces?: number;
}

/**
 * 叠加是与主图共用分类轴的第二套映射。
 * 数值列可以和主图重复，系列字段不能等于分类字段，也不能等于已选的叠加数值。
 * 多个叠加数值和叠加系列字段同时出现时不写系列，交给保存校验报冲突。
 * 右轴关闭时不写这一侧的单位。
 */
export const persistLineBarOverlay = (
  values: LineBarFormFields,
): {
  overlayFields?: string[];
  overlaySeriesField?: string;
  overlayRightAxis?: true;
  overlayUnit?: string;
  overlayUnitId?: string;
  overlayConversionFactor?: number;
  overlayDecimalPlaces?: number;
} => {
  const dimensionField = trimLineBarField(values.dimensionField);
  const userListedValues = Array.isArray(values.valueFields);
  const listedValues = userListedValues
    ? normalizeLineBarFieldList(values.valueFields)
    : [];
  const legacyValue = trimLineBarField(values.valueField);
  const mainValues = listedValues.length > 0
    ? listedValues
    : (!userListedValues && legacyValue ? [legacyValue] : []);
  if (mainValues.length === 0) return {};
  const overlayFields = normalizeLineBarFieldList(values.overlayFields)
    .filter((field) => field !== dimensionField);
  if (overlayFields.length === 0) return {};
  const rawSeries = trimLineBarField(values.overlaySeriesField);
  const seriesCollides = Boolean(
    rawSeries && (rawSeries === dimensionField || overlayFields.includes(rawSeries)),
  );
  const overlaySeriesField = !seriesCollides && overlayFields.length < 2 ? rawSeries : '';
  const rightAxis = values.overlayRightAxis === true;
  const overlayUnit = trimLineBarField(values.overlayUnit);
  const overlayUnitId = trimLineBarField(values.overlayUnitId);
  const conversion = values.overlayConversionFactor;
  const places = values.overlayDecimalPlaces;
  return {
    overlayFields,
    ...(overlaySeriesField ? { overlaySeriesField } : {}),
    ...(rightAxis ? { overlayRightAxis: true as const } : {}),
    ...(rightAxis && overlayUnit ? { overlayUnit } : {}),
    ...(rightAxis && overlayUnitId ? { overlayUnitId } : {}),
    ...(rightAxis && typeof conversion === 'number' && Number.isFinite(conversion)
      ? { overlayConversionFactor: conversion }
      : {}),
    ...(rightAxis && typeof places === 'number' && Number.isFinite(places)
      ? { overlayDecimalPlaces: places }
      : {}),
  };
};

/**
 * 叠加数值列。可以与主图数值重复。分类字段除外。
 * 主图系列字段不再让这些列失效。
 */
export const activeOverlayFields = (
  mapping?: LineBarFieldMappingInput,
): string[] => {
  const dimensionField = trimLineBarField(mapping?.dimensionField);
  return normalizeLineBarFieldList(mapping?.overlayFields)
    .filter((field) => field !== dimensionField);
};

/** 把叠加数值和系列交给主图同一套互斥规则。分类轴用主图的。 */
export const planOverlayMapping = (
  mapping?: LineBarFieldMappingInput,
): LineBarMappingPlan => {
  const dimensionField = trimLineBarField(mapping?.dimensionField);
  const overlayFields = activeOverlayFields(mapping);
  if (overlayFields.length === 0) return { kind: 'none' };
  const rawSeries = trimLineBarField(mapping?.overlaySeriesField);
  const seriesField = rawSeries && rawSeries !== dimensionField && !overlayFields.includes(rawSeries)
    ? rawSeries
    : '';
  return planLineBarMapping({
    dimensionField,
    valueFields: overlayFields,
    seriesField: seriesField || undefined,
    fieldLabels: mapping?.fieldLabels,
  });
};

export const persistLineBarFormFields = (
  values: LineBarFormFields,
  forPreview = false,
): { error: 'incomplete' | 'conflict' } | { fields: LineBarFormFields } => {
  const dimensionField = trimLineBarField(values.dimensionField);
  // 没有 valueFields 数组时沿用旧的 valueField，并且不把列表写回去。
  // 空数组表示用户清空了多选，不再退回 valueField。
  const userListedValues = Array.isArray(values.valueFields);
  const listedValues = userListedValues
    ? normalizeLineBarFieldList(values.valueFields)
    : [];
  const legacyValue = trimLineBarField(values.valueField);
  const valueFields = listedValues.length > 0
    ? listedValues
    : (!userListedValues && legacyValue ? [legacyValue] : []);
  const rawSeries = trimLineBarField(values.seriesField);
  const seriesCollides = Boolean(
    rawSeries && (rawSeries === dimensionField || valueFields.includes(rawSeries)),
  );
  const seriesField = seriesCollides ? '' : rawSeries;
  const any = Boolean(dimensionField || valueFields.length || rawSeries);
  if (!any) {
    return { fields: {} };
  }

  if (valueFields.length >= 2 && seriesField) {
    if (!forPreview) {
      return { error: 'conflict' };
    }
    return {
      fields: {
        dimensionField: dimensionField || undefined,
        valueFields,
        seriesField,
      },
    };
  }

  if (!dimensionField || valueFields.length === 0) {
    if (!forPreview) {
      return { error: 'incomplete' };
    }
    return {
      fields: {
        dimensionField: dimensionField || undefined,
        valueFields: userListedValues && valueFields.length > 0 ? valueFields : undefined,
        valueField: valueFields.length === 1 ? valueFields[0] : undefined,
        seriesField: seriesField || undefined,
      },
    };
  }

  return {
    fields: {
      dimensionField,
      valueFields: userListedValues ? valueFields : undefined,
      valueField: valueFields.length === 1 ? valueFields[0] : undefined,
      seriesField: seriesField || undefined,
    },
  };
};
