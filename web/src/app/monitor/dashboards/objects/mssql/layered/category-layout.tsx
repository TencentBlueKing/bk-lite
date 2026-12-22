'use client';

import { useEffect, useState, type Key } from 'react';
import { Tabs } from 'antd';
import { useRouter, useSearchParams } from 'next/navigation';
import { useDatabaseAlerts } from '../../common/use-database-alerts';
import type { TimeValuesProps } from '@/app/monitor/types';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import host from '../../host/layered/layered.module.scss';
import pageStyles from '../index.module.scss';
import OverviewPane from './overview-pane';
import BufferPane from './buffer-pane';
import IoPane from './io-pane';
import WaitsPane from './waits-pane';
import { isMssqlTab, MSSQL_TABS, mssqlFocusJump, mssqlKpiJump, resolveMssqlTab, type MssqlTab } from './ia';
import type { MssqlMetricMap } from './series';

interface MssqlCategoryLayoutProps {
  instanceId: Key;
  monitorObjectId: Key;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  loading: boolean;
  pendingMetricNames: ReadonlySet<string>;
  metricMap: MssqlMetricMap;
  reloadKey?: number;
  minStepSeconds?: number;
}

export default function MssqlCategoryLayout({
  instanceId,
  monitorObjectId,
  idValues,
  instanceIdKeys,
  timeValues,
  queryTimeRange,
  loading,
  pendingMetricNames,
  metricMap,
  reloadKey = 0,
  minStepSeconds
}: MssqlCategoryLayoutProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requested = searchParams.get('mssqlTab');
  const tabFromUrl = resolveMssqlTab(requested);
  const [tab, setTab] = useState<MssqlTab>(tabFromUrl);

  useEffect(() => {
    setTab(tabFromUrl);
  }, [tabFromUrl]);

  const selectTab = (next: MssqlTab, anchor?: string) => {
    setTab(next);
    const params = new URLSearchParams(searchParams.toString());
    params.set('mssqlTab', next);
    if (anchor) params.set('focus', anchor);
    else params.delete('focus');
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  const openTarget = (anchor: string) => {
    const target = mssqlKpiJump(anchor) || mssqlFocusJump(anchor) || (
      anchor === 'connections' || anchor === 'batch' || anchor === 'cpu'
        ? { tab: 'overview' as const, anchor }
        : null
    );
    if (!target) return;
    selectTab(target.tab, target.anchor);
  };

  useEffect(() => {
    const anchor = searchParams.get('focus');
    if (!anchor) return undefined;
    const id = `mssql-${anchor}`;
    const scroll = () => document.getElementById(id)?.scrollIntoView({ block: 'start' });
    scroll();
    const frame = window.requestAnimationFrame(scroll);
    return () => window.cancelAnimationFrame(frame);
  }, [searchParams, tab]);

  const alerts = useDatabaseAlerts({ instanceId, tab, timeValues, queryTimeRange });

  return (
    <ProTimeWindowProvider
      timeValues={timeValues}
      queryTimeRange={queryTimeRange}
      suspend={loading && pendingMetricNames.size === 0}
    >
      <div className={`${host.root} ${pageStyles.fitContent}`} data-mssql-pro="category">
        <div className={host.tabBand}>
          <Tabs
            className={host.partitionTabs}
            activeKey={tab}
            onChange={(key) => {
              if (isMssqlTab(key)) selectTab(key);
            }}
            items={MSSQL_TABS.map((item) => ({
              key: item.key,
              label: (
                <span className={host.tabLabel} data-mssql-tab={item.key} data-mssql-tab-mode="ready">
                  {item.label}
                </span>
              )
            }))}
          />
        </div>
        <div className={host.main}>
          {tab === 'overview' ? (
            <OverviewPane
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              booting={loading && pendingMetricNames.size === 0}
              batchLoading={loading}
              {...alerts.overview}
              onOpenFocus={openTarget}
            />
          ) : null}
          {tab === 'buffer_memory' ? (
            <BufferPane
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              batchLoading={loading}
            />
          ) : null}
          {tab === 'io_storage' ? (
            <IoPane
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              batchLoading={loading}
              instanceId={instanceId}
              monitorObjectId={monitorObjectId}
              idValues={idValues}
              instanceIdKeys={instanceIdKeys}
              timeValues={timeValues}
              minStepSeconds={minStepSeconds}
              reloadKey={reloadKey}
            />
          ) : null}
          {tab === 'waits' ? (
            <WaitsPane
              metricMap={metricMap}
              pendingMetricNames={pendingMetricNames}
              batchLoading={loading}
              instanceId={instanceId}
              monitorObjectId={monitorObjectId}
              idValues={idValues}
              instanceIdKeys={instanceIdKeys}
              timeValues={timeValues}
              minStepSeconds={minStepSeconds}
              reloadKey={reloadKey}
            />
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
