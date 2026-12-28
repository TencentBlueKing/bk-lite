import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useTableConfig } from '../useTableConfig';
import type { DisplayColumnRow } from '../../utils/columnProbing';
import { buildWidgetSubmitConfig } from '../../utils/submitConfig';
import { processDataSourceFormParamsForSubmit } from '@/app/ops-analysis/utils/dataSourceFormParams';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';

const styledColumn: DisplayColumnRow = {
  id: 'status-column',
  key: 'status',
  title: 'status',
  visible: true,
  order: 0,
  cellType: 'colorBackground',
  valueMappings: [
    {
      type: 'value',
      value: 'failed',
      result: { text: '失败', color: '#fd666d' },
    },
  ],
  cellThresholdColors: [{ value: '80', color: '#fd666d' }],
};

const otherColumn: DisplayColumnRow = {
  id: 'host-column',
  key: 'host',
  title: '主机',
  visible: true,
  order: 1,
  cellType: 'text',
  valueMappings: [
    { type: 'value', value: 'node-1', result: { text: '节点 1' } },
  ],
};

const renderTableConfig = (onEdit?: () => void) =>
  renderHook(() =>
    useTableConfig({
      form: { getFieldValue: vi.fn() } as never,
      markConfigEdit: (action) => (...args) => {
        onEdit?.();
        action(...args);
      },
      chartType: 'table',
      selectedDataSource: undefined,
      availableFields: [
        { key: 'status', title: '状态' },
        { key: 'host_name', title: '主机名' },
      ] as never,
      getSourceDataByApiId: vi.fn(),
      processFormParamsForSubmit: vi.fn(),
      t: (key) => key,
    }),
  );

describe('useTableConfig column field changes', () => {
  it('仅用户操作记录编辑，尾插保留现有顺序，行间插入和拖拽重新编号', () => {
    const edited = vi.fn();
    const { result } = renderTableConfig(edited);
    act(() => result.current.setDisplayColumns([{ ...styledColumn, order: 7 }]));
    expect(edited).not.toHaveBeenCalled();
    act(() => result.current.sectionActions.onAddNewDisplayColumn('data'));
    expect(result.current.displayColumns.map((column) => column.order)).toEqual([7, 1]);
    act(() => result.current.sectionActions.onAddDisplayColumn(0));
    expect(result.current.displayColumns.map((column) => column.order)).toEqual([0, 1, 2]);
    act(() => result.current.sectionActions.onDisplayColumnDragEnd([otherColumn, styledColumn]));
    expect(result.current.displayColumns.map(({ id, order }) => [id, order])).toEqual([
      [otherColumn.id, 0],
      [styledColumn.id, 1],
    ]);
    act(() => result.current.sectionActions.onDeleteDisplayColumn(otherColumn.id));
    expect(result.current.displayColumns).toEqual([styledColumn]);
    expect(edited).toHaveBeenCalledTimes(4);
    act(() => result.current.resetTableConfig());
    expect(edited).toHaveBeenCalledTimes(4);
  });

  it('clears only the changed column cell style when its key changes', () => {
    const { result } = renderTableConfig();
    act(() => result.current.setDisplayColumns([styledColumn, otherColumn]));

    act(() =>
      result.current.sectionActions.onDisplayColumnChange(
        styledColumn.id,
        'key',
        'host_name',
      ),
    );

    expect(result.current.displayColumns[0]).toEqual({
      id: 'status-column',
      key: 'host_name',
      title: '主机名',
      visible: true,
      order: 0,
    });
    expect(result.current.displayColumns[1]).toEqual(otherColumn);
  });

  it('keeps cell style when the normalized key does not change', () => {
    const { result } = renderTableConfig();
    act(() => result.current.setDisplayColumns([styledColumn]));

    act(() =>
      result.current.sectionActions.onDisplayColumnChange(styledColumn.id, 'key', 'status'),
    );

    expect(result.current.displayColumns[0]).toEqual({
      ...styledColumn,
      title: '状态',
    });
  });

  it('does not restore cleared style when the changed column is submitted', () => {
    const { result } = renderTableConfig();
    act(() => result.current.setDisplayColumns([styledColumn]));
    act(() =>
      result.current.sectionActions.onDisplayColumnChange(
        styledColumn.id,
        'key',
        'host_name',
      ),
    );

    const submitted = buildWidgetSubmitConfig({
      values: { name: '健康矩阵', chartType: 'table' },
      chartType: 'table',
      showChartThemeMode: false,
      showTableFilterFields: false,
      selectedFields: [],
      thresholdColors: [],
      filterBindings: {},
      displayColumns: result.current.displayColumns,
      filterFields: [],
      actions: [],
    });

    expect(submitted.config?.tableConfig?.columns?.[0]).toEqual({
      key: 'host_name',
      title: '主机名',
      visible: true,
      order: 0,
      columnType: undefined,
    });
  });
});

