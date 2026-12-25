import type { ChangeEvent } from 'react';
import { act, renderHook } from '@testing-library/react';
import { message } from 'antd';
import { describe, expect, it, vi } from 'vitest';
import { useOperationLogTable } from '@/hooks/useOperationLogTable';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('antd', () => ({ message: { error: vi.fn() } }));

const initial = { message: '', dateRange: null, scenarios: ['device_lifecycle'] };

describe('操作日志查询', () => {
  it('区分输入草稿与已提交条件，切页保持查询，筛选从第一页开始', async () => {
    const query = vi.fn().mockResolvedValue({ items: [{ id: 5 }], count: 95 });
    const { result } = renderHook(() => useOperationLogTable(initial, query));
    expect(query).not.toHaveBeenCalled();
    await act(async () => { await result.current.load(); });
    expect(query).toHaveBeenCalledWith({ ...initial, current: 1, pageSize: 20, total: 0 });

    act(() => result.current.searchProps.onChange({ target: { value: 'abc' } } as ChangeEvent<HTMLInputElement>));
    expect(query).toHaveBeenCalledTimes(1);
    await act(async () => result.current.tableProps.onChange({ current: 3, pageSize: 10, total: 95 }));
    expect(query).toHaveBeenLastCalledWith({ ...initial, current: 3, pageSize: 10, total: 95 });
    await act(async () => result.current.searchProps.onSearch());
    expect(query).toHaveBeenLastCalledWith({ ...initial, current: 1, pageSize: 10, total: 95, message: 'abc' });
    await act(async () => result.current.handleFilterChange('scenarios', []));
    expect(result.current.filters).toEqual({ ...initial, message: 'abc', scenarios: [] });
    await act(async () => result.current.searchProps.onSearch(''));
    expect(result.current.searchProps.value).toBe('');
    expect(query).toHaveBeenLastCalledWith({ ...initial, current: 1, pageSize: 10, total: 95, scenarios: [] });
    expect(query).toHaveBeenCalledTimes(5);
  });

  it('失败保留上次行和总数，收到空页后才清空', async () => {
    const query = vi.fn().mockResolvedValueOnce({ items: [1], count: 13 })
      .mockRejectedValueOnce(new Error('fixture')).mockResolvedValueOnce({ items: null, count: null });
    const { result } = renderHook(() => useOperationLogTable(initial, query));
    await act(async () => { await result.current.load(); });
    await act(async () => { await result.current.load(); });
    expect(result.current.loadError).toBe(true);
    expect(message.error).toHaveBeenCalledWith('common.loadListFailed');
    expect(result.current.tableProps).toMatchObject({ loading: false, dataSource: [1], pagination: { total: 13 } });
    await act(async () => { await result.current.load(); });
    expect(result.current.loadError).toBe(false);
    expect(result.current.tableProps).toMatchObject({ loading: false, dataSource: [], pagination: { total: 0 } });
  });
});
