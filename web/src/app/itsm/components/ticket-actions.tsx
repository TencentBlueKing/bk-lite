'use client';

import { DownOutlined, UpOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Select } from 'antd';
import dayjs from 'dayjs';
import { useId, useState } from 'react';
import { ItsmModal as Modal } from '@/app/itsm/components/interaction-surfaces';
import { displayActionLabel, ticketActionLabel } from '../constants/node-catalog';
import { UserSelector } from './user-selector';
import type { TicketDetail, TicketTaskItem } from '../types';
import { useTranslation } from '@/utils/i18n';

const IMMEDIATE_ACTIONS = new Set(['claim', 'save', 'respond', 'resume', 'urge']);
const DANGER_ACTIONS = new Set(['reject', 'terminate', 'close']);

export interface OperationInput {
  return_node_id?: string;
  target?: string;
  opinion?: string;
}

interface Props {
  ticket: TicketDetail;
  busy: boolean;
  onTaskChange?: (taskId: number) => void;
  operate: (action: string, task?: TicketTaskItem, extra?: OperationInput) => Promise<boolean>;
}

interface PendingOperation {
  action: string;
  label: string;
  ticketId: number;
  taskId?: number;
}

export function TicketActions({ ticket, busy, operate, onTaskChange }: Props) {
  const { t } = useTranslation();
  const tasks = ticket.tasks.filter(task => task.can_operate);
  const [taskId, setTaskId] = useState<number>();
  const task = tasks.find(item => item.id === (onTaskChange ? ticket.selected_task_id : taskId)) || tasks[0];
  const [pending, setPending] = useState<PendingOperation>();
  const [moreOpen, setMoreOpen] = useState(false);
  const [target, setTarget] = useState<string[]>([]);
  const [opinion, setOpinion] = useState('');
  const [returnTarget, setReturnTarget] = useState<string>();
  const recipientInputId = useId();
  const returnTargetId = useId();
  const opinionInputId = useId();

  const taskActions = (task?.allowed_actions ?? []).filter(action => action !== 'return' || task?.return_targets?.length);
  const sideActions = ticket.allowed_actions ?? [];
  const action = pending?.action ?? '';
  const confirmationTask = tasks.find(item => item.id === pending?.taskId && item.allowed_actions?.includes(action));
  const opinionActions = pending?.taskId === undefined ? ticket.required_opinion_actions : confirmationTask?.required_opinion_actions;
  const requiresOpinion = opinionActions?.includes(action) ?? false;
  const returnOptions = (confirmationTask?.return_targets ?? []).map(candidate => ({
    value: candidate.node_id,
    label: candidate.name,
    completedAt: candidate.completed_at,
  }));
  const canOperate = pending?.ticketId === ticket.id && (pending.taskId === undefined ? sideActions.includes(action) : Boolean(confirmationTask));
  const canConfirm = canOperate
    && (!requiresOpinion || Boolean(opinion.trim()))
    && (action !== 'transfer' || target.length > 0)
    && (action !== 'return' || returnOptions.some(option => option.value === returnTarget));

  const select = (value: string, label: string) => {
    const selectedTask = taskActions.includes(value) ? task : undefined;
    const requiredActions = selectedTask ? selectedTask.required_opinion_actions : ticket.required_opinion_actions;
    if (IMMEDIATE_ACTIONS.has(value) && !requiredActions?.includes(value)) {
      void operate(value, selectedTask);
      return;
    }
    setPending({ action: value, label, ticketId: ticket.id, taskId: selectedTask?.id });
    setTarget([]);
    setOpinion('');
    setReturnTarget(undefined);
  };

  const primary = taskActions.includes('approve') ? 'approve' : taskActions.includes('submit') ? 'submit' : '';
  const available = new Set([...taskActions, ...sideActions]);
  const configured = ((task ? task.action_display : ticket.action_display) ?? []).filter(row => available.has(row.action));
  const configuredActions = new Set(configured.map(row => row.action));
  const isDecision = (action: string) => action === 'reject' || action === primary;
  const leading = ['save'].filter(action => available.has(action) && !configuredActions.has(action));
  const configuredProcess = configured.filter(row => !isDecision(row.action));
  const following = ['return', 'resume'].filter(action => available.has(action) && !configuredActions.has(action));
  const decision = configured.filter(row => isDecision(row.action)).map(row => row.action);
  if (available.has('reject') && !decision.includes('reject')) {
    const primaryIndex = decision.indexOf(primary);
    decision.splice(primaryIndex >= 0 ? primaryIndex : decision.length, 0, 'reject');
  }
  if (primary && !decision.includes(primary)) decision.push(primary);
  const shown = new Set([...leading, ...configuredProcess.map(row => row.action), ...following, ...decision]);
  const more = [...available].filter(action => !shown.has(action));
  const renderButton = (value: string, label = ticketActionLabel(value, t)) => (
    <Button key={value} type={value === primary ? 'primary' : 'default'} danger={DANGER_ACTIONS.has(value)}
      loading={value === primary && busy} disabled={busy} onClick={() => select(value, label)}>{label}</Button>
  );

  return <>
    <div role="group" aria-label={t('itsm.ticketActions.groupLabel')} className="flex flex-wrap items-center gap-2">
      {tasks.length > 1 ? <Select aria-label={t('itsm.ticketActions.taskSelector')} value={task?.id} disabled={busy} onChange={onTaskChange || setTaskId} options={tasks.map(item => ({ value: item.id, label: item.node_name || item.node_id }))} /> : null}
      {leading.map(value => renderButton(value))}
      {configuredProcess.map(row => renderButton(row.action, displayActionLabel(row, action => ticketActionLabel(action, t))))}
      {following.map(value => renderButton(value))}
      {more.length ? <Dropdown disabled={busy} open={moreOpen} onOpenChange={setMoreOpen} menu={{ items: more.map(value => ({ key: value, label: ticketActionLabel(value, t), danger: DANGER_ACTIONS.has(value), onClick: () => select(value, ticketActionLabel(value, t)) })) }}><Button disabled={busy} aria-expanded={moreOpen} className="inline-flex items-center gap-1">{t('itsm.ticketActions.more')}{moreOpen ? <UpOutlined aria-hidden className="text-xs" /> : <DownOutlined aria-hidden className="text-xs" />}</Button></Dropdown> : null}
      {decision.map(value => renderButton(value, displayActionLabel(configured.find(row => row.action === value) ?? { action: value }, action => ticketActionLabel(action, t))))}
    </div>
    <Modal formValue={{ target, opinion, returnTarget }} title={t('itsm.ticketActions.confirmAction', undefined, { action: pending?.label || '' })} open={Boolean(pending)}
      confirmLoading={busy} okText={t('itsm.ticketActions.confirm', undefined, { action: pending?.label || t('itsm.common.action') })} cancelText={t('itsm.common.cancel')}
      onCancel={() => setPending(undefined)} okButtonProps={{ disabled: !canConfirm }}
      onOk={async () => {
        if (!canConfirm) return;
        const success = await operate(action, confirmationTask, {
          opinion: opinion.trim(),
          ...(action === 'transfer' ? { target: target[0] } : {}),
          ...(action === 'return' ? { return_node_id: returnTarget } : {}),
        });
        if (success) setPending(undefined);
      }}>
      <div className="flex flex-col gap-4 py-3">
        {pending && !canOperate && <span role="alert">{t('itsm.ticketActions.unavailable')}</span>}
        {pending && pending.label !== ticketActionLabel(action, t) && <div className="text-sm text-[var(--color-text-3)]">{t('itsm.ticketActions.operationType', undefined, { action: ticketActionLabel(action, t) })}</div>}
        {canOperate && confirmationTask && <div className="text-sm text-[var(--color-text-3)]">{t('itsm.ticketActions.currentStep', undefined, { name: confirmationTask.node_name || confirmationTask.node_id })}</div>}
        {canOperate && action === 'reject' && <Alert type="info" showIcon message={t('itsm.ticketActions.rejectContinues')} />}
        {canOperate && action === 'withdraw' && <Alert type="warning" showIcon message={t('itsm.ticketActions.withdrawEnds')} />}
        {canOperate && action === 'close' && <Alert type="warning" showIcon message={t('itsm.ticketActions.closeEnds')} />}
        {canOperate && action === 'terminate' && <Alert type="warning" showIcon message={t('itsm.ticketActions.terminateEnds')} />}
        {canOperate && action === 'reopen' && <Alert type="info" showIcon message={t('itsm.ticketActions.reopenStarts')} />}
        {canOperate && action === 'transfer' && confirmationTask && <div className="flex flex-col gap-2">
          <label htmlFor={recipientInputId}>{t('itsm.ticketActions.recipient')}</label>
          <UserSelector key={`${ticket.id}:${confirmationTask.id}`} id={recipientInputId} ariaLabel={t('itsm.ticketActions.recipient')}
            multiple={false} placeholder={t('itsm.ticketActions.selectRecipient')} allowClear value={target} onChange={setTarget}
            transfer={{ ticketId: ticket.id, taskId: confirmationTask.id }} />
        </div>}
        {canOperate && action === 'return' && <div className="flex flex-col gap-2">
          <label htmlFor={returnTargetId}>{t('itsm.ticketActions.returnNode')}</label>
          <Select id={returnTargetId} aria-label={t('itsm.ticketActions.returnNode')} aria-required showSearch optionFilterProp="label"
            placeholder={t('itsm.ticketActions.selectCompletedNode')} notFoundContent={t('itsm.ticketActions.noReturnNodes')}
            value={returnOptions.some(option => option.value === returnTarget) ? returnTarget : undefined}
            options={returnOptions} onChange={setReturnTarget}
            optionRender={({ data }) => <div className="flex items-center justify-between gap-3">
              <span>{data.label}</span>
              <time className="text-xs text-[var(--color-text-3)]" dateTime={data.completedAt}>
                {dayjs(data.completedAt).format('YYYY-MM-DD HH:mm')}
              </time>
            </div>} />
        </div>}
        <div className="flex flex-col gap-2">
          <label htmlFor={opinionInputId}>{t('itsm.ticketActions.opinion')}{requiresOpinion && <span className="text-[var(--color-text-3)]">{t('itsm.ticketActions.required')}</span>}</label>
          <Input.TextArea id={opinionInputId} aria-label={t('itsm.ticketActions.opinion')} required={requiresOpinion} disabled={!canOperate}
            placeholder={requiresOpinion ? t('itsm.ticketActions.enterOpinion') : t('itsm.ticketActions.enterOptionalOpinion')} value={opinion} maxLength={2000}
            onChange={event => setOpinion(event.target.value)} rows={3} />
        </div>
      </div>
    </Modal>
  </>;
}
