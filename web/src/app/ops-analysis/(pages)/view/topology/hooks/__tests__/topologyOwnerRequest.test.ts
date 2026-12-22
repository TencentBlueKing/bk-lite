// @vitest-environment jsdom

import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { TopologyNodeData } from '@/app/ops-analysis/types/topology';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { ValueConfig } from '@/app/ops-analysis/types/dashBoard';

const testState = vi.hoisted(() => ({
  fetchWidgetData: vi.fn(),
  fetchCompareData: vi.fn(),
  getSourceDataByApiId: vi.fn(),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/ops-analysis/api/topology', () => ({
  useTopologyApi: () => ({
    saveTopology: vi.fn(),
    getTopologyDetail: vi.fn(),
  }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getSourceDataByApiId: testState.getSourceDataByApiId,
  }),
  withRuntimeSourceDataErrorSuppression: <T,>(fn: T) => fn,
}));

vi.mock('@/app/ops-analysis/utils/widgetDataTransform', async () => {
  const actual = await vi.importActual<
    typeof import('@/app/ops-analysis/utils/widgetDataTransform')
      >('@/app/ops-analysis/utils/widgetDataTransform');
  return {
    ...actual,
    fetchWidgetData: (...args: unknown[]) => testState.fetchWidgetData(...args),
  };
});

vi.mock('@/app/ops-analysis/utils/compareQuery', async () => {
  const actual = await vi.importActual<
    typeof import('@/app/ops-analysis/utils/compareQuery')
      >('@/app/ops-analysis/utils/compareQuery');
  return {
    ...actual,
    fetchCompareData: (...args: unknown[]) => testState.fetchCompareData(...args),
  };
});

vi.mock('../../utils/singleValueNodeError', () => ({
  clearSingleValueFetchError: vi.fn(),
  resetSingleValueFetchErrorVisual: vi.fn(),
  showSingleValueFetchError: vi.fn(
    (node: { getData: () => Record<string, unknown>; setData: (next: Record<string, unknown>) => void }, errorMessage: string) => {
      node.setData({
        ...node.getData(),
        isLoading: false,
        hasError: true,
        fetchError: true,
        errorMessage,
      });
    },
  ),
  SINGLE_VALUE_ERROR_PLACEHOLDER: '--',
}));

vi.mock('../../utils/topologyUtils', async () => {
  const actual = await vi.importActual<
    typeof import('../../utils/topologyUtils')
      >('../../utils/topologyUtils');
  return {
    ...actual,
    adjustSingleValueNodeSize: vi.fn(),
  };
});

vi.mock('../../utils/registerNode', () => ({
  createNodeByType: vi.fn(),
  updateNodeAttributes: vi.fn(),
}));

import { createNodeByType, updateNodeAttributes } from '../../utils/registerNode';
import { useNodeRequests } from '../useNodeRequests';
import { useGraphData } from '../useGraphData';
import { useGraphNodeOperations } from '../useGraphNodeOperations';

const chartValueConfig: ValueConfig = {
  dataSource: 7,
  chartType: 'pie',
};

const singleValueNode: TopologyNodeData = {
  id: 'sv-1',
  type: 'single-value',
  name: 'cpu',
  valueConfig: {
    dataSource: 7,
    selectedFields: ['cpu'],
  },
};

const createFakeNode = (initial: Record<string, unknown> = {}) => {
  let data: Record<string, unknown> = { ...initial };
  return {
    getData: () => data,
    setData: (next: Record<string, unknown>) => {
      data = { ...next };
    },
    setAttrByPath: vi.fn(),
    isNode: () => true,
  };
};

const createFakeGraph = (nodes: Record<string, ReturnType<typeof createFakeNode>>) => ({
  getCellById: (id: string) => nodes[id] ?? null,
});

afterEach(() => {
  testState.fetchWidgetData.mockReset();
  testState.fetchCompareData.mockReset();
  testState.getSourceDataByApiId.mockReset();
  vi.mocked(updateNodeAttributes).mockReset();
  vi.mocked(createNodeByType).mockReset();
});

