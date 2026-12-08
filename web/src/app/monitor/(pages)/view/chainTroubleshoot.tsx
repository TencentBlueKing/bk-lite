'use client';

import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import useViewApi from '@/app/monitor/api/view';
import { StatusToneBadge, StatusTone } from '@/app/monitor/utils/statusTone';

interface ChainHop {
  key: string;
  state: string;
  summary: string;
  reason?: string;
  next_step?: string;
  evidence?: {
    lost_plugins?: string[];
    policies?: Array<Record<string, unknown>>;
    alerts?: Array<Record<string, unknown>>;
    reported_instance_ids?: string[];
  };
}

interface ChainPayload {
  diagnosed_at?: string | null;
  data_cached_at?: string | null;
  hops?: ChainHop[];
}

const HOP_TONE: Record<string, StatusTone> = {
  pass: 'success',
  warn: 'warning',
  stop: 'fail',
  na: 'neutral',
  pending: 'neutral',
  unchecked: 'neutral',
};

const ChainTroubleshoot: React.FC<{
  monitorObject: React.Key;
  instanceId: string;
  focusHop?: string;
  policyId?: string;
  alertId?: string;
}> = ({ monitorObject, instanceId, focusHop, policyId, alertId }) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getInstanceChain, diagnoseInstanceChain } = useViewApi();
  const [payload, setPayload] = useState<ChainPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [diagnosing, setDiagnosing] = useState(false);

  useEffect(() => {
    if (!instanceId) return undefined;
    let cancelled = false;
    setLoading(true);
    const sourceHop = (focusHop === 'scan' && policyId) || (focusHop === 'notice' && alertId) ? focusHop : undefined;
    getInstanceChain(monitorObject, instanceId, sourceHop)
      .then((data: ChainPayload) => {
        if (!cancelled) setPayload(data);
      })
      .catch(() => {
        if (!cancelled) setPayload(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [getInstanceChain, instanceId, monitorObject, focusHop, policyId, alertId]);

  const hops = payload?.hops || [];
  const blocked = hops.some(
    (hop) => (hop.key === 'access' || hop.key === 'collector') && hop.state === 'stop'
  );

  const diagnose = async () => {
    setDiagnosing(true);
    try {
      setPayload(await diagnoseInstanceChain(monitorObject, instanceId));
    } finally {
      setDiagnosing(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto p-1">
      <div className="flex items-center justify-between gap-3">
        <div className="text-[var(--color-text-2)]">{t('monitor.views.chainIntro')}</div>
        <Button type="primary" disabled={blocked || loading} loading={diagnosing} onClick={diagnose}>
          {t('monitor.views.chainDiagnose')}
        </Button>
      </div>
      {payload?.diagnosed_at ? (
        <div className="text-[12px] text-[var(--color-text-3)]">
          {t('monitor.views.chainDiagnosedAt')} {convertToLocalizedTime(payload.diagnosed_at)}
          {payload.data_cached_at
            ? ` · ${t('monitor.views.chainCachedAt')} ${convertToLocalizedTime(payload.data_cached_at)}`
            : ''}
        </div>
      ) : null}
      {hops.map((hop) => (
        <section
          key={hop.key}
          className={`rounded border border-solid border-[var(--color-border-1)] p-3 ${
            focusHop === hop.key ? 'ring-1 ring-[var(--color-primary)]' : ''
          }`}
        >
          <div className="mb-1 flex items-center gap-2">
            <span className="font-medium text-[var(--color-text-1)]">{t(`monitor.views.chainHop.${hop.key}`)}</span>
            <StatusToneBadge
              tone={HOP_TONE[hop.state] || 'neutral'}
              label={t(`monitor.views.chainState.${hop.state}`)}
            />
            {hop.key === 'scan' && policyId ? (
              <span className="text-[12px] text-[var(--color-text-3)]">#{policyId}</span>
            ) : null}
            {hop.key === 'notice' && alertId ? (
              <span className="text-[12px] text-[var(--color-text-3)]">#{alertId}</span>
            ) : null}
          </div>
          <div className="text-[var(--color-text-1)]">{hop.summary}</div>
          {hop.reason ? <div className="mt-1 text-[var(--color-text-2)]">{hop.reason}</div> : null}
          {hop.next_step ? (
            <div className="mt-1 text-[var(--color-text-3)]">{hop.next_step}</div>
          ) : null}
          {hop.evidence?.lost_plugins?.length ? (
            <div className="mt-1 text-[var(--color-text-2)]">{hop.evidence.lost_plugins.join('、')}</div>
          ) : null}
          {hop.evidence?.policies?.map((policy) => (
            <div key={String(policy.id)} className="mt-1 text-[12px] text-[var(--color-text-2)]">
              {String(policy.name || policy.id)} ·{' '}
              {policy.last_scan_result ? t(`monitor.events.scanResult.${String(policy.last_scan_result)}`) : '--'}
            </div>
          ))}
          {hop.evidence?.alerts?.map((alert) => (
            <div key={String(alert.alert_id)} className="mt-1 text-[12px] text-[var(--color-text-2)]">
              #{String(alert.alert_id)} ·{' '}
              {alert.notice_state ? t(`monitor.events.noticeState.${String(alert.notice_state)}`) : '--'}
              {Array.isArray((alert.notice_result as { channels?: Array<Record<string, unknown>> })?.channels)
                ? (alert.notice_result as { channels: Array<Record<string, unknown>> }).channels
                  .map(
                    (channel) =>
                      ` ${String(channel.name)} ${t(`monitor.events.noticeChannelStatus.${String(channel.status)}`)}` +
                      (channel.next_step ? `（${String(channel.next_step)}）` : '')
                  )
                  .join('；')
                : ''}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
};

export default ChainTroubleshoot;