const modelParams = (): ParamItem[] => [
  {
    name: 'analysis_mode',
    alias_name: '分析方式',
    type: 'string',
    filterType: 'params',
    value: 'detail',
    inputConfig: {
      control: 'select',
      optionsSource: {
        type: 'static',
        staticItems: [
          { label: '明细', value: 'detail' },
          { label: '计数', value: 'count' },
          { label: '分布', value: 'distribution' },
        ],
      },
    },
  },
  { name: 'page', alias_name: '页码', type: 'number', filterType: 'params', value: null },
  { name: 'page_size', alias_name: '每页', type: 'number', filterType: 'params', value: null },
];

describe('useTableConfig probe requests', () => {
  it('re-probes table columns from the row and does not restore alias fields', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const { result } = renderHook(() =>
      useTableConfig({
        form: { getFieldValue: () => ({ analysis_mode: 'detail', page: 3, page_size: 50 }) } as never,
        chartType: 'bar',
        selectedDataSource: undefined,
        availableFields: [],
        getSourceDataByApiId: vi.fn(async (_id, params) => {
          calls.push(params);
          return { data: { items: [{ classification_name: '计算', model_name: '主机', model_id: 'host', instance_count: 1 }] } };
        }),
        processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
        t: (key) => key,
      }),
    );

    let probed: Array<{ key: string }> = [];
    await act(async () => {
      probed = await result.current.probeDefaultDisplayColumns(
        {
          id: 9,
          params: modelParams(),
          namespaces: [],
          field_schema: [
            { key: 'classification_name', title: '分类' },
            { key: 'name', title: '名称' },
            { key: 'value', title: '值' },
          ],
        } as never,
        { analysis_mode: 'detail', page: 3, page_size: 50 },
        'table',
      );
    });

    expect(calls[0]?.analysis_mode).toBe('detail');
    expect(calls[0]?.page).toBe(3);
    expect(calls[0]?.page_size).toBe(50);
    expect(calls[0]?.top_n).toBeUndefined();
    expect(probed.map((column) => column.key)).toEqual([
      'classification_name',
      'model_name',
      'model_id',
      'instance_count',
    ]);
  });

  it('does not change the saved mode or paging when the probe chart is not a table', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const { result } = renderHook(() =>
      useTableConfig({
        form: { getFieldValue: () => ({}) } as never,
        chartType: 'bar',
        selectedDataSource: undefined,
        availableFields: [],
        getSourceDataByApiId: vi.fn(async (_id, params) => {
          calls.push(params);
          return { data: { items: [] } };
        }),
        processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
        t: (key) => key,
      }),
    );

    await act(async () => {
      await result.current.probeDefaultDisplayColumns(
        { id: 9, params: modelParams(), namespaces: [] } as never,
        { analysis_mode: 'detail', page: 1, page_size: 20 },
        'topN',
      );
    });

    expect(calls[0]?.analysis_mode).toBe('detail');
    expect(calls[0]?.page).toBe(1);
    expect(calls[0]?.page_size).toBe(20);
  });

  it('keeps distribution paging when the probe chart is a bar', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const { result } = renderHook(() =>
      useTableConfig({
        form: { getFieldValue: () => ({}) } as never,
        chartType: 'topN',
        selectedDataSource: undefined,
        availableFields: [],
        getSourceDataByApiId: vi.fn(async (_id, params) => {
          calls.push(params);
          return { data: { items: [] } };
        }),
        processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
        t: (key) => key,
      }),
    );

    await act(async () => {
      await result.current.probeDefaultDisplayColumns(
        { id: 9, params: modelParams(), namespaces: [] } as never,
        { analysis_mode: 'distribution', page: 2, page_size: 20 },
        'bar',
      );
    });

    expect(calls[0]?.analysis_mode).toBe('distribution');
    expect(calls[0]?.page).toBe(2);
    expect(calls[0]?.page_size).toBe(20);
  });

  it('keeps the configured table page instead of forcing page 1', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const { result } = renderHook(() =>
      useTableConfig({
        form: { getFieldValue: () => ({}) } as never,
        chartType: 'table',
        selectedDataSource: undefined,
        availableFields: [],
        getSourceDataByApiId: vi.fn(async (_id, params) => {
          calls.push(params);
          return { data: { items: [] } };
        }),
        processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
        t: (key) => key,
      }),
    );

    await act(async () => {
      await result.current.probeDefaultDisplayColumns(
        { id: 9, params: modelParams(), namespaces: [] } as never,
        { analysis_mode: 'distribution', page: 4, page_size: 50 },
        'table',
      );
    });

    expect(calls[0]?.analysis_mode).toBe('distribution');
    expect(calls[0]?.page).toBe(4);
    expect(calls[0]?.page_size).toBe(50);
  });

  it('still pages a legacy source that has no analysis mode', async () => {
    const legacy: ParamItem[] = [
      { name: 'query', alias_name: '查询', type: 'string', filterType: 'params', value: 'up' },
      { name: 'page', alias_name: '页码', type: 'number', filterType: 'params', value: 2 },
      { name: 'page_size', alias_name: '每页', type: 'number', filterType: 'params', value: 15 },
    ];
    const calls: Array<Record<string, unknown>> = [];
    const { result } = renderHook(() =>
      useTableConfig({
        form: { getFieldValue: () => ({}) } as never,
        chartType: 'table',
        selectedDataSource: undefined,
        availableFields: [],
        getSourceDataByApiId: vi.fn(async (_id, params) => {
          calls.push(params);
          return { data: { items: [{ query: 'up' }] } };
        }),
        processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
        t: (key) => key,
      }),
    );

    await act(async () => {
      await result.current.probeDefaultDisplayColumns(
        { id: 3, params: legacy, namespaces: [] } as never,
        { query: 'up', page: 2, page_size: 15 },
      );
    });

    expect(calls[0]?.page).toBe(2);
    expect(calls[0]?.page_size).toBe(15);
  });
});

