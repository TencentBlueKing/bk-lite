// @vitest-environment jsdom

import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DataSourceLookupStatus } from '@/app/ops-analysis/utils/widgetRequestVersion';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';

const testState = vi.hoisted(() => ({
  query: vi.fn(),
  lookupStatus: 'error' as DataSourceLookupStatus,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, args?: { label: string }) =>
      args?.label && fallback ? fallback.replace('{label}', args.label) : key,
  }),
}));

vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => ({
    canvasDataSourceLookupStatus: testState.lookupStatus,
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
      getSourceDataByApiId: testState.query,
      getDataSourceList: vi.fn(),
    }),
  };
});

vi.mock('@/app/ops-analysis/hooks/useParamInputOptions', () => ({
  useParamInputOptions: () => ({ status: 'idle', options: [] }),
}));

vi.mock('@/app/ops-analysis/components/widgetRegistry', () => ({
  getWidgetComponent: () => function FakeChart() {
    return <div data-testid="chart-renderer" />;
  },
}));

import WidgetWrapper from '../widgetDataRenderer';

afterEach(() => {
  cleanup();
  testState.lookupStatus = 'error';
});

describe('WidgetWrapper canvas data source lookup', () => {
  it('blocks initial load and reload on a cleared linked value and recovers on apply', async () => {
    testState.lookupStatus = 'success';
    testState.query.mockResolvedValue({ data: [{ value: 10 }] });
    const param = { name: 'host', type: 'string', alias_name: '主机', filterType: 'filter', value: 'old' } as const;
    const widget = (host: string | null, reloadVersion: string) => (
      <WidgetWrapper
        widgetId="test"
        chartType="line"
        config={{ dataSource: 7, dataSourceParams: [param], filterBindings: { host__string: true } }}
        dataSource={{ id: 7, params: [{ ...param, required: true }] } as never}
        filterDefinitions={[{ id: 'host__string', type: 'string', key: 'host', name: '主机', enabled: true, order: 0 }]}
        unifiedFilterValues={{ host__string: host }}
        reloadVersion={reloadVersion}
        runtimeActive
      />
    );
    const { rerender } = render(widget(null, '1'));
    expect(await screen.findByText('请选择主机')).toBeTruthy();
    rerender(widget('  ', '2'));
    expect(testState.query).not.toHaveBeenCalled();
    rerender(widget('web-02', '3'));
    await waitFor(() => expect(testState.query).toHaveBeenCalledTimes(1));
    expect(testState.query.mock.calls[0][1]).toEqual({ host: 'web-02' });
    rerender(widget(null, '4'));
    expect(await screen.findByText('请选择主机')).toBeTruthy();
    expect(testState.query).toHaveBeenCalledTimes(1);
  });

  it('shows data-source-load-error and reports failed when lookup is error', async () => {
    const onRenderStatus = vi.fn();
    render(
      <WidgetWrapper
        dashboardId="dashboard-1"
        widgetId="w-chart"
        chartType="line"
        config={{ dataSource: 7 }}
        onRenderStatus={onRenderStatus}
      />,
    );

    expect(await screen.findByText('dashboard.dataSourceLoadFailed')).toBeTruthy();
    await waitFor(() => {
      const last = onRenderStatus.mock.calls.at(-1)?.[0] as DashboardWidgetRenderResult;
      expect(last).toEqual({
        widgetId: 'w-chart',
        status: 'failed',
        error: 'dashboard.dataFetchFailed',
        errorCode: 'datasource_missing',
      });
    });
  });
});
