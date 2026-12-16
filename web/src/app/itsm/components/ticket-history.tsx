'use client';

import { useState } from 'react';
import { Alert, Button, Input, Popconfirm, Radio, Tag, Timeline } from 'antd';
import { ItsmModal } from './interaction-surfaces';
import { LoadingOutlined, UserOutlined } from '@ant-design/icons';
import { nodeLabelId, runningNodeLabel } from '../constants/node-catalog';
import type { AutoExecutionReview, TicketHistoryItem, TicketProgressNode } from '../types';
import { NodeGlyph } from './node-glyph';
import { jobProgressLabel, TicketJobRecords } from './ticket-job-progress';
import { formatTicketTime } from './ticket-collaboration';
import { useTranslation } from '@/utils/i18n';

interface TicketHistoryProps {
  items: TicketHistoryItem[];
  nodes: TicketProgressNode[];
  retry?: (id: number) => Promise<void>;
  reconcile?: (id: number, review: AutoExecutionReview) => Promise<void>;
  busy?: boolean;
}

const ACTION_LABEL_KEYS: Record<string, string> = {
  '待核对': 'itsm.ticketHistory.pendingReview',
  '等待重试': 'itsm.ticketHistory.waitingRetry',
  '自动节点失败': 'itsm.ticketHistory.automaticNodeFailed',
  '自动处理': 'itsm.ticketHistory.automaticProcessing',
  '执行中': 'itsm.ticketHistory.running',
};

function historyActionLabel(item: TicketHistoryItem, t: (id: string, defaultMessage?: string) => string) {
  if (item.action === 'create') return t('itsm.ticketHistory.created');
  if (item.action === 'end') return t('itsm.ticketHistory.ended');
  const key = ACTION_LABEL_KEYS[item.action_label];
  return key ? t(key) : item.action_label;
}

function ExecutionReview({ item, onClose, onSubmit }: {
  item: TicketHistoryItem; onClose: () => void; onSubmit: NonNullable<TicketHistoryProps['reconcile']>;
}) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<AutoExecutionReview['outcome']>();
  const [note, setNote] = useState('');
  const [rawValue, setRawValue] = useState('');
  const failedRows = item.job_template ? (item.job_records || []).filter(record => ['failed', 'timeout', 'cancelled'].includes(record.status || '')) : [];
  const [row, setRow] = useState<number | undefined>(failedRows[0]?.row);
  const needsResult = outcome === 'executed' && !!item.result_field;
  const submit = async () => {
    if (!item.execution_id || !item.review_token || !outcome || !note.trim() || (item.job_template && !row)) return;
    const review: AutoExecutionReview = { review_token: item.review_token, outcome, note: note.trim() };
    if (item.job_template) review.row = row;
    if (needsResult) {
      try { review.result_value = JSON.parse(rawValue); }
      catch { throw new Error(t('itsm.ticketHistory.invalidJson')); }
    }
    await onSubmit(item.execution_id, review);
    onClose();
  };
  return <ItsmModal open title={t('itsm.ticketHistory.reviewTitle', undefined, { name: item.name })} onCancel={onClose} onOk={submit} okText={t('itsm.ticketHistory.confirmReview')}
    formValue={{ outcome, note, rawValue, row }} okButtonProps={{ disabled: !outcome || !note.trim() || (item.job_template && !row) || (needsResult && !rawValue.trim()) }}>
    <div className="flex flex-col gap-3">
      <div>{item.job_template ? t('itsm.ticketHistory.reviewTemplateInstruction') : t('itsm.ticketHistory.reviewJobInstruction', undefined, { jobId: item.job_id })}</div>
      {item.job_template && <Radio.Group aria-label={t('itsm.ticketHistory.reviewRows')} value={row} onChange={event => setRow(event.target.value)}>
        <div className="flex flex-col gap-2">{failedRows.map(record => <Radio key={record.row} value={record.row}>{t('itsm.ticketHistory.jobRow', undefined, { row: record.row, jobId: record.job_id })}</Radio>)}</div>
      </Radio.Group>}
      <Radio.Group value={outcome} onChange={event => setOutcome(event.target.value)}>
        <Radio value="executed">{item.job_template ? t('itsm.ticketHistory.executedContinueItem') : t('itsm.ticketHistory.executedContinueFlow')}</Radio>
        <Radio value="not_executed">{item.job_template ? t('itsm.ticketHistory.notExecutedRetryItem') : t('itsm.ticketHistory.notExecutedRetryAction')}</Radio>
      </Radio.Group>
      {item.job_template && outcome === 'not_executed' && <Alert type="warning" showIcon message={t('itsm.ticketHistory.verifyNoExternalEffect')} />}
      <label>{t('itsm.ticketHistory.reviewEvidence')}<Input.TextArea aria-label={t('itsm.ticketHistory.reviewEvidence')} placeholder={t('itsm.ticketHistory.reviewEvidencePlaceholder')} maxLength={2000} value={note} onChange={e => setNote(e.target.value)} /></label>
      {needsResult && <label>{t('itsm.ticketHistory.returnValue', undefined, { field: item.result_field })}<Input.TextArea aria-label={t('itsm.ticketHistory.verifiedReturnValue')} placeholder={t('itsm.ticketHistory.returnValuePlaceholder')} value={rawValue} onChange={e => setRawValue(e.target.value)} /></label>}
    </div>
  </ItsmModal>;
}