describe('topology node requests', () => {
  it('keeps the newer request cancelable when the old one finishes and separates node types', async () => {
    const { result, unmount } = renderHook(() => ({
      chart: useNodeRequests(),
      single: useNodeRequests(),
    }));
    const { chart, single } = result.current;
    const first = chart.beginNodeRequest('a', false)!;
    const second = chart.beginNodeRequest('a', false)!;
    const other = single.beginNodeRequest('a', false)!;
    expect(first.signal.aborted).toBe(true);
    first.finish();
    expect(second.isCurrent()).toBe(true);
    expect(chart.beginNodeRequest('a', true)).toBeNull();
    chart.abortInflightRequests();
    expect(second.signal.aborted).toBe(true);
    expect(second.isCurrent()).toBe(false);
    expect(other.signal.aborted).toBe(false);
    second.finish();
    unmount();
    await Promise.resolve();
    expect(other.signal.aborted).toBe(true);
    other.finish();
  });
});

describe('topology node refresh', () => {
  it('adds the chart at the confirmed drop position without querying before filter sync', async () => {
    const graph = { addNode: vi.fn(() => ({ id: 'chart-1' })) };
    const { result } = renderHook(() => useGraphNodeOperations({
      graphInstance: graph as never, state: { editingNodeData: null } as never, handleSave: vi.fn(),
    }));
    const position = { x: 123, y: 456 };
    const added = await result.current.handleAddChartNode({ name: 'cpu', ...chartValueConfig }, position);
    expect(added?.nodeId).toBe('chart-1');
    expect(createNodeByType).toHaveBeenCalledWith(expect.objectContaining({ position, type: 'chart' }));
    expect(testState.fetchWidgetData).not.toHaveBeenCalled();
  });

  it('refreshes single values before charts and only uses their catalog after initialization', async () => {
    const single = createFakeNode({ ...singleValueNode });
    const chart = { ...createFakeNode({ type: 'chart', valueConfig: chartValueConfig }), id: 'chart-1' };
    const graph = {
      ...createFakeGraph({ 'sv-1': single, 'chart-1': chart }),
      getNodes: () => [chart, single],
    };
    const dataSource = { id: 7, name: 'test', params: [] } as DatasourceItem;
    const query = { definitions: [], dataSources: [dataSource], appliedValues: {}, namespaceId: 11 };
    testState.fetchCompareData.mockResolvedValue({ currentData: { cpu: 42 } });
    testState.fetchWidgetData.mockResolvedValue([{ cpu: 42 }]);
    const { result } = renderHook(() => useGraphNodeOperations({
      graphInstance: graph as never, state: {} as never, handleSave: vi.fn(),
    }));
    await act(async () => result.current.refreshDataNodes({ ...query, phase: 'initial' }));
    expect(testState.fetchCompareData).toHaveBeenCalledBefore(testState.fetchWidgetData);
    expect(testState.fetchCompareData.mock.calls[0][0].dataSource).toEqual({ params: [] });
    expect(testState.fetchWidgetData.mock.calls[0][0].dataSource).toBe(dataSource);

    await act(async () => result.current.refreshDataNodes({
      ...query,
      phase: 'refresh',
      shouldRefreshNode: (node) => node.type === 'single-value',
    }));
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(1);
    expect(testState.fetchCompareData.mock.calls[1][0].dataSource).toBe(dataSource);
    expect(testState.fetchCompareData.mock.calls[1][0].extraParams).toEqual({ namespace_id: 11 });
  });
});

