'use client';

import { Alert, Button, Tag } from 'antd';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../../api/useItsmApi';
import { ItsmDrawer } from '../../components/interaction-surfaces';
import CustomTable from '@/components/custom-table';
import { formatTicketTime } from '../../components/ticket-collaboration';
import { useTranslation } from '@/utils/i18n';

export interface ScheduleHistoryTarget {
  id?: number;
  name?: string;
}

interface ScheduleRun {
  id: number;
  schedule_name: string;
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'unconfirmed';
  due_at: string;
  finished_at: string | null;
  message: string;
  ticket_id: number | null;
}

const STATUS = {
  pending: 'default',
  running: 'processing',
  succeeded: 'success',
  failed: 'error',
  unconfirmed: 'warning',
};

export function ScheduleRunHistory({ target, onClose }: { target: ScheduleHistoryTarget; onClose: () => void }) {
  const { t, locale } = useTranslation();
  const { listScheduleRuns } = useItsmApi();
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [rows, setRows] = useState<ScheduleRun[]>([]);
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const load = useCallback(() => listScheduleRuns(page, target.id), [listScheduleRuns, page, target.id]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    void load().then((response) => {
      if (!active) return;
      const result = response as { items: ScheduleRun[]; count: number };
      setRows(result.items);
      setCount(result.count);
    }).catch((cause: unknown) => {
      if (active) setError(cause instanceof Error ? cause.message : t('itsm.scheduleHistory.loadFailed'));
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [load, revision, t]);

  return <ItsmDrawer fill open title={target.name ? t('itsm.scheduleHistory.namedTitle', undefined, { name: target.name }) : t('itsm.scheduleHistory.title')} onCancel={onClose}>
    <div className="mb-3 flex shrink-0 justify-end"><Button onClick={() => refresh(value => value + 1)}>{t('itsm.scheduleHistory.refresh')}</Button></div>
    {error && <Alert className="mb-3 shrink-0" type="error" message={error} />}
    <div className="min-h-0 flex-1"><CustomTable<ScheduleRun> rowKey="id" loading={loading} dataSource={rows}
      pagination={{ current: page, pageSize: 20, total: count, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: t('itsm.scheduleHistory.task'), dataIndex: 'schedule_name' },
        { title: t('itsm.scheduleHistory.scheduledTime'), dataIndex: 'due_at', render: value => formatTicketTime(value, locale) },
        { title: t('itsm.scheduleHistory.finishedTime'), dataIndex: 'finished_at', render: value => value ? formatTicketTime(value, locale) : '—' },
        { title: t('itsm.scheduleHistory.status'), dataIndex: 'status', render: (_value, row) => <Tag bordered={false} color={STATUS[row.status]}>{t(`itsm.scheduleHistory.${row.status}`)}</Tag> },
        { title: t('itsm.scheduleHistory.ticket'), dataIndex: 'ticket_id', render: (_value, row) => row.ticket_id ? <Link href={`/itsp/tickets/${row.ticket_id}`}>{t('itsm.scheduleHistory.viewTicket')}</Link> : '—' },
        { title: t('itsm.scheduleHistory.message'), dataIndex: 'message', render: value => value || '—' },
      ]}
    /></div>
  </ItsmDrawer>;
}
