import { cloneElement, createRef, type ReactElement, type ReactNode } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { message } from 'antd';
import { afterEach, expect, it, vi } from 'vitest';
import { ALGORITHM_TYPES, type ModalRef } from '@/app/mlops/types';
import ReleaseModal from '../ReleaseModal';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock('@/utils/request', () => ({ default: () => client }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({ selectedGroup: { id: '3' } }) }));
vi.mock('@/components/group-tree-select', () => ({ default: () => null }));
vi.mock('@/components/operate-modal', () => ({
  default: ({ children, open, footer }: {
    children: ReactElement<{ initialValues: object }>;
    open: boolean;
    footer: ReactNode;
  }) => open ? <div>{cloneElement(children, { initialValues: fields })}{footer}</div> : null
}));

const fields = { name: 'demo', model_version: '2', train_job: 7, port: 9100, description: 'test' };

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

function openModal(algorithm: string, type: string, builtin = false) {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }));
  const ref = createRef<ModalRef>();
  const onSuccess = vi.fn();
  client.get.mockResolvedValue({ versions: [{ status: 'READY', version: 2 }] });
  vi.spyOn(message, 'success').mockImplementation(vi.fn());
  render(<ReleaseModal ref={ref} trainjobs={[]} activeTag={[algorithm]} onSuccess={onSuccess} />);
  act(() => ref.current!.showModal({ type, form: { ...fields, id: 27, team: ['4'], is_builtin: builtin } }));
  return onSuccess;
}

async function submit(algorithm: string, type: string, builtin = false) {
  const onSuccess = openModal(algorithm, type, builtin);
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
  expect(screen.queryByText('common.confirm')).toBeNull();
}

it.each(ALGORITHM_TYPES)('发布 %s 使用当前组织，保留模型版本和端口', async algorithm => {
  await submit(algorithm, 'add');
  expect(client.post).toHaveBeenCalledExactlyOnceWith('/mlops/' + algorithm + '_servings/', { ...fields, team: [3] });
  expect(client.patch).not.toHaveBeenCalled();
  expect(message.success).toHaveBeenCalledWith('model-release.publishSuccess');
});

it.each(ALGORITHM_TYPES)('编辑 %s 更新指定服务', async algorithm => {
  await submit(algorithm, 'edit');
  expect(client.patch).toHaveBeenCalledExactlyOnceWith('/mlops/' + algorithm + '_servings/27/', { ...fields, team: [4] });
  expect(client.post).not.toHaveBeenCalled();
  expect(message.success).toHaveBeenCalledWith('common.updateSuccess');
});

it('内置服务只提交组织变更，不查询训练任务版本', async () => {
  await submit('classification', 'edit', true);
  expect(client.patch).toHaveBeenCalledExactlyOnceWith('/mlops/classification_servings/27/', { team: [4] });
  expect(client.get).not.toHaveBeenCalled();
});

it('编辑失败时保留弹窗，允许用相同参数重试', async () => {
  const error = vi.spyOn(message, 'error').mockImplementation(vi.fn());
  vi.spyOn(console, 'error').mockImplementation(vi.fn());
  client.patch.mockRejectedValueOnce(new Error('test'));
  const onSuccess = openModal('classification', 'edit');
  await act(async () => {
    fireEvent.click(screen.getByText('common.confirm'));
  });
  expect(client.patch).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(error).toHaveBeenCalledWith('common.error'));
  expect(onSuccess).not.toHaveBeenCalled();
  expect(message.success).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
  expect(client.patch.mock.calls[1]).toEqual(client.patch.mock.calls[0]);
});