describe('topology chart node owner requests', () => {
  it('skips a silent tick while a manual chart request is in flight and still accepts the manual success', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    let resolveManual: ((value: unknown) => void) | undefined;
    testState.fetchWidgetData.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveManual = resolve;
        }),
    );

    const { result } = renderHook(() =>
      useGraphData(graph as never, vi.fn()),
    );

    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(1);

    await act(async () => {
      await result.current.loadChartNodeData('chart-1', chartValueConfig, undefined, undefined, undefined, undefined, undefined, {
        silent: true,
      });
    });
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveManual?.({ name: 'Manual' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Manual' });
    expect(node.getData().hasError).toBe(false);
  });

  it('skips a silent tick while a manual chart request is in flight and still records the manual error', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    let rejectManual: ((reason?: unknown) => void) | undefined;
    testState.fetchWidgetData.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectManual = reject;
        }),
    );

    const { result } = renderHook(() =>
      useGraphData(graph as never, vi.fn()),
    );

    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();

    await act(async () => {
      await result.current.loadChartNodeData('chart-1', chartValueConfig, undefined, undefined, undefined, undefined, undefined, {
        silent: true,
      });
    });
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(1);

    await act(async () => {
      rejectManual?.(new Error('manual failed'));
      await Promise.resolve();
    });
    expect(node.getData().rawData).toBeNull();
    expect(node.getData().hasError).toBe(true);
  });

  it('lets a manual chart request become latest while a silent request is in flight', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    let resolveSilent: ((value: unknown) => void) | undefined;
    let resolveManual: ((value: unknown) => void) | undefined;
    testState.fetchWidgetData
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSilent = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveManual = resolve;
          }),
      );

    const { result } = renderHook(() =>
      useGraphData(graph as never, vi.fn()),
    );

    void result.current.loadChartNodeData(
      'chart-1',
      chartValueConfig,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      { silent: true },
    );
    await Promise.resolve();

    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveSilent?.({ name: 'Stale' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'A' });

    await act(async () => {
      resolveManual?.({ name: 'Latest' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Latest' });
  });

  it('skips the next periodic tick when an older silent chart request is still in flight after a newer manual completes', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    let resolveSilent: ((value: unknown) => void) | undefined;
    let resolveManual: ((value: unknown) => void) | undefined;
    testState.fetchWidgetData
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSilent = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveManual = resolve;
          }),
      );

    const { result } = renderHook(() =>
      useGraphData(graph as never, vi.fn()),
    );

    void result.current.loadChartNodeData(
      'chart-1',
      chartValueConfig,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      { silent: true },
    );
    await Promise.resolve();
    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveManual?.({ name: 'Latest' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Latest' });

    await act(async () => {
      await result.current.loadChartNodeData(
        'chart-1',
        chartValueConfig,
        undefined,
        undefined,
        undefined,
        undefined,
        undefined,
        { silent: true },
      );
    });
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveSilent?.({ name: 'Stale' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Latest' });
  });

  it('skips a visibility tick when an older manual chart request is still in flight after a newer manual completes', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    let resolveOlder: ((value: unknown) => void) | undefined;
    let resolveNewer: ((value: unknown) => void) | undefined;
    testState.fetchWidgetData
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveOlder = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveNewer = resolve;
          }),
      );

    const { result } = renderHook(() =>
      useGraphData(graph as never, vi.fn()),
    );

    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();
    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await Promise.resolve();
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveNewer?.({ name: 'Latest' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Latest' });

    await act(async () => {
      await result.current.loadChartNodeData(
        'chart-1',
        chartValueConfig,
        undefined,
        undefined,
        undefined,
        undefined,
        undefined,
        { silent: true },
      );
    });
    expect(testState.fetchWidgetData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveOlder?.({ name: 'Stale' });
      await Promise.resolve();
    });
    expect(node.getData().rawData).toEqual({ name: 'Latest' });
  });

  it('aborts the in-flight chart query when the canvas drops it and does not mark an error', async () => {
    const node = createFakeNode({ type: 'chart', rawData: { name: 'A' } });
    const graph = createFakeGraph({ 'chart-1': node });
    const signals: AbortSignal[] = [];
    testState.getSourceDataByApiId.mockImplementation((_id: number, _params: unknown, signal?: AbortSignal) => {
      if (signal) signals.push(signal);
      return new Promise(() => {});
    });
    testState.fetchWidgetData.mockImplementation(async (input: {
      getSourceDataByApiId: (id: number, params?: unknown) => Promise<{ data: unknown }>;
    }) => {
      await input.getSourceDataByApiId(1, {});
      return { name: 'late' };
    });

    const { result } = renderHook(() => useGraphData(graph as never, vi.fn()));
    void result.current.loadChartNodeData('chart-1', chartValueConfig);
    await waitFor(() => expect(signals).toHaveLength(1));

    act(() => {
      result.current.abortInflightChartRequests();
    });

    expect(signals[0]?.aborted).toBe(true);
    await act(async () => {
      await Promise.resolve();
    });
    expect(node.getData().hasError).not.toBe(true);
    expect(node.getData().rawData).toEqual({ name: 'A' });
  });
});

