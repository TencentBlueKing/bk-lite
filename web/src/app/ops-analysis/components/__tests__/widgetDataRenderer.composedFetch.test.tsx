// @vitest-environment jsdom

import React, { useEffect } from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const fetchState = vi.hoisted(() => ({
  ids: [] as number[],
  namespaceIds: [] as Array<number | undefined>,
  failId: 0,
  lookupStatus: 'success' as 'idle' | 'loading' | 'success' | 'error',
  dataSources: [] as Array<{
    id: number;
    hasAuth?: boolean;
    params?: Array<Record<string, unknown>>;
    namespaces?: number[];
    field_schema?: Array<{ key: string; title: string; value_type: string }>;
  }>,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => ({
    canvasDataSourceLookupStatus: fetchState.lookupStatus,
    dataSources: fetchState.dataSources,
  }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', async () => {
  const actual = await vi.importActual<typeof import('@/app/ops-analysis/api/dataSource')>(
    '@/app/ops-analysis/api/dataSource',
  );
  return {
    ...actual,
    useDataSourceApi: () => ({
      getSourceDataByApiId: vi.fn(async () => ({ data: [] })),
      getDataSourceList: vi.fn(),
    }),
  };
});

vi.mock('@/app/ops-analysis/hooks/useParamInputOptions', () => ({
  useParamInputOptions: () => ({ status: 'idle', options: [] }),
}));

vi.mock('@/app/ops-analysis/utils/compareQuery', async () => {
  const actual = await vi.importActual<typeof import('@/app/ops-analysis/utils/compareQuery')>(
    '@/app/ops-analysis/utils/compareQuery',
  );
  return {
    ...actual,
    fetchCompareData: async ({ dataSourceId, extraParams }: {
      dataSourceId: number;
      extraParams?: { namespace_id?: number };
    }) => {
      fetchState.ids.push(dataSourceId);
      fetchState.namespaceIds.push(extraParams?.namespace_id);
      if (dataSourceId === fetchState.failId) {
        throw new Error('source failed');
      }
      return {
        currentData: [{ day: '2026-11-16', n: dataSourceId }],
        baselineData: null,
      };
    },
  };
});

vi.mock('@/app/ops-analysis/components/widgetRegistry', () => ({
  getWidgetComponent: () => function FakeChart({
    rawData,
    loading,
    onReady,
  }: {
    rawData?: { payloads?: Array<{ failed?: boolean }> };
    loading?: boolean;
    onReady?: (hasData?: boolean) => void;
  }) {
    const payloads = rawData?.payloads;
    const hasData = Boolean(payloads?.some((item) => item && !item.failed));
    useEffect(() => {
      if (!loading) onReady?.(hasData);
    }, [hasData, loading, onReady]);
    return <div>{payloads ? 'has-payloads' : 'empty'}</div>;
  },
}));

import WidgetWrapper from '../widgetDataRenderer';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';

const composedConfig = {
  chartType: 'composedLineBar',
  sources: [
    {
      chartType: 'line',
      dataSource: 1,
      dimensionField: 'day',
      valueField: 'n',
      mergeTitle: '新建',
      x: 0,
      y: 0,
      w: 8,
      h: 4,
      groupId: null,
    },
    {
      chartType: 'bar',
      dataSource: 2,
      dimensionField: 'day',
      valueField: 'n',
      stackBars: true,
      mergeTitle: '闭环',
      x: 8,
      y: 0,
      w: 8,
      h: 6,
      groupId: null,
    },
  ],
};

const lastTerminalStatus = (onRenderStatus: ReturnType<typeof vi.fn>) => {
  const calls = onRenderStatus.mock.calls.map(
    ([result]) => result as DashboardWidgetRenderResult,
  );
  return [...calls].reverse().find((result) => result.status !== 'loading');
};

afterEach(() => {
  cleanup();
  fetchState.ids = [];
  fetchState.namespaceIds = [];
  fetchState.failId = 0;
  fetchState.lookupStatus = 'success';
  fetchState.dataSources = [];
});

describe('composed chart fetch without a top-level dataSource', () => {
  it('uses parseInt semantics for stored string source ids through readiness and fetch', async () => {
    const config = {
      ...composedConfig,
      sources: composedConfig.sources.map((source, index) => ({
        ...source,
        dataSource: index === 0 ? '1legacy' : '2',
      })),
    };
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={config}
      />,
    );

    expect(await screen.findByText('has-payloads')).toBeTruthy();
    expect(fetchState.ids.slice().sort()).toEqual([1, 2]);
  });

  it('uses the built-in namespace for sources that declare namespaces', async () => {
    fetchState.dataSources = [
      { id: 1, namespaces: [7] },
      { id: 2, namespaces: [8] },
    ];
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
        builtinNamespaceId={99}
      />,
    );

    await waitFor(() => expect(fetchState.ids).toHaveLength(2));
    expect(fetchState.namespaceIds).toEqual([99, 99]);
  });

  it('fetches both sources and draws instead of the empty state', async () => {
    const onRenderStatus = vi.fn();
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
        onRenderStatus={onRenderStatus}
      />,
    );

    expect(await screen.findByText('has-payloads')).toBeTruthy();
    expect(screen.queryByText('dashboard.noData')).toBeNull();
    expect(fetchState.ids.slice().sort()).toEqual([1, 2]);
    await waitFor(() => {
      expect(lastTerminalStatus(onRenderStatus)?.status).toBe('ready');
    });
  });

  it('draws the successful source when the other query fails', async () => {
    fetchState.failId = 2;
    const onRenderStatus = vi.fn();
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
        onRenderStatus={onRenderStatus}
      />,
    );

    expect(await screen.findByText('has-payloads')).toBeTruthy();
    await waitFor(() => {
      expect(lastTerminalStatus(onRenderStatus)?.status).toBe('ready');
    });
    expect(fetchState.ids).toContain(1);
    expect(fetchState.ids).toContain(2);
  });

  it('does not request a source the user cannot access', async () => {
    fetchState.dataSources = [
      { id: 1, hasAuth: true },
      { id: 2, hasAuth: false },
    ];
    const onRenderStatus = vi.fn();
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
        onRenderStatus={onRenderStatus}
      />,
    );

    expect(await screen.findByText('has-payloads')).toBeTruthy();
    await waitFor(() => {
      expect(fetchState.ids).toEqual([1]);
    });
    expect(fetchState.ids).not.toContain(2);
  });

  it('shows no access when both sources are forbidden', async () => {
    fetchState.dataSources = [
      { id: 1, hasAuth: false },
      { id: 2, hasAuth: false },
    ];
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
      />,
    );

    expect(await screen.findByText('common.noAuth')).toBeTruthy();
    expect(fetchState.ids).toEqual([]);
  });

  it('fetches the other source while one object switch is still loading', async () => {
    fetchState.dataSources = [
      { id: 1 },
      {
        id: 2,
        params: [{
          name: 'host',
          type: 'string',
          filterType: 'params',
          value: 'web-1',
          inputConfig: { control: 'select', componentSwitch: true },
        }],
      },
    ];
    render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
      />,
    );

    await waitFor(() => {
      expect(fetchState.ids).toEqual([1]);
    });
    expect(fetchState.ids).not.toContain(2);
  });

  it('waits for the data source catalog before requesting a switched source', async () => {
    fetchState.lookupStatus = 'loading';
    fetchState.dataSources = [
      { id: 1 },
      {
        id: 2,
        params: [{
          name: 'host',
          type: 'string',
          filterType: 'params',
          value: 'web-1',
          inputConfig: { control: 'select', componentSwitch: true },
        }],
      },
    ];
    const view = render(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
      />,
    );

    await waitFor(() => {
      expect(document.querySelector('.ant-spin')).toBeTruthy();
    });
    expect(fetchState.ids).toEqual([]);

    fetchState.lookupStatus = 'success';
    view.rerender(
      <WidgetWrapper
        dashboardId="board"
        widgetId="merged"
        chartType="composedLineBar"
        config={composedConfig}
        onRenderStatus={() => undefined}
      />,
    );

    await waitFor(() => {
      expect(fetchState.ids).toEqual([1]);
    });
    expect(fetchState.ids).not.toContain(2);
  });
});
