'use client';

import { useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Tag, type TableColumnsType } from 'antd';
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import CustomTable from '@/components/custom-table';
import { itsmTableEmpty } from './itsm-list-table';
import { useItsmApi } from '../api/useItsmApi';
import type { TicketExportRecord } from '../types';
import { ItsmDrawer } from './interaction-surfaces';
import { ItsmListToolbar } from './list-controls';
import { showItsmError } from './error-feedback';
import { useTranslation } from '@/utils/i18n';

const STATUS = {
  pending: { label: 'itsm.ticketExportHistory.pending', color: 'default' },
  running: { label: 'itsm.ticketExportHistory.running', color: 'processing' },
  done: { label: 'itsm.ticketExportHistory.done', color: 'success' },
  failed: { label: 'itsm.ticketExportHistory.failed', color: 'error' },
};

export function TicketExportHistory({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const { listTicketExports, retryTicketExport, downloadTicketExport } = useItsmApi();
  const { message } = App.useApp();
  const [rows, setRows] = useState<TicketExportRecord[]>([]);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState({ current: 1, size: 20 });
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<number | null>(null);
  const actionLock = useRef(false);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    setLoading(true);
    const load = async () => {
      try {
        const result = await listTicketExports(page.current, page.size);
        if (!active) return;
        setRows(result.items);
        setCount(result.count);
        setError('');
        if (result.items.some(item => item.status === 'pending' || item.status === 'running')) {
          timer = setTimeout(() => void load(), 2500);
        }
      } catch {
        if (active) setError(t('itsm.ticketExportHistory.loadFailed'));
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => { active = false; clearTimeout(timer); };
  }, [listTicketExports, page, refresh, t]);

  const operate = async (item: TicketExportRecord) => {
    if (actionLock.current) return;
    actionLock.current = true;
    setBusy(item.id);
    try {
      if (item.status === 'failed') {
        await retryTicketExport(item.id);
        setPage(current => ({ ...current, current: 1 }));
        message.success(t('itsm.ticketExportHistory.retrySubmitted'));
        return;
      }
      const file = await downloadTicketExport(item.id);
      const url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = item.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (failure) {
      const fallback = item.status === 'failed' ? t('itsm.ticketExportHistory.retryFailed') : t('itsm.ticketExportHistory.downloadFailed');
      showItsmError(failure, fallback, message.error);
    } finally {
      actionLock.current = false;
      setBusy(null);
    }
  };

  const columns: TableColumnsType<TicketExportRecord> = [
    { title: t('itsm.ticketExportHistory.submittedAt'), dataIndex: 'created_at', width: 150, className: 'tabular-nums', render: value => dayjs(value).format('YYYY-MM-DD HH:mm:ss') },
    { title: t('itsm.ticketExportHistory.status'), dataIndex: 'status', width: 85, render: (value: TicketExportRecord['status']) => <Tag bordered={false} color={STATUS[value].color}>{t(STATUS[value].label)}</Tag> },
    { title: t('itsm.ticketExportHistory.ticketCount'), dataIndex: 'count', width: 75, className: 'tabular-nums',
      render: (value, item) => item.status === 'done' ? value : '—' },
    { title: t('itsm.ticketExportHistory.fileOrNote'), render: (_, item) => <span className="break-all">
      {item.error || (item.status === 'done' ? item.downloadable ? item.filename : t('itsm.ticketExportHistory.fileExpired') : '—')}
    </span> },
    { title: t('itsm.ticketExportHistory.action'), width: 95, render: (_, item) => {
      if (item.status !== 'failed' && !item.downloadable) return '—';
      return <Button type="link" size="small" loading={busy === item.id} disabled={busy !== null && busy !== item.id}
        icon={item.downloadable ? <DownloadOutlined /> : undefined} onClick={() => void operate(item)}>
        {item.downloadable ? t('itsm.ticketExportHistory.download') : t('itsm.common.retry')}
      </Button>;
    } },
  ];

  return <ItsmDrawer fill open title={t('itsm.ticketExportHistory.title')} width="min(860px, 100vw)" onCancel={onClose}>
    <div className="shrink-0"><ItsmListToolbar actions={<Button icon={<ReloadOutlined />} onClick={() => setRefresh(value => value + 1)}>{t('itsm.ticketCenter.refreshList')}</Button>} /></div>
    {error && <Alert className="mb-3 shrink-0" type="error" showIcon message={error} />}
    <div className="min-h-0 flex-1"><CustomTable<TicketExportRecord> loading={loading} rowKey="id" columns={columns} dataSource={rows}
      locale={{ emptyText: itsmTableEmpty(t('itsm.ticketExportHistory.empty')) }}
      pagination={{
        total: count, current: page.current, pageSize: page.size, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100],
        onChange: (current, size) => setPage({ current: size === page.size ? current : 1, size }),
      }} /></div>
  </ItsmDrawer>;
}
