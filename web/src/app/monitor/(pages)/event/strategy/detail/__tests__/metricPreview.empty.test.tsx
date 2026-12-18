import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { MetricItem } from '@/app/monitor/types';
import { createMetricRow } from '../formulaExpressionUtils';
import MetricPreview from '../metricPreview';

const { getInstanceList, previewMonitorPolicy } = vi.hoisted(() => ({
  getInstanceList: vi.fn(),
  previewMonitorPolicy: vi.fn()
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    getInstanceList
  })
}));

vi.mock('@/app/monitor/api/event', () => ({
  default: () => ({
    previewMonitorPolicy
  })
}));

vi.mock('@/app/monitor/components/charts/lineChart', () => ({
  default: () => <div data-testid="line-chart" />
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) => {
      if (key === 'monitor.events.metricPreview') return '指标预览';
      if (key === 'monitor.asset') return '资产';
      return fallback || key;
    }
  })
}));

const successRate = {
  id: 7,
  metric_group: 3,
  metric_object: 1,
  name: 'http_node_success_rate',
  type: 'gauge',
  display_name: '单点成功率',
  dimensions: [],
  unit: 'percent',
  query: 'avg(probe_http_success)'
} as MetricItem;

const renderPreview = (
  override: Partial<React.ComponentProps<typeof MetricPreview>> = {}
) =>
  render(
    <MetricPreview
      monitorObjId="website"
      source={{ type: 'instance', values: ['web-1', 'web-2'] }}
      metric="http_node_success_rate"
      metrics={[successRate]}
      groupBy={['instance_id']}
      groupAlgorithm="max"
      conditions={[]}
      period={5}
      periodUnit="min"
      algorithm="last_over_time"
      threshold={[]}
      compareMode="absolute"
      metricRows={[
        createMetricRow(0, {
          metricId: 7,
          metricName: 'http_node_success_rate',
          groupBy: ['instance_id', 'agent_id'],
          groupAlgorithm: 'avg'
        })
      ]}
      metricExpressionMode="metric"
      resultName=""
      expression=""
      {...override}
    />
  );

afterEach(() => {
  cleanup();
  getInstanceList.mockReset();
  previewMonitorPolicy.mockReset();
});

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  });
  getInstanceList.mockResolvedValue({
    results: [
      { instance_id: 'web-1', instance_name: '第一台' },
      { instance_id: 'web-2', instance_name: '第二台' }
    ]
  });
  previewMonitorPolicy.mockResolvedValue({
    data: { data: { result: [] } }
  });
});

describe('策略组指标预览', () => {
  it('用这条规则的汇聚和分组预览，默认第一台实例，没有点时用共享空态', async () => {
    const user = userEvent.setup();
    renderPreview();

    expect(await screen.findByText('第一台')).toBeTruthy();
    await waitFor(() => {
      expect(previewMonitorPolicy).toHaveBeenCalled();
    });
    const firstPayload = previewMonitorPolicy.mock.calls.at(-1)?.[0];
    expect(firstPayload.query_condition.metric_id).toBe(7);
    expect(firstPayload.period).toEqual({ type: 'min', value: 5 });
    expect(firstPayload.algorithm).toBe('last_over_time');
    expect(firstPayload.group_algorithm).toBe('avg');
    expect(firstPayload.group_by).toEqual(['instance_id', 'agent_id']);
    expect(firstPayload.preview.instance_id).toBe('web-1');
    await waitFor(() => {
      expect(document.querySelector('.ant-empty')).toBeTruthy();
    });
    expect(screen.queryByTestId('line-chart')).toBeNull();

    await user.click(screen.getByText('第一台'));
    await user.click(await screen.findByText('第二台'));
    await waitFor(() => {
      const latest = previewMonitorPolicy.mock.calls.at(-1)?.[0];
      expect(latest.preview.instance_id).toBe('web-2');
    });
  });

  it('指标没对上目录时不发预览请求', async () => {
    renderPreview({ metrics: [] });
    expect(await screen.findByText('指标不存在或尚未加载')).toBeTruthy();
    expect(previewMonitorPolicy).not.toHaveBeenCalled();
  });

  it('目录还在加载时不先报指标不存在', async () => {
    renderPreview({ metrics: [], metricsLoading: true });
    expect(await screen.findByText('第一台')).toBeTruthy();
    expect(screen.queryByText('指标不存在或尚未加载')).toBeNull();
    expect(previewMonitorPolicy).not.toHaveBeenCalled();
  });

  it('策略组没有实例时预览卡仍在，详情还没回来时不显示这句话', async () => {
    const { rerender } = renderPreview({
      source: { type: '', values: [] },
      emptyScopeMessage: '策略组还没有实例，无法预览'
    });
    expect(screen.queryByText('策略组还没有实例，无法预览')).toBeNull();

    rerender(
      <MetricPreview
        monitorObjId="website"
        source={{ type: 'instance', values: [] }}
        metric="http_node_success_rate"
        metrics={[successRate]}
        groupBy={['instance_id']}
        groupAlgorithm="avg"
        conditions={[]}
        period={5}
        periodUnit="min"
        algorithm="last_over_time"
        threshold={[]}
        compareMode="absolute"
        metricRows={[
          createMetricRow(0, {
            metricId: 7,
            metricName: 'http_node_success_rate',
            groupBy: ['instance_id', 'agent_id'],
            groupAlgorithm: 'avg'
          })
        ]}
        metricExpressionMode="metric"
        resultName=""
        expression=""
        emptyScopeMessage="策略组还没有实例，无法预览"
      />
    );

    expect(await screen.findByText('指标预览')).toBeTruthy();
    expect(screen.getByText('策略组还没有实例，无法预览')).toBeTruthy();
    expect(screen.queryByText('第一台')).toBeNull();
    expect(previewMonitorPolicy).not.toHaveBeenCalled();
  });
});
