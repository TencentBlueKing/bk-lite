import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import useAssetDataStore from '@/app/cmdb/store/useAssetDataStore';
import FilterBar from '../filterBar';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string) =>
      ({
        'FilterBar.filterItems': '基础筛选',
        'FilterBar.advancedItems': '高级筛选',
        'FilterBar.saveAction': '收藏条件',
        'FilterBar.clearConditions': '清空全部',
        'FilterBar.saveFilters': '收藏当前条件',
        'FilterBar.exact': '精确',
        'subscription.subscribe': '订阅',
      })[id] ?? id,
  }),
}));

const saveFilters = vi.hoisted(() => vi.fn());

vi.mock('@/app/cmdb/api/userConfig', () => ({
  useSavedFiltersApi: () => ({ saveFilters }),
}));

Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: () => ({
    matches: false,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }),
});

afterEach(() => {
  cleanup();
  useAssetDataStore.setState({ query_list: [], advanced_filter: null, user_configs: {} });
  saveFilters.mockClear();
});

it('映射字段的检索标签显示选项名', () => {
  useAssetDataStore.setState({
    query_list: [
      { field: 'os_type', type: 'list_any[]', value: [1] },
      { field: 'cloud', type: 'int=', value: 0 },
      { field: 'org', type: 'list[]', value: [2] },
    ],
  });
  render(
    <FilterBar
      attrList={[
        {
          attr_id: 'os_type',
          attr_name: '操作系统类型',
          attr_type: 'enum',
          is_required: false,
          editable: true,
          option: [{ id: '1', name: 'Linux' }],
        },
        {
          attr_id: 'cloud',
          attr_name: '云区域',
          attr_type: 'int',
          is_required: false,
          editable: true,
          option: { min_value: '', max_value: '' },
        },
        {
          attr_id: 'org',
          attr_name: '组织',
          attr_type: 'organization',
          is_required: false,
          editable: true,
          option: [],
        },
      ]}
      proxyOptions={[{ proxy_id: '0', proxy_name: 'default' }]}
      groups={[{ id: 2, name: '研发' }]}
    />,
  );

  expect(screen.getByText('Linux')).toBeTruthy();
  expect(screen.getByText('default')).toBeTruthy();
  expect(screen.getByText('研发')).toBeTruthy();
  expect(screen.queryByText('1')).toBeNull();
});

it('keeps subscribe hidden until a filter condition exists', () => {
  render(<FilterBar onSubscribe={vi.fn()} />);
  expect(screen.queryByRole('button', { name: '订阅' })).toBeNull();
});

const advanced = {
  logic: 'OR' as const,
  conditions: [{ path: [], field: 'name', type: 'str=', value: 'db' }],
};

it('高级条件在前，基础条件后依次展示订阅、清空和收藏，清空同时移除两个分组', () => {
  useAssetDataStore.setState({
    query_list: [{ field: 'bk_name', type: 'str=', value: 'web' }],
    advanced_filter: advanced,
  });
  const onSubscribe = vi.fn();
  render(<FilterBar onSubscribe={onSubscribe} advancedChips={<span>db</span>} />);
  const subscribe = screen.getByRole('button', { name: /订阅/ });
  const chip = screen.getByText('db');
  const clear = screen.getByRole('button', { name: /清空/ });
  const basic = screen.getByText('web');
  expect(chip.compareDocumentPosition(basic) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(basic.compareDocumentPosition(subscribe) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getAllByRole('button').map((button) => button.textContent)).toEqual(['订阅', '清空全部', '收藏条件']);
  fireEvent.click(subscribe);
  expect(onSubscribe).toHaveBeenCalledOnce();
  fireEvent.click(clear);
  expect(useAssetDataStore.getState().query_list).toEqual([]);
  expect(useAssetDataStore.getState().advanced_filter).toBeNull();
  expect(screen.queryByRole('button')).toBeNull();
});

it.each([true, false])('收藏保留高级条件，有基础条件时才展示订阅 (basic=%s)', async (basic) => {
  const filters = basic ? [{ field: 'bk_name', type: 'str=', value: 'web' }] : [];
  useAssetDataStore.setState({ query_list: filters, advanced_filter: advanced });
  render(<FilterBar modelId="host" onSubscribe={vi.fn()} advancedChips={<span>db</span>} />);
  expect(Boolean(screen.queryByRole('button', { name: /订阅/ }))).toBe(basic);
  fireEvent.click(screen.getByRole('button', { name: /收藏/ }));
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'test' } });
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(saveFilters).toHaveBeenCalledOnce());
  expect(saveFilters.mock.calls[0][1].host[0]).toMatchObject({ filters, advanced_filter: advanced });
});
