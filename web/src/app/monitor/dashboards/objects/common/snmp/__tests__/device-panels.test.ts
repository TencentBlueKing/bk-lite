import { describe, expect, it } from 'vitest';
import { FIREWALL_DASHBOARD_CONFIG as firewall } from '../../../firewall/config';
import { LOADBALANCE_DASHBOARD_CONFIG as loadbalance } from '../../../loadbalance/config';
import { ROUTER_DASHBOARD_CONFIG as router } from '../../../router/config';
import { SWITCH_DASHBOARD_CONFIG as switchConfig } from '../../../switch/config';
import { WANOPT_DASHBOARD_CONFIG as wanopt } from '../../../wanopt/config';

const devices = [switchConfig, router, firewall, loadbalance, wanopt];

describe('SNMP 设备健康看板', () => {
  it.each(devices)('$routeKey 的概览卡、趋势与指标引用保持一致', (device) => {
    const metrics = new Map(device.metrics.map((metric) => [metric.name, metric]));
    for (const card of device.summaryCards) {
      expect(metrics.has(card.metric)).toBe(true);
      for (const field of card.footer || []) expect(metrics.has(field.metric)).toBe(true);
    }
    for (const chart of device.charts) {
      for (const series of chart.series) expect(metrics.has(series.metric)).toBe(true);
    }
    expect(device.charts[0].series.map((series) => series.metric)).toEqual([
      'device_cpu_usage', 'device_memory_usage'
    ]);
    expect(metrics.get('device_total_incoming_traffic')?.query).toMatch(/ifHCInOctets.* or .*ifInOctets/);
    expect(metrics.get('device_total_outgoing_traffic')?.query).toMatch(/ifHCOutOctets.* or .*ifOutOctets/);
  });

  it('按对象保留内存回退的首选来源与顺序', () => {
    const sources = ({ metrics }: typeof router) => {
      const memory = metrics.find(({ name }) => name === 'device_memory_usage');
      return memory?.query.split(' or ') ?? [];
    };
    expect(devices.map((device) => sources(device).length)).toEqual([7, 5, 6, 4, 3]);
    expect(sources(switchConfig)[0]).toMatch(/^max\(device_memory_usage/);
    expect(sources(router)[1]).toContain('device_memory_free');
    expect(sources(firewall)[1]).toContain('snmp_device_memory_usage');
    expect(sources(loadbalance)[1]).toContain('device_memory_total');
    expect(sources(wanopt)[0]).toContain('snmp_device_memory_used');
  });

  it('独立维护设备指标和面板，设备类型决定硬件状态与专属指标', () => {
    expect(new Set(devices.map((device) => device.metrics[1])).size).toBe(devices.length);
    expect(new Set(devices.map((device) => device.charts[1])).size).toBe(devices.length);
    const visibleOn = (name: string) => devices
      .filter((device) => device.charts.some((chart) => chart.metric === name))
      .map((device) => device.routeKey);
    expect(visibleOn('device_temperature_celsius')).toEqual(['switch', 'router', 'loadbalance', 'wanopt']);
    expect(visibleOn('device_fan_state')).toEqual(['switch', 'router', 'loadbalance']);
    expect(visibleOn('device_psu_state')).toEqual(['switch', 'router', 'loadbalance']);
    expect(visibleOn('lb_connections')).toEqual(['loadbalance']);
    expect(visibleOn('firewall_sessions')).toEqual(['firewall']);
  });
});
