import dayjs from 'dayjs';
import { describe, expect, it, vi } from 'vitest';
import type { ParamItem } from '../../types/dataSource';
import { missingRequiredParams, requiredParamsMessage } from '../requiredParams';
import { buildWidgetRequestParams, buildWidgetRequestSignatureParams, fetchWidgetData } from '../widgetDataTransform';

const host: ParamItem = {
  name: 'host', type: 'string', alias_name: '主机', filterType: 'filter', value: 'local', required: true,
};
const filter = { key: 'host', id: 'host__string', name: '全局主机', type: 'string', order: 0, enabled: true } as const;

describe('实际请求值的必填校验', () => {
  it('按类型判空，保留零和布尔假', () => {
    const invalid: [string, unknown][] = [
      ['string', undefined], ['string', null], ['string', '  '], ['string', []], ['string', [' ']],
      ['number', NaN], ['date', dayjs('invalid')], ['dateRange', ['2026-02-31', '2026-03-01']], ['timeRange', { selectValue: 0 }],
      ['timeRange', ['bad', '2026-01-01']], ['timeRange', [22, 12]], ['conditionFilter', { items: [] }],
    ];
    for (const [type, value] of invalid) {
      const param = { ...host, type };
      expect(missingRequiredParams([param], { host: value })).toEqual([param]);
    }
    for (const [type, value] of [
      ['boolean', false], ['number', 0], ['string', [0]], ['date', dayjs('2026-01-01')], ['dateRange', ['2026-01-01', '2026-01-01']],
      ['timeRange', { selectValue: 30 }], ['timeRange', [1720000000000, 1720000010000]],
    ] as const) {
      expect(missingRequiredParams([{ ...host, type }], { host: value })).toEqual([]);
    }
  });

  it('按最新数据源定义校验并列出全部缺项，不带入组件旧的必填配置', async () => {
    const query = vi.fn();
    const config = { dataSource: 1, dataSourceParams: [{ ...host, value: null, required: false }] };
    const dataSource = { params: [host, { ...host, name: 'metric', alias_name: '指标', filterType: 'params' as const }] };
    expect(buildWidgetRequestSignatureParams({ config, dataSource })).toBeNull();
    await fetchWidgetData({ config, dataSource, getSourceDataByApiId: query });
    expect(query).not.toHaveBeenCalled();
    const missing = missingRequiredParams(dataSource.params, {});
    const message = requiredParamsMessage(missing, (_id, fallback, values) =>
      fallback!.replace('{label}', values!.label), [filter]);
    expect(message).toContain('指标');
    expect(message).toContain('全局主机');
    expect(buildWidgetRequestParams({
      config: { ...config, dataSourceParams: [{ ...host, value: null }] },
      dataSource: { params: [{ ...host, required: false }] },
    })).toEqual({});
  });

  it('无全局项、关闭联动和页面禁用都使用组件值，联动且清空时不回退', () => {
    const input = {
      config: { dataSourceParams: [host] },
      unifiedFilterValues: { host__string: 'page' },
      filterDefinitions: [filter],
    };
    expect(buildWidgetRequestParams(input)).toEqual({ host: 'page' });
    expect(buildWidgetRequestParams({ ...input, filterDefinitions: [] })).toEqual({ host: 'local' });
    expect(buildWidgetRequestParams({ ...input, filterBindings: { host__string: false } })).toEqual({ host: 'local' });
    expect(buildWidgetRequestParams({ ...input, filterDefinitions: [{ ...filter, enabled: false }] })).toEqual({ host: 'local' });
    expect(buildWidgetRequestParams({ ...input, unifiedFilterValues: { host__string: null } })).toBeNull();
  });
});
