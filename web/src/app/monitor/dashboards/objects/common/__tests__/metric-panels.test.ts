import { describe, expect, it } from 'vitest';
import { HAPROXY_DASHBOARD_CONFIG as haproxy } from '../../haproxy/config';
import { MSSQL_DASHBOARD_CONFIG as mssql } from '../../mssql/config';
import { VLLM_DASHBOARD_CONFIG as vllm } from '../../vllm/config';

describe('看板面板引用指标', () => {
  it('摘要可不携带单位，说明标签也可与卡片标题不同', () => {
    const card = mssql.summaryCards.find(item => item.metric === 'sqlserver_performance_value_rate');
    expect(card?.title).toBe('批量请求速率');
    expect(card).not.toHaveProperty('unit');
    expect(card?.guide[0].label).toBe('批量请求');
  });

  it('趋势序列保留图例别名、独立配色和单位', () => {
    const chart = mssql.charts.find(item => item.title === '读写延迟');
    expect(chart?.series).toEqual([
      { metric: 'sqlserver_database_io_read_latency_ms', label: '读延迟', color: '#2563EB', unit: 'ms' },
      { metric: 'sqlserver_database_io_write_latency_ms', label: '写延迟', color: '#F97316', unit: 'ms' }
    ]);
  });

  it('展示顺序和主指标可以不同', () => {
    const queue = haproxy.charts.find(item => item.metric === 'haproxy_be_rtime');
    const tokens = vllm.charts.find(item => item.metric === 'vllm_output_tpm');
    expect(queue?.series[0].metric).toBe('haproxy_be_qtime');
    expect(tokens?.series[0].metric).toBe('vllm_input_tpm');
  });
});
