import React, { type ReactNode } from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ChartData } from '@/app/monitor/types';
import type { MetricSeries } from '../../types';
import PerformancePane from '../performance-pane';

vi.mock('../../../../shared/utils/content-i18n', () => ({
  useDashboardText: () => ({ t: (_id: string, fallback: string) => fallback })
}));
vi.mock('../../../host/layered/pro-chrome', () => ({
  ProSection: ({ id, children }: { id?: string; children: ReactNode }) => <section id={id}>{children}</section>,
  GrayTabEmptyState: ({ title }: { title: string }) => <div>{title}</div>,
  ThinTimeSeries: ({ data, loading, emptyText }: { data: ChartData[]; loading?: boolean; emptyText?: string }) => (
    <div data-state={loading ? 'loading' : 'ready'} data-empty={emptyText}>{data[0]?.value1}</div>
  )
}));

const gauge = (name: string, value: number): MetricSeries => ({
  name, display_name: name, description: name, unit: 'cps', query: name, color: '',
  loadState: 'success', viewData: [{ time: 1, value1: value }]
});

afterEach(cleanup);

describe('MySQL 性能分区', () => {
  it('无采点时保留固定槽位，最大连接数等待采点时不占位', () => {
    const pending = new Set(['mysql_max_used_connections', 'mysql_innodb_data_reads_rate']);
    const { container } = render(<PerformancePane metricMap={{}} pendingMetricNames={pending} />);
    expect(container.querySelector('#mysql-perf-buffer')).toBeTruthy();
    expect(container.querySelector('#mysql-perf-max-used')).toBeNull();
    const innodb = container.querySelector('#mysql-perf-innodb [data-state="loading"]');
    expect(innodb).toBeTruthy();
    expect(innodb?.hasAttribute('data-empty')).toBe(false);
  });

  it('TPS 总速率已有采点时仍等待提交与回滚明细，收到明细后切换图例和数据', () => {
    const metricMap = { mysql_tps_rate: gauge('mysql_tps_rate', 10) };
    const pending = new Set(['mysql_com_commit_rate']);
    const { container, rerender } = render(<PerformancePane metricMap={metricMap} pendingMetricNames={pending} />);
    const tps = () => container.querySelector('#mysql-perf-tps [data-state]');
    expect(tps()?.textContent).toBe('10');
    expect(tps()?.getAttribute('data-state')).toBe('loading');
    rerender(<PerformancePane
      metricMap={{ ...metricMap, mysql_com_commit_rate: gauge('mysql_com_commit_rate', 8) }}
      pendingMetricNames={new Set()}
    />);
    expect(tps()?.textContent).toBe('8');
    expect(tps()?.getAttribute('data-state')).toBe('ready');
  });
});
