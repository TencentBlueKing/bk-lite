import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { freezeNginxFlightWindow, nginxQueryParamsForFlight } from '../layered/flight-window';
import { buildNginxDashboard, rememberNginxVtsProbe, EMPTY_NGINX_VTS_CACHE, type RangeSeries } from '../layered/model';
import ConnectionsPane from '../layered/connections-pane';
import OverviewPane, { nginxProTabs } from '../layered/overview-pane';
import { NGINX_CARD_QUERIES, type NginxQueryPhase } from '../layered/query-phase';
import { NGINX_OVERVIEW_FIRST_KEYS, nginxStartupQueryKeys } from '../layered/query-schedule';

vi.mock('../layered/nginx-plot', () => ({
  NginxPlot: () => <div data-nginx-plot="" />
}));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: () => ({ containerRef: () => undefined, getInstance: () => null })
}));

vi.mock('../layered/nginx-hint', () => ({
  NginxHint: () => null
}));

vi.mock('../../host/layered/events-rail', () => ({
  default: () => <div data-events-rail="" />
}));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const now = 1_700_000_000;
const context = { monitorObjectId: 7, instanceId: 'nginx-a' };

const series = (
  name: string,
  labels: Record<string, string>,
  points: { time: number; value: number }[]
): RangeSeries => ({ name, labels, points });

const fresh = (metric: string) => ({ labels: { metric }, value: now });

const readyPhases = (): Record<string, NginxQueryPhase> => ({
  ...Object.fromEntries(Object.values(NGINX_CARD_QUERIES).flat().map((key) => [key, 'ready' as const])),
  serverCap: 'ready',
  upstreamCap: 'ready'
});

describe('nginx flight window', () => {
  it('reuses one frozen start, end, and step after the clock moves', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-30T02:00:00.000Z'));
    const relative = { timeRange: [0, 1], originValue: 15 };
    const flight = freezeNginxFlightWindow(relative, 60);
    vi.setSystemTime(new Date('2026-11-30T02:00:06.000Z'));
    const later = freezeNginxFlightWindow(relative, 60);
    expect(later.endMs - flight.endMs).toBeGreaterThanOrEqual(5000);
    expect(flight.stepSeconds).toBe(60);

    const accepts = nginxQueryParamsForFlight('rate(nginx_accepts{__$labels__}[__$rate_window__])', flight, context, 60);
    const handled = nginxQueryParamsForFlight('rate(nginx_handled{__$labels__}[__$rate_window__])', flight, context, 60);
    expect(accepts.start).toBe(flight.startMs);
    expect(handled.start).toBe(accepts.start);
    expect(handled.end).toBe(accepts.end);
    expect(handled.step).toBe(accepts.step);
    expect(handled.time).toBe(flight.endMs);
    expect(nginxStartupQueryKeys().slice(0, NGINX_OVERVIEW_FIRST_KEYS.length)).toEqual([...NGINX_OVERVIEW_FIRST_KEYS]);
  });
});

describe('nginx step alignment', () => {
  const offsetModel = (stepSeconds: number) => buildNginxDashboard({
    onboarded: true,
    nowSeconds: now,
    intervalSeconds: 60,
    stepSeconds,
    data: {
      range: {
        acceptsRate: [series('nginx_accepts', {}, [
          { time: 1_000, value: 0.3 },
          { time: 1_060, value: 0.3 }
        ])],
        handledRate: [series('nginx_handled', {}, [
          { time: 1_006, value: 0.3 },
          { time: 1_066, value: 0.3 }
        ])],
        conn: [
          series('nginx_connections', { status: 'reading' }, [{ time: 1_000, value: 1 }]),
          series('nginx_connections', { status: 'writing' }, [{ time: 1_006, value: 1 }]),
          series('nginx_connections', { status: 'active' }, [{ time: 1_000, value: 4 }]),
          series('nginx_connections', { status: 'waiting' }, [{ time: 1_000, value: 2 }])
        ]
      },
      instant: {
        serverCap: [],
        upstreamCap: [],
        stubFresh: [fresh('nginx_accepts'), fresh('nginx_handled'), fresh('nginx_reading'), fresh('nginx_writing'), fresh('nginx_active')]
      }
    },
    capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
  });

  it('keeps a zero difference when paired samples sit within one step', () => {
    const aligned = offsetModel(60);
    expect(aligned.droppedPoints).toEqual([
      { time: 1_000, value: 0 },
      { time: 1_060, value: 0 }
    ]);
    expect(aligned.busyPoints).toEqual([{ time: 1_000, value: 50 }]);
    expect(offsetModel(1).droppedPoints).toEqual([]);
    expect(offsetModel(1).busyPoints).toEqual([]);

    const view = render(
      <ConnectionsPane
        model={aligned}
        phases={readyPhases()}
        emptyText="暂无数据"
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
      />
    );
    const dropped = view.container.querySelector('[data-nginx-chart="丢弃连接速率"]');
    expect(dropped?.getAttribute('data-nginx-line-skin')).toBe('shared');
    expect(dropped?.textContent).not.toContain('暂无数据');
    expect(dropped?.querySelector('[data-nginx-unit]')).toBeNull();
    expect(dropped?.hasAttribute('data-nginx-axis-numbers')).toBe(false);
    expect(dropped?.textContent).not.toContain('连接/秒');
    expect(dropped?.querySelector('[data-nginx-legend]')).toBeNull();
  });

  it('stays empty only when both source series have no points', () => {
    const empty = buildNginxDashboard({
      onboarded: true,
      nowSeconds: now,
      stepSeconds: 60,
      data: { range: {}, instant: { serverCap: [], upstreamCap: [] } },
      capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
    });
    expect(empty.droppedPoints).toEqual([]);
    const view = render(
      <ConnectionsPane
        model={empty}
        phases={readyPhases()}
        emptyText="暂无数据"
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
      />
    );
    expect(view.container.querySelector('[data-nginx-chart="丢弃连接速率"]')?.textContent).toContain('暂无数据');
  });
});

