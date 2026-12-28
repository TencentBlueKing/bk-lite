import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useApacheDashboard } from '../apacheDashboard';
import { useNginxDashboard } from '../nginxDashboard';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

describe('Web 访问日志看板', () => {
  it.each([
    ['apache', useApacheDashboard, 'remote_ip', 'client'],
    ['nginx', useNginxDashboard, 'referrer', 'connection_id']
  ] as const)('%s 的统计、明细跳转和错误列使用同一采集源', (type, useDashboard, field, errorField) => {
    const { result, rerender } = renderHook(() => useDashboard());
    const panels = result.current.view_sets;
    expect(panels).toHaveLength(11);
    const ids = new Set(panels.map(({ i }) => i));
    expect(ids.size).toBe(11);
    for (const { valueConfig, name } of panels) {
      const source = name === '最近错误日志' ? 'error' : 'access';
      const prefix = `collect_type:"${type}" service.name:"bk-lite-analysis-sample" event.dataset:"${type}.${source}"`;
      const params = valueConfig.dataSourceParams;
      const queries = 'queries' in params ? params.queries.map(({ query }) => query) : [params.query];
      for (const query of [params.searchQuery, ...queries]) expect(query?.startsWith(prefix)).toBe(true);
    }
    expect(panels[7].valueConfig).toMatchObject({ displayMaps: { key: `${type}.access.${field}` } });
    expect(panels[10].valueConfig).toMatchObject({
      columns: expect.arrayContaining([expect.objectContaining({ dataIndex: `${type}.error.${errorField}` })])
    });
    rerender();
    expect(result.current.view_sets.some(({ i }) => ids.has(i))).toBe(false);
  });
});
