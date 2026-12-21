'use client';

import { Alert, Table, Tag, Tooltip } from 'antd';
import type { JobRecordDetail, JobRecordFile } from '../types';
import { useTranslation } from '@/utils/i18n';

interface WriteResult {
  file_name: string;
  success: boolean;
  skipped?: boolean;
  source_dir?: string;
}

interface TargetResult {
  target_key: string;
  status: string;
  skip_only?: boolean;
  file_results?: WriteResult[];
}

type SourceTargetId = NonNullable<JobRecordFile['source_target_id']>;

export function sourceRows(files: JobRecordFile[] = []) {
  const rows = new Map<SourceTargetId, { id: SourceTargetId; host: string; ip: string; count: number; bytes: number; error: string }>();
  for (const f of files) {
    if (f.source_kind !== 'target' || !f.source_target_id) continue;
    const id = f.source_target_id;
    const row = rows.get(id) || { id, host: f.source_target_name || '', ip: f.source_target_ip || '', count: 0, bytes: 0, error: '' };
    if (f.file_key) { row.count++; row.bytes += f.size || 0; }
    if (f.pull_error) row.error = f.pull_error;
    rows.set(id, row);
  }
  return [...rows.values()].sort((a, b) => Number(!!b.error) - Number(!!a.error));
}

export function SourcePullResults({ detail }: { detail: JobRecordDetail }) {
  const { t } = useTranslation();
  const rows = sourceRows(detail.files);
  if (rows.length < 2) return rows[0]?.error ? <Alert type="error" showIcon message={rows[0].error} /> : null;
  const results: TargetResult[] = detail.execution_results || [];
  const skipped = results.reduce((n, r) => n + (r.file_results?.filter(f => f.skipped).length || 0), 0);
  const summary = (key: string, success: number, failed: number) => t(key).replace('{success}', String(success)).replace('{failed}', String(failed));
  return <section className="mb-3">
    <div className="mb-2 flex flex-wrap gap-2">
      <Tag>{summary('job.pullSummary', rows.filter(r => r.count && !r.error).length, rows.filter(r => r.error).length)}</Tag>
      <Tag>{summary('job.writeSummary', results.filter(r => r.status === 'success' && !r.skip_only).length,
        results.filter(r => ['failed', 'timeout'].includes(r.status)).length)}</Tag>
      {skipped > 0 && <Tag>{t('job.skippedCount').replace('{count}', String(skipped))}</Tag>}
    </div>
    <Table size="small" rowKey="id" dataSource={rows} pagination={false} scroll={{ y: 200 }} columns={[
      { title: t('job.sourceHost'), render: (_, r) => `${r.host} (${r.ip})` },
      { title: t('job.status'), render: (_, r) => <Tag color={r.error ? 'error' : r.count ? 'success' : 'default'}>
        {t(r.error ? 'job.pullFailed' : r.count ? 'job.pulled' : 'job.pendingPull')}</Tag> },
      { title: t('job.matchedFiles'), render: (_, r) => r.count ? t('job.matchedSize').replace('{count}', String(r.count))
        .replace('{size}', (r.bytes / 1024 ** 2).toFixed(1)) : '—' },
      { title: t('job.pullNote'), ellipsis: true, render: (_, r) => <Tooltip title={r.error}>{r.error || '—'}</Tooltip> },
    ]} />
  </section>;
}

export function SourceWriteDetails({ detail, targetKey }: { detail: JobRecordDetail; targetKey?: string }) {
  const { t } = useTranslation();
  if (!detail.files?.some(f => f.source_kind === 'target')) return null;
  const targets: TargetResult[] = detail.execution_results || [];
  const files = targets.find(r => String(r.target_key) === targetKey)?.file_results || [];
  const written = files.filter(f => f.success && !f.skipped && f.source_dir);
  const dirs = [...new Set(written.map(f => `${f.source_dir}/`))].join(', ');
  const skipped = files.filter(f => f.skipped);
  if (!written.length && !skipped.length) return null;
  return <div className="px-4 py-2 text-sm">
    {written.length > 0 && <div>{t('job.writtenDirs').replace('{dirs}', dirs).replace('{count}', String(written.length))}</div>}
    {skipped.map((f, index) => <div key={index}><Tag>{t('job.copySkipped')}</Tag>{f.file_name} · {t('job.selfCopySkipped')}</div>)}
  </div>;
}
