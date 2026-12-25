import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { MetricSeriesBase } from '../../../shared/types';
import type { StatCardProps, TrendChartPanelProps } from '../../../shared/widgets';
import { ClassicMetricCard, ClassicTrendPanel } from '../database-classic-panels';
import { palette } from '../metric-config';

const rendered = vi.hoisted(() => ({
  trend: vi.fn<(props: TrendChartPanelProps) => null>(() => null),
  card: vi.fn<(props: StatCardProps) => null>(() => null)
}));

vi.mock('../../../shared/widgets', () => ({
  TitleWithGuide: () => null,
  TrendChartPanel: rendered.trend,
  StatCard: rendered.card
}));

const sample = (name: string, value: number): MetricSeriesBase => ({
  name, display_name: name, description: name, query: name, color: palette.blue,
  unit: 'counts', loadState: 'success', viewData: [{ time: 1, value1: value }]
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('数据库经典看板', () => {
  it('以图例顺序合并同一时刻的值，其他指标更新时沿用原曲线', () => {
    const memory = sample('memory', 2);
    const props = {
      title: '内存', guide: [], styles: {}, unit: 'bytes' as const, fallback: memory,
      series: [{ name: 'memory', factor: 1024 ** 2 }, { name: 'limit' }] as const,
      legends: [{ label: '已用', color: palette.blue }, { label: '上限', color: palette.gray }]
    };
    const limit = sample('limit', 20);
    const view = (map: Record<string, MetricSeriesBase>) => (
      <ClassicTrendPanel {...props} metricMap={map} />
    );
    const { rerender } = render(view({ limit, memory }));
    const data = rendered.trend.mock.lastCall![0].data;
    expect(data).toMatchObject([{ time: 1, value1: 2097152, value2: 20, title: '已用' }]);
    expect(memory.viewData[0].value1).toBe(2);
    rerender(view({ memory, limit, another: sample('another', 5) }));
    expect(rendered.trend.mock.lastCall![0].data).toBe(data);
    rerender(view({ memory, limit: sample('limit', 25) }));
    expect(rendered.trend.mock.lastCall![0].data[0].value2).toBe(25);
  });

  it('有样本时计算环比，失败时保留错误态，空数据不显示环比', () => {
    const current = sample('qps', 15);
    const view = (qps: MetricSeriesBase | undefined) => (
      <ClassicMetricCard
        title="QPS" guide={[]} styles={{}} icon={null} color={palette.blue}
        metricName="qps" displayUnit="cps" metricMap={{ qps }}
        previousMetricMap={{ qps: sample('qps', 10) }}
      />
    );
    const { rerender } = render(view(current));
    expect(rendered.card.mock.lastCall![0].compare).toEqual({ direction: 'up', value: '50.0%' });
    rerender(view({ ...current, loadState: 'error' }));
    expect(rendered.card.mock.lastCall![0]).toMatchObject({ value: '--', unit: '', noDataType: 'error', compare: null });
    rerender(view(undefined));
    expect(rendered.card.mock.lastCall![0]).toMatchObject({ value: '--', unit: '', noDataType: 'empty', compare: null });
  });
});
