import { describe, expect, it } from 'vitest';

import { buildFiltersFromDashboardLayout } from '../useDashboardLayoutSync';
import { isOrganizationFilterDefinition } from '@/app/ops-analysis/utils/unifiedFilterState';
import type { DashboardLayoutItem } from '@/app/ops-analysis/types/dashBoard';

describe('prepared widget params become dashboard filters', () => {
  it('keeps the organization control and turns a numeric time default into a relative range', () => {
    const layout: DashboardLayoutItem[] = [
      {
        i: 'card-1',
        x: 0,
        y: 0,
        w: 6,
        h: 4,
        name: '资产',
        valueConfig: {
          chartType: 'single',
          dataSource: 2,
          selectedFields: ['value'],
          dataSourceParams: [
            {
              name: 'organization',
              alias_name: '组织',
              type: 'string',
              filterType: 'filter',
              value: null,
              inputConfig: { control: 'organization' },
            },
            {
              name: 'time',
              alias_name: '时间',
              type: 'timeRange',
              filterType: 'filter',
              value: 60,
            },
          ],
        },
      },
    ];

    const filters = buildFiltersFromDashboardLayout({
      layout,
      previousDefinitions: [],
      dataSources: [],
    });
    const organization = filters.find((item) => item.key === 'organization');
    const time = filters.find((item) => item.key === 'time');

    expect(organization && isOrganizationFilterDefinition(organization)).toBe(true);
    expect(time?.type).toBe('timeRange');
    expect(time?.defaultValue).toMatchObject({ selectValue: 60 });
  });
});

it.each([
  { range: [1700000000000, 1700000060000] },
  { range: ['2023-11-14T22:13:20.000Z', '2023-11-14T22:14:20.000Z'] },
])('only a following widget supplies initial filter values for $range', ({ range }) => {
  const card = (name: string, linked: boolean): DashboardLayoutItem => ({
    i: name, x: 0, y: 0, w: 6, h: 4, name,
    valueConfig: {
      chartType: 'single', dataSource: 2,
      filterBindings: { host__string: linked, time__timeRange: linked },
      dataSourceParams: [
        { name: 'host', type: 'string', filterType: 'filter', value: name, alias_name: '主机' },
        { name: 'time', type: 'timeRange', filterType: 'filter', value: range, alias_name: '时间' },
      ],
    },
  });
  const local = card('web-01', false);
  const input = { previousDefinitions: [], dataSources: [] };
  expect(buildFiltersFromDashboardLayout({ ...input, layout: [local] })).toEqual([]);
  const filters = buildFiltersFromDashboardLayout({ ...input, layout: [local, card('web-02', true)] });
  expect(filters.find((item) => item.key === 'host')?.defaultValue).toBe('web-02');
  expect(filters.find((item) => item.key === 'time')?.defaultValue).toEqual({
    selectValue: 0, start: '2023-11-14T22:13:20.000Z', end: '2023-11-14T22:14:20.000Z',
  });
  const updated = buildFiltersFromDashboardLayout({
    ...input, previousDefinitions: filters, layout: [local, card('web-03', true)],
  });
  expect(updated.find((item) => item.key === 'host')?.defaultValue).toBe('web-02');
});
