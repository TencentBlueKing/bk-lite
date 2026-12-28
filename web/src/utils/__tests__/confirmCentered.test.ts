import { beforeEach, expect, it, vi } from 'vitest';
import { Modal } from 'antd';
import { confirmCentered, confirmDelete } from '../confirmCentered';

vi.mock('antd', () => ({ Modal: { confirm: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

it('forwards options, callbacks, and the AntD instance', async () => {
  const instance = { destroy: vi.fn(), update: vi.fn() };
  vi.mocked(Modal.confirm).mockReturnValue(instance);
  const t = vi.fn((key: string) => `translated:${key}`);
  const onOk = vi.fn(async () => 'done');
  const onCancel = vi.fn();
  const result = confirmCentered(t, {
    title: 'Remove item',
    content: 'Are you sure?',
    okButtonProps: { danger: true },
    onOk,
    onCancel,
  });

  expect(result).toBe(instance);
  expect(t.mock.calls).toEqual([['common.confirm'], ['common.cancel']]);
  expect(Modal.confirm).toHaveBeenCalledWith({
    centered: true,
    okText: 'translated:common.confirm',
    cancelText: 'translated:common.cancel',
    title: 'Remove item',
    content: 'Are you sure?',
    okButtonProps: { danger: true },
    onOk,
    onCancel,
  });
  const props = vi.mocked(Modal.confirm).mock.calls[0][0];
  await props.onOk?.(vi.fn());
  expect(onOk).toHaveBeenCalledOnce();
});

it('applies the shared delete copy and danger option', () => {
  const t = vi.fn((key: string) => key);
  const onOk = vi.fn();
  confirmDelete(t, { onOk });
  expect(Modal.confirm).toHaveBeenCalledWith({
    centered: true,
    okText: 'common.confirm',
    cancelText: 'common.cancel',
    title: 'common.delConfirm',
    content: 'common.delConfirmCxt',
    okButtonProps: { danger: true },
    onOk,
  });
});
