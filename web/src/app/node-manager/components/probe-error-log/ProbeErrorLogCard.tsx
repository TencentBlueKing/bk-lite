'use client';

import React from 'react';
import { Button, Segmented } from 'antd';
import { ReloadOutlined, WarningOutlined } from '@ant-design/icons';
import CompactEmptyState from '@/components/compact-empty-state';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';

const MESSAGE_PREFIX = 'node-manager.cloudregion.node.probeLog';

export type ProbeLogLevel = 'E' | 'W';
export type ProbeErrorLogLevelFilter = 'all' | ProbeLogLevel;

export interface ProbeLogGroup {
  level: ProbeLogLevel;
  plugin: string;
  message: string;
  count: number;
  first_at: string;
  last_at: string;
}

export type ProbeLogCardStatus =
  | 'loading'
  | 'unsupported'
  | 'offline'
  | 'executor_stopped'
  | 'not_configured'
  | 'executor_no_response'
  | 'timeout'
  | 'no_file'
  | 'read_failed'
  | 'ready';

export interface ProbeLogReadyView {
  readAt: string;
  windowStart: string;
  coveredFrom: string;
  truncated: boolean;
  groups: ProbeLogGroup[];
}

interface ProbeErrorLogCardProps {
  status: ProbeLogCardStatus;
  ready?: ProbeLogReadyView | null;
  level: ProbeErrorLogLevelFilter;
  fill?: boolean;
  plain?: boolean;
  onLevelChange?: (level: ProbeErrorLogLevelFilter) => void;
  onRefresh?: () => void;
}

const STATUS_MESSAGE: Record<Exclude<ProbeLogCardStatus, 'loading' | 'ready'>, string> = {
  unsupported: 'unsupported',
  offline: 'offline',
  executor_stopped: 'executorStopped',
  not_configured: 'notConfigured',
  executor_no_response: 'executorNoResponse',
  timeout: 'timeout',
  no_file: 'noFile',
  read_failed: 'readFailed',
};

function coverageIsPartial(windowStart: string, coveredFrom: string) {
  const start = Date.parse(windowStart);
  const covered = Date.parse(coveredFrom);
  return Number.isFinite(start) && Number.isFinite(covered) && covered > start;
}

