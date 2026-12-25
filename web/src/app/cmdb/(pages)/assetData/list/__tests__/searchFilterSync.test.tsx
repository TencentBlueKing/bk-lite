import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import useAssetDataStore from '@/app/cmdb/store/useAssetDataStore';
import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import SearchFilter from '../searchFilter';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/cmdb/api/userConfig', () => ({
  useSavedFiltersApi: () => ({ saveFilters: vi.fn() }),
}));

const hostAttrs = [
  { attr_id: 'ip_addr', attr_name: '内网IP', attr_type: 'str' },
  { attr_id: 'hostname', attr_name: '主机名称', attr_type: 'str' },
] as AttrFieldType[];

const appAttrs = [
  { attr_id: 'inst_name', attr_name: '应用系统', attr_type: 'str' },
] as AttrFieldType[];

function FilterPair() {
  return (
    <>
      <SearchFilter
        attrList={hostAttrs}
        displayFieldKeys={['ip_addr', 'hostname']}
        proxyOptions={[]}
        userList={[]}
        onSearch={vi.fn()}
      />
      <SearchFilter
        attrList={appAttrs}
        proxyOptions={[]}
        userList={[]}
        syncSearchAttr={false}
        onSearch={vi.fn()}
      />
    </>
  );
}

describe('搜索字段和列表缓存', () => {
  beforeEach(() => {
    useAssetDataStore.setState({
      searchAttr: 'inst_name',
      case_sensitive: false,
      user_configs: {},
    });
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: () => ({
        matches: false,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }),
    });
  });

  it('精确位于搜索按钮后，切到时间时隐藏，切回后保留选择', async () => {
    const attrs = [...appAttrs, { attr_id: 'created_at', attr_name: '创建时间', attr_type: 'time' }] as AttrFieldType[];
    render(<SearchFilter allowShrink attrList={attrs} proxyOptions={[]} userList={[]} onSearch={vi.fn()} />);
    const input = await screen.findByRole('textbox');
    const exact = await screen.findByRole('checkbox');
    const joined = input.closest('[data-toolbar-cluster="true"]');
    expect(joined?.nextElementSibling?.contains(exact)).toBe(true);
    expect(exact.closest('.ant-input-affix-wrapper')).toBeNull();
    expect(screen.getByText('Model.isExactSearch_abbreviation')).toBeTruthy();
    fireEvent.click(exact);
    expect(exact).toHaveProperty('checked', true);
    act(() => useAssetDataStore.setState({ searchAttr: 'created_at' }));
    expect(screen.queryByRole('checkbox')).toBeNull();
    act(() => useAssetDataStore.setState({ searchAttr: 'inst_name' }));
    expect(screen.getByRole('checkbox')).toHaveProperty('checked', true);
  });

  it('清除关键词不重置精确模式，按回车按当前模式搜索', async () => {
    const onSearch = vi.fn();
    render(<SearchFilter allowShrink attrList={appAttrs} proxyOptions={[]} userList={[]} onSearch={onSearch} />);
    const input = screen.getByRole('textbox');
    fireEvent.change(input, { target: { value: 'web' } });
    fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });
    expect(onSearch).toHaveBeenLastCalledWith({ field: 'inst_name', type: 'str*', value: 'web' }, 'web');
    fireEvent.click(screen.getByRole('checkbox'));
    await waitFor(() => expect(screen.getByRole('checkbox')).toHaveProperty('checked', true));
    fireEvent.click(screen.getByRole('button', { name: 'common.search' }));
    expect(onSearch).toHaveBeenLastCalledWith({ field: 'inst_name', type: 'str=', value: 'web' }, 'web');
    fireEvent.click(input.closest('.ant-input-affix-wrapper')!.querySelector('.ant-input-clear-icon')!);
    expect(input).toHaveProperty('value', '');
    expect(screen.getByRole('checkbox')).toHaveProperty('checked', true);
  }, 10000);

  it('多个 IP 自动精确匹配，恢复单个 IP 后可切换', () => {
    useAssetDataStore.setState({ searchAttr: 'ip_addr' });
    render(<SearchFilter allowShrink attrList={hostAttrs} proxyOptions={[]} userList={[]} onSearch={vi.fn()} />);
    const input = screen.getByRole('textbox');
    fireEvent.change(input, { target: { value: '10.0.0.1,10.0.0.2' } });
    expect(screen.getByRole('checkbox')).toHaveProperty('disabled', true);
    expect(screen.getByRole('checkbox')).toHaveProperty('checked', true);
    fireEvent.change(input, { target: { value: '10.0.0.1' } });
    expect(screen.getByRole('checkbox')).toHaveProperty('disabled', false);
    expect(screen.getByRole('checkbox')).toHaveProperty('checked', false);
  });

  it('列表把不可见的 inst_name 改成自己的第一个字段，弹窗不写回去', async () => {
    render(<FilterPair />);
    await screen.findByText('内网IP');
    await screen.findByText('应用系统');
    expect(useAssetDataStore.getState().searchAttr).toBe('ip_addr');
  }, 20000);
});
