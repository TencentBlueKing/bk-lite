'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Tabs } from 'antd';
import { useRouter, useSearchParams } from 'next/navigation';
import useMonitorApi from '@/app/monitor/api';
import useViewApi from '@/app/monitor/api/view';
import type { TimeValuesProps } from '@/app/monitor/types';
import { freezeNginxFlightWindow, nginxQueryParamsForFlight, type NginxFlightWindow } from './flight-window';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import { type NginxQueryPhase } from './query-phase';
import {
  nginxDeferredQueryKeys,
  nginxQueryOutcomePhase,
  nginxQuerySpecs,
  nginxStartupQueryKeys,
  nginxStartupSettled,
  runNginxQueriesProgressively,
  shouldApplyNginxQuery,
  writeNginxQueryResult
} from './query-schedule';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import { hostAlertRailEvents, type HostAlertRailEvent } from '../../host/layered/events-rail';
import { NGINX_ALERT_DRAWER_COPY, nginxAlertWindow, nginxOverviewAlertParams } from './nginx-alert-query';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import layered from '../../host/layered/layered.module.scss';
import { NGINX_PRO_QUERIES } from '../queries';
import ConnectionsPane from './connections-pane';
import {
  buildNginxDashboard,
  EMPTY_NGINX_VTS_CACHE,
  rememberNginxVtsProbe,
  readInstantSamples,
  type NginxQueryResult,
  type NginxVtsCache
} from './model';
import OverviewPane, { nginxProTabs, type NginxTabKey } from './overview-pane';
import SitesPane from './sites-pane';
import UpstreamPane from './upstream-pane';

const EMPTY_RESULT: NginxQueryResult = { range: {}, instant: {} };
const TAB_QUERY = 'nginxTab';

const isTab = (value: string | null): value is NginxTabKey => (
  value === 'overview' || value === 'connections' || value === 'sites' || value === 'upstream'
);

