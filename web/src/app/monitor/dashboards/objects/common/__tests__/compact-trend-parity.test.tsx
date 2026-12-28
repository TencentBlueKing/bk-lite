import React, { type ReactNode } from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { CompactTrendSection } from '../compact-dashboard';
import { useSimpleDashboardData } from '../simple-dashboard-core';
import { TOMCAT_DASHBOARD_CONFIG } from '../../tomcat/config';
import TomcatDashboardPage from '../../tomcat/dashboard';
import OracleDashboardPage from '../../oracle/dashboard';

const state = vi.hoisted(() => ({
  charts: [] as { chart: { title: string; subtitle: string; guide: string }; legends: string[]; data: number[]; metric: string; unit: string; seriesStyles: string }[],
  onRange: vi.fn(),
  getInstanceQuery: vi.fn()
}));

vi.mock('../simple-dashboard-core', () => ({
  useSimpleDashboardData: () => ({
    summaryCards: [],
    chartPanels: state.charts,
    ringPanels: [],
    detailPanels: [],
    loading: true,
    onXRangeChange: state.onRange,
    idValues: ['node-1'],
    timeValues: { timeRange: [1, 2], originValue: null },
    isDashboardMode: true,
    loadTick: 1,
    currentInstanceInterval: 60,
    monitorObjectId: 7,
    instanceId: 8
  })
}));

vi.mock('@/app/monitor/components/metric-views', () => ({ default: () => null }));
vi.mock('../dashboard-components', async (importOriginal) => ({
  ...await importOriginal<typeof import('../dashboard-components')>(),
  DashboardShell: ({ dashboardContent }: { dashboardContent: ReactNode }) => <main>{dashboardContent}</main>,
  DashboardSectionLabel: ({ children }: { children: ReactNode }) => <h2>{children}</h2>,
  KpiSection: () => null,
  DetailPanelCard: () => null,
  useFilteredSummaryCards: () => [],
  useFilteredRingPanels: () => [],
  useFilteredDetailPanels: () => []
}));

vi.mock('../../../shared/widgets', () => ({
  TrendChartPanel: ({ title, subtitle, guide, legends, data, metric, unit, loading, seriesStyles, onXRangeChange, className, styles }: any) => (
    <button
      type="button"
      data-testid="trend"
      data-title={title}
      data-props={JSON.stringify({ subtitle, guide, legends, data, metric, unit, loading, seriesStyles, className, styles })}
      onClick={() => onXRangeChange('range')}
    >{title}</button>
  ),
  RingChartPanel: () => null,
  HorizontalBarPanel: ({ title, items, className }: any) => <article data-testid="ranking" data-items={JSON.stringify(items)} data-class={className}>{title}</article>,
  TitleWithGuide: ({ title, items, className }: any) => <span data-guide={JSON.stringify(items)} data-class={className}>{title}</span>
}));

vi.mock('next/navigation', () => {
  const params = new URLSearchParams('instance_id_keys=instance_id');
  return { useSearchParams: () => params };
});
vi.mock('@/app/monitor/api/view', () => ({ default: () => ({ getInstanceQuery: state.getInstanceQuery }) }));

const panel = (title: string) => ({
  chart: { title, subtitle: `副标题 ${title}`, guide: `说明 ${title}` },
  legends: ['系列'], data: [1, 2], metric: 'value', unit: 'percent', seriesStyles: 'line'
});

const titles = () => screen.queryAllByTestId('trend').map((item) => item.getAttribute('data-title'));
const className = (value: string | null) => value?.replace(/_[a-f0-9]{6}/g, '').replace(/_/g, '');

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  state.charts = [];
});

