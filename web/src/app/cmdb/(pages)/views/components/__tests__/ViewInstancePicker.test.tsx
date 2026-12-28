import React from 'react';
import { message } from 'antd';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import ViewInstancePicker from '../ViewInstancePicker';

const search = vi.hoisted(() => vi.fn());
vi.mock('@/app/cmdb/api', () => ({ useInstanceApi: () => ({ searchInstances: search }) }));
vi.mock('@/app/cmdb/context/common', () => ({ useCommon: () => ({ modelList: [] }) }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({}) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const uuid = (n: number) => `00000000-0000-4000-aaaa-${String(n).padStart(12, '0')}`;
const instance = (n: number) => ({ inst_uuid: uuid(n), inst_name: `Asset ${n}` });

beforeEach(() => search.mockReset());

it('只在展开时加载，旧请求晚到不会覆盖新搜索结果', async () => {
  let release!: (page: unknown) => void;
  search.mockReturnValueOnce(new Promise((resolve) => { release = resolve; }))
    .mockResolvedValueOnce({ insts: [instance(2)] });
  render(<ViewInstancePicker viewType="application" eligibleModelIds={['host']} focus={null} onFocusChange={vi.fn()} />);
  expect(search).not.toHaveBeenCalled();
  const input = screen.getAllByRole('combobox')[1];
  fireEvent.mouseDown(input);
  await waitFor(() => expect(search).toHaveBeenCalledOnce());
  fireEvent.change(input, { target: { value: '  new  ' } });
  await screen.findByText('Asset 2');
  expect(search).toHaveBeenLastCalledWith(expect.objectContaining({
    model_id: 'host',
    page: 1,
    query_list: [{ field: 'inst_name', type: 'str*', value: 'new' }],
  }));
  await act(async () => release({ insts: [instance(1)] }));
  expect(screen.queryByText('Asset 1')).toBeNull();
  expect(screen.getByText('Asset 2')).toBeTruthy();
});

it('跨模型保留已选项，新增项按查询模型回填并过滤无效实例', async () => {
  const initial = [{ ...instance(1), model_id: 'host' }, { ...instance(2), model_id: 'db' }];
  const onChange = vi.fn();
  search.mockResolvedValueOnce({ insts: [] })
    .mockResolvedValueOnce({ insts: [{ inst_uuid: 'bad', inst_name: 'Invalid' }, instance(3)] });
  render(
    <ViewInstancePicker
      viewType="network"
      eligibleModelIds={['host', 'db']}
      focus={initial[0]}
      focuses={initial}
      onFocusChange={vi.fn()}
      onFocusesChange={onChange}
    />
  );
  fireEvent.mouseDown(screen.getAllByRole('combobox')[1]);
  const item = await screen.findByText('db / Asset 3');
  expect(screen.queryByText('db / Invalid')).toBeNull();
  expect(search.mock.calls.map(([params]) => params.model_id)).toEqual(['host', 'db']);
  fireEvent.click(item);
  expect(onChange).toHaveBeenCalledWith([...initial, { ...instance(3), model_id: 'db' }]);
});

it('跨模型超过 100 个节点时保留当前选择并提示上限', async () => {
  const initial = Array.from({ length: 100 }, (_, index) => ({
    ...instance(index),
    model_id: index === 0 ? 'db' : 'host',
  }));
  const warning = vi.spyOn(message, 'warning').mockImplementation(vi.fn());
  const onChange = vi.fn();
  search.mockResolvedValueOnce({ insts: [instance(101)] }).mockResolvedValueOnce({ insts: [] });
  try {
    render(
      <ViewInstancePicker
        viewType="network"
        eligibleModelIds={['db', 'host']}
        focus={initial[0]}
        focuses={initial}
        onFocusChange={vi.fn()}
        onFocusesChange={onChange}
      />
    );
    fireEvent.mouseDown(screen.getAllByRole('combobox')[1]);
    fireEvent.click(await screen.findByText('db / Asset 101'));
    expect(warning).toHaveBeenCalledWith('Model.networkTopoNodeLimit');
    expect(onChange).not.toHaveBeenCalled();
  } finally {
    warning.mockRestore();
  }
});
