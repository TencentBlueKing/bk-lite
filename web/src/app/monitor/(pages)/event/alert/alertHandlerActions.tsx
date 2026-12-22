'use client';

import React from 'react';
import AlertHandlerActions, { type AlertActionProps } from '@/components/alert-handler-actions';
import { useTranslation } from '@/utils/i18n';
import useMonitorApi from '@/app/monitor/api';
import type { TableDataItem } from '@/app/monitor/types';

interface Props extends AlertActionProps {
  record: TableDataItem;
  requiredPermissions?: string[];
}

export default function MonitorAlertActions({ record, size = 'middle', closeText, onSuccess, requiredPermissions }: Props) {
  const { t } = useTranslation();
  const { patchMonitorAlert, claimMonitorAlert, assignMonitorAlert, reassignMonitorAlert, getAllUsers } =
    useMonitorApi();
  const id = record.id as React.Key;
  return (
    <AlertHandlerActions
      closeText={closeText}
      onSuccess={onSuccess}
      requiredPermissions={requiredPermissions}
      size={size}
      status={record.status}
      handlers={record.handlers}
      activeStatus="new"
      instPermissions={record.permission}
      text={(key) => t('monitor.events.' + key)}
      loadUsers={() => getAllUsers(Array.isArray(record.organizations) ? record.organizations : [])}
      claim={() => claimMonitorAlert(id)}
      close={() => patchMonitorAlert(id, { status: 'closed' })}
      assign={(ids) => assignMonitorAlert(id, ids)}
      reassign={(ids) => reassignMonitorAlert(id, ids)}
    />
  );
}