it('preserves Tomcat trend order, spans, props and range event', () => {
  state.charts = ['请求错误趋势', '线程池趋势', 'JVM 内存趋势', '发送流量趋势', 'MemoryPool 趋势'].map(panel);
  render(<TomcatDashboardPage />);
  expect(titles()).toEqual(state.charts.map((item) => item.chart.title));
  expect(screen.getAllByTestId('trend').map((item) => className(JSON.parse(item.getAttribute('data-props')!).className))).toEqual([
    'span6 compactTrend', 'span6 compactTrend', 'span6 compactTrend', 'span6 compactTrend', 'span4 compactTrend'
  ]);
  expect(JSON.parse(screen.getAllByTestId('trend')[0].getAttribute('data-props')!)).toMatchObject({
    subtitle: '副标题 请求错误趋势', guide: '说明 请求错误趋势', legends: ['系列'], data: [1, 2],
    metric: 'value', unit: 'percent', loading: true, seriesStyles: 'line'
  });
  fireEvent.click(screen.getAllByTestId('trend')[0]);
  expect(state.onRange).toHaveBeenCalledExactlyOnceWith('range');
});

it('preserves the compressed slots when a Tomcat trend is missing', () => {
  state.charts = ['线程池趋势', 'JVM 内存趋势', '发送流量趋势', 'MemoryPool 趋势'].map(panel);
  render(<TomcatDashboardPage />);
  expect(titles()).toEqual(['线程池趋势', 'JVM 内存趋势', '发送流量趋势', 'MemoryPool 趋势']);
  expect(screen.getAllByTestId('trend').map((item) => className(JSON.parse(item.getAttribute('data-props')!).className))).toEqual([
    'span6 compactTrend', 'span6 compactTrend', 'span6 compactTrend', 'span6 compactTrend'
  ]);
});

it('preserves Oracle compressed trends and ranking requests', async () => {
  state.charts = ['SQL 活性', 'Wait Class 概览', '内存使用'].map(panel);
  state.getInstanceQuery.mockResolvedValue({ data: { result: [] } });
  render(<OracleDashboardPage />);
  expect(titles()).toEqual(['SQL 活性', 'Wait Class 概览', '内存使用']);
  expect(screen.getAllByTestId('trend').map((item) => className(JSON.parse(item.getAttribute('data-props')!).className))).toEqual([
    'span6 compactTrend', 'span6 compactTrend', 'span6 compactTrend'
  ]);
  expect(screen.getAllByTestId('ranking').map((item) => item.textContent)).toEqual(['表空间使用率 Top', '资源限制使用率 Top']);
  expect(screen.getAllByTestId('ranking').map((item) => className(item.getAttribute('data-class')))).toEqual(['panel span6', 'panel span6']);
  await waitFor(() => expect(state.getInstanceQuery).toHaveBeenCalledTimes(2));
  expect(state.getInstanceQuery.mock.calls.map(([params]) => params)).toMatchInlineSnapshot(`
    [
      {
        "auto_convert_unit": false,
        "capability_id": "dashboard:v1:d0edd9ad",
        "collection_interval": 60,
        "detect_gaps": true,
        "end": 2,
        "instance_ids": [
          "8",
        ],
        "monitor_object_id": 7,
        "source_unit": "percent",
        "start": 1,
        "step": 60,
        "time": 2,
      },
      {
        "auto_convert_unit": false,
        "capability_id": "dashboard:v1:a06486a6",
        "collection_interval": 60,
        "detect_gaps": true,
        "end": 2,
        "instance_ids": [
          "8",
        ],
        "monitor_object_id": 7,
        "source_unit": "percent",
        "start": 1,
        "step": 60,
        "time": 2,
      },
    ]
  `);
  fireEvent.click(screen.getAllByTestId('trend')[0]);
  expect(state.onRange).toHaveBeenCalledExactlyOnceWith('range');
});

it('缺少单张趋势图只保留标题，多图缺失仍保留原网格', () => {
  function Section({ slots }: { slots: number }) {
    const dashboard = useSimpleDashboardData(TOMCAT_DASHBOARD_CONFIG);
    return (
      <CompactTrendSection
        dashboard={dashboard}
        styles={{ sectionGrid: 'grid' }}
        title="趋势"
        charts={Array.from({ length: slots }, () => undefined)}
      />
    );
  }

  const { container, rerender } = render(<Section slots={1} />);
  expect(screen.getByRole('heading').textContent).toBe('趋势');
  expect(container.querySelector('.grid')).toBeNull();
  rerender(<Section slots={2} />);
  expect(container.querySelector('.grid')).not.toBeNull();
});
