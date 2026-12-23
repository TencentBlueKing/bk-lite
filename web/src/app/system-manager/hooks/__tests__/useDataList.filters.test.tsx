// @vitest-environment jsdom

import { act, render, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useDataList } from '../useDataManagement';

const getGroupDataRule = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ groups: [] }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getGroupDataRule: (...args: unknown[]) => getGroupDataRule(...args),
    deleteGroupDataRule: vi.fn(),
  }),
}));

function ListProbe({ app }: { app: string }) {
  const { dataList, handleGroupFilter, handleSearch } = useDataList({ clientId: app });
  return (
    <div>
      <div>{dataList.map((item) => item.name).join(',')}</div>
      <button type="button" onClick={() => handleGroupFilter('1')}>filter</button>
      <button type="button" onClick={() => handleSearch('itsm')}>search</button>
    </div>
  );
}

describe('useDataList filters', () => {
  beforeEach(() => {
    getGroupDataRule.mockReset();
    getGroupDataRule.mockResolvedValue({ items: [], count: 0 });
  });

  it('clears search and organization filters when the application changes', async () => {
    const view = render(<ListProbe app="cmdb" />);
    await waitFor(() => {
      expect(getGroupDataRule).toHaveBeenCalled();
    });

    act(() => {
      view.getByText('filter').click();
      view.getByText('search').click();
    });
    await waitFor(() => {
      expect(getGroupDataRule).toHaveBeenCalledWith({
        params: expect.objectContaining({ app: 'cmdb', search: 'itsm', group_id: '1' }),
      });
    });

    getGroupDataRule.mockClear();
    act(() => {
      view.rerender(<ListProbe app="ops-analysis" />);
    });
    await waitFor(() => {
      expect(getGroupDataRule).toHaveBeenCalledWith({
        params: { app: 'ops-analysis', page: 1, page_size: 20 },
      });
    });
    expect(getGroupDataRule.mock.calls.every((call) => {
      const params = call[0].params as Record<string, unknown>;
      return params.search == null && params.group_id == null;
    })).toBe(true);
  });

  it('drops the previous application rows while the next list loads', async () => {
    let resolveNext: ((value: { items: Array<{ id: number; name: string }>; count: number }) => void) | undefined;
    getGroupDataRule
      .mockResolvedValueOnce({ items: [{ id: 1, name: 'cmdb-rule' }], count: 1 })
      .mockImplementationOnce(() => new Promise((resolve) => {
        resolveNext = resolve;
      }));

    const view = render(<ListProbe app="cmdb" />);
    await waitFor(() => {
      expect(view.getByText('cmdb-rule')).toBeTruthy();
    });

    act(() => {
      view.rerender(<ListProbe app="ops-analysis" />);
    });
    expect(view.queryByText('cmdb-rule')).toBeNull();

    await waitFor(() => {
      expect(resolveNext).toBeTypeOf('function');
    });
    await act(async () => {
      resolveNext?.({ items: [{ id: 2, name: 'ops-rule' }], count: 1 });
    });
    await waitFor(() => {
      expect(view.getByText('ops-rule')).toBeTruthy();
    });
  });
});
