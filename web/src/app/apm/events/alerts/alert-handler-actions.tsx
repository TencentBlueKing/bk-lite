'use client';

import useApmApi from '@/app/apm/api';
import type { ApmAlert } from '@/app/apm/types';
import AlertHandlerActions, { type AlertActionProps } from '@/components/alert-handler-actions';
import { useTranslation } from '@/utils/i18n';

const labels = {
  claim: ['claim', '认领'],
  claimTitle: ['claimTitle', '确认认领该告警？'],
  claimContent: ['claimContent', '认领后你将成为该告警的处理人。'],
  closeTitle: ['closeConfirm', '确定关闭此告警？'],
  closeContent: ['closeConfirmDescription', '关闭后会追加人工关闭事件，确认继续？'],
  assign: ['assign', '分派'],
  assignTitle: ['assignTitle', '分派处理人'],
  assignPlaceholder: ['assignPlaceholder', '从告警所属组织选择处理人'],
  reassign: ['reassign', '转派'],
  reassignTitle: ['reassignTitle', '转派处理人'],
  reassignPlaceholder: ['reassignPlaceholder', '从告警所属组织选择处理人'],
  successfullyClaimed: ['successfullyClaimed', '认领成功'],
  successfullyAssigned: ['successfullyAssigned', '分派成功'],
  successfullyReassigned: ['successfullyReassigned', '转派成功'],
  successfullyClosed: ['closed', '告警已关闭'],
} as const;

export default function ApmAlertActions({
  alert, size = 'small', closeText, onSuccess
}: AlertActionProps & { alert: ApmAlert }) {
  const { t } = useTranslation();
  const { closeAlert, claimAlert, assignAlert, reassignAlert, getNotificationRecipients } = useApmApi();
  return (
    <AlertHandlerActions
      closeText={closeText}
      onSuccess={onSuccess}
      size={size}
      status={alert.status}
      handlers={alert.handlers}
      activeStatus="active"
      permissionPath="/apm/events/policies"
      stopRowClick
      disableCloseConfirm={alert.status !== 'active'}
      confirmText={t('apm.alerts.confirmAction', '确定')}
      cancelText={t('common.cancel', '取消')}
      text={(key) => t('apm.alerts.' + labels[key][0], labels[key][1])}
      loadUsers={() => {
        const ids = (alert.organizations || []).join(',');
        return ids ? getNotificationRecipients({ organization_ids: ids, limit: 100 }) : [];
      }}
      claim={() => claimAlert(alert.id)}
      close={() => closeAlert(alert.id)}
      assign={(ids) => assignAlert(alert.id, ids)}
      reassign={(ids) => reassignAlert(alert.id, ids)}
    />
  );
}
