// @vitest-environment jsdom

import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import type { DatasourceItem, InputControlConfig, ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { LayoutItem } from '@/app/ops-analysis/types/dashBoard';
import {
  getDataSourceFormParamInitialValue,
  processDataSourceFormParamsForSubmit,
} from '@/app/ops-analysis/utils/dataSourceFormParams';
import WidgetWrapper from '@/app/ops-analysis/components/widgetDataRenderer';
import { buildFiltersFromDashboardLayout } from '@/app/ops-analysis/(pages)/view/dashBoard/hooks/useDashboardLayoutSync';
import { syncFilterValuesWithDefinitions } from '@/app/ops-analysis/utils/unifiedFilterState';
import ViewConfig from '@/app/ops-analysis/components/widgetConfig';

const calls = vi.hoisted(() => ({
  getSourceDataByApiId: vi.fn(),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
});

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, args?: { label: string }) =>
      args?.label && fallback ? fallback.replace('{label}', args.label) : key,
  }),
}));

vi.mock('@/hooks/useUnsavedConfirm', () => ({
  default: () => (_dirty: boolean, onClose?: () => void) => {
    onClose?.();
  },
}));

vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => ({ canvasDataSourceLookupStatus: 'success', dataSources: [] }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', async () => {
  const actual = await vi.importActual<typeof import('@/app/ops-analysis/api/dataSource')>(
    '@/app/ops-analysis/api/dataSource',
  );
  return {
    ...actual,
    useDataSourceApi: () => ({
      getSourceDataByApiId: (...args: unknown[]) => calls.getSourceDataByApiId(...args),
      getDataSourceDetail: vi.fn(),
      getDataSourceList: vi.fn(),
    }),
  };
});

vi.mock('@/app/ops-analysis/components/widgetSelector', () => ({
  default: () => null,
}));

vi.mock('@/app/ops-analysis/components/paramInputConfigEditor', () => ({
  ParamInputConfigEditor: ({ open, onConfirm }: {
    open: boolean;
    onConfirm: (config: InputControlConfig) => void;
  }) => open ? (
    <>
      <button type="button" onClick={() => onConfirm({ control: 'input' })}>改用输入框</button>
      <button type="button" onClick={() => onConfirm(multiConfig)}>改用多选</button>
    </>
  ) : null,
}));

vi.mock('@/app/ops-analysis/components/unifiedFilter', () => ({
  FilterBindingPanel: () => null,
}));

vi.mock(
  '@/app/ops-analysis/components/widgetConfig/hooks/useNetworkStatusTopologyConfig',
  () => ({
    useNetworkStatusTopologyConfig: () => ({
      instanceOptions: [],
      instanceOptionsLoading: false,
      resetInstanceOptions: vi.fn(),
      loadInstanceOptions: vi.fn(),
    }),
  }),
);

vi.mock('@/app/ops-analysis/hooks/useSingleValueConfig', () => ({
  useSingleValueConfig: () => ({
    thresholdColors: [],
    setThresholdColors: vi.fn(),
    selectedFields: ['value'],
    setSelectedFields: vi.fn(),
    resetSingleValueConfig: vi.fn(),
    singleValueTreeData: [],
    loadingSingleValueData: false,
    compareAvailable: false,
    handleSingleValueFieldChange: vi.fn(),
    handleThresholdChange: vi.fn(),
    handleThresholdBlur: vi.fn(),
    addThreshold: vi.fn(),
    removeThreshold: vi.fn(),
  }),
}));

vi.mock('@/app/cmdb/(pages)/assetManage/management/list/selectIcon', () => ({
  default: () => null,
}));

vi.mock('@/app/ops-analysis/components/widgetConfig/hooks/useTableConfig', () => ({
  useTableConfig: () => ({
    displayColumns: [],
    filterFields: [],
    detectedDisplayColumns: [],
    displayColumnsError: '',
    setDisplayColumns: vi.fn(),
    setFilterFields: vi.fn(),
    setDetectedDisplayColumns: vi.fn(),
    setDisplayColumnsError: vi.fn(),
    setParamsChangedAfterProbe: vi.fn(),
    resetTableConfig: vi.fn(),
    handleChartTypeChange: vi.fn(),
    probeDefaultDisplayColumns: vi.fn(async () => []),
  }),
}));

vi.mock('@/app/ops-analysis/components/widgetRegistry', () => ({
  getWidgetComponent: (chartType?: string) => function FakeChart() {
    return <div data-testid="chart-renderer" data-chart-type={chartType} />;
  },
}));

