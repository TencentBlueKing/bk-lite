'use client';

import React from 'react';
import AlertHandlerActions, { type AlertActionProps } from '@/components/alert-handler-actions';
import { useTranslation } from '@/utils/i18n';
import useLogApi from '@/app/log/api';
import useLogEventApi from '@/app/log/api/event';
import type { TableDataItem } from '@/app/log/types';

interface Props extends Omit<AlertActionProps, 'size'> {
  record: TableDataItem;
  requiredPermissions?: string[];
}

export default function LogAlertActions({ record, closeText, onSuccess, requiredPermissions }: Props) {
  const { t } = useTranslation();
  const { getAllUsers } = useLogApi();
  const { patchLogAlert, claimLogAlert, assignLogAlert, reassignLogAlert } = useLogEventApi();
  const id = record.id as React.Key;
  return (
    <AlertHandlerActions
      closeText={closeText}
      onSuccess={onSuccess}
      requiredPermissions={requiredPermissions}
      inline
      status={record.status}
      handlers={record.handlers}
      activeStatus="new"
      instPermissions={record.permission}
      text={(key) => t('log.event.' + key)}
      loadUsers={() => getAllUsers(Array.isArray(record.organizations) ? record.organizations : [])}
      claim={() => claimLogAlert(id)}
      close={() => patchLogAlert({ id: record.id, status: 'closed' })}
      assign={(ids) => assignLogAlert(id, ids)}
      reassign={(ids) => reassignLogAlert(id, ids)}
    />
  );
}
