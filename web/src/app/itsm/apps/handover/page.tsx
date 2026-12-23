'use client';

import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Table, Tag, message, type TableColumnsType } from 'antd';
import { useItsmApi } from '../../api/useItsmApi';
import { showItsmError } from '../../components/error-feedback';
import { ItsmModal } from '../../components/interaction-surfaces';
import ItsmListTable, { itsmTableEmpty } from '../../components/itsm-list-table';
import { ItsmCreateButton, ItsmListToolbar, ItsmRowActions } from '../../components/list-controls';
import { UserNames } from '../../components/user-names';
import type { HandoverRecord, HandoverResult, HandoverResultStatus } from '../../types';
import { HandoverForm } from './handover-form';
import { useTranslation } from '@/utils/i18n';
import { formatTicketTime } from '../../components/ticket-collaboration';

const STATUS: Record<HandoverResultStatus, { labelKey: string; color: string }> = {
  pending: { labelKey: 'itsm.handover.statusPending', color: 'default' },
  succeeded: { labelKey: 'itsm.handover.statusSucceeded', color: 'success' },
  failed: { labelKey: 'itsm.handover.statusFailed', color: 'error' },
  skipped: { labelKey: 'itsm.handover.statusSkipped', color: 'default' },
  unconfirmed: { labelKey: 'itsm.handover.statusUnconfirmed', color: 'warning' },
};

function Summary({ results }: { results?: HandoverResult[] }) {
  const { t } = useTranslation();
  const counts = new Map<HandoverResultStatus, number>();
  for (const result of results || []) {
    counts.set(result.status, (counts.get(result.status) || 0) + 1);
  }
  return results?.length ? <div className="flex flex-wrap gap-y-1">
    {(Object.keys(STATUS) as HandoverResultStatus[]).map(key => counts.has(key)
      ? <Tag key={key} bordered={false} color={STATUS[key].color}>{t(STATUS[key].labelKey)} {counts.get(key)}</Tag> : null)}
  </div> : '—';
}

function resultMessage(value: string | undefined, t: ReturnType<typeof useTranslation>['t']) {
  const messages: Record<string, string> = {
    待执行: 'itsm.handover.messagePending',
    '原待办或处理人已变化，已跳过': 'itsm.handover.messageSkipped',
    '待办暂时无法转交所选人员': 'itsm.handover.messageTransferFailed',
  };
  return value ? (messages[value] ? t(messages[value]) : value) : '—';
}

