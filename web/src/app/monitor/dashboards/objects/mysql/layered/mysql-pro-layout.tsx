'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Tabs } from 'antd';
import useMonitorApi from '@/app/monitor/api';
import { useDatabaseDigest } from '../../common/use-database-digest';
import type { TimeValuesProps } from '@/app/monitor/types';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import { useUrlTabFocus } from '../../common/use-url-tab-focus';
import { hostAlertRailEvents, type HostAlertRailEvent } from '../../host/layered/events-rail';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import { useDashboardText } from '../../../shared/utils/content-i18n';
import { activeHostAlertParams, HOST_ALERT_PAGE_SIZE, normalizeHostAlerts } from '../../host/layered/host-alert-list';
import { mysqlCategoryText, type MysqlCategoryCopyKey } from './mysql-copy';
import type { MetricSeries } from '../types';
import { MYSQL_DIGEST_METRICS } from '../queries';
import OverviewPane from './overview-pane';
import PerformancePane from './performance-pane';
import ReplicationPane from './replication-pane';
import { StatementPane, WaitPane } from './digest-pane';
import {
  MYSQL_IA_TABS,
  readMysqlDigestLoad,
  isMysqlIaTab,
  isSlowQueryAlertText,
  mysqlCollectionConfigPath,
  readMysqlOverview,
  readMysqlReplicationTabBadge,
  readMysqlStatementRows,
  readMysqlWaitRows,
  type MysqlIaTab
} from './ia';
import host from '../../host/layered/layered.module.scss';
import pro from './pro.module.scss';

interface MysqlProLayoutProps {
  metricMap: Record<string, MetricSeries | undefined>;
  previousMetricMap: Record<string, MetricSeries | undefined>;
  pendingMetricNames: ReadonlySet<string>;
  instanceId: string;
  monitorObjectId?: React.Key;
  instanceName: string;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  queryTimeRange?: { startMs: number; endMs: number } | null;
  /** 刷新按钮。时间档位不变时也要按当前窗口重拉语句和等待。 */
  reloadKey?: number;
  minStepSeconds?: number;
}

const TAB_QUERY = 'mysqlTab';
const TAB_COPY: Record<MysqlIaTab, MysqlCategoryCopyKey> = {
  overview: 'tabOverview',
  performance: 'tabPerformance',
  replication: 'tabReplication',
  statements: 'tabStatements',
  waits: 'tabWaits'
};