it('does not probe columns with a cleared linked value and respects restored independent bindings', async () => {
  const query = vi.fn(async () => ({ data: [] }));
  const source = {
    id: 8,
    params: [{ name: 'env', alias_name: '环境', type: 'string', filterType: 'filter', required: true, value: 'default' }],
  } as never;
  const { result } = renderHook(() => useTableConfig({
    form: { getFieldValue: () => ({ env: 'local' }) } as never,
    selectedDataSource: source, chartType: 'table', availableFields: [],
    processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
    filterDefinitions: [{ id: 'env__string', key: 'env', type: 'string', name: '环境', enabled: true, order: 0 }],
    unifiedFilterValues: { env__string: null },
    getSourceDataByApiId: query,
    t: (key) => key,
  }));
  await act(async () => { await result.current.sectionActions.onReProbeColumns(); });
  expect(query).not.toHaveBeenCalled();
  await result.current.probeDefaultDisplayColumns(source, { env: 'local' }, 'table', { env__string: false });
  expect(query).toHaveBeenCalledWith(8, { env: 'local' });
});

it.each(['table', 'eventTable'])('缺少必填参数切换到 %s 时保持列数组并允许补齐后探测', async (target) => {
  const query = vi.fn(async () => ({ data: [{ size: 1 }] }));
  const params = { host: '' };
  const { result } = renderHook(() => useTableConfig({
    form: { getFieldValue: () => params } as never,
    selectedDataSource: {
      id: 8, params: [{ name: 'host', alias_name: '主机', type: 'string', filterType: 'params', required: true }],
    } as never,
    chartType: 'line', availableFields: [],
    processFormParamsForSubmit: processDataSourceFormParamsForSubmit,
    getSourceDataByApiId: query, t: (key) => key,
  }));
  await act(async () => { await result.current.handleChartTypeChange(target); });
  expect(query).not.toHaveBeenCalled();
  expect(result.current.detectedDisplayColumns).toEqual([]);
  params.host = 'A';
  await act(async () => { await result.current.handleChartTypeChange(target); });
  expect(result.current.detectedDisplayColumns.map((column) => column.key)).toEqual(['size']);
});
