'use client';

import React from 'react';
import { Button, Space, type ButtonProps } from 'antd';

type ButtonAction = ButtonProps['onClick'];
type ConfirmState = Pick<ButtonProps, 'loading' | 'disabled'>;

export function renderConfirmCancel(
  t: (key: string) => string,
  onConfirm: ButtonAction,
  onCancel: ButtonAction,
  state: ConfirmState = {}
) {
  return (
    <div>
      <Button className="mr-[10px]" type="primary" {...state} onClick={onConfirm}>
        {t('common.confirm')}
      </Button>
      <Button onClick={onCancel}>{t('common.cancel')}</Button>
    </div>
  );
}

export interface FormFeedbackFooterProps {
  confirmText?: React.ReactNode;
  cancelText?: React.ReactNode;
  onConfirm?: () => void;
  onCancel?: () => void;
  confirmLoading?: boolean;
  confirmDisabled?: boolean;
  cancelDisabled?: boolean;
  confirmType?: 'primary' | 'default' | 'dashed' | 'link' | 'text';
  confirmDanger?: boolean;
  primaryFirst?: boolean;
  secondaryActions?: React.ReactNode;
  secondaryActionsPosition?: 'left' | 'right' | 'afterConfirm';
  extra?: React.ReactNode;
  confirmPopconfirm?: {
    title: React.ReactNode;
    description?: React.ReactNode;
    okText?: React.ReactNode;
    cancelText?: React.ReactNode;
    onConfirm?: () => void | Promise<void>;
  };
}

export const renderFormFeedbackFooter = ({
  confirmText = 'common.confirm',
  cancelText = 'common.cancel',
  onConfirm,
  onCancel,
  confirmLoading = false,
  confirmDisabled = false,
  cancelDisabled = false,
  confirmType = 'primary',
  confirmDanger = false,
  primaryFirst = true,
  secondaryActions,
  secondaryActionsPosition = 'left',
}: FormFeedbackFooterProps): React.ReactNode => {
  const confirm = (
    <Button
      type={confirmType}
      danger={confirmDanger}
      loading={confirmLoading}
      disabled={confirmDisabled}
      onClick={onConfirm}
    >
      {confirmText}
    </Button>
  );
  const cancel = (
    <Button
      disabled={cancelDisabled}
      onClick={onCancel}
    >
      {cancelText}
    </Button>
  );

  return (
    <Space>
      {secondaryActions && secondaryActionsPosition === 'left' ? secondaryActions : null}
      {primaryFirst ? (
        <>
          {confirm}
          {cancel}
        </>
      ) : (
        <>
          {cancel}
          {confirm}
        </>
      )}
      {secondaryActions && secondaryActionsPosition === 'right' ? secondaryActions : null}
    </Space>
  );
};

export default renderFormFeedbackFooter;

export function splitFormFeedbackProps<Props extends FormFeedbackFooterProps & { hideFooter?: boolean }>({
  confirmText,
  cancelText,
  onConfirm,
  onCancel,
  confirmLoading,
  confirmDisabled,
  cancelDisabled,
  confirmType,
  confirmDanger,
  primaryFirst,
  secondaryActionsPosition,
  extra,
  secondaryActions,
  hideFooter = false,
  ...containerProps
}: Props) {
  const footerProps = hideFooter ? null : {
    confirmText,
    cancelText,
    onConfirm,
    onCancel,
    confirmLoading,
    confirmDisabled,
    cancelDisabled,
    confirmType,
    confirmDanger,
    primaryFirst,
    secondaryActionsPosition,
    extra,
    secondaryActions,
  };
  return { containerProps, footerProps };
}