function eventTime(item: TicketHistoryItem) {
  return item.finished_at || item.started_at || '';
}

export function TicketHistory({ items, nodes, retry, reconcile, busy }: TicketHistoryProps) {
  const { t, locale } = useTranslation();
  const [review, setReview] = useState<TicketHistoryItem>();
  const nodeTypes = new Map(nodes.map((node) => [node.id, node.type === 'handle' ? 'manual' : node.type]));
  const latestRecorded = items.reduce((latest, item) => {
    if (item.state === 'current') return latest;
    const time = eventTime(item);
    return time > latest ? time : latest;
  }, '');
  return <><Timeline className="!pl-2 !pt-3" items={items.map((item) => {
    const type = nodeTypes.get(item.node_id) || 'unknown';
    const label = type === 'unknown' ? t('itsm.ticketHistory.workflowOperation') : t(nodeLabelId(type), t('itsm.ticketHistory.workflowOperation'));
    const executionId = item.execution_id;
    const note = item.action === 'auto' ? item.message : item.action === 'auto_reconcile' ? [item.message, item.opinion].filter(Boolean).join(' · ') : item.opinion;
    const time = eventTime(item);
    const shownTime = !time ? '' : item.state === 'current' && latestRecorded && time < latestRecorded
      ? t('itsm.ticketHistory.arrivedAt', undefined, { time: formatTicketTime(time, locale) })
      : formatTicketTime(time, locale);
    return {
      key: item.id,
      dot: <span aria-label={label} className="inline-flex rounded-lg bg-[var(--color-bg)]"><NodeGlyph type={type} compact /></span>,
      children: <div className="ml-2 flex flex-col gap-1.5 pb-2">
        <div className="flex flex-col gap-0.5">
          {shownTime ? <span className="text-xs leading-4 text-[var(--color-text-3)]">{shownTime}</span> : null}
          <span className="text-sm font-medium leading-5 text-[var(--color-text-1)]">{item.name}</span>
        </div>
        <div className="flex flex-wrap gap-1">
          {(item.operator || !item.executing) && <Tag icon={<UserOutlined />}>{item.operator === '系统' ? t('itsm.ticketHistory.system') : item.operator || t('itsm.ticket.unassigned')}</Tag>}
          {item.state === 'current' ? <Tag color="processing" icon={item.executing ? <LoadingOutlined /> : undefined}>{item.executing ? runningNodeLabel(type, t) : item.action === 'auto' ? historyActionLabel(item, t) : t('itsm.ticketHistory.pending')}</Tag> : null}
          {item.state === 'failed' ? <Tag color={item.action_label === '待核对' ? 'warning' : 'error'}>{item.action_label === '待核对' ? t('itsm.ticketHistory.pendingReview') : t('itsm.ticketHistory.executionFailed')}</Tag> : null}
          {['auto_retry', 'return', 'auto_reconcile', 'claim', 'transfer'].includes(item.action) ? <Tag>{historyActionLabel(item, t)}</Tag> : null}
        </div>
        {note ? <span className="whitespace-pre-wrap break-words text-xs text-[var(--color-text-2)]">{note}</span> : null}
        {item.job_progress && !!item.job_progress.total ? <details className="max-w-sm text-xs">
          <summary className="cursor-pointer py-1 text-[var(--color-primary)]">{jobProgressLabel(item.job_progress, item.job_records || [], t)} · {t('itsm.ticketHistory.jobRecords')}</summary>
          <TicketJobRecords progress={item.job_progress} records={item.job_records || []} />
        </details> : item.job_records?.map(record => <a key={record.job_id} className="self-start text-xs" target="_blank" rel="noopener noreferrer"
          href={`/job/execution/job-record?id=${record.job_id}`}>
          {t('itsm.ticketHistory.jobRowLabel', undefined, { row: record.row, jobId: record.job_id })}
        </a>)}
        {item.review_token && executionId && reconcile && <Button size="small" className="self-start" disabled={busy} onClick={() => setReview(item)}>{t('itsm.ticketHistory.reviewExecution')}</Button>}
        {item.can_retry && executionId && retry ? (
          <Popconfirm title={t('itsm.ticketHistory.retryConfirm', undefined, { name: item.name })} description={t('itsm.ticketHistory.retryDescription')} okText={t('itsm.ticketHistory.confirmRetry')} onConfirm={() => retry(executionId)}>
            <Button size="small" className="self-start" disabled={busy}>{t('itsm.ticketHistory.retryNode')}</Button>
          </Popconfirm>
        ) : null}
      </div>,
    };
  })} />{review && reconcile && <ExecutionReview item={review} onClose={() => setReview(undefined)} onSubmit={reconcile} />}</>;
}
