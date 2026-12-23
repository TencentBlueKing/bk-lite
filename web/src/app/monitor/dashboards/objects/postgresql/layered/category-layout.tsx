'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Tabs } from 'antd';
import { useDatabaseAlerts } from '../../common/use-database-alerts';
import { useUrlTabFocus } from '../../common/use-url-tab-focus';
import type { TimeValuesProps } from '@/app/monitor/types';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import { useDatabaseDigest } from '../../common/use-database-digest';
import host from '../../host/layered/layered.module.scss';
import pageStyles from '../index.module.scss';
import { POSTGRES_DIGEST_METRICS } from '../queries';
import type { PostgresMetricMap } from './series';
import OverviewPane from './overview-pane';
import { CacheTxnPane, CheckpointAnomalyPane } from './performance-pane';
import { isPostgresTab, POSTGRES_TABS, postgresOpenTarget, resolvePostgresTab } from './ia';
import { StatementPane, WaitPane } from './digest-pane';
import ReplicationPane from './replication-pane';
import {
  postgresReplicationDimmed,
  postgresReplicationTabMode,
  readPostgresReplication
} from './replication';
import {
  postgresCollectionConfigPath,
  readPostgresDigestLoad,
  readPostgresStatementRows,
  readPostgresWaitRows
} from './digest';

interface PostgresCategoryLayoutProps {
  instanceId: React.Key;
  monitorObjectId: React.Key;
  instanceName: string;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  loading: boolean;
  pendingMetricNames: ReadonlySet<string>;
  metricMap: PostgresMetricMap;
  reloadKey?: number;
  minStepSeconds?: number;
}

const tabBadgeClass = (
  'ml-1 inline-flex h-[18px] items-center rounded-full border border-[var(--color-border)] bg-[var(--color-bg)] px-1.5 text-[12px] font-normal leading-[18px] text-[var(--color-text-3)]'
);

