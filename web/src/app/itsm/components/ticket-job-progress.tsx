import type { TicketJobProgress, TicketJobRecord } from '../types';
import { useTranslation } from '@/utils/i18n';

const statusLabelKeys: Record<string, string> = {
  pending: 'itsm.ticketJobs.pending', running: 'itsm.ticketJobs.running', cancelling: 'itsm.ticketJobs.cancelling',
  success: 'itsm.ticketJobs.success', failed: 'itsm.ticketJobs.failed', timeout: 'itsm.ticketJobs.timeout', cancelled: 'itsm.ticketJobs.cancelled',
};
const terminal = new Set(['success', 'failed', 'timeout', 'cancelled']);

export function jobProgressLabel(progress: TicketJobProgress, records: TicketJobRecord[], t: (id: string, defaultMessage?: string, values?: Record<string, string | number>) => string) {
  if (progress.mode === 'once') return t('itsm.ticketJobs.runOnce');
  const { total, batch_size: size } = progress;
  const parallel = progress.dispatch_mode === 'parallel' || (!progress.dispatch_mode && !size);
  if (!total) return parallel ? t('itsm.ticketJobs.parallel') : t('itsm.ticketJobs.sequentialBatch', undefined, { size });
  const completed = records.filter(record => terminal.has(record.status || '')).length;
  const dispatched = Math.max(0, ...records.map(record => record.row));
  const batch = size && size < total && dispatched ? t('itsm.ticketJobs.batch', undefined, { current: Math.ceil(dispatched / size), total: Math.ceil(total / size) }) : '';
  return t('itsm.ticketJobs.progress', undefined, { mode: parallel ? t('itsm.ticketJobs.parallelPrefix') : '', completed, total, batch });
}

export function TicketJobRecords({ progress, records }: { progress: TicketJobProgress; records: TicketJobRecord[] }) {
  const { t } = useTranslation();
  const byRow = new Map(records.map(record => [record.row, record]));
  const total = progress.total ?? records.length;
  return <ol aria-label={t('itsm.ticketJobs.records')} className="m-0 max-h-64 overflow-y-auto p-0 text-xs">
    {Array.from({ length: total }, (_, index) => {
      const row = index + 1;
      const record = byRow.get(row);
      return <li key={row} className="flex items-center gap-2 border-b border-[var(--color-border)] py-1.5 last:border-b-0">
        {progress.mode === 'each' && <span>{t('itsm.ticketJobs.item', undefined, { row })}</span>}
        <span>{record?.verified_success ? t('itsm.ticketJobs.verifiedSuccess') : record ? t(statusLabelKeys[record.status || ''] || 'itsm.ticketJobs.dispatched') : t('itsm.ticketJobs.notDispatched')}</span>
        {record && <div className="ml-auto flex flex-wrap gap-2">
          {(record.previous_job_ids || []).map(id => <a key={id} target="_blank" rel="noopener noreferrer" href={`/job/execution/job-record?id=${id}`}>{t('itsm.ticketJobs.historicalJob', undefined, { id })}</a>)}
          <a target="_blank" rel="noopener noreferrer" href={`/job/execution/job-record?id=${record.job_id}`}>{t('itsm.ticketJobs.job', undefined, { id: record.job_id })}</a>
        </div>}
      </li>;
    })}
  </ol>;
}
