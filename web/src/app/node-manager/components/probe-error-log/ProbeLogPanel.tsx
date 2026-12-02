'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Segmented } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import useNodeApi from '@/app/node-manager/api/useNodeApi';
import { useTranslation } from '@/utils/i18n';
import ProbeErrorLogCard, {
  type ProbeErrorLogLevelFilter,
  type ProbeLogCardStatus,
  type ProbeLogGroup,
  type ProbeLogReadyView,
} from './ProbeErrorLogCard';

const WINDOWS = [5, 15, 30, 60];
const MESSAGE_PREFIX = 'node-manager.cloudregion.node.probeLog';
const KNOWN_STATUSES = new Set<ProbeLogCardStatus>([
  'unsupported',
  'offline',
  'executor_stopped',
  'not_configured',
  'executor_no_response',
  'timeout',
  'no_file',
  'read_failed',
  'ready',
]);

export interface ProbeLogPanelProps {
  nodeId: string;
  collectorId: string;
  collectorName: string;
  active: boolean;
}

interface ProbeLogPayload {
  status?: string;
  read_at?: string;
  window_start?: string;
  covered_from?: string;
  truncated?: boolean;
  groups?: ProbeLogGroup[];
}

function isProbeGroup(item: unknown): item is ProbeLogGroup {
  if (!item || typeof item !== 'object') {
    return false;
  }
  const group = item as ProbeLogGroup;
  return (
    (group.level === 'E' || group.level === 'W') &&
    typeof group.plugin === 'string' &&
    typeof group.message === 'string' &&
    typeof group.count === 'number' &&
    typeof group.first_at === 'string' &&
    typeof group.last_at === 'string'
  );
}

const ProbeLogPanel: React.FC<ProbeLogPanelProps> = ({
  nodeId,
  collectorId,
  collectorName,
  active,
}) => {
  const { t } = useTranslation();
  const { getProbeLog } = useNodeApi();
  const getProbeLogRef = useRef(getProbeLog);
  getProbeLogRef.current = getProbeLog;
  const requestSeq = useRef(0);
  const [minutes, setMinutes] = useState(15);
  const [level, setLevel] = useState<ProbeErrorLogLevelFilter>('all');
  const [refreshTick, setRefreshTick] = useState(0);
  const queryKey = active
    ? `${nodeId}\0${collectorId}\0${collectorName}\0${minutes}\0${refreshTick}`
    : 'inactive';
  const [appliedKey, setAppliedKey] = useState(queryKey);
  const [status, setStatus] = useState<ProbeLogCardStatus>(
    collectorName === 'Telegraf' ? 'loading' : 'unsupported'
  );
  const [ready, setReady] = useState<ProbeLogReadyView | null>(null);

  if (queryKey !== appliedKey) {
    setAppliedKey(queryKey);
    setStatus(active && collectorName !== 'Telegraf' ? 'unsupported' : 'loading');
    setReady(null);
    setLevel('all');
  }

  useEffect(() => {
    if (!active || collectorName !== 'Telegraf') {
      return;
    }
    if (!nodeId || !collectorId) {
      setStatus('read_failed');
      setReady(null);
      return;
    }
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let cancelled = false;
    setStatus('loading');
    getProbeLogRef.current(nodeId, collectorId, minutes)
      .then((data: ProbeLogPayload) => {
        if (cancelled || seq !== requestSeq.current) {
          return;
        }
        if (data?.status === 'ready' && Array.isArray(data.groups)) {
          setReady({
            readAt: String(data.read_at || ''),
            windowStart: String(data.window_start || ''),
            coveredFrom: String(data.covered_from || ''),
            truncated: data.truncated === true,
            groups: data.groups.filter(isProbeGroup),
          });
          setStatus('ready');
          return;
        }
        const nextStatus = KNOWN_STATUSES.has(data?.status as ProbeLogCardStatus)
          ? (data?.status as ProbeLogCardStatus)
          : 'read_failed';
        setReady(null);
        setStatus(nextStatus === 'ready' ? 'read_failed' : nextStatus);
      })
      .catch(() => {
        if (cancelled || seq !== requestSeq.current) {
          return;
        }
        setReady(null);
        setStatus('read_failed');
      });
    return () => {
      cancelled = true;
    };
  }, [active, collectorId, collectorName, minutes, nodeId, refreshTick]);

  if (!active) {
    return null;
  }

  const groups = ready?.groups ?? [];
  const errorCount = groups.filter((group) => group.level === 'E').length;
  const warningCount = groups.filter((group) => group.level === 'W').length;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-sm text-[var(--color-text-2)]">
        <span>{t(`${MESSAGE_PREFIX}.recent`)}</span>
        <Segmented
          size="small"
          value={String(minutes)}
          options={WINDOWS.map(String)}
          onChange={(value) => setMinutes(Number(value))}
        />
        <span>{t(`${MESSAGE_PREFIX}.minutes`)}</span>
        <Segmented
          className="ml-auto"
          size="small"
          value={level}
          disabled={status !== 'ready'}
          onChange={(value) => setLevel(value as ProbeErrorLogLevelFilter)}
          options={[
            { label: t(`${MESSAGE_PREFIX}.all`), value: 'all' },
            { label: t(`${MESSAGE_PREFIX}.error`, undefined, { count: errorCount }), value: 'E' },
            { label: t(`${MESSAGE_PREFIX}.warning`, undefined, { count: warningCount }), value: 'W' },
          ]}
        />
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={status === 'loading'}
          onClick={() => setRefreshTick((current) => current + 1)}
        >
          {t(`${MESSAGE_PREFIX}.refresh`)}
        </Button>
      </div>
      <ProbeErrorLogCard
        plain
        status={status}
        ready={ready}
        level={level}
        onLevelChange={setLevel}
      />
    </div>
  );
};

export default ProbeLogPanel;