export default function PostgresCategoryLayout({
  instanceId,
  monitorObjectId,
  instanceName,
  idValues,
  instanceIdKeys,
  timeValues,
  queryTimeRange,
  loading,
  pendingMetricNames,
  metricMap,
  reloadKey = 0,
  minStepSeconds
}: PostgresCategoryLayoutProps) {
  const digest = useDatabaseDigest(POSTGRES_DIGEST_METRICS, {
    monitorObjectId, instanceId, instanceName, idValues, instanceIdKeys, timeValues, reloadKey, minStepSeconds
  });
  const { statements, waits, statementsLoad, waitsLoad } = useMemo(() => {
    const byName = digest ?? {};
    const statements = readPostgresStatementRows(
      byName.postgresql_statement_time,
      byName.postgresql_statement_calls,
      byName.postgresql_statement_rows,
      byName.postgresql_statement_time_rate
    );
    const waits = readPostgresWaitRows(byName.postgresql_wait_sessions);
    const statementsLoad = readPostgresDigestLoad(statements.length, [
      byName.postgresql_statement_time,
      byName.postgresql_statement_calls,
      byName.postgresql_statement_rows
    ]);
    const waitsLoad = readPostgresDigestLoad(waits.length, [byName.postgresql_wait_sessions]);
    return { statements, waits, statementsLoad, waitsLoad };
  }, [digest]);
  const [statementId, setStatementId] = useState('');
  const [waitId, setWaitId] = useState('');
  const { tab, selectTab, searchParams, router } = useUrlTabFocus('postgresTab', resolvePostgresTab);

  useEffect(() => {
    if (tab !== 'cache-txn' && tab !== 'checkpoint-anomaly') return;
    const anchor = searchParams.get('focus');
    if (!anchor) return;
    const target = document.getElementById(`pg-perf-${anchor}`)
      || document.getElementById(`pg-zone-${anchor}`);
    target?.scrollIntoView({ block: 'start' });
  }, [searchParams, tab]);

  const alerts = useDatabaseAlerts({ instanceId, tab, timeValues, queryTimeRange });

  const openCollectionConfig = () => {
    const objectId = typeof monitorObjectId === 'string' || typeof monitorObjectId === 'number'
      ? monitorObjectId
      : null;
    router.push(postgresCollectionConfigPath({
      monitorObjectId: objectId,
      instanceId: String(instanceId || ''),
      instanceName
    }));
  };

  const statementsDimmed = digest !== null && statementsLoad === 'not_collected';
  const waitsDimmed = digest !== null && waitsLoad === 'not_collected';
  const replicationBooting = loading && pendingMetricNames.size === 0;
  const replication = useMemo(
    () => readPostgresReplication(metricMap, pendingMetricNames, replicationBooting),
    [metricMap, pendingMetricNames, replicationBooting]
  );
  const replicationDimmed = postgresReplicationDimmed(replication.load);

  return (
    <ProTimeWindowProvider
      timeValues={timeValues}
      queryTimeRange={queryTimeRange}
      suspend={loading && pendingMetricNames.size === 0}
    >
      <div className={`${host.root} ${pageStyles.fitContent}`} data-postgres-pro="category">
        <div className={host.tabBand}>
          <Tabs
            className={host.partitionTabs}
            activeKey={tab}
            onChange={(key) => {
              if (isPostgresTab(key)) selectTab(key);
            }}
            items={POSTGRES_TABS.map((item) => {
              const dimmed = item.key === 'statements'
                ? statementsDimmed
                : item.key === 'waits'
                  ? waitsDimmed
                  : item.key === 'replication'
                    ? replicationDimmed
                    : false;
              const mode = item.key === 'statements'
                ? (statementsLoad === 'query_failed' ? 'failed' : statementsLoad === 'collected' ? 'ready' : 'empty')
                : item.key === 'waits'
                  ? (waitsLoad === 'query_failed' ? 'failed' : waitsLoad === 'collected' ? 'ready' : 'empty')
                  : item.key === 'replication'
                    ? postgresReplicationTabMode(replication.load)
                    : 'ready';
              return {
                key: item.key,
                label: (
                  <span
                    className={`${host.tabLabel}${dimmed ? ' !text-[var(--color-text-4)] [.ant-tabs-tab-active_&]:!text-[var(--color-text-1)]' : ''}`}
                    data-postgres-tab={item.key}
                    data-postgres-tab-mode={mode}
                  >
                    {item.label}
                    {dimmed ? <span className={tabBadgeClass}>未采集</span> : null}
                  </span>
                )
              };
            })}
          />
        </div>
        <div className={host.main}>
          {tab === 'overview' ? (
            <OverviewPane
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              booting={loading && pendingMetricNames.size === 0}
              {...alerts.overview}
              eventsLoading={alerts.eventsLoading}
              onOpenFocus={(anchor) => {
                const target = postgresOpenTarget(anchor);
                selectTab(target.tab, target.anchor);
              }}
            />
          ) : null}
          {tab === 'cache-txn' ? (
            <CacheTxnPane metricMap={metricMap} pendingMetricNames={pendingMetricNames} />
          ) : null}
          {tab === 'checkpoint-anomaly' ? (
            <CheckpointAnomalyPane metricMap={metricMap} pendingMetricNames={pendingMetricNames} />
          ) : null}
          {tab === 'statements' ? (
            <div data-postgres-empty={statementsLoad === 'collected' ? undefined : 'statements'}>
              <StatementPane
                rows={statements}
                selectedId={statementId}
                onSelect={setStatementId}
                loading={digest === null}
                queryFailed={statementsLoad === 'query_failed'}
                instanceName={instanceName}
                onOpenCollection={openCollectionConfig}
              />
            </div>
          ) : null}
          {tab === 'waits' ? (
            <div data-postgres-empty={waitsLoad === 'collected' ? undefined : 'waits'}>
              <WaitPane
                rows={waits}
                selectedId={waitId}
                onSelect={setWaitId}
                loading={digest === null}
                queryFailed={waitsLoad === 'query_failed'}
                instanceName={instanceName}
                onOpenCollection={openCollectionConfig}
              />
            </div>
          ) : null}
          {tab === 'replication' ? (
            <div className="w-full shrink-0" data-postgres-empty={replicationDimmed ? 'replication' : undefined}>
              <ReplicationPane
                metricMap={metricMap}
                pendingMetricNames={pendingMetricNames}
                booting={replicationBooting}
                onOpenCollection={openCollectionConfig}
              />
            </div>
          ) : null}
        </div>
        <HostAlertDrawer
          {...alerts.drawer}
          monitorObjectId={monitorObjectId}
          title="告警"
          footerHint="这里只列出当前实例尚未恢复的告警。"
          emptyCopy="当前无活跃告警"
          emptyHint="本实例暂无未恢复告警。"
        />
      </div>
    </ProTimeWindowProvider>
  );
}