const ProbeErrorLogCard: React.FC<ProbeErrorLogCardProps> = ({
  status,
  ready = null,
  level,
  fill = false,
  plain = false,
  onLevelChange,
  onRefresh,
}) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const groups = ready?.groups ?? [];
  const visible = groups.filter((group) => level === 'all' || group.level === level);
  const errorCount = groups.filter((group) => group.level === 'E').length;
  const warningCount = groups.filter((group) => group.level === 'W').length;
  const statusKey = status === 'loading' || status === 'ready' ? null : STATUS_MESSAGE[status];
  const showCovered = ready ? coverageIsPartial(ready.windowStart, ready.coveredFrom) : false;
  const coveredTime = ready && showCovered ? convertToLocalizedTime(ready.coveredFrom, 'HH:mm') : '';

  return (
    <section
      className={
        plain
          ? ''
          : `overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)] ${
            fill ? 'flex h-full flex-col' : ''
          }`
      }
    >
      {plain ? null : (
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <WarningOutlined className="text-sm text-[var(--color-warning)]" />
          <h2 className="m-0 text-[13px] font-semibold text-[var(--color-text-1)]">
            {t(`${MESSAGE_PREFIX}.title`)}
          </h2>
          {visible.length > 0 ? (
            <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-warning)_12%,var(--color-bg))] px-1.5 text-xs font-semibold tabular-nums text-[var(--color-warning)]">
              {visible.length}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <Segmented
            size="small"
            value={level}
            disabled={status !== 'ready'}
            onChange={(value) => onLevelChange?.(value as ProbeErrorLogLevelFilter)}
            options={[
              { label: t(`${MESSAGE_PREFIX}.all`), value: 'all' },
              { label: t(`${MESSAGE_PREFIX}.error`, undefined, { count: errorCount }), value: 'E' },
              { label: t(`${MESSAGE_PREFIX}.warning`, undefined, { count: warningCount }), value: 'W' },
            ]}
          />
          <Button size="small" icon={<ReloadOutlined />} disabled={status === 'loading'} onClick={onRefresh}>
            {t(`${MESSAGE_PREFIX}.refresh`)}
          </Button>
        </div>
      </div>
      )}

      <div className={fill ? 'flex min-h-0 flex-1 flex-col overflow-y-auto' : ''}>
        {status === 'loading' ? (
          <div className={plain ? 'space-y-2' : 'space-y-2 p-3'}>
            <p className="m-0 text-xs text-[var(--color-text-3)]">{t(`${MESSAGE_PREFIX}.loading`)}</p>
            {[0, 1, 2].map((row) => (
              <div key={row} className="h-12 animate-neutral-pulse rounded-md bg-[var(--color-fill-2)] motion-reduce:animate-none" />
            ))}
          </div>
        ) : null}

        {statusKey ? (
          <div className={fill ? 'flex flex-1 items-center justify-center' : ''}>
            <CompactEmptyState description={t(`${MESSAGE_PREFIX}.${statusKey}`)} />
          </div>
        ) : null}

        {status === 'ready' && ready ? (
          <div className={plain ? '' : 'p-3'}>
            <p className="m-0 mb-2 text-xs leading-5 text-[var(--color-text-3)]">
              {t(`${MESSAGE_PREFIX}.readAt`, undefined, {
                time: convertToLocalizedTime(ready.readAt),
              })}
            </p>
            {showCovered ? (
              <p className="m-0 mb-2 text-xs leading-5 text-[var(--color-text-3)]">
                {t(`${MESSAGE_PREFIX}.covered`, undefined, { time: coveredTime })}
              </p>
            ) : null}
            {ready.truncated ? (
              <p className="m-0 mb-2 text-xs leading-5 text-[var(--color-text-3)]">
                {t(`${MESSAGE_PREFIX}.truncated`)}
              </p>
            ) : null}
            {groups.length === 0 ? (
              <CompactEmptyState description={t(`${MESSAGE_PREFIX}.empty`)} />
            ) : visible.length === 0 ? (
              <CompactEmptyState description={t(`${MESSAGE_PREFIX}.filterEmpty`)} />
            ) : (
              <div
                className={
                  plain
                    ? 'max-h-[max(240px,calc(100vh-560px))] space-y-2 overflow-y-auto overscroll-y-contain pr-1'
                    : 'space-y-2'
                }
              >
                {visible.map((group) => {
                  const tone = group.level === 'E' ? 'var(--color-fail)' : 'var(--color-warning)';
                  const occurrence = t(`${MESSAGE_PREFIX}.occurrence`, undefined, {
                    count: group.count,
                    first: convertToLocalizedTime(group.first_at),
                    last: convertToLocalizedTime(group.last_at),
                  });
                  return (
                    <div
                      key={`${group.level}-${group.plugin}-${group.message}`}
                      className="rounded border border-[var(--color-border-1)] border-l-4 bg-[var(--color-bg-1)] px-3 py-2.5"
                      style={{ borderLeftColor: tone }}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="shrink-0 font-mono text-xs font-semibold" style={{ color: tone }}>
                          {group.level}!
                        </span>
                        <span className="shrink-0 font-mono text-xs text-[var(--color-text-2)]">
                          [{group.plugin}]
                        </span>
                        <span className="min-w-0 flex-1 truncate text-right text-xs text-[var(--color-text-3)]" title={occurrence}>
                          {occurrence}
                        </span>
                      </div>
                      <p className="mb-0 mt-1 break-words text-xs leading-5 text-[var(--color-text-1)]">{group.message}</p>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ) : null}
      </div>
    </section>
  );
};

export default ProbeErrorLogCard;
