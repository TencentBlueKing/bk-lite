'use client';

import React, { useEffect, useState } from 'react';
import { Button, Drawer } from 'antd';
import { useScreenAwareRouter } from '@/console-layout';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import useApiClient from '@/utils/request';
import {
  ScanResultBadge,
  scanNextStep,
  scanReasonText,
  scanStageText
} from '@/app/monitor/utils/scanResult';

interface ScanInstance {
  instance_id: string;
  instance_name?: string;
  blocker?: { label?: string; code?: string };
}

function visibleInstanceName(row: ScanInstance) {
  const name = String(row.instance_name || '').trim();
  if (!name || name === row.instance_id) return '—';
  return name;
}

const ScanResultDrawer: React.FC<{
  open: boolean;
  policy?: {
    id?: React.Key;
    name?: string;
    monitor_object?: React.Key;
    last_scan_result?: string | null;
    last_scan_at?: string | null;
    last_scan_detail?: Record<string, unknown>;
  } | null;
  onClose: () => void;
}> = ({ open, policy, onClose }) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { get } = useApiClient();
  const router = useScreenAwareRouter();
  const [rows, setRows] = useState<ScanInstance[]>([]);
  const [total, setTotal] = useState(0);
  const detail = policy?.last_scan_detail || {};
  const showInstances = policy?.last_scan_result === 'failed' || policy?.last_scan_result === 'zero_hit';

  useEffect(() => {
    if (!open || !policy?.id || !showInstances) {
      setRows([]);
      setTotal(0);
      return undefined;
    }
    let cancelled = false;
    get(`/monitor/api/monitor_policy/${String(policy.id)}/scan_instances/`)
      .then((data: { results?: ScanInstance[]; total?: number }) => {
        if (cancelled) return;
        setRows(data?.results || []);
        setTotal(data?.total || 0);
      })
      .catch(() => {
        if (!cancelled) {
          setRows([]);
          setTotal(0);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [get, open, policy?.id, showInstances]);

  return (
    <Drawer title={policy?.name || t('monitor.events.lastScan')} open={open} width={480} onClose={onClose}>
      <dl className="mb-4 grid grid-cols-[72px_1fr] gap-x-3 gap-y-2 text-[var(--color-text-2)]">
        <dt className="text-[var(--color-text-3)]">{t('monitor.events.scanConclusion')}</dt>
        <dd className="m-0">
          <ScanResultBadge result={policy?.last_scan_result} t={t} />
          {policy?.last_scan_at ? (
            <span className="ml-2 text-[12px] text-[var(--color-text-3)]">
              {convertToLocalizedTime(policy.last_scan_at)}
            </span>
          ) : null}
        </dd>
        <dt className="text-[var(--color-text-3)]">{t('monitor.events.scanStageLabel')}</dt>
        <dd className="m-0">{scanStageText(detail.stage, t)}</dd>
        <dt className="text-[var(--color-text-3)]">{t('monitor.events.scanReasonLabel')}</dt>
        <dd className="m-0">
          {scanReasonText(detail, t)}
          {detail.locked_rounds
            ? ` · ${t('monitor.events.lockedRounds', undefined, { rounds: Number(detail.locked_rounds) })}`
            : ''}
        </dd>
        <dt className="text-[var(--color-text-3)]">{t('monitor.events.scanCountsLabel')}</dt>
        <dd className="m-0">
          {t('monitor.events.scanCounts', undefined, {
            covered: String(detail.covered ?? '--'),
            hit: String(detail.hit ?? '--'),
            alerts: String(detail.new_alerts ?? '--')
          })}
        </dd>
        <dt className="text-[var(--color-text-3)]">{t('monitor.events.scanNextStepLabel')}</dt>
        <dd className="m-0 text-[var(--color-text-1)]">{scanNextStep(policy?.last_scan_result, t) || '--'}</dd>
      </dl>
      {showInstances ? (
        <div className="flex flex-col gap-2">
          <div className="text-[12px] text-[var(--color-text-3)]">
            {t('monitor.events.scanInstancesTotal', undefined, { total })}
          </div>
          {rows.map((row) => (
            <Button
              key={row.instance_id}
              type="link"
              className="h-auto justify-start px-0 text-left"
              onClick={() => {
                const params = new URLSearchParams({
                  object_id: String(policy?.monitor_object || ''),
                  chain_instance: row.instance_id,
                  chain_hop: 'data',
                  policy_id: String(policy?.id || ''),
                });
                router.push(`/monitor/view?${params.toString()}`);
              }}
            >
              {visibleInstanceName(row)} · {row.blocker?.label || '--'}
            </Button>
          ))}
        </div>
      ) : null}
    </Drawer>
  );
};

export default ScanResultDrawer;
