'use client';

import type { ReactNode } from 'react';
import {
  BellOutlined,
  CloseOutlined,
  DeleteOutlined,
  EditOutlined,
  ExportOutlined,
  LinkOutlined,
} from '@ant-design/icons';
import PermissionWrapper from '@/components/permission';
import { useTranslation } from '@/utils/i18n';

export interface SelectionActionBarProps {
  count: number;
  canBatchEdit: boolean;
  showMonitorLink: boolean;
  canExport: boolean;
  onBatchEdit: () => void;
  onExport: () => void;
  onSubscribe: () => void;
  onMonitorLink: () => void;
  onDelete: () => void;
  onClear: () => void;
}

const actionButtonClassName =
  'inline-flex h-8 shrink-0 cursor-pointer flex-row items-center gap-1 rounded-md px-2.5 text-[13px] leading-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)] disabled:cursor-not-allowed disabled:opacity-40';

const quietButtonClassName =
  ' text-[var(--table-selection-fg)] hover:bg-[var(--table-selection-hover)]';

const dangerButtonClassName =
  ' text-[var(--table-selection-danger)] hover:bg-[var(--table-selection-danger-hover)]';

const ActionButton = ({
  label,
  icon,
  danger = false,
  disabled = false,
  onClick,
}: {
  label: string;
  icon: ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) => (
  <button
    type="button"
    className={`${actionButtonClassName}${danger ? dangerButtonClassName : quietButtonClassName}`}
    disabled={disabled}
    onClick={onClick}
  >
    <span className="inline-flex text-[14px] leading-none" aria-hidden="true">{icon}</span>
    <span className="whitespace-nowrap text-[13px] leading-none">{label}</span>
  </button>
);

const SelectionActionBar = ({
  count,
  canBatchEdit,
  showMonitorLink,
  canExport,
  onBatchEdit,
  onExport,
  onSubscribe,
  onMonitorLink,
  onDelete,
  onClear,
}: SelectionActionBarProps) => {
  const { t } = useTranslation();
  if (count <= 0) return null;

  const summary = `${t('common.checked')} ${count} ${t('common.items')}`;

  return (
    <div
      role="toolbar"
      aria-label={summary}
      className="absolute bottom-16 left-1/2 z-20 inline-flex h-10 w-max max-w-[calc(100%-2rem)] -translate-x-1/2 flex-row items-center gap-0.5 overflow-x-auto rounded-full bg-[var(--table-selection-bg)] px-1.5 text-[13px] leading-none text-[var(--table-selection-fg)] shadow-[var(--table-selection-shadow)]"
    >
      <span className="shrink-0 px-2 text-[var(--table-selection-muted)]">
        {t('common.checked')}{' '}
        <span className="font-medium tabular-nums text-[var(--table-selection-fg)]">{count}</span>
        {' '}{t('common.items')}
      </span>
      <span aria-hidden="true" className="mx-0.5 h-3.5 w-px shrink-0 bg-[var(--table-selection-line)]" />
      <PermissionWrapper requiredPermissions={['Edit']}>
        <ActionButton
          label={t('batchEdit')}
          icon={<EditOutlined />}
          disabled={!canBatchEdit}
          onClick={onBatchEdit}
        />
      </PermissionWrapper>
      {canExport ? <ActionButton label={t('export')} icon={<ExportOutlined />} onClick={onExport} /> : null}
      <ActionButton label={t('subscription.subscribe')} icon={<BellOutlined />} onClick={onSubscribe} />
      {showMonitorLink ? (
        <PermissionWrapper requiredPermissions={['Edit']}>
          <ActionButton
            label={t('Model.systemLinkageBatchSync')}
            icon={<LinkOutlined />}
            onClick={onMonitorLink}
          />
        </PermissionWrapper>
      ) : null}
      <PermissionWrapper requiredPermissions={['Delete']}>
        <ActionButton
          danger
          label={t('common.batchDelete')}
          icon={<DeleteOutlined />}
          onClick={onDelete}
        />
      </PermissionWrapper>
      <span aria-hidden="true" className="mx-0.5 h-3.5 w-px shrink-0 bg-[var(--table-selection-line)]" />
      <button
        type="button"
        aria-label={t('selectionBarClear')}
        className="inline-flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-full text-[14px] leading-none text-[var(--table-selection-muted)] hover:bg-[var(--table-selection-hover)] hover:text-[var(--table-selection-fg)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]"
        onClick={onClear}
      >
        <CloseOutlined aria-hidden="true" />
      </button>
    </div>
  );
};

export default SelectionActionBar;
