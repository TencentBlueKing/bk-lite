import { Modal } from 'antd';

type ConfirmOptions = Omit<Parameters<typeof Modal.confirm>[0], 'centered' | 'okText' | 'cancelText'>;

export function confirmCentered(t: (key: string) => string, options: ConfirmOptions) {
  return Modal.confirm({
    centered: true,
    okText: t('common.confirm'),
    cancelText: t('common.cancel'),
    ...options,
  });
}

type DeleteOptions = Omit<ConfirmOptions, 'title' | 'content' | 'okButtonProps'>;

export function confirmDelete(t: (key: string) => string, options: DeleteOptions) {
  return confirmCentered(t, {
    title: t('common.delConfirm'),
    content: t('common.delConfirmCxt'),
    okButtonProps: { danger: true },
    ...options,
  });
}