export default function MysqlProLayout({
  metricMap,
  previousMetricMap,
  pendingMetricNames,
  instanceId,
  monitorObjectId,
  instanceName,
  idValues,
  instanceIdKeys,
  timeValues,
  queryTimeRange,
  reloadKey = 0,
  minStepSeconds
}: MysqlProLayoutProps) {
  const { t } = useDashboardText();
  const { getMonitorAlert } = useMonitorApi();
  const digest = useDatabaseDigest(MYSQL_DIGEST_METRICS, {
    monitorObjectId, instanceId, instanceName, idValues, instanceIdKeys, timeValues, reloadKey, minStepSeconds
  });
  const { statements, waits, statementsLoad, waitsLoad } = useMemo(() => {
    const byName = digest ?? {};
    const statements = readMysqlStatementRows(
      byName.mysql_statement_time,
      byName.mysql_statement_calls,
      byName.mysql_statement_rows_examined,
      byName.mysql_statement_time_rate
    );
    const waits = readMysqlWaitRows(
      byName.mysql_wait_event_count,
      byName.mysql_wait_event_time,
      byName.mysql_wait_event_time_rate
    );
    const statementsLoad = readMysqlDigestLoad(statements.length, [
      byName.mysql_statement_time,
      byName.mysql_statement_calls,
      byName.mysql_statement_rows_examined
    ]);
    const waitsLoad = readMysqlDigestLoad(waits.length, [
      byName.mysql_wait_event_count,
      byName.mysql_wait_event_time
    ]);
    return { statements, waits, statementsLoad, waitsLoad };
  }, [digest]);
  const statementsCollected = statementsLoad === 'collected';
  const waitsCollected = waitsLoad === 'collected';
  const statementsQueryFailed = statementsLoad === 'query_failed';
  const waitsQueryFailed = waitsLoad === 'query_failed';
  const replicationBadge = useMemo(
    () => readMysqlReplicationTabBadge(metricMap, pendingMetricNames, instanceName),
    [instanceName, metricMap, pendingMetricNames]
  );
  const digestLoading = digest === null;
  const { tab, selectTab: selectUrlTab, router } = useUrlTabFocus<MysqlIaTab>(
    TAB_QUERY, (requested) => isMysqlIaTab(requested) ? requested : 'overview'
  );
  const [statementId, setStatementId] = useState('');
  const [waitId, setWaitId] = useState('');
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const [slowAlertActive, setSlowAlertActive] = useState(false);
  const [alertEvents, setAlertEvents] = useState<HostAlertRailEvent[]>([]);
  const [eventsPhase, setEventsPhase] = useState<'loading' | 'ready'>('loading');
  const eventsScopeRef = useRef<string | null>(null);
  const [alertDrawerOpen, setAlertDrawerOpen] = useState(false);
  const [alertRefreshKey, setAlertRefreshKey] = useState(0);
  const [focusAlertId, setFocusAlertId] = useState('');

  const chartWindow = useMemo(
    () => selectProChartWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );
  const chartWindowKey = chartWindow ? `${chartWindow.startSec}|${chartWindow.endSec}` : '';
  const readings = useMemo(
    () => readMysqlOverview(metricMap, alertCount),
    [alertCount, metricMap]
  );
  const selectTab = (next: MysqlIaTab, anchor?: string) => {
    selectUrlTab(next, anchor);
    if (anchor) {
      window.requestAnimationFrame(() => {
        const named = document.getElementById(`mysql-perf-${anchor}`)
          || document.getElementById(anchor);
        const fallback = anchor === 'throughput'
          ? document.getElementById('mysql-perf-connections')
          : anchor === 'mysql-repl-trend'
            ? document.querySelector('[data-replication-state="ready"]')
            : null;
        (named || fallback)?.scrollIntoView({ block: 'start' });
      });
    }
  };

  const openStatements = () => {
    const top = statements[0];
    if (top) setStatementId(top.id);
    selectTab('statements');
  };

  const openCollectionConfig = () => {
    const objectId = typeof monitorObjectId === 'string' || typeof monitorObjectId === 'number'
      ? monitorObjectId
      : null;
    router.push(mysqlCollectionConfigPath({
      monitorObjectId: objectId,
      instanceId,
      instanceName
    }));
  };

  useCurrentEffect(({ guard, isCurrent }) => {
    if (tab !== 'overview' || alertDrawerOpen) return undefined;
    if (!instanceId) {
      setAlertCount(null);
      setSlowAlertActive(false);
      return undefined;
    }
    setSlowAlertActive(false);
    const loadAlerts = async () => {
      const pageSize = HOST_ALERT_PAGE_SIZE;
      let matched = false;
      let total = 0;
      for (let page = 1; page <= 4; page += 1) {
        const data = await getMonitorAlert(activeHostAlertParams(instanceId, page, pageSize));
        if (!isCurrent()) return;
        if (page === 1) {
          total = typeof data?.count === 'number' ? data.count : 0;
          setAlertCount(typeof data?.count === 'number' ? data.count : null);
        }
        const rows = normalizeHostAlerts(data?.results);
        if (rows.some((row) => isSlowQueryAlertText(row.content, row.policy?.name || ''))) {
          matched = true;
          break;
        }
        if (rows.length === 0 || page * pageSize >= total) break;
      }
      if (isCurrent()) setSlowAlertActive(matched);
    };
    loadAlerts().catch(guard(() => {
      setAlertCount(null);
      setSlowAlertActive(false);
    }));
  }, [alertDrawerOpen, getMonitorAlert, instanceId, tab]);

  const eventsScope = `${instanceId}|${
    chartWindow ? Math.round(chartWindow.endSec - chartWindow.startSec) : ''
  }`;
  useEffect(() => {
    if (eventsScopeRef.current === eventsScope) return;
    const first = eventsScopeRef.current == null;
    eventsScopeRef.current = eventsScope;
    if (first) return;
    setAlertEvents([]);
    setEventsPhase('loading');
  }, [eventsScope]);

  useCurrentEffect(({ guard }) => {
    if (tab !== 'overview') return undefined;
    if (!instanceId) {
      setAlertEvents([]);
      setEventsPhase('ready');
      return undefined;
    }
    getMonitorAlert({
      monitor_instance_id: instanceId,
      page: 1,
      page_size: 20
    })
      .then(guard((data) => {
        setAlertEvents(hostAlertRailEvents(data?.results));
        setEventsPhase('ready');
      }))
      .catch(guard(() => {
        setAlertEvents([]);
        setEventsPhase('ready');
      }));
  }, [chartWindowKey, getMonitorAlert, instanceId, tab]);

  const pane = () => {
    if (tab === 'performance') {
      return <PerformancePane metricMap={metricMap} pendingMetricNames={pendingMetricNames} />;
    }
    if (tab === 'replication') {
      return (
        <ReplicationPane
          metricMap={metricMap}
          pendingMetricNames={pendingMetricNames}
          instanceName={instanceName}
          onOpenCollection={openCollectionConfig}
        />
      );
    }
    if (tab === 'statements') {
      return (
        <StatementPane
          rows={statements}
          waits={waits}
          selectedId={statementId}
          onSelect={setStatementId}
          loading={digestLoading}
          queryFailed={statementsQueryFailed}
          instanceName={instanceName}
          onOpenCollection={openCollectionConfig}
        />
      );
    }
    if (tab === 'waits') {
      return (
        <WaitPane
          rows={waits}
          statements={statements}
          loading={digestLoading}
          queryFailed={waitsQueryFailed}
          selectedId={waitId}
          onSelect={setWaitId}
          instanceName={instanceName}
          statementsCollected={statementsLoad !== 'not_collected'}
          onOpenCollection={openCollectionConfig}
        />
      );
    }
    return (
      <OverviewPane
        readings={readings}
        metricMap={metricMap}
        previousMetricMap={previousMetricMap}
        pendingMetricNames={pendingMetricNames}
        alertsOpen={alertDrawerOpen}
        alertEvents={alertEvents}
        eventsLoading={eventsPhase === 'loading'}
        slowAlertActive={slowAlertActive}
        instanceName={instanceName}
        onOpenAlerts={() => {
          setFocusAlertId('');
          setAlertDrawerOpen(true);
          setAlertRefreshKey((key) => key + 1);
        }}
        onFocusAlert={(alertId) => {
          setFocusAlertId(alertId);
          setAlertDrawerOpen(true);
          setAlertRefreshKey((key) => key + 1);
        }}
        onOpenFocus={(card) => {
          if (card.tab === 'statements') {
            openStatements();
            return;
          }
          selectTab(card.tab, card.anchor);
        }}
        onOpenHealthKpi={(next, anchor) => selectTab(next, anchor)}
      />
    );
  };

  return (
    <ProTimeWindowProvider timeValues={timeValues} queryTimeRange={queryTimeRange}>
    <div className={`${host.root} ${pro.fitContent}`}>
      <div className={host.tabBand}>
        <Tabs
          className={host.partitionTabs}
          activeKey={tab}
          onChange={(key) => {
            if (isMysqlIaTab(key)) selectTab(key);
          }}
          items={MYSQL_IA_TABS.map((item) => {
            const statementDimmed = digest !== null && (
              (item.key === 'statements' && !statementsCollected && !statementsQueryFailed)
              || (item.key === 'waits' && !waitsCollected && !waitsQueryFailed)
            );
            const replicationMark = item.key === 'replication' ? replicationBadge : null;
            const collectedGap = replicationMark === 'not_collected' || replicationMark === 'partial';
            const dimmed = statementDimmed || collectedGap;
            const badgeKey = statementDimmed
              ? 'notCollected'
              : replicationMark === 'unconfigured'
                ? 'replicationUnsupported'
                : collectedGap
                  ? 'notCollected'
                  : null;
            return {
              key: item.key,
              label: (
                <span className={`${host.tabLabel}${dimmed ? ` ${pro.tabGhost}` : ''}`}>
                  {mysqlCategoryText(t, TAB_COPY[item.key])}
                  {badgeKey ? (
                    <span className={pro.tabBadge}>{mysqlCategoryText(t, badgeKey)}</span>
                  ) : null}
                </span>
              )
            };
          })}
        />
      </div>
      <div className={`${host.main} ${pro.stackMain}`}>{pane()}</div>
      <HostAlertDrawer
        open={alertDrawerOpen}
        refreshKey={alertRefreshKey}
        instanceId={instanceId}
        monitorObjectId={monitorObjectId}
        focusAlertId={focusAlertId}
        onClose={() => setAlertDrawerOpen(false)}
        onCount={setAlertCount}
        title={mysqlCategoryText(t, 'alertTitle')}
        footerHint={mysqlCategoryText(t, 'alertFooter')}
        emptyCopy={mysqlCategoryText(t, 'alertEmpty')}
        emptyHint={mysqlCategoryText(t, 'alertEmptyHint')}
      />
    </div>
    </ProTimeWindowProvider>
  );
}
