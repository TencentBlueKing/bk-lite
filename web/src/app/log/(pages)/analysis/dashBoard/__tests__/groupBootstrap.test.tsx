import { act, render, screen } from '@testing-library/react';
import { message } from 'antd';
import { afterEach, expect, it, vi } from 'vitest';
import Dashboard from '..';

const getLogStreams = vi.hoisted(() => vi.fn());
vi.mock('@/app/log/api/integration', () => ({ default: () => ({ getLogStreams }) }));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false }) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/time-selector', () => ({ default: () => null }));
vi.mock('../components/widgetWrapper', () => ({
  default: ({ otherConfig }: { otherConfig: { groupIds: number[] } }) => (
    <output>{JSON.stringify(otherConfig.groupIds)}</output>
  )
}));

afterEach(() => {
  vi.restoreAllMocks();
  getLogStreams.mockReset();
});

it.each([
  { groups: [], empty: true },
  { groups: [{ id: 3, name: '应用日志' }], empty: false }
])('分组初始化完成前切换看板不应误报，空分组为 $empty', async ({ groups, empty }) => {
  const error = vi.spyOn(message, 'error').mockImplementation(vi.fn());
  let resolveGroups!: (value: typeof groups) => void;
  const pending = new Promise<typeof groups>(resolve => { resolveGroups = resolve; });
  getLogStreams.mockReturnValue(pending);

  const { rerender } = render(<Dashboard selectedDashboard={{ id: '1', name: '流量' }} />);
  const view_sets = [{ i: 'volume', name: '日志量', x: 0, y: 0, w: 4, h: 2 }];
  rerender(<Dashboard selectedDashboard={{ id: '2', name: '访问日志', view_sets }} />);
  expect(screen.getByRole('heading').textContent).toContain('访问日志');
  expect(getLogStreams).toHaveBeenCalledTimes(1);
  expect(error).not.toHaveBeenCalled();

  await act(async () => { resolveGroups(groups); });
  if (empty) {
    expect(error).toHaveBeenCalledExactlyOnceWith('log.search.searchError');
  } else {
    expect(error).not.toHaveBeenCalled();
  }
  expect(screen.getByRole('status').textContent).toBe(empty ? '[]' : '[3]');
});
