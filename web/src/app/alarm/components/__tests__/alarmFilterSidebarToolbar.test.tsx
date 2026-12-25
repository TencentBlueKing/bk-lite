import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ResizableSidebar from '@/components/resizable-sidebar';
import IncidentAlarmFilters from '../alarm-filters';
import AlarmFilters from '../alarmFilters';
import type { FiltersConfig } from '../../types/alarms';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock('@/app/alarm/context/common', () => ({
  useCommon: () => ({ levelList: [], levelMap: {} }),
}));
vi.mock('@/app/alarm/api/integration', () => ({
  useSourceApi: () => ({
    getAlertSourceOptions: vi.fn().mockResolvedValue([]),
    getPushSourceIdOptions: vi.fn().mockResolvedValue([]),
  }),
}));

afterEach(cleanup);

const emptyIncidentFilters = {
  level: [],
  state: [],
  alarm_source: [],
};

const emptyAlarmFilters: FiltersConfig = {
  level: [],
  state: [],
  alarm_source: [],
  push_source_ids: [],
  resource_names: [],
};

it('事件筛选标题和收起按钮在同一工具栏，不再走顶部兜底定位', () => {
  const { container } = render(
    <ResizableSidebar collapseStorageKey="test.alarm.incidents.collapsed">
      <IncidentAlarmFilters
        fill
        filterSource={false}
        filters={emptyIncidentFilters}
        levelOptions={[]}
        stateOptions={[]}
        onFilterChange={vi.fn()}
        clearFilters={vi.fn()}
      />
    </ResizableSidebar>,
  );

  const title = screen.getByText('alarms.filterItems');
  const collapse = screen.getByRole('button', { name: 'common.collapseSidebar' });
  expect(title).toBeTruthy();
  expect(collapse.closest('[data-resizable-sidebar-collapse]')).not.toBeNull();
  expect(container.querySelector('[data-resizable-sidebar-inner]')?.contains(title)).toBe(true);
});

it('活跃告警筛选标题和收起按钮在同一工具栏，不再走顶部兜底定位', () => {
  const { container } = render(
    <ResizableSidebar collapseStorageKey="test.alarm.alarms.collapsed">
      <AlarmFilters
        filters={emptyAlarmFilters}
        stateOptions={[]}
        onFilterChange={vi.fn()}
        clearFilters={vi.fn()}
      />
    </ResizableSidebar>,
  );

  const title = screen.getByText('alarms.filterItems');
  const collapse = screen.getByRole('button', { name: 'common.collapseSidebar' });
  expect(title).toBeTruthy();
  expect(collapse.closest('[data-resizable-sidebar-collapse]')).not.toBeNull();
  expect(container.querySelector('[data-resizable-sidebar-inner]')?.contains(title)).toBe(true);
});