describe('nginx vts tabs while loading', () => {
  it('shows four tabs before the probe returns and keeps a cached stub on two', () => {
    const pending = buildNginxDashboard({
      onboarded: true,
      nowSeconds: now,
      data: { range: {}, instant: {} },
      capabilityPhases: { serverCap: 'loading', upstreamCap: 'loading' }
    });
    expect(pending.tabs).toEqual({ sites: true, upstream: true });
    expect(nginxProTabs(pending.tabs).map((item) => item.label)).toEqual(['概览', '连接', '请求与站点', '上游']);

    const cachedStub = buildNginxDashboard({
      onboarded: true,
      nowSeconds: now,
      data: { range: {}, instant: {} },
      capabilityPhases: { serverCap: 'loading', upstreamCap: 'loading' },
      vtsCache: { sites: false, upstream: false }
    });
    expect(cachedStub.tabs).toEqual({ sites: false, upstream: false });
    expect(nginxProTabs(cachedStub.tabs).map((item) => item.label)).toEqual(['概览', '连接']);

    const confirmed = buildNginxDashboard({
      onboarded: true,
      nowSeconds: now,
      data: { range: {}, instant: { serverCap: [], upstreamCap: [] } },
      capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' },
      vtsCache: { sites: true, upstream: true }
    });
    expect(confirmed.tabs).toEqual({ sites: false, upstream: false });
    expect(rememberNginxVtsProbe(EMPTY_NGINX_VTS_CACHE, 'serverCap', [], false)).toEqual({
      sites: false,
      upstream: null
    });
    expect(rememberNginxVtsProbe({ sites: false, upstream: false }, 'serverCap', null, true)).toEqual({
      sites: false,
      upstream: false
    });
  });

  it('keeps 查看趋势 on the overview request chart when there is no VTS tab', () => {
    const stub = buildNginxDashboard({
      onboarded: true,
      nowSeconds: now,
      intervalSeconds: 60,
      data: {
        range: {
          requestsRate: [series('nginx_requests', {}, [{ time: now, value: 4 }])]
        },
        instant: {
          serverCap: [],
          upstreamCap: [],
          stubFresh: [fresh('nginx_requests')]
        }
      },
      capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
    });
    const opened: Array<[string, string | undefined]> = [];
    const view = render(
      <OverviewPane
        model={stub}
        phases={readyPhases()}
        alertPhase="ready"
        emptyText="暂无数据"
        alertCount={0}
        alertEvents={[]}
        nodeId=""
        ip=""
        onOpenAlerts={() => undefined}
        onFocusAlert={() => undefined}
        onOpen={(tab, anchor) => opened.push([tab, anchor])}
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    expect(view.container.querySelector('#nginx-trends')).toBeTruthy();
    expect(view.container.querySelector('[data-nginx-chart="请求速率"]')?.closest('[data-nginx-width="1/1"]')).toBeTruthy();
    expect(view.container.querySelector('[data-nginx-chart="连接接受与处理"]')).toBeNull();
    view.container.querySelector<HTMLButtonElement>('[data-nginx-jump="查看趋势"]')?.click();
    expect(opened).toEqual([['overview', 'nginx-request-trend']]);
  });
});
