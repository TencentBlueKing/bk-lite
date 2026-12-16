// @vitest-environment jsdom

import React, { useEffect } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';

const testState = vi.hoisted(() => ({
  getSourceDataByApiId: vi.fn(),
  autoReady: true,
  onReady: undefined as ((hasData?: boolean) => void) | undefined,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => ({
    canvasDataSourceLookupStatus: 'ready',
    dataSources: [],
  }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', async () => {
  const actual = await vi.importActual<typeof import('@/app/ops-analysis/api/dataSource')>(
    '@/app/ops-analysis/api/dataSource',
  );
  return {
    ...actual,
    useDataSourceApi: () => ({
      getSourceDataByApiId: testState.getSourceDataByApiId,
      getDataSourceList: vi.fn(),
    }),
  };
});

vi.mock('@/app/ops-analysis/hooks/useParamInputOptions', () => ({
  useParamInputOptions: () => ({ status: 'idle', options: [] }),
}));

vi.mock('@/app/ops-analysis/components/widgetRegistry', () => ({
  getWidgetComponent: () => function FakeChart({
    loading,
    rawData,
    onReady,
  }: {
    loading?: boolean;
    rawData?: unknown;
    onReady?: (hasData?: boolean) => void;
  }) {
    useEffect(() => {
      testState.onReady = onReady;
    }, [onReady]);
    const hasData = Boolean(rawData);
    useEffect(() => {
      if (!loading && testState.autoReady) {
        onReady?.(hasData);
      }
    }, [hasData, loading, onReady]);
    return <div data-testid="fake-chart">{loading ? 'loading' : 'done'}</div>;
  },
}));

import WidgetWrapper from '../widgetDataRenderer';
import { DashboardRuntimeSchedulerProvider } from '@/app/ops-analysis/context/dashboardRuntimeScheduler';
import { useDashboardRuntimeScheduler } from '@/app/ops-analysis/context/dashboardRuntimeScheduler';

const datasource: DatasourceItem = {
  id: 42,
  created_at: '',
  updated_at: '',
  created_by: '',
  updated_by: '',
  domain: '',
  updated_by_domain: '',
  name: '折线数据源',
  source_type: 'rest_api',
  desc: '',
  params: [],
  chart_type: ['line'],
  namespaces: [],
};

const widgetConfig = {
  dataSource: datasource.id,
  chartType: 'line',
  dimensionField: 'day',
  valueField: 'n',
  filterBindings: { filterA: true },
};

const buildWidget = (props: {
  filterSearchVersion?: number;
  readinessProbeVersion?: number;
  runtimeActive?: boolean;
  onRenderStatus?: (result: DashboardWidgetRenderResult) => void;
}) => (
  <WidgetWrapper
    dashboardId="board-readiness"
    widgetId="widget-readiness"
    chartType="line"
    config={widgetConfig}
    dataSource={datasource}
    {...props}
  />
);

const lastStatus = (onRenderStatus: ReturnType<typeof vi.fn>) =>
  onRenderStatus.mock.calls.at(-1)?.[0] as DashboardWidgetRenderResult | undefined;

const SchedulerBlocker = ({ count }: { count: number }) => {
  const scheduler = useDashboardRuntimeScheduler();
  useEffect(() => {
    if (!scheduler || count === 0) return;
    Array.from({ length: count }, (_, index) => {
      void scheduler
        .schedule({
          consumerId: `blocker-${index}`,
          ownerId: `blocker-${index}`,
          physicalKey: `blocker-physical-${index}`,
          priority: { cause: 0, visibility: 0, distance: index, order: 0 },
          start: () => new Promise(() => {}),
        })
        .catch(() => undefined);
    });
  }, [count, scheduler]);
  return null;
};

const buildScheduledWidget = ({
  blockers,
  props,
}: {
  blockers: number;
  props: Parameters<typeof buildWidget>[0];
}) => (
  <DashboardRuntimeSchedulerProvider>
    <SchedulerBlocker count={blockers} />
    {buildWidget(props)}
  </DashboardRuntimeSchedulerProvider>
);

afterEach(() => {
  cleanup();
  testState.getSourceDataByApiId.mockReset();
  testState.autoReady = true;
  testState.onReady = undefined;
});

describe('WidgetWrapper PDF readiness probe', () => {
  it('does not reuse a previous request terminal status before the new request renders', async () => {
    testState.getSourceDataByApiId.mockResolvedValue({
      data: [{ day: '2026-12-01', n: 1 }],
    });
    const onRenderStatus = vi.fn();
    const { rerender } = render(
      buildWidget({ filterSearchVersion: 0, onRenderStatus }),
    );

    await waitFor(() => {
      expect(lastStatus(onRenderStatus)?.status).toBe('ready');
    });

    testState.autoReady = false;
    rerender(buildWidget({ filterSearchVersion: 1, onRenderStatus }));
    await waitFor(() => {
      expect(testState.getSourceDataByApiId).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId('fake-chart').textContent).toBe('done');
    });
    const callsBeforeProbe = onRenderStatus.mock.calls.length;

    rerender(
      buildWidget({
        filterSearchVersion: 1,
        readinessProbeVersion: 1,
        onRenderStatus,
      }),
    );

    await waitFor(() => {
      expect(onRenderStatus.mock.calls.length).toBeGreaterThan(callsBeforeProbe);
    });
    expect(lastStatus(onRenderStatus)?.status).toBe('loading');

    act(() => {
      testState.onReady?.(true);
    });
    await waitFor(() => {
      expect(lastStatus(onRenderStatus)?.status).toBe('ready');
    });

    const callsBeforeMatchedProbe = onRenderStatus.mock.calls.length;
    rerender(
      buildWidget({
        filterSearchVersion: 1,
        readinessProbeVersion: 2,
        onRenderStatus,
      }),
    );
    await waitFor(() => {
      expect(onRenderStatus.mock.calls.length).toBeGreaterThan(callsBeforeMatchedProbe);
    });
    expect(lastStatus(onRenderStatus)?.status).toBe('ready');
  });

  it('does not mark a cancelled queued request as settled for the current key', async () => {
    testState.getSourceDataByApiId.mockResolvedValue({
      data: [{ day: '2026-12-01', n: 1 }],
    });
    const onRenderStatus = vi.fn();
    const { rerender } = render(
      buildScheduledWidget({
        blockers: 0,
        props: { filterSearchVersion: 0, runtimeActive: true, onRenderStatus },
      }),
    );

    await waitFor(() => {
      expect(lastStatus(onRenderStatus)?.status).toBe('ready');
    });

    rerender(
      buildScheduledWidget({
        blockers: 6,
        props: { filterSearchVersion: 1, runtimeActive: true, onRenderStatus },
      }),
    );
    await act(async () => {
      await Promise.resolve();
    });
    expect(testState.getSourceDataByApiId).toHaveBeenCalledTimes(1);
    onRenderStatus.mockClear();

    rerender(
      buildScheduledWidget({
        blockers: 6,
        props: { filterSearchVersion: 1, runtimeActive: false, onRenderStatus },
      }),
    );
    await waitFor(() => {
      expect(lastStatus(onRenderStatus)?.status).toBe('loading');
    });

    rerender(
      buildScheduledWidget({
        blockers: 6,
        props: {
          filterSearchVersion: 1,
          runtimeActive: false,
          readinessProbeVersion: 1,
          onRenderStatus,
        },
      }),
    );
    await waitFor(() => {
      expect(lastStatus(onRenderStatus)?.status).toBe('loading');
    });
    expect(
      onRenderStatus.mock.calls.some(
        ([result]) => (result as DashboardWidgetRenderResult).status === 'ready',
      ),
    ).toBe(false);
    expect(testState.getSourceDataByApiId).toHaveBeenCalledTimes(1);
  });
});
