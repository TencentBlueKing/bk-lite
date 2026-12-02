// @vitest-environment jsdom

import React, { useEffect } from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const fetchState = vi.hoisted(() => ({
  ids: [] as number[],
  failId: 0,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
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
    fetchCompareData: async ({ dataSourceId }: { dataSourceId: number }) => {
      fetchState.ids.push(dataSourceId);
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
  fetchState.failId = 0;
});

describe('composed chart fetch without a top-level dataSource', () => {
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
});
