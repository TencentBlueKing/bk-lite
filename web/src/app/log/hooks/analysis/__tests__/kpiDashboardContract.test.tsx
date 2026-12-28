import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useDockerDashboard } from '../dockerDashboard';
import { usePacketbeatDashboard } from '../packetbeatDashboard';
import { getHttpDashboardSections } from '../httpDashboard';
import { useApacheDashboard } from '../apacheDashboard';
import { useNginxDashboard } from '../nginxDashboard';
import { useElasticsearchDashboard } from '../elasticsearchDashboard';
import { useFileIntegrityDashboard } from '../fileIntegrityDashboard';
import { useKafkaDashboard } from '../kafkaDashboard';
import { useMongodbDashboard } from '../mongodbDashboard';
import { useMysqlDashboard } from '../mysqlDashboard';
import { usePostgresqlDashboard } from '../postgresqlDashboard';
import { useRabbitmqDashboard } from '../rabbitmqDashboard';
import { useRedisDashboard } from '../redisDashboard';
import { useSyslogDashboard } from '../syslogDashboard';
import { useWindowsEventDashboard } from '../windowsEventDashboard';

let id = 0;
vi.mock('uuid', () => ({ v4: () => `uuid-${++id}` }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const dashboards = [
  ['apache', useApacheDashboard],
  ['nginx', useNginxDashboard],
  ['elasticsearch', useElasticsearchDashboard],
  ['fileIntegrity', useFileIntegrityDashboard],
  ['kafka', useKafkaDashboard],
  ['mongodb', useMongodbDashboard],
  ['mysql', useMysqlDashboard],
  ['postgresql', usePostgresqlDashboard],
  ['rabbitmq', useRabbitmqDashboard],
  ['redis', useRedisDashboard],
  ['syslog', useSyslogDashboard],
  ['windowsEvent', useWindowsEventDashboard]
] as const;

describe('内置 KPI 看板契约', () => {
  it.each(dashboards)('%s 的面板导出和重复渲染保持稳定', (name, useDashboard) => {
    id = 0;
    const { result, rerender } = renderHook(() => useDashboard());
    const first = result.current.view_sets;
    const cards = first.filter(panel => panel.y === 0);
    const width = name === 'elasticsearch' ? 2 : 3;
    expect(cards).toHaveLength(12 / width);
    cards.forEach((panel, index) => {
      expect(panel).toMatchObject({
        x: index * width, y: 0, w: width, h: 2,
        valueConfig: {
          chartType: `${name}KpiCard`,
          dataSource: 1,
          displayMaps: { type: 'single', key: '_time', value: expect.any(String) },
          dataSourceParams: { query: expect.any(String), searchQuery: expect.any(String) }
        }
      });
    });
    expect(id).toBe(first.length);
    rerender();
    expect(id).toBe(first.length * 2);
    expect(result.current.view_sets.map(panel => panel.i)).toEqual(
      first.map((_, index) => `uuid-${first.length + index + 1}`)
    );
  });

  it('Redis 多条件卡片下钻保留分组和消息前缀空格', () => {
    const { result } = renderHook(useRedisDashboard);
    expect(result.current.view_sets[2].valueConfig.dataSourceParams).toEqual({
      searchQuery: 'collect_type:"redis" event.dataset:"redis.log" (message:"WRONGTYPE " OR message:"CLUSTERDOWN ")',
      query: 'collect_type:"redis" event.dataset:"redis.log" | stats by (_time:${_time}) count() if (message:"WRONGTYPE " OR message:"CLUSTERDOWN ") as type_err_count'
    });
  });

  it('容器与流量卡片按指标字段取值并沿用各自的下钻条件', () => {
    const docker = renderHook(useDockerDashboard).result.current.view_sets[1];
    const flow = renderHook(usePacketbeatDashboard).result.current.view_sets[3];
    for (const [panel, field, searchQuery] of [
      [docker, 'errcount', 'collect_type:"docker" (message:"ERROR" OR message:"FATAL")'],
      [flow, 'long_flows', 'collect_type:"flows" event.duration:>60000000000']
    ] as const) {
      expect(panel.valueConfig).toMatchObject({
        metricLabel: panel.name,
        displayMaps: { type: 'single', key: field, value: field, tooltipField: field },
        dataSourceParams: { searchQuery }
      });
    }
    expect(docker.valueConfig).toMatchObject({ icon: 'error' });
    expect(flow.valueConfig).not.toHaveProperty('icon');
  });

  it('保留内置看板的历史 ID 和实例筛选范围，每次构建返回独立条件', () => {
    const { result, rerender } = renderHook(() => ({
      file: useFileIntegrityDashboard(), syslog: useSyslogDashboard(), flow: usePacketbeatDashboard()
    }));
    const { file, syslog, flow } = result.current;
    expect(file).toMatchObject({
      id: 'mock-file-integrity', collectTypeName: 'file_integrity',
      filters: { group: true, instance: true }
    });
    expect(syslog).toMatchObject({ id: 'mock-syslog', filters: { group: true, instance: false } });
    expect(flow).toMatchObject({ id: '1', collectTypeName: 'flows', categoryName: 'log.analysis.category.network' });
    expect(flow.filters).toEqual({});
    rerender();
    expect(result.current.file.filters).not.toBe(file.filters);
    expect(result.current.flow.filters).not.toBe(flow.filters);
  });

  it('HTTP 成功率和错误率按原始请求总数计算，P95 独立查询请求量和分位数', () => {
    const sections = getHttpDashboardSections(key => key);
    const config = (id: string) => sections.find(item => item.i === id)?.valueConfig;
    const base = 'collect_type:"http"';
    const byTime = 'stats by (_time:${_time})';
    for (const [id, status, field] of [
      ['http-success-rate', 'OK', 'success_count'],
      ['http-error-rate', 'Error', 'error_count']
    ]) {
      expect(config(id)).toMatchObject({
        calculation: 'ratio', numeratorField: field, denominatorField: 'total_count', multiplier: 100,
        dataSourceParams: {
          searchQuery: base,
          query: `${base} | ${byTime} count() as total_count, count() if (status:"${status}") as ${field}`
        }
      });
    }
    const searchQuery = `${base} event.duration:>0`;
    expect(config('http-p95-latency')?.dataSourceParams).toEqual({
      searchQuery,
      queries: [
        { key: 'count', query: `${searchQuery} | ${byTime} count() as reqcount` },
        {
          key: 'p95',
          query: `${searchQuery} | ${byTime} quantile(0.95, event.duration) if (event.duration:*) as p95_duration ` +
            '| math p95_duration / 1000000 as p95_duration'
        }
      ]
    });
  });

  it('HTTP 四行各占满 12 列，保留固定标识和不同的表格列', () => {
    const sections = getHttpDashboardSections(key => key);
    expect(sections).toHaveLength(14);
    for (const [y, minHeight] of [[0, 176], [2, 300], [6, 296], [10, 288]]) {
      let x = 0;
      for (const item of sections.filter(section => section.y === y)) {
        expect(item).toMatchObject({ x, colSpan: item.w, minHeight });
        x += item.w;
      }
      expect(x).toBe(12);
    }
    const fields = (id: string) => sections.find(item => item.i === id)
      ?.valueConfig?.columns.map((column: { key: string }) => column.key);
    expect(fields('http-top-urls')).toEqual(['url.path', 'reqcount', 'req_ratio', 'avg_duration', 'p95_duration']);
    expect(fields('http-slow-urls')).toEqual(['url.path', 'reqcount', 'avg_duration', 'p95_duration']);
    expect(fields('http-error-urls')).toEqual(['url.path', 'reqcount', 'error_count', 'error_rate', 'primary_status_code']);
  });
});
