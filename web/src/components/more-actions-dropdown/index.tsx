import React from 'react';
import { Button, Dropdown, Modal } from 'antd';
import { MoreOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import PermissionWrapper from '@/components/permission';

export interface MoreActionsDropdownItem {
  key: string;
  label: React.ReactNode;
  onClick?: (e?: React.MouseEvent) => unknown;
  permission?: string | string[];
  disabled?: boolean;
  danger?: boolean;
  icon?: React.ReactNode;
  confirm?: {
    title: React.ReactNode;
    content?: React.ReactNode;
    okText?: React.ReactNode;
    cancelText?: React.ReactNode;
  };
}

export interface MoreActionsDropdownProps {
  items: MoreActionsDropdownItem[];
  ariaLabel?: string;
  placement?: 'bottomRight' | 'bottomLeft' | 'bottom' | 'topRight' | 'topLeft' | 'top';
  trigger?: ('click' | 'hover' | 'contextMenu')[];
  stopPropagation?: boolean;
  buttonSize?: 'small' | 'middle' | 'large';
  buttonType?: 'text' | 'link' | 'default';
  buttonClassName?: string;
  overlayClassName?: string;
  iconStyle?: React.CSSProperties;
  /** 菜单文字对齐。默认居中，画布等纯文字菜单可传 start。 */
  labelAlign?: 'center' | 'start';
}

const MoreActionsDropdown: React.FC<MoreActionsDropdownProps> = ({
  items,
  ariaLabel,
  placement = 'bottomRight',
  trigger = ['click'],
  stopPropagation = false,
  buttonSize = 'small',
  buttonType = 'text',
  buttonClassName,
  overlayClassName,
  iconStyle,
  labelAlign = 'center',
}) => {
  const { t } = useTranslation();
  const label = ariaLabel ?? t('common.more');

  const runItem = (item: MoreActionsDropdownItem) => {
    if (item.disabled) return;
    if (item.confirm) {
      Modal.confirm({
        title: item.confirm.title,
        content: item.confirm.content,
        okText: item.confirm.okText ?? t('common.confirm'),
        cancelText: item.confirm.cancelText ?? t('common.cancel'),
        centered: true,
        onOk: () => Promise.resolve(item.onClick?.()),
      });
      return;
    }
    Promise.resolve(item.onClick?.()).catch(() => undefined);
  };

  const toMenuItem = (item: MoreActionsDropdownItem): {
    key: string;
    label: React.ReactNode;
    disabled?: boolean;
    danger?: boolean;
    onClick?: (info: { domEvent: React.MouseEvent | React.KeyboardEvent }) => void;
  } => {
    const requiredPermissions = item.permission
      ? Array.isArray(item.permission)
        ? item.permission
        : [item.permission]
      : null;
    const itemNode = (
      <span
        className={
          labelAlign === 'start'
            ? 'flex items-center justify-start gap-2 whitespace-nowrap text-left'
            : 'flex w-full items-center justify-center gap-2 text-center'
        }
      >
        {item.icon}
        {item.label}
      </span>
    );
    return {
      key: item.key,
      label: requiredPermissions ? (
        <PermissionWrapper requiredPermissions={requiredPermissions}>
          {itemNode}
        </PermissionWrapper>
      ) : (
        itemNode
      ),
      disabled: item.disabled,
      danger: item.danger,
      onClick: ({ domEvent }) => {
        if (stopPropagation) domEvent.stopPropagation();
        runItem(item);
      },
    };
  };

  const menuOverlayClassName = [
    overlayClassName,
    labelAlign === 'start'
      ? '[&_.ant-dropdown-menu]:!min-w-0 [&_.ant-dropdown-menu]:w-max'
      : null,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <Dropdown
      menu={{
        items: items.map(toMenuItem),
      }}
      trigger={trigger}
      placement={placement}
      overlayClassName={menuOverlayClassName || undefined}
    >
      <Button
        type={buttonType}
        size={buttonSize}
        aria-label={label}
        icon={<MoreOutlined aria-hidden="true" style={iconStyle} />}
        className={buttonClassName}
        onClick={(e) => {
          if (stopPropagation) e.stopPropagation();
        }}
        onMouseDown={(e) => {
          if (stopPropagation) e.stopPropagation();
        }}
      />
    </Dropdown>
  );
};

export default MoreActionsDropdown;
