'use client';

import React, { useEffect, useState } from 'react';
import { Tabs } from 'antd';
import { useDatabaseAlerts } from '../../common/use-database-alerts';
import type { TimeValuesProps } from '@/app/monitor/types';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import type { PreparedSummaryCard } from '../../common/simple-dashboard-core';
import { useDashboardText } from '../../../shared/utils/content-i18n';
import layered from '../../host/layered/layered.module.scss';
import OverviewPane from './overview-pane';
import type { RedisTopicTab } from './focus-pane';
import { CachePane, ConnThroughputPane, MemoryCacheTrendPane, MemoryPane } from './topic-panes';
import { ClusterPane, ReplicationPane } from './architecture-panes';
import { replicationTabMode } from './architecture-state';
import { redisArchitectureView } from './architecture-view';
import { REDIS_REPLICATION_METRIC_NAMES } from './overview-metrics';
import { redisCategoryText, type RedisCategoryCopyKey } from './redis-copy';
import { redisLatest, type RedisMetricMap } from './series';

type RedisContentTab = 'overview' | 'memoryCache' | 'connThroughput' | 'replication' | 'cluster';

const TABS: ReadonlyArray<{ key: RedisContentTab; copy: RedisCategoryCopyKey }> = [
  { key: 'overview', copy: 'tabOverview' },
  { key: 'memoryCache', copy: 'tabMemoryCache' },
  { key: 'connThroughput', copy: 'tabConnThroughput' },
  { key: 'replication', copy: 'tabReplication' },
  { key: 'cluster', copy: 'tabCluster' }
];

/** 重点关注仍写内存/缓存两个跳转，都落到合并后的同一个 Tab。 */
const topicTab = (next: RedisTopicTab): RedisContentTab => (
  next === 'memory' || next === 'cache' ? 'memoryCache' : next
);

interface RedisCategoryLayoutProps {
  instanceId: React.Key;
  monitorObjectId: React.Key;
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  loading: boolean;
  pendingMetricNames: ReadonlySet<string>;
  summaryCards: PreparedSummaryCard[];
  metricMap: RedisMetricMap;
}

export default function RedisCategoryLayout({
  instanceId,
  monitorObjectId,
  timeValues,
  queryTimeRange,
  loading,
  pendingMetricNames,
  summaryCards,
  metricMap
}: RedisCategoryLayoutProps) {
  const { t } = useDashboardText();
  const text = (key: RedisCategoryCopyKey) => redisCategoryText(t, key);
  const [tab, setTab] = useState<RedisContentTab>('overview');
  const kpiLoading = (loading && pendingMetricNames.size === 0)
    || summaryCards.some((card) => pendingMetricNames.has(card.card.metric));
  const booting = loading && pendingMetricNames.size === 0;
  const replicationMode = replicationTabMode({
    hasPoint: REDIS_REPLICATION_METRIC_NAMES.some((name) => redisLatest(metricMap, name) != null),
    pending: REDIS_REPLICATION_METRIC_NAMES.some((name) => pendingMetricNames.has(name)),
    booting
  });
  const showCluster = redisArchitectureView({
    instanceKey: String(instanceId || ''),
    metricMap,
    pending: pendingMetricNames,
    booting
  }).kind === 'cluster';
  const visibleTabs = TABS.filter((item) => item.key !== 'cluster' || showCluster);
  const activeTab = visibleTabs.some((item) => item.key === tab) ? tab : 'overview';

  const alerts = useDatabaseAlerts({
    instanceId,
    tab,
    timeValues,
    queryTimeRange,
    clearSelectionOnInstanceChange: true
  });

  useEffect(() => {
    if (tab === 'cluster' && !showCluster) setTab('overview');
  }, [showCluster, tab]);

  return (
    <ProTimeWindowProvider
      timeValues={timeValues}
      queryTimeRange={queryTimeRange}
      suspend={loading && pendingMetricNames.size === 0}
    >
      <div
        className={layered.root}
        data-redis-pro="category"
        data-redis-alert-count={alerts.overview.alertCount ?? undefined}
        data-redis-replication-mode={replicationMode}
        data-redis-cluster-tab={showCluster ? 'show' : 'hide'}
      >
        <div className={layered.tabBand}>
          <Tabs
            className={layered.partitionTabs}
            activeKey={activeTab}
            onChange={(key) => setTab(key as RedisContentTab)}
            items={visibleTabs.map((item) => {
              const gray = item.key === 'replication' && replicationMode === 'gray';
              return {
                key: item.key,
                label: (
                  <span
                    className={`${layered.tabLabel}${gray && tab !== item.key ? ' text-[var(--color-text-4)]' : ''}`}
                    data-redis-tab={item.key}
                    data-redis-tab-mode={item.key === 'replication' ? replicationMode : 'ready'}
                  >
                    {text(item.copy)}
                    {gray ? (
                      <span className="inline-flex h-[18px] items-center rounded-full border border-[var(--color-border)] px-1.5 text-[12px] font-normal leading-[18px] text-[var(--color-text-3)]">
                        {text('collectionNotReady')}
                      </span>
                    ) : null}
                  </span>
                )
              };
            })}
          />
        </div>
        <div className={layered.main}>
          {activeTab === 'overview' ? (
            <OverviewPane
              summaryCards={summaryCards}
              loading={kpiLoading}
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              {...alerts.overview}
              eventsLoading={alerts.eventsLoading}
              onOpen={(next) => setTab(topicTab(next))}
            />
          ) : null}
          {activeTab === 'memoryCache' ? (
            <div data-redis-pane="memory-cache" className="contents">
              <MemoryPane metricMap={metricMap} pending={pendingMetricNames} />
              <CachePane metricMap={metricMap} pending={pendingMetricNames} />
              <MemoryCacheTrendPane metricMap={metricMap} pending={pendingMetricNames} />
            </div>
          ) : null}
          {activeTab === 'connThroughput' ? (
            <ConnThroughputPane metricMap={metricMap} pending={pendingMetricNames} />
          ) : null}
          {activeTab === 'replication' ? (
            <ReplicationPane
              metricMap={metricMap}
              pending={pendingMetricNames}
              mode={replicationMode}
            />
          ) : null}
          {activeTab === 'cluster' ? (
            <ClusterPane metricMap={metricMap} pending={pendingMetricNames} />
          ) : null}
        </div>
        <HostAlertDrawer
          {...alerts.drawer}
          monitorObjectId={monitorObjectId}
          title={text('alertTitle')}
          footerHint={text('alertFooter')}
          emptyCopy={text('alertEmpty')}
          emptyHint={text('alertEmptyHint')}
        />
      </div>
    </ProTimeWindowProvider>
  );
}