const modelParam: ParamItem = {
  name: 'model_id',
  alias_name: '模型',
  type: 'string',
  filterType: 'params',
  value: 'host',
};

const multiConfig: InputControlConfig = {
  control: 'select', multiple: true,
  optionsSource: {
    type: 'static',
    staticItems: [{ value: 'host', label: '主机' }, { value: 'nic', label: '网卡' }],
  },
};

const datasource: DatasourceItem = {
  id: 149,
  created_at: '',
  updated_at: '',
  created_by: '',
  updated_by: '',
  domain: '',
  updated_by_domain: '',
  name: 'CMDB 实例查询',
  source_type: 'nats',
  desc: '',
  params: [modelParam],
  chart_type: ['table', 'line'],
  namespaces: [],
};

const tableItem = (): LayoutItem => ({
  i: 'cmdb-1',
  x: 0,
  y: 0,
  w: 6,
  h: 4,
  name: 'CMDB 实例查询',
  description: '按所选模型查询当前权限范围内的实例',
  valueConfig: {
    dataSource: datasource.id,
    chartType: 'table',
    dataSourceParams: [modelParam],
  },
});

const hostRows = {
  items: [{ inst_uuid: '4c4b9718', inst_name: 'bare-01', model_id: 'host' }],
  count: 16,
  fields: [],
};

const nicRows = {
  items: [{ inst_uuid: 'aa11', inst_name: 'nic-01', model_id: 'nic' }],
  count: 2,
  fields: [],
};

const buildManager = (dataSource: DatasourceItem) => {
  let selectedDataSource: DatasourceItem | undefined = dataSource;
  return {
    selectedDataSource,
    setSelectedDataSource: (next?: DatasourceItem) => {
      selectedDataSource = next;
    },
    ensureDataSource: async () => dataSource,
    setDefaultParamValues: (params: ParamItem[], formParams: Record<string, unknown>) => {
      params.forEach((param) => {
        formParams[param.name] = getDataSourceFormParamInitialValue(param);
      });
    },
    restoreUserParamValues: (dataSourceParams: ParamItem[], formParams: Record<string, unknown>) => {
      dataSourceParams.forEach((param) => {
        if (param.value !== undefined) formParams[param.name] = param.value;
      });
    },
    processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
    dataSources: [dataSource],
    dataSourcesLoading: false,
    fetchDataSources: vi.fn(),
    loadCanvasDataSources: vi.fn(),
    findDataSource: () => dataSource,
  };
};

const requestedModel = (call: unknown[]) => {
  const params = call[1] as { model_id?: string } | undefined;
  return params?.model_id;
};

afterEach(() => {
  cleanup();
  calls.getSourceDataByApiId.mockReset();
});