export default function NginxProLayout({
  instanceId,
  monitorObjectId,
  timeValues,
  queryTimeRange,
  instanceLoading = false,
  intervalSeconds,
  reloadKey = 0,
  linkedNodeId = '',
  linkedIp = ''
}: {
  instanceId: string;
  monitorObjectId: string | number;
  timeValues: TimeValuesProps;
  queryTimeRange?: { startMs: number; endMs: number } | null;
  instanceLoading?: boolean;
  intervalSeconds?: number;
  reloadKey?: number;
  linkedNodeId?: string;
  linkedIp?: string;
}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { getInstanceQuery, getInstanceInstantQuery } = useViewApi();
  const { getMonitorAlert } = useMonitorApi();
  const [bundle, setBundle] = useState<NginxQueryResult>(EMPTY_RESULT);
  const [phases, setPhases] = useState<Record<string, NginxQueryPhase>>({});
  const [nowSeconds, setNowSeconds] = useState(() => Date.now() / 1000);
  const [tab, setTab] = useState<NginxTabKey>('overview');
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const [alertEvents, setAlertEvents] = useState<HostAlertRailEvent[]>([]);
  const [eventsPhase, setEventsPhase] = useState<NginxQueryPhase>('loading');
  const [alertRetry, setAlertRetry] = useState(0);
  const eventsScopeRef = useRef<string | null>(null);
  const [alertDrawerOpen, setAlertDrawerOpen] = useState(false);
  const alertDrawerOpenRef = useRef(false);
  alertDrawerOpenRef.current = alertDrawerOpen;
  const [alertRefreshKey, setAlertRefreshKey] = useState(0);
  const [focusAlertId, setFocusAlertId] = useState('');
  const [seenInstance, setSeenInstance] = useState(instanceId);
  const [vtsCache, setVtsCache] = useState<NginxVtsCache>(EMPTY_NGINX_VTS_CACHE);
  const [flightStep, setFlightStep] = useState<number | undefined>(undefined);
  const flightRef = useRef(0);
  const settledFlightRef = useRef(0);
  const flightWindowRef = useRef<NginxFlightWindow | null>(null);
  const armedRef = useRef(new Set<string>());
  const keyGenRef = useRef<Record<string, number>>({});
  const abortRef = useRef<AbortController | null>(null);
  if (instanceId !== seenInstance) {
    setSeenInstance(instanceId);
    setBundle(EMPTY_RESULT);
    setPhases({});
    setVtsCache(EMPTY_NGINX_VTS_CACHE);
    setFlightStep(undefined);
    setAlertCount(null);
    setAlertEvents([]);
    setFocusAlertId('');
    setTab('overview');
    flightRef.current = 0;
    settledFlightRef.current = 0;
    flightWindowRef.current = null;
    armedRef.current = new Set();
    keyGenRef.current = {};
    abortRef.current?.abort();
    abortRef.current = null;
  }

  const requested = searchParams.get(TAB_QUERY);
  useEffect(() => {
    if (isTab(requested)) setTab(requested);
  }, [requested]);

  const timeValuesRef = useRef(timeValues);
  timeValuesRef.current = timeValues;
  const timeKey = `${timeValues.timeRange.join(',')}|${timeValues.originValue ?? ''}|${reloadKey}`;
  const loadQueries = useCallback((keys?: readonly string[]) => {
    if (instanceLoading) return undefined;
    if (!monitorObjectId || !instanceId) {
      setBundle(EMPTY_RESULT);
      setPhases(Object.fromEntries(NGINX_PRO_QUERIES.map((item) => [item.key, 'ready' as const])));
      return undefined;
    }
    const specs = nginxQuerySpecs(keys ?? nginxStartupQueryKeys());
    if (!keys) {
      abortRef.current?.abort();
      abortRef.current = new AbortController();
      flightRef.current += 1;
      settledFlightRef.current = 0;
      armedRef.current = new Set();
      flightWindowRef.current = freezeNginxFlightWindow(timeValuesRef.current, intervalSeconds);
      setFlightStep(flightWindowRef.current.stepSeconds);
      setBundle(EMPTY_RESULT);
    } else if (!abortRef.current) {
      abortRef.current = new AbortController();
    }
    if (!flightWindowRef.current) {
      flightWindowRef.current = freezeNginxFlightWindow(timeValuesRef.current, intervalSeconds);
      setFlightStep(flightWindowRef.current.stepSeconds);
    }
    const flightWindow = flightWindowRef.current;
    const controller = abortRef.current;
    if (!flightWindow || !controller) return undefined;
    const ticket = flightRef.current;
    const signal = controller.signal;
    const generations = new Map<string, number>();
    specs.forEach((spec) => {
      const generation = (keyGenRef.current[spec.key] ?? 0) + 1;
      keyGenRef.current[spec.key] = generation;
      generations.set(spec.key, generation);
      armedRef.current.add(spec.key);
    });
    setPhases((current) => {
      const next = keys ? { ...current } : {};
      specs.forEach((item) => {
        next[item.key] = 'loading';
      });
      return next;
    });
    const context = { monitorObjectId, instanceId };
    void runNginxQueriesProgressively(specs, signal, (spec) => {
      const params = nginxQueryParamsForFlight(spec.query, flightWindow, context, intervalSeconds);
      return spec.instant ? getInstanceInstantQuery(params) : getInstanceQuery(params);
    }, (spec, result, failed) => {
      if (!shouldApplyNginxQuery({
        flight: flightRef.current,
        ticket,
        generation: keyGenRef.current[spec.key] ?? 0,
        scheduledGeneration: generations.get(spec.key) ?? -1,
        aborted: signal.aborted
      })) return;
      setVtsCache((cache) => rememberNginxVtsProbe(
        cache,
        spec.key,
        failed ? null : readInstantSamples(result),
        failed
      ));
      setBundle((current) => writeNginxQueryResult(current, spec, result, failed));
      setPhases((current) => {
        const next = { ...current, [spec.key]: nginxQueryOutcomePhase(failed, result) };
        if (flightRef.current === ticket && nginxStartupSettled(next)) {
          settledFlightRef.current = ticket;
        }
        return next;
      });
      setNowSeconds(Date.now() / 1000);
    });
    return () => {
      if (!keys) controller.abort();
    };
  }, [getInstanceInstantQuery, getInstanceQuery, instanceId, instanceLoading, intervalSeconds, monitorObjectId]);
  useEffect(() => {
    const stop = loadQueries();
    return () => stop?.();
  }, [loadQueries, timeKey]);
  const retryKeys = (keys: readonly string[]) => {
    loadQueries(keys);
  };
  const retryFailed = () => {
    const failed = Object.entries(phases).filter(([, value]) => value === 'error').map(([key]) => key);
    if (failed.length) loadQueries(failed);
  };

  const model = useMemo(() => buildNginxDashboard({
    onboarded: Boolean(instanceId) && !instanceLoading,
    nowSeconds,
    intervalSeconds,
    data: bundle,
    capabilityPhases: phases,
    stepSeconds: flightStep,
    vtsCache
  }), [bundle, flightStep, instanceId, instanceLoading, intervalSeconds, nowSeconds, phases, vtsCache]);

  useEffect(() => {
    if (tab === 'sites' && !model.tabs.sites) setTab('overview');
    if (tab === 'upstream' && !model.tabs.upstream) setTab('overview');
  }, [model.tabs.sites, model.tabs.upstream, tab]);

  const chartWindow = useMemo(
    () => selectProChartWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );
  const alertWindow = useMemo(
    () => nginxAlertWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );
  const chartWindowKey = chartWindow ? `${chartWindow.startSec}|${chartWindow.endSec}` : '';
  const eventsScope = `${instanceId}|${chartWindow ? Math.round(chartWindow.endSec - chartWindow.startSec) : ''}`;
  useEffect(() => {
    if (eventsScopeRef.current === eventsScope) return;
    const first = eventsScopeRef.current == null;
    eventsScopeRef.current = eventsScope;
    if (first) return;
    setAlertEvents([]);
    setEventsPhase('loading');
  }, [eventsScope]);

  useEffect(() => {
    if (!instanceId || instanceLoading) {
      setAlertCount(null);
      setAlertEvents([]);
      setEventsPhase('ready');
      return undefined;
    }
    let active = true;
    setEventsPhase('loading');
    getMonitorAlert(nginxOverviewAlertParams(instanceId, alertWindow))
      .then((data) => {
        if (!active) return;
        setAlertEvents(hostAlertRailEvents(data?.results));
        setEventsPhase('ready');
        if (!alertDrawerOpenRef.current) {
          setAlertCount(typeof data?.count === 'number' ? data.count : null);
        }
      })
      .catch(() => {
        if (!active) return;
        setAlertEvents([]);
        setEventsPhase('error');
        if (!alertDrawerOpenRef.current) setAlertCount(null);
      });
    return () => {
      active = false;
    };
  }, [alertRetry, alertWindow, chartWindowKey, getMonitorAlert, instanceId, instanceLoading]);

  const [anchor, setAnchor] = useState('');
  const selectTab = (next: NginxTabKey, nextAnchor?: string) => {
    setTab(next);
    setAnchor(nextAnchor || '');
    const params = new URLSearchParams(searchParams.toString());
    params.set(TAB_QUERY, next);
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  const emptyText = model.collection.kind === 'not_onboarded' ? '尚未接入采集' : '暂无数据';
  const tabs = nginxProTabs(model.tabs);
  const activeTab = tabs.some((item) => item.key === tab) ? tab : 'overview';
  useEffect(() => {
    if (instanceLoading || !instanceId || !monitorObjectId) return;
    const missing = nginxDeferredQueryKeys({
      flight: flightRef.current,
      settledFlight: settledFlightRef.current,
      phases,
      tab: activeTab,
      sites: model.tabs.sites,
      upstream: model.tabs.upstream,
      filter: model.showFilter
    }).filter((key) => !armedRef.current.has(key));
    if (missing.length) loadQueries(missing);
  }, [
    activeTab,
    instanceId,
    instanceLoading,
    loadQueries,
    model.showFilter,
    model.tabs.sites,
    model.tabs.upstream,
    monitorObjectId,
    phases
  ]);
  useEffect(() => {
    if (!anchor) return undefined;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(anchor)?.scrollIntoView({ block: 'start' });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [anchor, activeTab]);

  return (
    <ProTimeWindowProvider timeValues={timeValues} queryTimeRange={queryTimeRange} suspend={instanceLoading}>
      <div className={layered.root} data-nginx-pro="category" data-nginx-collection={model.collection.kind}>
        <div className={layered.tabBand}>
          <Tabs
            className={layered.partitionTabs}
            activeKey={activeTab}
            onChange={(key) => selectTab(key as NginxTabKey)}
            items={tabs.map((item) => ({
              key: item.key,
              label: <span data-nginx-tab={item.key}>{item.label}</span>
            }))}
          />
        </div>
        <div className={layered.main} key={instanceId}>
          {activeTab === 'overview' ? (
            <OverviewPane
              model={model}
              phases={phases}
              alertPhase={eventsPhase}
              emptyText={emptyText}
              alertCount={alertCount}
              alertEvents={alertEvents}
              nodeId={linkedNodeId}
              ip={linkedIp}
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
              onOpen={selectTab}
              onRetry={retryKeys}
              onRetryFailed={retryFailed}
              onRetryAlerts={() => setAlertRetry((value) => value + 1)}
            />
          ) : null}
          {activeTab === 'connections' ? (
            <ConnectionsPane
              model={model}
              phases={phases}
              emptyText={emptyText}
              onRetry={retryKeys}
              onRetryFailed={retryFailed}
            />
          ) : null}
          {activeTab === 'sites' ? (
            <SitesPane
              model={model}
              phases={phases}
              emptyText={emptyText}
              onRetry={retryKeys}
              onRetryFailed={retryFailed}
            />
          ) : null}
          {activeTab === 'upstream' ? (
            <UpstreamPane
              model={model}
              phases={phases}
              emptyText={emptyText}
              onRetry={retryKeys}
              onRetryFailed={retryFailed}
            />
          ) : null}
        </div>
        <HostAlertDrawer
          open={alertDrawerOpen}
          refreshKey={alertRefreshKey}
          instanceId={instanceId}
          monitorObjectId={monitorObjectId}
          focusAlertId={focusAlertId}
          onClose={() => setAlertDrawerOpen(false)}
          onCount={setAlertCount}
          title="告警数量"
          timeRange={alertWindow}
          allStatuses
          footerHint={NGINX_ALERT_DRAWER_COPY.footerHint}
          emptyCopy={NGINX_ALERT_DRAWER_COPY.emptyCopy}
          emptyHint={NGINX_ALERT_DRAWER_COPY.emptyHint}
        />
      </div>
    </ProTimeWindowProvider>
  );
}
