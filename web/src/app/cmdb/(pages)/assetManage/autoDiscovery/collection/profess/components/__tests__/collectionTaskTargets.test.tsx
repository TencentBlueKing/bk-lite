import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import IPMITask from '../ipmiTask';
import SslCerTask from '../sslCerTask';

const state = vi.hoisted(() => ({
  copyTaskData: null as Record<string, unknown> | null,
  fetchTaskDetail: vi.fn(),
  initCollectionType: vi.fn(),
  form: { setFieldsValue: vi.fn() },
}));
vi.mock('@/app/cmdb/store/useAssetManage', () => ({
  default: (select?: (store: typeof state) => unknown) => select ? select(state) : state,
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({ selectedGroup: null }) }));
vi.mock('../../hooks/useCollectionFormLayout', () => ({ useCollectionFormLayout: () => ({}) }));
vi.mock('../../hooks/useTaskForm', () => ({
  getCleanupFormValues: () => ({}),
  getCycleFormValues: () => ({}),
  useTaskForm: () => state,
}));
vi.mock('../credentialPoolEditor', () => ({ default: () => null }));
vi.mock('../baseTask', async () => {
  const { forwardRef, useImperativeHandle } = await import('react');
  return { default: forwardRef(function Targets(_, ref) {
    useImperativeHandle(ref, () => ({ initCollectionType: state.initCollectionType }));
    return null;
  }) };
});
vi.mock('antd', () => {
  const Container = ({ children }: React.PropsWithChildren) => children;
  return { Form: Object.assign(Container, { Item: Container }), Spin: Container, Alert: () => null };
});

const props = {
  modelItem: { model_id: 'test' },
  selectedNode: { id: 'group' },
  onClose: () => undefined,
} as React.ComponentProps<typeof IPMITask>;

afterEach(() => {
  cleanup();
  state.copyTaskData = null;
  vi.clearAllMocks();
});

it('复制优先于编辑，选择 IP 范围并清空任务名称和密码', () => {
  state.copyTaskData = { name: 'saved', ip_range: '192.0.2.1-192.0.2.5', credential: [{ user: 'test' }] };
  render(<IPMITask {...props} editId={7} />);
  expect(state.fetchTaskDetail).not.toHaveBeenCalled();
  expect(state.initCollectionType).toHaveBeenCalledWith(['192.0.2.1', '192.0.2.5'], 'ip');
  expect(state.form.setFieldsValue).toHaveBeenCalledWith(expect.objectContaining({
    taskName: '',
    credentialPool: [expect.objectContaining({ username: 'test', password: '' })],
  }));
});

it('无 IP 范围的编辑保留已有资产和任务名称', async () => {
  const instances = [{ inst_uuid: 'asset' }];
  state.fetchTaskDetail.mockResolvedValueOnce({ name: 'saved', instances });
  await act(async () => { render(<IPMITask {...props} editId={7} />); });
  expect(state.fetchTaskDetail).toHaveBeenCalledWith(7);
  expect(state.initCollectionType).toHaveBeenCalledWith(instances, 'asset');
  expect(state.form.setFieldsValue).toHaveBeenCalledWith(expect.objectContaining({ taskName: 'saved' }));
});

it('证书新建默认空资产，详情加载失败时不会重置成新建状态', async () => {
  const view = render(<SslCerTask {...props} />);
  expect(state.initCollectionType).toHaveBeenCalledWith([], 'asset');
  state.fetchTaskDetail.mockResolvedValueOnce(undefined);
  await act(async () => { view.rerender(<SslCerTask {...props} editId={8} />); });
  expect(state.fetchTaskDetail).toHaveBeenCalledWith(8);
  expect(state.initCollectionType).toHaveBeenCalledTimes(1);
  expect(state.form.setFieldsValue).toHaveBeenCalledTimes(1);
});