describe('topology single-value node owner requests', () => {
  const dummyState = {} as never;

  it('shows which parameter is missing before either node can issue a query', async () => {
    const chart = createFakeNode({ type: 'chart' });
    const single = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'chart-1': chart, 'sv-1': single });
    const dataSourceParams = [
      { name: 'host', alias_name: '主机', type: 'string', filterType: 'params', required: true, value: ' ' },
    ] as ValueConfig['dataSourceParams'];
    const { result } = renderHook(() =>
      useGraphNodeOperations({ graphInstance: graph as never, state: dummyState, handleSave: vi.fn() }),
    );
    const chartHook = renderHook(() => useGraphData(graph as never, vi.fn()));
    await act(async () => {
      await result.current.updateSingleNodeData({
        ...singleValueNode, valueConfig: { ...singleValueNode.valueConfig, dataSourceParams },
      });
      await chartHook.result.current.loadChartNodeData('chart-1', { ...chartValueConfig, dataSourceParams });
    });
    expect(testState.fetchCompareData).not.toHaveBeenCalled();
    expect(testState.fetchWidgetData).not.toHaveBeenCalled();
    for (const node of [chart, single]) {
      expect(node.getData()).toMatchObject({
        isLoading: false, errorMessage: 'dataSource.missingRequiredParams',
      });
    }
  });

  it('skips a silent tick while a manual single-value request is in flight and still accepts the manual success', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    let resolveManual: ((value: unknown) => void) | undefined;
    testState.fetchCompareData.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveManual = resolve;
        }),
    );

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: dummyState,
        handleSave: vi.fn(),
      }),
    );

    void result.current.updateSingleNodeData(singleValueNode);
    await Promise.resolve();
    expect(testState.fetchCompareData).toHaveBeenCalledTimes(1);

    await act(async () => {
      await result.current.updateSingleNodeData(singleValueNode, undefined, undefined, undefined, {
        silent: true,
      });
    });
    expect(testState.fetchCompareData).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveManual?.({ currentData: { cpu: 42 }, baselineData: null });
      await Promise.resolve();
    });
    expect(node.setAttrByPath).toHaveBeenCalledWith('label/text', '42');
    expect(node.getData().hasError).toBe(false);
  });

  it('skips a silent tick while a manual single-value request is in flight and still records the manual error', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    let rejectManual: ((reason?: unknown) => void) | undefined;
    testState.fetchCompareData.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectManual = reject;
        }),
    );

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: dummyState,
        handleSave: vi.fn(),
      }),
    );

    void result.current.updateSingleNodeData(singleValueNode);
    await Promise.resolve();

    await act(async () => {
      await result.current.updateSingleNodeData(singleValueNode, undefined, undefined, undefined, {
        silent: true,
      });
    });
    expect(testState.fetchCompareData).toHaveBeenCalledTimes(1);

    await act(async () => {
      rejectManual?.(new Error('manual failed'));
      await Promise.resolve();
    });
    expect(node.getData().hasError).toBe(true);
    expect(node.getData().fetchError).toBe(true);
    expect(node.getData().errorMessage).toBe('manual failed');
  });

  it('lets a manual single-value request become latest while a silent request is in flight', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    let resolveSilent: ((value: unknown) => void) | undefined;
    let resolveManual: ((value: unknown) => void) | undefined;
    testState.fetchCompareData
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSilent = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveManual = resolve;
          }),
      );

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: dummyState,
        handleSave: vi.fn(),
      }),
    );

    void result.current.updateSingleNodeData(singleValueNode, undefined, undefined, undefined, {
      silent: true,
    });
    await Promise.resolve();

    void result.current.updateSingleNodeData(singleValueNode);
    await Promise.resolve();
    expect(testState.fetchCompareData).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveSilent?.({ currentData: { cpu: 1 }, baselineData: null });
      await Promise.resolve();
    });
    expect(node.setAttrByPath).not.toHaveBeenCalledWith('label/text', '1');

    await act(async () => {
      resolveManual?.({ currentData: { cpu: 9 }, baselineData: null });
      await Promise.resolve();
    });
    expect(node.setAttrByPath).toHaveBeenCalledWith('label/text', '9');
  });

  it('keeps numeric compare mode after editing a node that previously used percent', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    testState.fetchCompareData.mockResolvedValue({
      currentData: { cpu: 42 },
      baselineData: { cpu: 40 },
    });

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: {
          editingNodeData: {
            ...singleValueNode,
            valueConfig: {
              ...singleValueNode.valueConfig,
              compare: true,
              compareMode: 'percent',
              filterBindings: { time: 'range' },
            },
          },
          setNodeEditVisible: vi.fn(),
          setEditingNodeData: vi.fn(),
        } as never,
        handleSave: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleNodeUpdate({
        name: 'cpu',
        compare: true,
        compareMode: 'value',
        selectedFields: ['cpu'],
        dataSource: 7,
      });
    });

    expect(updateNodeAttributes).toHaveBeenCalledWith(
      node,
      expect.objectContaining({
        valueConfig: expect.objectContaining({
          compare: true,
          compareMode: 'value',
          filterBindings: { time: 'range' },
        }),
      }),
    );

    await waitFor(() => {
      expect(node.setAttrByPath).toHaveBeenCalledWith(
        'label/text',
        expect.stringMatching(/↑2(?!\.)/),
      );
    });
    const label = vi.mocked(node.setAttrByPath).mock.calls
      .filter((call) => call[0] === 'label/text')
      .at(-1)?.[1];
    expect(String(label)).not.toContain('%');
  });

  it('keeps the previous compare mode when period compare is turned off', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    testState.fetchCompareData.mockResolvedValue({
      currentData: { cpu: 42 },
      baselineData: { cpu: 40 },
    });

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: {
          editingNodeData: {
            ...singleValueNode,
            valueConfig: {
              ...singleValueNode.valueConfig,
              compare: true,
              compareMode: 'value',
            },
          },
          setNodeEditVisible: vi.fn(),
          setEditingNodeData: vi.fn(),
        } as never,
        handleSave: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleNodeUpdate({
        name: 'cpu',
        compare: false,
        selectedFields: ['cpu'],
        dataSource: 7,
      });
    });

    expect(updateNodeAttributes).toHaveBeenCalledWith(
      node,
      expect.objectContaining({
        valueConfig: expect.objectContaining({
          compare: false,
          compareMode: 'value',
        }),
      }),
    );
  });

  it('aborts an in-flight single-value query without showing a fetch error', async () => {
    const node = createFakeNode({ type: 'single-value' });
    const graph = createFakeGraph({ 'sv-1': node });
    const signals: AbortSignal[] = [];
    testState.getSourceDataByApiId.mockImplementation((_id: number, _params: unknown, signal?: AbortSignal) => {
      if (signal) signals.push(signal);
      return new Promise(() => {});
    });
    testState.fetchCompareData.mockImplementation(async (input: {
      getSourceDataByApiId: (id: number, params?: unknown) => Promise<unknown>;
    }) => {
      await input.getSourceDataByApiId(7, { current: true });
      return { currentData: { cpu: 1 }, baselineData: null };
    });

    const { result } = renderHook(() =>
      useGraphNodeOperations({
        graphInstance: graph as never,
        state: dummyState,
        handleSave: vi.fn(),
      }),
    );

    void result.current.updateSingleNodeData(singleValueNode);
    await waitFor(() => expect(signals).toHaveLength(1));
    act(() => {
      result.current.abortInflightSingleValueRequests();
    });
    expect(signals[0]?.aborted).toBe(true);
    await act(async () => {
      await Promise.resolve();
    });
    expect(node.getData().hasError).not.toBe(true);
    expect(node.getData().fetchError).not.toBe(true);
  });
});
