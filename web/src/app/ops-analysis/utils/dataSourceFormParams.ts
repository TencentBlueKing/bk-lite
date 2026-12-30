import dayjs, { type Dayjs } from 'dayjs';

import type { DateRangeValue } from '@/app/ops-analysis/types/dateRange';
import type { ConditionFilterValue, ParamItem, PromqlQueryRows } from '@/app/ops-analysis/types/dataSource';
import { parseConditionGroup } from '@/app/ops-analysis/utils/conditionFilter';
import { isDataVariableRef } from '@/app/ops-analysis/utils/dataVariable';
import { formatOpsRequestTime } from '@/app/ops-analysis/utils/dateTime';

export type DataSourceFormParamValue =
  | string
  | number
  | boolean
  | Dayjs
  | Array<string | number>
  | PromqlQueryRows
  | [number, number]
  | DateRangeValue
  | ConditionFilterValue
  | { dataVariableId: string }
  | null
  | undefined;

export type DataSourceFormParams = Record<string, DataSourceFormParamValue>;
type SubmittedParamValue = Exclude<DataSourceFormParamValue, Dayjs | undefined>;

/**
 * 已保存的页码 / 每页条数为空时，保留数据源给出的数字默认值。
 * 用户填过的数字仍然覆盖默认值。
 */
export const mergeRestoredParamValue = (
  current: DataSourceFormParamValue,
  param: Pick<ParamItem, 'name' | 'type' | 'value'>,
): DataSourceFormParamValue => {
  const saved = param.value;
  if (saved === undefined) return current;
  if (
    (param.name === 'page' || param.name === 'page_size')
    && (saved === null || saved === '')
    && typeof current === 'number'
  ) {
    return current;
  }
  if (param.type === 'date' && saved) {
    if (typeof saved === 'string' || typeof saved === 'number') {
      return dayjs(saved);
    }
    return current;
  }
  return saved as DataSourceFormParamValue;
};

export const getDataSourceFormParamInitialValue = (
  param: ParamItem,
): DataSourceFormParamValue => {
  const { type = 'string', value } = param;
  if (isDataVariableRef(value)) return value;
  if (type === 'conditionFilter') {
    return parseConditionGroup(value);
  }
  if (param.filterType !== 'fixed' && value === null) {
    return null;
  }

  switch (type) {
    case 'boolean':
      return value ?? false;
    case 'number':
      return value === undefined ? null : value;
    case 'timeRange':
      return value ?? 10080;
    case 'dateRange':
      if (value === undefined || value === '' || value === null) {
        return null;
      }
      return value;
    case 'date':
      if (value && (typeof value === 'string' || typeof value === 'number')) {
        return dayjs(value);
      }
      return null;
    default:
      return value ?? '';
  }
};

const hasSavedParamValue = (value: ParamItem['value']): boolean => {
  if (value === null || value === undefined || value === '') return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') return Object.keys(value).length > 0;
  return true;
};

const catalogUsesMetricTimeFilter = (catalog?: ParamItem[]): boolean =>
  Boolean(catalog?.some((param) => (
    param.name === 'time' && param.type === 'timeRange' && param.filterType === 'filter'
  )));

export const isLegacyMetricQueryTimeMigration = (
  saved: ParamItem[] | undefined,
  catalog?: ParamItem[],
): boolean => {
  if (!catalogUsesMetricTimeFilter(catalog) || !saved?.length) return false;
  const savedTime = saved.find((param) => param.name === 'time');
  const legacy = saved.find((param) => param.name === 'time_range');
  return Boolean(legacy && hasSavedParamValue(legacy.value) && !hasSavedParamValue(savedTime?.value));
};

/** 旧图把独立时间参数存在 time_range。目录改成 time 筛选后，请求和回显都改用这份旧值。 */
export const migrateLegacyMetricQueryTimeParams = (
  saved: ParamItem[] | undefined,
  catalog?: ParamItem[],
): ParamItem[] => {
  const params = Array.isArray(saved) ? saved : [];
  if (!isLegacyMetricQueryTimeMigration(params, catalog)) return params;
  const catalogTime = catalog?.find((param) => param.name === 'time');
  const legacy = params.find((param) => param.name === 'time_range');
  if (!catalogTime || !legacy) return params;
  return [
    ...params.filter((param) => param.name !== 'time_range' && param.name !== 'time'),
    {
      ...catalogTime,
      ...legacy,
      name: 'time',
      type: 'timeRange',
      alias_name: catalogTime.alias_name || legacy.alias_name,
      // 未重存前仍按旧的独立参数出数，避免画布全局时间覆盖快照。
      filterType: legacy.filterType || 'params',
      required: true,
      value: legacy.value,
    },
  ];
};

export const processDataSourceFormParamsForSubmit = (
  formParams: DataSourceFormParams,
  sourceParams: ParamItem[],
): ParamItem[] => {
  const processedParams: Record<string, SubmittedParamValue> = {};

  sourceParams.forEach((param) => {
    const hasFormValue = Object.prototype.hasOwnProperty.call(
      formParams,
      param.name,
    );
    const value = formParams[param.name];
    if (
      hasFormValue
      && param.filterType !== 'fixed'
      && (value === null || value === undefined || value === '')
    ) {
      processedParams[param.name] = null;
      return;
    }
    if (value === null) {
      processedParams[param.name] = null;
      return;
    }
    if (isDataVariableRef(value)) {
      processedParams[param.name] = value;
      return;
    }
    if (param.type === 'date' && value) {
      if (dayjs.isDayjs(value)) {
        processedParams[param.name] = formatOpsRequestTime(value);
      } else if (typeof value === 'string' || typeof value === 'number') {
        processedParams[param.name] = formatOpsRequestTime(value);
      }
      return;
    }
    if (param.type === 'dateRange' && value !== undefined) {
      processedParams[param.name] = value as DateRangeValue | null;
      return;
    }
    if (
      param.type === 'conditionFilter'
      && value
      && typeof value === 'object'
      && !Array.isArray(value)
    ) {
      processedParams[param.name] = value as ConditionFilterValue;
      return;
    }
    if (
      value !== undefined
      && value !== null
      && (typeof value === 'string'
        || typeof value === 'number'
        || typeof value === 'boolean'
        || Array.isArray(value))
    ) {
      processedParams[param.name] = value;
    }
  });

  return sourceParams.map((param) => ({
    ...param,
    value: Object.prototype.hasOwnProperty.call(processedParams, param.name)
      ? processedParams[param.name]
      : param.value,
  }));
};
