'use client';

import { Alert, App, Button, Input } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { HandledRequestError } from '@/utils/request';
import { useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import { ticketActionLabel } from '../constants/node-catalog';
import type { TicketDetail } from '../types';
import { ItsmModal } from './interaction-surfaces';
import { useTranslation } from '@/utils/i18n';

export function TicketEngineRecovery({ ticket, refresh }: { ticket: TicketDetail; refresh: () => Promise<void> }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const start = ticket.start_recovery;
  const manual = ticket.manual_recovery;
  if (!start && !manual && !ticket.engine_pending) return null;

  const recover = async (confirmed = false) => {
    setBusy(true);
    try {
      if (start) {
        if (confirmed && !start.sent_at) return;
        await api.recoverStart(ticket.id, confirmed ? { id: start.id, action: 'confirmed_not_started', sent_at: start.sent_at!, reason: reason.trim() } : { id: start.id, action: 'check' });
      } else if (confirmed) {
        if (!manual?.token || !manual.sent_at) return;
        await api.recoverOperation(ticket.id, { decision: 'abandon', token: manual.token, sent_at: manual.sent_at, verified: true, reason: reason.trim() });
      } else {
        const result = await api.recoverOperation(ticket.id);
        if (result.status === 'pending') message.info(t('itsm.ticketRecovery.enginePendingRetained'));
      }
      setOpen(false);
      await refresh();
    } catch (error) {
      if (error instanceof HandledRequestError && error.status === 409) {
        message.info(t('itsm.ticketRecovery.enginePendingRetry'));
      } else {
        showItsmError(error, t('itsm.common.operationFailed'), message.error, true);
      }
    } finally {
      setBusy(false);
    }
  };
  const action = start ? t(start.kind === 'reopen' ? 'itsm.ticketRecovery.reopen' : 'itsm.ticketRecovery.submit') : manual ? ticketActionLabel(manual.action, t) : t('itsm.ticketRecovery.workflowStart');
  return <>
    <Alert type="warning" showIcon message={t('itsm.ticketRecovery.resultPending', undefined, { action })} description={t('itsm.ticketRecovery.description')}
      action={<div className="flex flex-wrap gap-2">
        {(start || manual?.can_check) && <Button loading={busy} onClick={() => void recover()}>{t('itsm.ticketRecovery.checkResult')}</Button>}
        {(start?.can_confirm || manual?.can_abandon) && <Button danger disabled={busy} onClick={() => { setReason(''); setOpen(true); }}>{t(start ? 'itsm.ticketRecovery.confirmNotStarted' : 'itsm.ticketRecovery.confirmNotAccepted')}</Button>}
      </div>} />
    {(start?.can_confirm || manual?.can_abandon) && <ItsmModal title={t(start ? 'itsm.ticketRecovery.confirmStartTitle' : 'itsm.ticketRecovery.confirmActionTitle')} open={open} formValue={reason} onCancel={() => setOpen(false)}
      okText={t(start ? 'itsm.ticketRecovery.resendStart' : 'itsm.ticketRecovery.clearPending')} okButtonProps={{ disabled: !reason.trim(), danger: true }} confirmLoading={busy}
      onOk={() => recover(true)}>
      {start ? <p>{t('itsm.ticketRecovery.startInstructions', undefined, { businessKey: start.business_key })}</p> : <p>{t('itsm.ticketRecovery.actionInstructions')}</p>}
      <label htmlFor="start-recovery-reason">{t('itsm.ticketRecovery.evidence')}</label>
      <Input.TextArea id="start-recovery-reason" rows={3} value={reason} maxLength={1000} onChange={e => setReason(e.target.value)} />
    </ItsmModal>}
  </>;
}
