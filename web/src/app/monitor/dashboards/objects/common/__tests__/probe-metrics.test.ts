import { describe, expect, it } from 'vitest';
import { PING_DASHBOARD_CONFIG } from '../../ping/config';
import { TCP_DASHBOARD_CONFIG } from '../../tcp/config';
import { WEBSITE_DASHBOARD_CONFIG } from '../../website/config';

describe('探针结果码占比', () => {
  it('HTTP、TCP、Ping 的 16 项结果码占比保留采集字段、码值和百分比单位', () => {
    const cases = [
      [WEBSITE_DASHBOARD_CONFIG, 'http_response_result_code', [0, 1, 2, 3, 4, 5, 6]],
      [TCP_DASHBOARD_CONFIG, 'net_response_result_code', [0, 0, 1, 2, 3, 4]],
      [PING_DASHBOARD_CONFIG, 'ping_result_code', [0, 1, 2]]
    ] as const;

    for (const [dashboard, source, codes] of cases) {
      const rates = dashboard.metrics.filter((metric) => metric.name.includes('_result_') || metric.name === 'tcp_success_rate');
      expect(rates).toHaveLength(codes.length);
      rates.forEach((metric, index) => {
        expect(metric.unit).toBe('percent');
        expect(metric.query).toBe(`avg(${source}{__$labels__} == bool ${codes[index]}) * 100`);
      });
    }

    expect(TCP_DASHBOARD_CONFIG.metrics.find((metric) => metric.name === 'tcp_success_rate')?.query)
      .toBe('avg(net_response_result_code{__$labels__} == bool 0) * 100');
    expect(TCP_DASHBOARD_CONFIG.metrics.find((metric) => metric.name === 'tcp_result_success_rate')?.query)
      .toBe('avg(net_response_result_code{__$labels__} == bool 0) * 100');
    expect(TCP_DASHBOARD_CONFIG.metrics.find((metric) => metric.name === 'tcp_failure_rate')?.query)
      .toBe('avg(net_response_result_code{__$labels__} != bool 0) * 100');
  });
});
