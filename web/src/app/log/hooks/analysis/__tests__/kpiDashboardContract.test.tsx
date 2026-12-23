import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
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
});
