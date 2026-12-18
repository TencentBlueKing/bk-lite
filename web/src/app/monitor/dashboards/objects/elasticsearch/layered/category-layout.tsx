'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';
import { Tabs } from 'antd';
import useMonitorApi from '@/app/monitor/api';
import type { TimeValuesProps } from '@/app/monitor/types';
import HostAlertDrawer from '../../host/layered/host-alert-drawer';
import EventsRail, { hostAlertRailEvents, type HostAlertRailEvent } from '../../host/layered/events-rail';
import { EVENT_RAIL_HINT_LINES, ProInfoHint } from '../../host/layered/alert-event-hint';
import { KpiStrip, type KpiCardModel } from '../../host/layered/signal-bar';
import { ES_ALERT_DRAWER_COPY, esAlertWindow, esOverviewAlertParams } from './es-alert';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import layered from '../../host/layered/layered.module.scss';
import type { EsTabId, EsView } from './assemble';
import { BusiestNodeCard, EsHintIcon, FocusCard, TrendCard } from './board';
import { proChartSpan as spanClass } from '../../host/layered/pro-chrome';
import { proChromeClass } from '../../host/layered/focus-card';
import { ProSection } from '../../host/layered/section-title';
import hostLayered from '../../host/layered/layered.module.scss';

function useContentWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width ?? 0;
      setWidth((prev) => (Math.abs(prev - next) < 1 ? prev : next));
    });
    observer.observe(node);
    setWidth(node.getBoundingClientRect().width);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

function RetryBanner({ count, onRetry }: { count: number; onRetry: () => void }) {
  if (count < 3) return null;
  return (
    <div className="mb-4 flex h-10 items-center justify-between rounded-xl border border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 text-[13px] text-[var(--color-text-2)]">
      <span>有 {count} 张卡加载失败</span>
      <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>全部重试</button>
    </div>
  );
}

