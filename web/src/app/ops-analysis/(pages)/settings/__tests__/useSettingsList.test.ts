import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useSettingsList } from '../useSettingsList';

const confirm = vi.hoisted(() => vi.fn());
vi.mock('antd', () => ({ Modal: { confirm }, message: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it('filters by source type using the submitted search, keeping the pending input', async () => {
  const list = vi.fn().mockResolvedValue({ items: [], count: 0 });
  const { result } = renderHook(() => useSettingsList({
    list, resource: 'dataSource', searchField: 'search', remove: vi.fn(),
  }));
  await waitFor(() => expect(result.current.listProps.tableLoading).toBe(false));
  await act(async () => result.current.listProps.onSearch('  usage '));
  act(() => result.current.listProps.onSearchValueChange('draft'));
  await act(async () => result.current.filterByType('mysql'));
  expect(list).toHaveBeenLastCalledWith({ page: 1, page_size: 20, search: 'usage', source_type: 'mysql' });
  expect(result.current.listProps.searchValue).toBe('draft');
});

it('refreshes namespace choices before reloading the previous page after deleting its last row', async () => {
  const calls: string[] = [];
  const { result } = renderHook(() => useSettingsList({
    list: async ({ page, name }) => {
      calls.push(`page ${page} ${name}`);
      return { items: [{ id: 21 }], count: 21 };
    },
    resource: 'namespace',
    searchField: 'name',
    remove: async (id) => calls.push(`remove ${id}`),
    afterDelete: async () => calls.push('refresh'),
  }));
  await waitFor(() => expect(result.current.listProps.tableLoading).toBe(false));
  await act(async () => result.current.listProps.onSearch('  production '));
  await act(async () => result.current.listProps.tableProps.onChange({ current: 2 }));
  calls.length = 0;
  result.current.confirmDelete({ id: 21 });
  expect(calls).toEqual([]);
  await act(async () => confirm.mock.calls[0][0].onOk());
  expect(calls.slice(0, 3)).toEqual(['remove 21', 'refresh', 'page 1 production']);
  expect(result.current.listProps.pagination.current).toBe(1);
});

it('clears a failed list and retries without logging the response', async () => {
  const log = vi.spyOn(console, 'error').mockImplementation(() => {});
  const list = vi.fn()
    .mockResolvedValueOnce({ items: [{ id: 1 }], count: 1 })
    .mockRejectedValueOnce(new Error('sensitive-response'))
    .mockResolvedValueOnce({ items: [{ id: 2 }], count: 1 });
  try {
    const { result } = renderHook(() => useSettingsList({
      list, resource: 'dataSource', searchField: 'search', remove: vi.fn(),
    }));
    await waitFor(() => expect(result.current.listProps.dataSource).toEqual([{ id: 1 }]));
    await act(async () => result.current.reload());
    expect(result.current.listProps.dataSource).toEqual([]);
    expect(result.current.listProps.tableLoading).toBe(false);
    expect(log.mock.calls).toEqual([['Settings list request failed: %s', 'dataSource']]);
    await act(async () => result.current.reload());
    expect(result.current.listProps.dataSource).toEqual([{ id: 2 }]);
  } finally {
    log.mockRestore();
  }
});
