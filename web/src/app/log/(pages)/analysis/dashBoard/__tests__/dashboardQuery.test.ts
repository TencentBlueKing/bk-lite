import { describe, expect, it } from 'vitest';
import { applyDashboardFilters } from '../dashboardQuery';

describe('分析看板的图表和下钻查询', () => {
  it('未选择实例或容器时不改写原文', () => {
    const query = ' *   | stats count() ';
    expect(applyDashboardFilters(query, { instanceIds: [] })).toBe(query);
  });

  it('空条件由选择的实例替换，保留整个管道', () => {
    expect(applyDashboardFilters(' * | stats count() | sort by (count)', { instanceIds: [0, 'b'] }))
      .toBe('(instance_id:"0" OR instance_id:"b") | stats count() | sort by (count)');
  });

  it('先筛选实例再筛选容器，保留原始组合优先级', () => {
    expect(applyDashboardFilters('a OR b', { instanceIds: [3], containerNames: ['api', 'web'] }))
      .toBe('((a OR b) AND instance_id:"3") AND (container_name:"api" OR container_name:"web")');
  });
});