export default function ElasticsearchCategoryLayout({
  instanceId,
  monitorObjectId,
  timeValues,
  queryTimeRange,
  view,
  onAlertChange
}: {
  instanceId: Key;
  monitorObjectId: Key;
  linkedNodeId: string;
  linkedIp: string;
  instanceLoading: boolean;
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  view: EsView;
  onAlertChange: (next: { count: number | null; pending: boolean }) => void;
}) {
  const { getMonitorAlert } = useMonitorApi();
  const instanceKey = String(instanceId || '');
  const [tab, setTab] = useState<EsTabId>('overview');
  const [alertOpen, setAlertOpen] = useState(false);
  const [alertRefreshKey, setAlertRefreshKey] = useState(0);
  const [events, setEvents] = useState<HostAlertRailEvent[]>([]);
  const [eventsLoading, setEventsLoading] = useState(true);
  const { ref, width } = useContentWidth();
  const visibleTabs = view.tabs;
  const activeTab = visibleTabs.some((item) => item.id === tab) ? tab : (visibleTabs[0]?.id ?? 'overview');
  const retry = view.retry;
  const alertWindow = useMemo(
    () => esAlertWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );

  const openAlerts = useCallback(() => {
    setAlertOpen(true);
    setAlertRefreshKey((key) => key + 1);
  }, []);

  const jump = useCallback((target: EsView['focuses'][number]['target']) => {
    setTab(target);
    ref.current?.scrollIntoView({ block: 'start' });
  }, [ref]);

  useEffect(() => {
    setTab('overview');
    onAlertChange({ count: null, pending: true });
  }, [instanceKey, onAlertChange]);

  useEffect(() => {
    if (!instanceKey) {
      onAlertChange({ count: null, pending: false });
      setEvents([]);
      setEventsLoading(false);
      return undefined;
    }
    let active = true;
    onAlertChange({ count: null, pending: true });
    setEventsLoading(true);
    getMonitorAlert(esOverviewAlertParams(instanceKey, alertWindow))
      .then((data) => {
        if (!active) return;
        setEvents(hostAlertRailEvents(data?.results));
        setEventsLoading(false);
        onAlertChange({
          count: typeof data?.count === 'number' ? data.count : 0,
          pending: false
        });
      })
      .catch(() => {
        if (!active) return;
        setEvents([]);
        setEventsLoading(false);
        onAlertChange({ count: null, pending: false });
      });
    return () => {
      active = false;
    };
  }, [alertWindow, getMonitorAlert, instanceKey, onAlertChange]);

  const overviewErrors = [
    ...view.kpis,
    ...view.focuses,
    view.httpOpen,
    view.httpRate
  ].filter((card) => card.status === 'error').length;
  const pairErrors = activeTab === 'overview'
    ? []
    : view.pairs[activeTab].flatMap((pair) => [pair.trend, pair.rank]).filter((card) => card.status === 'error');
  const errorCount = activeTab === 'overview' ? overviewErrors : pairErrors.length;

  return (
    <ProTimeWindowProvider timeValues={timeValues} queryTimeRange={queryTimeRange} suspend={view.pending}>
      <div className={`${layered.root} @container`} ref={ref} data-es-pro="">
        <div className={layered.tabBand}>
          <Tabs
            className={layered.partitionTabs}
            activeKey={activeTab}
            onChange={(key) => setTab(key as EsTabId)}
            items={visibleTabs.map((item) => ({
              key: item.id,
              label: <span data-es-tab={item.id}>{item.title}</span>
            }))}
          />
        </div>
        <div className={`${layered.main} flex flex-col gap-6`}>
          <RetryBanner count={errorCount} onRetry={retry} />
          {activeTab === 'overview' ? (
            <>
              <ProSection title="健康概览">
                <div data-es-kpi-row="health">
                  <KpiStrip columns={4} items={view.kpis.slice(0, 4).map((card): KpiCardModel => ({
                    key: card.id,
                    label: card.title,
                    value: card.status === 'value' ? card.value : card.status === 'empty' ? (card.emptyText || '暂无数据') : '--',
                    busy: card.status === 'loading',
                    tone: card.tone === 'success'
                      ? 'var(--color-success)'
                      : card.tone === 'warning'
                        ? 'var(--color-warning)'
                        : card.tone === 'fail'
                          ? 'var(--color-fail)'
                          : undefined,
                    subtitle: card.unit || undefined,
                    onActivate: card.opensAlerts ? openAlerts : undefined,
                    info: card.id === 'alerts' ? undefined : (
                      <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
                    )
                  }))} />
                </div>
              </ProSection>
              <ProSection
                title="事件"
                hint={<ProInfoHint kind="events" lines={EVENT_RAIL_HINT_LINES} />}
              >
                <div data-es-card="events">
                  <EventsRail events={events} loading={eventsLoading} onFocusAlert={() => openAlerts()} />
                </div>
              </ProSection>
              <ProSection title="最忙节点">
                <div className={`${proChromeClass.shortcutGrid} ${hostLayered.shortcutGrid3}`} data-es-kpi-row="nodes">
                  {view.kpis.slice(4).filter((card) => card.id !== 'heap').map((card) => {
                    const pairs = card.id === 'cpu' ? view.pairs.jvm : view.pairs.disk;
                    return (
                      <BusiestNodeCard
                        key={card.id}
                        card={card}
                        trend={pairs.find((pair) => pair.id === card.id)?.trend}
                      />
                    );
                  })}
                </div>
              </ProSection>
              <ProSection title="重点关注">
                <div className={`${proChromeClass.shortcutGrid} ${hostLayered.shortcutGrid3}`}>
                  {view.focuses.map((card) => (
                    <FocusCard key={card.id} card={card} onOpen={jump} onRetry={retry} />
                  ))}
                </div>
              </ProSection>
              <ProSection title="连接">
                <div className="grid grid-cols-12 gap-4">
                  <div className={spanClass('half', width)} data-es-width="1/2"><TrendCard card={view.httpOpen} onRetry={retry} /></div>
                  <div className={spanClass('half', width)} data-es-width="1/2"><TrendCard card={view.httpRate} onRetry={retry} /></div>
                </div>
              </ProSection>
            </>
          ) : activeTab === 'jvm' ? (
            <>
              {view.pairs.jvm.filter((pair) => pair.id === 'cpu').map((pair) => (
                <ProSection key={pair.id} title={pair.section}>
                  <TrendCard card={pair.trend} onRetry={retry} />
                </ProSection>
              ))}
              <div className="grid grid-cols-12 gap-4">
                {([
                  ['heap', width > 0 && width < 720 ? 'col-span-12' : 'col-span-8'],
                  ['gc', width > 0 && width < 720 ? 'col-span-12' : 'col-span-4']
                ] as const).map(([id, span]) => {
                  const pair = view.pairs.jvm.find((item) => item.id === id);
                  if (!pair) return null;
                  return (
                    <div key={pair.id} className={span}>
                      <ProSection title={pair.section}>
                        <TrendCard card={pair.trend} onRetry={retry} />
                      </ProSection>
                    </div>
                  );
                })}
              </div>
            </>
          ) : activeTab === 'disk' ? (
            [
              { title: '磁盘', ids: ['disk', 'write'] },
              { title: '文件', ids: ['fd', 'deleted'] }
            ].map((row) => (
              <ProSection key={row.title} title={row.title}>
                <div className="grid grid-cols-12 gap-4">
                  {row.ids.map((id) => {
                    const pair = view.pairs.disk.find((item) => item.id === id);
                    if (!pair) return null;
                    return (
                      <div key={pair.id} className={spanClass('half', width)} data-es-width="1/2">
                        <TrendCard card={pair.trend} onRetry={retry} />
                      </div>
                    );
                  })}
                </div>
              </ProSection>
            ))
          ) : activeTab === 'queues' ? (
            <>
              <ProSection title="队列">
                <div className="grid grid-cols-12 gap-4">
                  {(['write-queue', 'search-queue'] as const).map((id) => {
                    const pair = view.pairs.queues.find((item) => item.id === id);
                    if (!pair) return null;
                    return (
                      <div key={pair.id} className={spanClass('half', width)} data-es-width="1/2">
                        <TrendCard card={pair.trend} onRetry={retry} />
                      </div>
                    );
                  })}
                </div>
              </ProSection>
              {view.pairs.queues.filter((pair) => pair.id === 'breakers').map((pair) => (
                <ProSection key={pair.id} title={pair.section}>
                  <TrendCard card={pair.trend} onRetry={retry} />
                </ProSection>
              ))}
            </>
          ) : null}
        </div>
        <HostAlertDrawer
          open={alertOpen}
          refreshKey={alertRefreshKey}
          instanceId={instanceKey}
          monitorObjectId={monitorObjectId}
          onClose={() => setAlertOpen(false)}
          onCount={(count) => onAlertChange({ count, pending: false })}
          title="告警"
          footerHint={ES_ALERT_DRAWER_COPY.footerHint}
          emptyCopy={ES_ALERT_DRAWER_COPY.emptyCopy}
          emptyHint={ES_ALERT_DRAWER_COPY.emptyHint}
          timeRange={alertWindow}
          allStatuses
        />
      </div>
    </ProTimeWindowProvider>
  );
}
