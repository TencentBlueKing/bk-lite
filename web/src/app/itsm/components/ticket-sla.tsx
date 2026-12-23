'use client';

import { Empty, Tag } from 'antd';
import type { TicketSLAItem } from '../types';
import { formatTicketTime } from './ticket-collaboration';
import { useTranslation } from '@/utils/i18n';

const RESULT = {
  sent: { label: 'itsm.ticketSla.sent', color: 'success' },
  failed: { label: 'itsm.ticketSla.sendFailed', color: 'error' },
  skipped: { label: 'itsm.ticketSla.skipped', color: 'default' },
};

export function TicketSla({ records }: { records: TicketSLAItem[] }) {
  const { t, locale } = useTranslation();
  if (!records.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.ticketSla.unconfigured')} />;
  return <div className="flex flex-col gap-4 py-3">
    {records.map(record => {
      const label = t(record.target === 'response' ? 'itsm.ticketSla.responseTime' : 'itsm.ticketSla.resolutionTime');
      const status = t(record.paused ? 'itsm.ticketSla.paused' : record.breached ? 'itsm.ticketSla.overdue' : record.finished_at ? 'itsm.ticketSla.met' : 'itsm.ticketSla.running');
      const color = record.paused ? 'default' : record.breached ? 'error' : record.finished_at ? 'success' : 'processing';
      return <section key={record.target} aria-label={label} className="rounded-md border border-[var(--color-border)] p-3">
        <div className="flex items-center justify-between gap-2"><span className="font-medium">{label}</span><Tag color={color}>{status}</Tag></div>
        <div className="mt-2 flex flex-col gap-1 text-xs text-[var(--color-text-3)]">
          {record.warning_at && <span>{t('itsm.ticketSla.warningAt', undefined, { time: formatTicketTime(record.warning_at, locale) })}</span>}
          <time dateTime={record.due_at}>{t('itsm.ticketSla.dueAt', undefined, { time: formatTicketTime(record.due_at, locale) })}</time>
        </div>
        <ul aria-label={t('itsm.ticketSla.executionRecords', undefined, { name: label })} className="mt-3 flex flex-col gap-3">
          {record.notices?.map(notice => <li key={notice.id} className="flex flex-col gap-1 border-t border-[var(--color-border)] pt-2">
            <div className="flex flex-wrap items-center gap-2">
              <span>{t(notice.kind === 'warning' ? 'itsm.ticketSla.warning' : 'itsm.ticketSla.escalation')}</span>
              <Tag color={RESULT[notice.status].color}>{t(RESULT[notice.status].label)}</Tag>
            </div>
            <span className="text-xs text-[var(--color-text-3)]">{formatTicketTime(notice.triggered_at, locale)}</span>
            <div className="flex flex-wrap gap-1">{notice.recipients.map(user => <Tag key={user}>{user}</Tag>)}</div>
            {notice.message && <span className="text-xs text-[var(--color-text-3)]">{notice.message}</span>}
          </li>)}
          {!record.notices?.length && <li className="text-xs text-[var(--color-text-3)]">{t('itsm.ticketSla.noNotifications')}</li>}
        </ul>
      </section>;
    })}
  </div>;
}