describe('ViewConfig table preview refresh', () => {
  const openHostTrend = async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const params: ParamItem[] = [
      {
        name: 'instance_ids', alias_name: '主机', type: 'string', filterType: 'filter', required: true, value: [],
        inputConfig: {
          control: 'select', multiple: true,
          optionsSource: { type: 'dynamic', sourceId: 12, labelField: 'display_name', valueField: 'instance_id' },
        },
      },
      { name: 'metric_type', alias_name: '指标类型', type: 'string', filterType: 'params', required: true, value: 'cpu' },
      { name: 'time', alias_name: '时间范围', type: 'timeRange', filterType: 'filter', required: true, value: 10080 },
    ];
    const source = { ...datasource, name: '主机指标趋势', chart_type: ['line', 'bar'], params };
    const item = {
      ...tableItem(), i: 'pending:line:', name: source.name,
      valueConfig: { dataSource: source.id, chartType: 'line', dataSourceParams: params },
    };
    calls.getSourceDataByApiId.mockImplementation(async (id: number) => id === 12
      ? { data: [{ instance_id: 'host-01', display_name: '主机 A' }] }
      : { data: { cpu: [[1, 42]] } });
    const view = render(
      <ViewConfig
        open
        item={item}
        onConfirm={onConfirm}
        onClose={() => undefined}
        dataSourceManager={buildManager(source) as never}
      />,
    );
    const hostField = (await screen.findByText('主机')).closest<HTMLElement>('.ant-form-item')!;
    const host = within(hostField).getByRole('combobox');
    const selectHost = async () => {
      await user.click(host);
      await user.click(await screen.findByText('主机 A'));
      await user.keyboard('{Escape}');
    };
    const queries = () => calls.getSourceDataByApiId.mock.calls.filter(([id]) => id === source.id);
    return { user, source, item, selectHost, onConfirm, queries, view };
  };

  const expectedTrend = { instance_ids: ['host-01'], metric_type: 'cpu', time: { selectValue: 10080 } };

  it('主机为空或清空时间范围时，刷新字段和预览均提示缺项且不查询', async () => {
    const { user, selectHost, queries } = await openHostTrend();
    const refresh = screen.getByRole('button', { name: /dashboard.refreshFields/ });
    const preview = screen.getByTestId('widget-config-preview-button');
    const checkMissing = async (label: string) => {
      await user.click(refresh);
      await user.click(preview);
      await waitFor(() => expect(screen.getAllByText('请补充必填参数：' + label)).toHaveLength(2));
      expect(queries()).toHaveLength(0);
    };
    await checkMissing('主机');
    await selectHost();
    const time = screen.getByText('时间范围').closest<HTMLElement>('.ant-form-item')!;
    await user.click(time.querySelector<HTMLElement>('.ant-select-clear')!);
    await checkMissing('时间范围');
  }, 20000);

  it('选择主机后，刷新字段和预览发送一致的多选与时间参数', async () => {
    const { user, selectHost, queries } = await openHostTrend();
    await selectHost();
    await user.click(screen.getByRole('button', { name: /dashboard.refreshFields/ }));
    await waitFor(() => expect(queries()).toHaveLength(1));
    expect(queries()[0][1]).toEqual(expectedTrend);
    await user.click(screen.getByTestId('widget-config-preview-button'));
    await waitFor(() => expect(queries()).toHaveLength(2));
    expect(queries()[1][1]).toEqual(expectedTrend);
  }, 20000);

  it('确认后按新建全局默认值查询，清空任一筛选均拦截，补齐后恢复', async () => {
    const { user, selectHost, onConfirm, queries, view, item, source } = await openHostTrend();
    const confirm = screen.getByTestId('widget-config-apply');
    await user.click(confirm);
    expect(await screen.findByText('请配置主机')).toBeTruthy();
    expect(screen.queryByText('请配置时间范围')).toBeNull();
    expect(onConfirm).not.toHaveBeenCalled();
    await selectHost();
    await user.click(confirm);
    await waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1));
    expect(onConfirm.mock.calls[0][0].dataSourceParams).toEqual(expect.arrayContaining([
      expect.objectContaining({ name: 'instance_ids', value: ['host-01'] }),
      expect.objectContaining({ name: 'time', value: 10080 }),
    ]));
    expect(onConfirm.mock.calls[0][0].filterBindings).toMatchObject({
      instance_ids__string: true, time__timeRange: true,
    });
    const config = onConfirm.mock.calls[0][0];
    view.unmount();
    const filters = buildFiltersFromDashboardLayout({
      layout: [{ ...item, valueConfig: config }], previousDefinitions: [], dataSources: [source],
    });
    const defaults = syncFilterValuesWithDefinitions(filters, {});
    const widget = (values: typeof defaults, reloadVersion: string) => (
      <WidgetWrapper
        widgetId="host-trend"
        chartType="line"
        config={config}
        dataSource={source}
        filterDefinitions={filters}
        unifiedFilterValues={values}
        reloadVersion={reloadVersion}
        runtimeActive
      />
    );
    const { rerender } = render(widget(defaults, '1'));
    await waitFor(() => expect(queries()).toHaveLength(1));
    expect(queries()[0][1]).toEqual(expectedTrend);
    rerender(widget({ ...defaults, instance_ids__string: [] }, '2'));
    expect(await screen.findByText('请选择主机')).toBeTruthy();
    rerender(widget({ ...defaults, time__timeRange: null }, '3'));
    expect(await screen.findByText('请选择时间范围')).toBeTruthy();
    expect(queries()).toHaveLength(1);
    rerender(widget({ ...defaults, instance_ids__string: ['host-02', 'host-03'] }, '4'));
    await waitFor(() => expect(queries()).toHaveLength(2));
    expect(queries()[1][1]).toEqual({ ...expectedTrend, instance_ids: ['host-02', 'host-03'] });
  }, 20000);

  const openModelFilter = async (
    existing: boolean,
    saved?: LayoutItem['valueConfig'],
    applied = ['nic', 'host'],
  ) => {
    const param: ParamItem = { ...modelParam, required: true, filterType: 'filter' };
    const source = { ...datasource, params: [param] };
    const item = {
      ...tableItem(),
      valueConfig: saved ?? { dataSource: datasource.id, chartType: 'line', dataSourceParams: [param] },
    };
    const onConfirm = vi.fn();
    const user = userEvent.setup();
    const view = render(
      <ViewConfig
        open
        item={item}
        onClose={() => undefined}
        onConfirm={onConfirm}
        dataSourceManager={buildManager(source) as never}
        filterDefinitions={existing ? [{
          id: 'model_id__string', type: 'string', key: 'model_id', name: '模型',
          enabled: true, order: 0, inputConfig: multiConfig, defaultValue: ['host'],
        }] : []}
        unifiedFilterValues={{ model_id__string: applied }}
      />,
    );
    const field = within((await screen.findByText('模型')).closest<HTMLElement>('.ant-form-item')!);
    const toggle = () => user.click(field.getByRole('switch'));
    const checkRequest = async (expected: string[]) => {
      calls.getSourceDataByApiId.mockClear().mockResolvedValue({ data: nicRows });
      await user.click(screen.getByRole('button', { name: /dashboard.refreshFields/ }));
      await waitFor(() => expect(calls.getSourceDataByApiId.mock.calls[0]?.[1]).toEqual({ model_id: expected }));
    };
    const save = async () => {
      await user.click(screen.getByTestId('widget-config-apply'));
      await waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1));
      view.unmount();
      return onConfirm.mock.calls[0][0];
    };
    return { field, user, toggle, save, item, source, checkRequest };
  };

  it('新建筛选项使用组件编辑的控件和多选默认值，独立保存时可重新打开且不创建全局项', async () => {
    for (const linked of [true, false]) {
      const { field, user, toggle, save, item, source } = await openModelFilter(false);
      if (!linked) await toggle();
      await user.click(field.getByText('paramInput.editButton'));
      await user.click(screen.getByText('改用多选'));
      expect(field.getByRole('combobox')).toBeTruthy();
      const config = await save();
      expect(config.dataSourceParams[0]).toMatchObject({ inputConfig: multiConfig, value: ['host'] });
      const filters = buildFiltersFromDashboardLayout({
        layout: [{ ...item, valueConfig: config }], previousDefinitions: [], dataSources: [source],
      });
      if (linked) {
        expect(filters[0]).toMatchObject({ inputConfig: multiConfig, defaultValue: ['host'] });
      } else {
        expect(filters).toEqual([]);
        const reopened = await openModelFilter(true, config);
        await reopened.checkRequest(['host']);
        expect(reopened.field.getByText('paramInput.editButton')).toBeTruthy();
      }
    }
  }, 20000);

  it('同次编辑保留独立配置和值，联动保存后再次关闭按最新全局配置和值初始化', async () => {
    const { field, user, toggle, save, checkRequest } = await openModelFilter(true);
    expect(field.queryByText('paramInput.editButton')).toBeNull();
    expect(field.getByRole<HTMLInputElement>('combobox').disabled).toBe(true);
    await toggle();
    await checkRequest(['nic', 'host']);
    await user.click(field.getByText('paramInput.editButton'));
    await user.click(screen.getByText('改用输入框'));
    const input = field.getByRole('textbox');
    await user.clear(input);
    await user.type(input, 'local-only');
    await toggle();
    expect(field.queryByText('paramInput.editButton')).toBeNull();
    await checkRequest(['nic', 'host']);
    await toggle();
    expect(field.getByDisplayValue('local-only')).toBeTruthy();
    await toggle();
    const config = await save();
    expect(config.dataSourceParams[0].value).not.toBe('local-only');
    expect(config.dataSourceParams[0].filterInputCustomized).toBeUndefined();
    const reopened = await openModelFilter(true, config, ['nic']);
    await reopened.toggle();
    await reopened.checkRequest(['nic']);
    expect(reopened.field.getByRole<HTMLInputElement>('combobox').disabled).toBe(false);
  }, 20000);

  it('refreshes fields with the applied filter and blocks the next refresh after clearing it', async () => {
    const user = userEvent.setup();
    const param: ParamItem = { ...modelParam, required: true, filterType: 'filter' };
    const source = { ...datasource, params: [param] };
    const manager = buildManager(source);
    const item = tableItem();
    item.valueConfig = { ...item.valueConfig, chartType: 'line', dataSourceParams: [param] };
    const drawer = (model: string | null) => (
      <ViewConfig
        open
        item={item}
        onClose={() => undefined}
        dataSourceManager={manager as never}
        filterDefinitions={[{ id: 'model_id__string', type: 'string', key: 'model_id', name: '模型', enabled: true, order: 0 }]}
        unifiedFilterValues={{ model_id__string: model }}
      />
    );
    calls.getSourceDataByApiId.mockResolvedValue({ data: nicRows });
    const { rerender } = render(drawer('nic'));
    await screen.findByDisplayValue('nic');
    await user.click(await screen.findByRole('button', { name: /dashboard.refreshFields/ }));
    await waitFor(() => expect(calls.getSourceDataByApiId).toHaveBeenCalledTimes(1));
    expect(requestedModel(calls.getSourceDataByApiId.mock.calls[0])).toBe('nic');
    rerender(drawer(null));
    await user.click(await screen.findByRole('button', { name: /dashboard.refreshFields/ }));
    expect(await screen.findByText('请选择模型')).toBeTruthy();
    expect(calls.getSourceDataByApiId).toHaveBeenCalledTimes(1);
  }, 20000);

  it('blocks a blank first filter in a real drawer, then previews using the draft value', async () => {
    const user = userEvent.setup();
    const param: ParamItem = { ...modelParam, required: true, filterType: 'filter', value: null };
    const source = { ...datasource, params: [param] };
    const item = tableItem();
    item.valueConfig = { ...item.valueConfig, dataSourceParams: [param] };
    calls.getSourceDataByApiId.mockResolvedValue({ data: hostRows });
    const onConfirm = vi.fn();
    render(
      <ViewConfig
        open
        item={item}
        onConfirm={onConfirm}
        onClose={() => undefined}
        dataSourceManager={buildManager(source) as never}
      />,
    );
    const input = await screen.findByRole('textbox', { name: /模型/ });
    expect(screen.getByRole('switch', { name: /模型/ }).getAttribute('aria-checked')).toBe('true');
    await user.click(screen.getByTestId('widget-config-preview-button'));
    expect(await screen.findByText('请补充必填参数：模型')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(calls.getSourceDataByApiId).not.toHaveBeenCalled();
    await user.type(input, 'host');
    await user.click(screen.getByTestId('widget-config-preview-button'));
    await waitFor(() => expect(calls.getSourceDataByApiId).toHaveBeenCalledTimes(1), { timeout: 8000 });
    expect(requestedModel(calls.getSourceDataByApiId.mock.calls[0])).toBe('host');
  }, 20000);

  it('shows raw json after the first preview and refetches the edited model on manual refresh', async () => {
    const user = userEvent.setup();
    calls.getSourceDataByApiId.mockImplementation(async (_id: unknown, params?: { model_id?: string }) => (
      params?.model_id === 'nic' ? { data: nicRows } : { data: hostRows }
    ));

    render(
      <ViewConfig
        open
        item={tableItem()}
        onClose={() => undefined}
        dataSourceManager={buildManager(datasource) as never}
      />,
    );

    const modelInput = await screen.findByRole('textbox', { name: /模型/ });
    await waitFor(() => {
      expect((modelInput as HTMLInputElement).value).toBe('host');
    });

    await user.click(await screen.findByTestId('widget-config-preview-button'));

    // 真实 Drawer 会懒加载 WidgetDataRenderer，冷启动可能超过 waitFor 默认 1 秒。
    await waitFor(() => {
      expect(calls.getSourceDataByApiId).toHaveBeenCalled();
      expect(requestedModel(calls.getSourceDataByApiId.mock.calls[0])).toBe('host');
    }, { timeout: 8000 });

    await user.click(screen.getByText('dashboard.configPreviewRawJson'));
    await waitFor(() => {
      expect(screen.getByTestId('widget-config-preview-json').textContent).toContain('bare-01');
    });
    expect(screen.queryByTestId('widget-config-preview-json-loading')).toBeNull();

    await user.clear(modelInput);
    await user.type(modelInput, 'nic');

    expect(screen.getByTestId('widget-config-preview-stale')).toBeTruthy();
    expect(calls.getSourceDataByApiId).toHaveBeenCalledTimes(1);
    const refresh = screen.getByTestId('widget-config-preview-refresh');
    expect(refresh.hasAttribute('disabled')).toBe(false);

    await user.click(refresh);

    await waitFor(() => {
      expect(calls.getSourceDataByApiId).toHaveBeenCalledTimes(2);
      expect(requestedModel(calls.getSourceDataByApiId.mock.calls[1])).toBe('nic');
    });
    await waitFor(() => {
      expect(screen.getByTestId('widget-config-preview-json').textContent).toContain('nic-01');
    });
    expect(screen.queryByTestId('widget-config-preview-stale')).toBeNull();
    expect(screen.getByTestId('widget-config-preview-refresh').hasAttribute('disabled')).toBe(false);
  }, 20000);
});
