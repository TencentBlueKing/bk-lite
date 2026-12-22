import React, { createRef } from 'react';
import '@ant-design/v5-patch-for-react-19';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import CopyModelModal, { type CopyModelModalRef } from '../list/copyModelModal';
import ModelModal, { type ModelModalRef } from '../list/modelModal';

const api = vi.hoisted(() => ({
  createModel: vi.fn(), updateModel: vi.fn(), copyModel: vi.fn(), push: vi.fn(),
}));
vi.mock('@/app/cmdb/api', () => ({ useModelApi: () => api }));
vi.mock('@/console-layout', () => ({ useScreenAwareRouter: () => api }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({ selectedGroup: { id: 5 } }) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/app/cmdb/utils/common', () => ({ deepClone: structuredClone }));
vi.mock('@/app/cmdb/components/model-icon', () => ({ default: () => null }));
vi.mock('@/components/group-tree-select', () => ({ default: () => null }));
vi.mock('@/components/model-icons/selectIcon', () => ({ default: () => null }));
vi.mock('@/components/operate-modal', () => ({
  default: ({ visible, children, footer }: React.PropsWithChildren<{ visible: boolean; footer: React.ReactNode }>) =>
    visible ? <>{children}{footer}</> : null,
}));

const group = { classification_id: 'app', classification_name: 'Apps' };
const source = { classification_id: 'app', model_id: 'old', model_name: 'Old', icn: '', group: [6] };
const props = { modelGroupList: [group], onSuccess: vi.fn() };
beforeAll(() => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addListener: vi.fn(), removeListener: vi.fn() });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('新建沿用当前组织，默认拓扑层级为 none', async () => {
  const ref = createRef<ModelModalRef>();
  render(<ModelModal ref={ref} {...props} />);
  act(() => ref.current?.showModal({
    type: 'add', title: '', subTitle: '',
    modelForm: { classification_id: 'app', model_id: 'new', model_name: 'New' },
  }));
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(api.createModel).toHaveBeenCalledWith({
    classification_id: 'app', model_id: 'new', model_name: 'New',
    group: [5], app_topo_layer: 'none', icn: 'icon-cc-host',
  }));
});

it('编辑内置模型时保留 ID，允许修改名称并按数组提交组织', async () => {
  const ref = createRef<ModelModalRef>();
  render(<ModelModal ref={ref} {...props} />);
  act(() => ref.current?.showModal({
    type: 'edit', title: '', subTitle: '',
    modelForm: { ...source, is_pre: true, app_topo_layer: 'service', group: 6 },
  }));
  expect((screen.getByLabelText('id') as HTMLInputElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('name'), { target: { value: 'Renamed' } });
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(api.updateModel).toHaveBeenCalledWith('old', {
    classification_id: 'app', model_name: 'Renamed', group: [6],
    app_topo_layer: 'service', icn: 'icon-cc-host',
  }));
});

it('复制单独校验标识，先回调表单值再跳转新模型', async () => {
  const ref = createRef<CopyModelModalRef>();
  api.copyModel.mockResolvedValueOnce({ model_id: '3-copy' });
  render(<CopyModelModal ref={ref} {...props} />);
  act(() => ref.current?.showModal(source));
  fireEvent.change(screen.getByLabelText('id'), { target: { value: '3-copy' } });
  fireEvent.change(screen.getByLabelText('name'), { target: { value: 'A & B' } });
  fireEvent.click(screen.getByText('Model.relationships'));
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(api.push).toHaveBeenCalledWith(
    '/cmdb/assetManage/management/detail/attributes?model_id=3-copy&model_name=A+%26+B&icn=icon-cc-host&classification_id=app&is_pre=false',
  ));
  expect(api.copyModel).toHaveBeenCalledWith('old', {
    new_model_id: '3-copy', new_model_name: 'A & B', classification_id: 'app',
    copy_attributes: true, copy_relationships: true, group: [6], icn: 'icon-cc-host',
  });
  expect(props.onSuccess).toHaveBeenCalledBefore(api.push);
  expect(props.onSuccess).toHaveBeenCalledWith({
    model_id: '3-copy', model_name: 'A & B', classification_id: 'app',
    group: [6], copy_mode: ['attributes', 'relationships'],
  });
});
