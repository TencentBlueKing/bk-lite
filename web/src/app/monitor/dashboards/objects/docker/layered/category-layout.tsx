'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';
import { Tabs } from 'antd';
import useMonitorApi from '@/app/monitor/api';
import type { TimeValuesProps } from '@/app/monitor/types';
import { useDashboardText } from '../../../shared/utils/content-i18n';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import { hostAlertRailEvents, type HostAlertRailEvent } from '../../host/layered/events-rail';
import host from '../../host/layered/layered.module.scss';
import pageStyles from '../index.module.scss';
import DockerContainersPane from './containers-pane';
import { dockerText, type DockerCopyKey } from './copy';
import {
  DOCKER_ALERT_DRAWER_COPY,
  dockerAlertWindow,
  dockerOverviewAlertParams
} from './docker-alert';
import DockerOverviewPane from './overview-pane';
import { showDockerContainersTab } from './view';
import { useDockerPro } from './use-docker-pro';

interface DockerCategoryLayoutProps {
  instanceId: Key;
  monitorObjectId: Key;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  intervalSec?: number;
  reloadKey: number;
}

type DockerTab = 'overview' | 'containers';

export default function DockerCategoryLayout({
  instanceId,
  monitorObjectId,
  idValues,
  instanceIdKeys,
  timeValues,
  queryTimeRange,
  intervalSec,
  reloadKey
}: DockerCategoryLayoutProps) {
  const { t } = useDashboardText();
  const text = (key: DockerCopyKey) => dockerText(t, key);
  const { getMonitorAlert } = useMonitorApi();
  const pro = useDockerPro({
    instanceId,
    monitorObjectId,
    idValues,
    instanceIdKeys,
    timeValues,
    queryTimeRange,
    intervalSec,
    reloadKey
  });
  const [tab, setTab] = useState<DockerTab>('overview');
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const [alertEvents, setAlertEvents] = useState<HostAlertRailEvent[]>([]);
  const [alertPhase, setAlertPhase] = useState<'loading' | 'ready' | 'error'>('loading');
  const [alertRetry, setAlertRetry] = useState(0);
  const [alertDrawerOpen, setAlertDrawerOpen] = useState(false);
  const alertDrawerOpenRef = useRef(false);
  alertDrawerOpenRef.current = alertDrawerOpen;
  const [alertRefreshKey, setAlertRefreshKey] = useState(0);
  const instanceKey = String(instanceId || '');
  const alertWindow = useMemo(
    () => dockerAlertWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );
  const showContainers = showDockerContainersTab(
    pro.phase,
    pro.view?.containersVisible ?? false,
    pro.view?.containersUncertain ?? false
  );
  const activeTab: DockerTab = tab === 'containers' && showContainers ? 'containers' : 'overview';
  const openAlerts = useCallback(() => {
    setAlertDrawerOpen(true);
    setAlertRefreshKey((key) => key + 1);
  }, []);
  const openContainers = useCallback(() => {
    setTab('containers');
  }, []);

  useEffect(() => {
    if (!instanceKey) {
      setAlertCount(null);
      setAlertEvents([]);
      setAlertPhase('ready');
      return undefined;
    }
    let active = true;
    setAlertPhase('loading');
    getMonitorAlert(dockerOverviewAlertParams(instanceKey, alertWindow))
      .then((data) => {
        if (!active) return;
        setAlertEvents(hostAlertRailEvents(data?.results));
        setAlertPhase('ready');
        if (!alertDrawerOpenRef.current) {
          setAlertCount(typeof data?.count === 'number' ? data.count : null);
        }
      })
      .catch(() => {
        if (!active) return;
        setAlertEvents([]);
        setAlertPhase('error');
        if (!alertDrawerOpenRef.current) setAlertCount(null);
      });
    return () => {
      active = false;
    };
  }, [alertRetry, alertWindow, getMonitorAlert, instanceKey, reloadKey]);

  return (
    <ProTimeWindowProvider timeValues={timeValues} queryTimeRange={queryTimeRange} suspend={false}>
      <div className={`${host.root} ${pageStyles.fitContent}`} data-docker-pro="category">
        <div className={host.tabBand}>
          <Tabs
            className={host.partitionTabs}
            activeKey={activeTab}
            onChange={(key) => setTab(key === 'containers' ? 'containers' : 'overview')}
            items={[
              { key: 'overview', label: <span data-docker-tab="overview">{text('tabOverview')}</span> },
              ...(showContainers ? [{
                key: 'containers',
                label: <span data-docker-tab="containers">{text('tabContainers')}</span>
              }] : [])
            ]}
          />
        </div>
        <div className={host.main}>
          {activeTab === 'overview' ? (
            <DockerOverviewPane
              phase={pro.phase}
              view={pro.view}
              alertPhase={alertPhase}
              alertCount={alertCount}
              alertEvents={alertEvents}
              onOpenAlerts={openAlerts}
              onOpenContainers={openContainers}
              onRetry={pro.retry}
              onRetryAlerts={() => setAlertRetry((value) => value + 1)}
            />
          ) : (
            <DockerContainersPane phase={pro.phase} view={pro.view} onRetry={pro.retry} />
          )}
        </div>
        <HostAlertDrawer
          open={alertDrawerOpen}
          refreshKey={alertRefreshKey}
          instanceId={instanceKey}
          monitorObjectId={monitorObjectId}
          onClose={() => setAlertDrawerOpen(false)}
          onCount={setAlertCount}
          title={text('alertDrawerTitle')}
          footerHint={DOCKER_ALERT_DRAWER_COPY.footerHint}
          emptyCopy={DOCKER_ALERT_DRAWER_COPY.emptyCopy}
          emptyHint={DOCKER_ALERT_DRAWER_COPY.emptyHint}
          timeRange={alertWindow}
          allStatuses
        />
      </div>
    </ProTimeWindowProvider>
  );
}
