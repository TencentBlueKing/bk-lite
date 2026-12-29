import { describe, expect, it } from 'vitest';
import { applyParamInputOverrides } from '@/app/ops-analysis/utils/componentFilterOptions';
import { mergeSavedDataSourceParams } from '@/app/ops-analysis/utils/componentParamSwitch';
import { retainFilterValueInOptions } from '@/app/ops-analysis/utils/optionBackedFilterValue';
import { mapDynamicItems } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';

const catalogMetric: ParamItem = {
  name: 'metric_id',
  alias_name: '指标',
  value: '',
  type: 'string',
  filterType: 'params',
  inputConfig: {
    control: 'select',
    optionsSource: {
      type: 'dynamic',
      sourceRef: { type: 'rest_api', value: '监控指标列表::monitor/monitor_metrics' },
      valueField: 'id',
      labelField: 'option_label',
      queryParams: {
        monitor_obj_id: { ref: 'monitor_object_id' },
        instance_ids: { ref: 'instance_ids' },
      },
      emptyUpstreamHintKey: 'dashboard.selectInstanceFirst',
    },
  },
};

describe('builtin option deps and collapsed metric options', () => {
  it('keeps catalog option query params when a saved widget snapshot is older', () => {
    const merged = applyParamInputOverrides(
      [catalogMetric],
      [{
        name: 'metric_id',
        alias_name: '指标',
        value: '',
        type: 'string',
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceRef: { type: 'rest_api', value: '监控指标列表::monitor/monitor_metrics' },
            valueField: 'id',
            labelField: 'option_label',
            queryParams: { monitor_obj_id: { ref: 'monitor_object_id' } },
          },
        },
      }],
      { preferCatalogOptionDeps: true },
    );
    expect(merged[0].inputConfig).toEqual(catalogMetric.inputConfig);
  });

  it('still lets a custom source keep the saved option snapshot', () => {
    const merged = applyParamInputOverrides(
      [catalogMetric],
      [{
        name: 'metric_id',
        alias_name: '指标',
        value: '',
        type: 'string',
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceRef: { type: 'rest_api', value: 'custom/metrics' },
            valueField: 'id',
            labelField: 'name',
          },
        },
      }],
    );
    expect(merged[0].inputConfig?.control === 'select' && merged[0].inputConfig.optionsSource.type === 'dynamic'
      ? merged[0].inputConfig.optionsSource.sourceRef?.value
      : '').toBe('custom/metrics');
  });

  it('keeps legacy metric ids on mapped dropdown options', () => {
    expect(mapDynamicItems(
      [{ id: 12, option_label: 'CPU 使用率', legacy_ids: [12, 18] }],
      'id',
      'option_label',
    )).toEqual([{ value: 12, label: 'CPU 使用率', legacyIds: [12, 18] }]);
  });

  it('keeps builtin runtime option deps from the catalog snapshot', () => {
    const merged = mergeSavedDataSourceParams(
      [catalogMetric],
      [{
        ...catalogMetric,
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceRef: { type: 'rest_api', value: '监控指标列表::monitor/monitor_metrics' },
            valueField: 'id',
            labelField: 'option_label',
            queryParams: { monitor_obj_id: { ref: 'monitor_object_id' } },
          },
        },
      }],
      { preferCatalogOptionDeps: true },
    );
    expect(merged[0].inputConfig).toEqual(catalogMetric.inputConfig);
  });

  it('maps a saved legacy metric id onto the collapsed filter option', () => {
    expect(retainFilterValueInOptions(18, [{ value: 12, legacyIds: [12, 18] }])).toBe(12);
  });

  it('lets builtin multiple and maxCount override a saved single-select snapshot', () => {
    const catalogMulti: ParamItem = {
      ...catalogMetric,
      value: [],
      inputConfig: {
        ...catalogMetric.inputConfig!,
        multiple: true,
        maxCount: 5,
      },
    };
    const merged = applyParamInputOverrides(
      [catalogMulti],
      [{
        name: 'metric_id',
        alias_name: '指标',
        value: 18,
        type: 'string',
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceRef: { type: 'rest_api', value: '监控指标列表::monitor/monitor_metrics' },
            valueField: 'id',
            labelField: 'option_label',
          },
        },
      }],
      { preferCatalogOptionDeps: true },
    );
    expect(merged[0].inputConfig).toMatchObject({ multiple: true, maxCount: 5 });
  });
});
