import assert from 'node:assert/strict';
import { describe, it } from 'vitest';

import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import {
  applyOpenedValueConfigToFormValues,
  buildOpenedWidgetFormValues,
} from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
import {
  mergeRestoredParamValue,
  migrateLegacyMetricQueryTimeParams,
  processDataSourceFormParamsForSubmit,
} from '@/app/ops-analysis/utils/dataSourceFormParams';
import {
  buildDefaultFilterBindings,
  buildWidgetRequestParams,
  restoreMetricQueryTimeBindings,
} from '@/app/ops-analysis/utils/widgetDataTransform';

const catalogTime: ParamItem = {
  name: 'time',
  alias_name: '时间范围',
  type: 'timeRange',
  filterType: 'filter',
  required: true,
  value: 360,
};

const catalog: ParamItem[] = [
  {
    name: 'metric_id',
    alias_name: '指标',
    type: 'string',
    filterType: 'params',
    required: true,
    value: ['507'],
    inputConfig: { control: 'select', multiple: true },
  },
  catalogTime,
];

const legacySaved: ParamItem[] = [
  {
    name: 'metric_id',
    alias_name: '指标',
    type: 'string',
    filterType: 'params',
    required: true,
    value: ['507'],
    inputConfig: { control: 'select', multiple: true },
  },
  {
    name: 'time_range',
    alias_name: '时间范围',
    type: 'timeRange',
    filterType: 'params',
    required: true,
    value: 1440,
  },
];

const timeDefinition: UnifiedFilterDefinition = {
  id: 'time__timeRange',
  key: 'time',
  name: '时间范围',
  type: 'timeRange',
  defaultValue: { selectValue: 10080 },
  order: 0,
  enabled: true,
};

describe('monitor metric query time filter', () => {
  it('lets a new widget follow the canvas time filter with the 6 hour default', () => {
    const bindings = buildDefaultFilterBindings(catalog, [timeDefinition]);
    assert.deepEqual(bindings, { time__timeRange: true });
    assert.deepEqual(
      buildWidgetRequestParams({
        config: { dataSourceParams: catalog, filterBindings: bindings },
        dataSource: { params: catalog },
        filterDefinitions: [timeDefinition],
        unifiedFilterValues: { time__timeRange: 10080 },
        filterBindings: bindings,
      }),
      { metric_id: ['507'], time: { selectValue: 10080 } },
    );
  });

  it('keeps an unsaved legacy time_range snapshot querying its own value', () => {
    assert.deepEqual(
      buildWidgetRequestParams({
        config: { dataSourceParams: legacySaved },
        dataSource: { params: catalog },
        filterDefinitions: [timeDefinition],
        unifiedFilterValues: { time__timeRange: 10080 },
      }),
      { metric_id: ['507'], time: { selectValue: 1440 } },
    );
  });

  it('reopens a legacy chart with the saved time and the time link turned off', () => {
    const migrated = migrateLegacyMetricQueryTimeParams(legacySaved, catalog);
    assert.equal(migrated.find((param) => param.name === 'time')?.value, 1440);
    assert.equal(migrated.some((param) => param.name === 'time_range'), false);

    const formParams: Record<string, unknown> = { time: 360 };
    migrated.forEach((param) => {
      formParams[param.name] = mergeRestoredParamValue(
        formParams[param.name] as never,
        param,
      );
    });
    assert.equal(formParams.time, 1440);

    const bindings = restoreMetricQueryTimeBindings(
      legacySaved,
      catalog,
      [timeDefinition],
      undefined,
    );
    assert.equal(bindings?.time__timeRange, false);

    const saved = processDataSourceFormParamsForSubmit(
      formParams as Parameters<typeof processDataSourceFormParamsForSubmit>[0],
      catalog,
    );
    assert.equal(saved.find((param) => param.name === 'time')?.value, 1440);
    assert.equal(saved.find((param) => param.name === 'time')?.filterType, 'filter');
    assert.equal(saved.some((param) => param.name === 'time_range'), false);
    assert.deepEqual(
      buildWidgetRequestParams({
        config: { dataSourceParams: saved, filterBindings: bindings },
        dataSource: { params: catalog },
        filterDefinitions: [timeDefinition],
        unifiedFilterValues: { time__timeRange: 10080 },
        filterBindings: bindings,
      }),
      { metric_id: ['507'], time: { selectValue: 1440 } },
    );
  });

  it('follows the canvas time after the user turns the migrated link back on', () => {
    const migrated = migrateLegacyMetricQueryTimeParams(legacySaved, catalog).map((param) => (
      param.name === 'time' ? { ...param, filterType: 'filter' as const } : param
    ));
    const bindings = { time__timeRange: true };
    assert.deepEqual(
      buildWidgetRequestParams({
        config: { dataSourceParams: migrated, filterBindings: bindings },
        dataSource: { params: catalog },
        filterDefinitions: [timeDefinition],
        unifiedFilterValues: { time__timeRange: 10080 },
        filterBindings: bindings,
      }),
      { metric_id: ['507'], time: { selectValue: 10080 } },
    );
  });

  it('reopens a composed legacy source with the saved time and the time link turned off', () => {
    const source = (chartType: 'line' | 'bar', title: string) => ({
      chartType,
      dataSource: 11,
      dataSourceParams: legacySaved,
      dimensionField: 'day',
      valueField: 'cpu',
      mergeTitle: title,
      x: 0,
      y: 0,
      w: 6,
      h: 4,
      groupId: null,
    });
    const formValues = buildOpenedWidgetFormValues({
      i: 'mix',
      x: 0,
      y: 0,
      w: 12,
      h: 6,
      name: '组合',
      valueConfig: {
        chartType: 'composedLineBar',
        sources: [source('line', '左'), source('bar', '右')],
      },
    }, { showChartThemeMode: false });
    applyOpenedValueConfigToFormValues(formValues, {
      chartType: 'composedLineBar',
      sources: [source('line', '左'), source('bar', '右')],
    } as never, undefined, [{ id: 11, params: catalog }]);

    const opened = formValues.sources?.[0] as {
      params?: Record<string, unknown>;
      filterBindings?: Record<string, boolean>;
      dataSourceParams?: ParamItem[];
    };
    assert.equal(opened.params?.time, 1440);
    assert.equal(opened.filterBindings?.time__timeRange, false);
    assert.equal(opened.dataSourceParams?.some((param) => param.name === 'time_range'), false);
  });
});