function HandoverResults({ record, canRetry, onRetry, onClose }: {
  record: HandoverRecord;
  canRetry: boolean;
  onRetry: () => Promise<void>;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [pending, setPending] = useState(false);
  const retrying = useRef(false);
  const results = record.results || [];
  const hasRetryable = results.some(row => row.status === 'pending' || row.status === 'failed');
  const retry = async () => {
    if (!canRetry || !hasRetryable || retrying.current) return;
    retrying.current = true;
    setPending(true);
    try {
      await onRetry();
    } catch (failure) {
      showItsmError(failure, t('itsm.handover.retryFailed'), message.error);
    } finally {
      retrying.current = false;
      setPending(false);
    }
  };
  return <ItsmModal open width={720} title={t('itsm.handover.resultTitle')} confirmLoading={pending} onCancel={onClose}
    footer={<>
      <Button disabled={pending} onClick={onClose}>{t('itsm.handover.closeResult')}</Button>
      {canRetry && hasRetryable && <Button type="primary" loading={pending} onClick={() => void retry()}>{t('itsm.handover.retryItems')}</Button>}
    </>}>
    <div className="flex flex-col gap-3 py-2">
      <div>{record.from_user} → {record.to_user}</div>
      <Summary results={results} />
      {results.some(row => row.status === 'unconfirmed') &&
        <Alert type="warning" showIcon message={t('itsm.handover.unconfirmedWarning')} />}
      <Table<HandoverResult> rowKey={row => `${row.ticket_id}:${row.task_id ?? ''}`} size="small"
        scroll={{ y: 360 }} pagination={false} dataSource={results} locale={{ emptyText: itsmTableEmpty(t('itsm.handover.noItemResults')) }}
        columns={[
          { title: t('itsm.handover.ticketId'), dataIndex: 'ticket_id', width: 90 },
          { title: t('itsm.handover.taskId'), dataIndex: 'task_id', width: 90, render: value => value ?? '—' },
          { title: t('itsm.handover.status'), dataIndex: 'status', width: 90, render: (status: HandoverResultStatus) =>
            <Tag bordered={false} color={STATUS[status]?.color}>{STATUS[status] ? t(STATUS[status].labelKey) : '—'}</Tag> },
          { title: t('itsm.handover.message'), dataIndex: 'message', render: value => resultMessage(value, t) },
        ]} />
    </div>
  </ItsmModal>;
}

export default function Page() {
  const { t, locale } = useTranslation();
  const { ready, listHandovers, retryHandover } = useItsmApi();
  const [rows, setRows] = useState<HandoverRecord[]>([]);
  const [permissions, setPermissions] = useState({ create: false, retry: false });
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [keyword, setKeyword] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [resultId, setResultId] = useState<number>();
  const record = rows.find(row => row.id === resultId);

  useEffect(() => {
    if (!ready) return;
    let active = true;
    setLoading(true);
    setFailed(false);
    void listHandovers().then(data => {
      if (!active) return;
      setRows(data.items);
      setPermissions({ create: data.can_add === true, retry: data.can_retry === true });
    }).catch(() => {
      if (active) setFailed(true);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [ready, listHandovers, refresh]);

  const columns: TableColumnsType<HandoverRecord> = [
    { title: t('itsm.handover.fromUser'), dataIndex: 'from_user', render: (value: string) => <UserNames names={value ? [value] : []} /> },
    { title: t('itsm.handover.toUser'), dataIndex: 'to_user', render: (value: string) => <UserNames names={value ? [value] : []} /> },
    { title: t('itsm.handover.ticketCount'), render: (_, row) => Array.isArray(row.ticket_ids) ? row.ticket_ids.length : '--' },
    { title: t('itsm.handover.executionResult'), render: (_, row) => <Summary results={row.results} /> },
    { title: t('itsm.handover.createdAt'), dataIndex: 'created_at', width: 180, className: 'tabular-nums', render: value => value ? formatTicketTime(value, locale) : '--' },
    { title: t('itsm.handover.actions'), width: 160, render: (_, row) => <ItsmRowActions items={[
      { key: 'result', label: t('itsm.handover.viewResult'), kind: 'history', onClick: () => setResultId(row.id) },
    ]} /> },
  ];
  const filteredRows = rows.filter(row => `${row.from_user} ${row.to_user}`.toLowerCase().includes(keyword.trim().toLowerCase()));

  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, label: t('itsm.handover.search'), placeholder: t('itsm.handover.searchPeople') }}
      actions={permissions.create && <ItsmCreateButton onClick={() => setCreateOpen(true)}>{t('itsm.handover.new')}</ItsmCreateButton>} />
    {failed && <Alert className="mb-3" type="error" showIcon message={t('itsm.handover.recordsLoadFailed')}
      action={<Button size="small" onClick={() => setRefresh(value => value + 1)}>{t('itsm.handover.reload')}</Button>} />}
    <ItsmListTable<HandoverRecord> fill loading={loading} rowKey="id" columns={columns} queryKey={keyword}
      dataSource={filteredRows} locale={{ emptyText: t('itsm.handover.noRecords') }} />
    {createOpen && permissions.create && <HandoverForm onClose={() => setCreateOpen(false)} onCreated={created => {
      setRows(current => [created, ...current]);
      setCreateOpen(false);
      setResultId(created.id);
    }} />}
    {record && <HandoverResults key={record.id} record={record} canRetry={permissions.retry} onClose={() => setResultId(undefined)}
      onRetry={async () => {
        const updated = await retryHandover(record.id);
        setRows(current => current.map(row => row.id === updated.id ? updated : row));
      }} />}
  </div>;
}
