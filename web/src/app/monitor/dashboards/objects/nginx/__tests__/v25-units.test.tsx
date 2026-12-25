import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { stripCountUnit } from '../layered/format';
import { NGINX_HINTS } from '../layered/hints';
import { buildNginxDashboard, type RangeSeries } from '../layered/model';
import ConnectionsPane from '../layered/connections-pane';
import OverviewPane from '../layered/overview-pane';
import SitesPane from '../layered/sites-pane';
import { annotateCountUnit, annotateRequestRateUnit } from '../layered/nginx-card';
import { NGINX_CARD_QUERIES, type NginxQueryPhase } from '../layered/query-phase';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, fallback?: string) => fallback ?? id,
  }),
}));

vi.mock('../layered/nginx-plot', () => ({
  NginxPlot: () => <div data-nginx-plot="" />
}));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: () => ({ containerRef: () => undefined, getInstance: () => null })
}));

vi.mock('../../host/layered/events-rail', () => ({
  default: () => <div data-events-rail="" />
}));

afterEach(() => {
  cleanup();
});

const now = 1_700_000_000;

const series = (
  name: string,
  labels: Record<string, string>,
  points: { time: number; value: number }[]
): RangeSeries => ({ name, labels, points });

const fresh = (metric: string) => ({ labels: { metric }, value: now });

const readyPhases = (): Record<string, NginxQueryPhase> => (
  Object.fromEntries(Object.values(NGINX_CARD_QUERIES).flat().map((key) => [key, 'ready' as const]))
);

const modelWithRates = (points: { time: number; value: number }[]) => buildNginxDashboard({
  onboarded: true,
  nowSeconds: now,
  intervalSeconds: 60,
  data: {
    range: {
      requestsRate: [series('nginx_requests', {}, points)],
      acceptsRate: [series('nginx_accepts', {}, [{ time: now, value: 0.3 }])],
      handledRate: [series('nginx_handled', {}, [{ time: now, value: 0.3 }])],
      conn: [
        series('nginx_connections', { status: 'active' }, [{ time: now, value: 3 }]),
        series('nginx_connections', { status: 'reading' }, [{ time: now, value: 0 }]),
        series('nginx_connections', { status: 'writing' }, [{ time: now, value: 1 }]),
        series('nginx_connections', { status: 'waiting' }, [{ time: now, value: 2 }])
      ]
    },
    instant: {
      serverCap: [{ labels: { metric: 'nginx_vts_server_requests' }, value: 1 }],
      upstreamCap: [{ labels: { metric: 'nginx_vts_upstream_requests' }, value: 1 }],
      stubFresh: [
        fresh('nginx_requests'),
        fresh('nginx_active'),
        fresh('nginx_reading'),
        fresh('nginx_writing'),
        fresh('nginx_waiting'),
        fresh('nginx_accepts'),
        fresh('nginx_handled')
      ],
      active: [{ labels: {}, value: 3 }],
      reading: [{ labels: {}, value: 0 }],
      writing: [{ labels: {}, value: 1 }],
      waiting: [{ labels: {}, value: 2 }]
    }
  },
  capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
});

const faceText = (node: Element | null | undefined) => {
  const title = node?.querySelector('[data-nginx-title], [data-nginx-focus-title]');
  const figure = node?.querySelector('[data-nginx-figure], [data-nginx-figure-row], [data-nginx-legend]');
  return `${title?.textContent || ''}|${figure?.textContent || ''}`;
};

describe('nginx rate change copy', () => {
  it('does not write a rise or drop on the focus cards', () => {
    expect(stripCountUnit('3 个')).toBe('3');
    expect(stripCountUnit('5 次')).toBe('5');
    expect(stripCountUnit('0.3 次/秒')).toBe('0.3 次/秒');
    expect(stripCountUnit('3 次 · 60.0%')).toBe('3 · 60.0%');

    const flat = modelWithRates([
      { time: now - 60, value: 0.13 },
      { time: now, value: 0.13 }
    ]);
    expect(flat.board.focusRequestSub).toBe('');
    expect(flat.board.requestFigure).toBe('0.13');

    const moved = modelWithRates([
      { time: now - 60, value: 1 },
      { time: now, value: 1.2 }
    ]);
    expect(moved.board.focusRequestSub).toBe('');
    expect(moved.board.requestFigure).toBe('1.2');
    const view = render(
      <OverviewPane
        model={moved}
        phases={readyPhases()}
        alertPhase="ready"
        emptyText="暂无数据"
        alertCount={0}
        alertEvents={[]}
        nodeId=""
        ip=""
        onOpenAlerts={() => undefined}
        onFocusAlert={() => undefined}
        onOpen={() => undefined}
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const focus = view.container.querySelector('[data-nginx-pane="overview"] [data-nginx-focus-row]');
    expect(focus?.textContent).not.toMatch(/升|降/);
    expect(focus?.querySelector('[data-nginx-focus="请求速率"] [data-nginx-sub]')).toBeNull();
    expect(focus?.querySelector('[data-nginx-focus="丢弃连接速率"]')?.textContent).not.toContain('完成率');
  });
});

describe('nginx card face units', () => {
  it('keeps hard units on the card and moves 次 and 个 into the hint', () => {
    const active = annotateCountUnit(NGINX_HINTS.active, '个');
    expect(Array.isArray(active) ? '' : active?.body).toContain('单位：个。');
    expect(annotateCountUnit(NGINX_HINTS.request, '次/秒')).toEqual(NGINX_HINTS.request);
    expect(annotateRequestRateUnit(NGINX_HINTS.request).body).toContain('单位：次/秒。');
    expect(annotateRequestRateUnit(NGINX_HINTS.request).body.startsWith(NGINX_HINTS.request.body)).toBe(true);

    const flat = modelWithRates([
      { time: now - 60, value: 0.13 },
      { time: now, value: 0.13 }
    ]);
    const overview = render(
      <OverviewPane
        model={flat}
        phases={readyPhases()}
        alertPhase="ready"
        emptyText="暂无数据"
        alertCount={0}
        alertEvents={[]}
        nodeId=""
        ip=""
        onOpenAlerts={() => undefined}
        onFocusAlert={() => undefined}
        onOpen={() => undefined}
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );

    const requestTile = overview.container.querySelector('[data-nginx-tile="请求速率"]');
    expect(requestTile?.querySelector('[data-nginx-unit]')?.textContent ?? '').toBe('');
    expect(requestTile?.querySelector('[data-nginx-hint-body]')?.getAttribute('data-nginx-hint-body')).toContain('单位：次/秒。');
    expect(requestTile?.querySelector('[data-nginx-figure]')?.textContent).toBe('0.13');
    expect(requestTile?.querySelector('[data-nginx-figure-row]')?.textContent).not.toContain('次/秒');
    expect(overview.container.querySelector('[data-nginx-tile="活跃连接"] [data-nginx-unit]')).toBeNull();
    expect(overview.container.querySelector('[data-nginx-tile="等待连接"] [data-nginx-unit]')).toBeNull();
    expect(overview.container.querySelector('[data-nginx-tile="丢弃连接"] [data-nginx-unit]')).toBeNull();
    expect(overview.container.querySelector('[data-nginx-tile="告警数量"] [data-nginx-unit]')).toBeNull();
    ['活跃连接', '等待连接', '丢弃连接', '告警数量'].forEach((label) => {
      expect(faceText(overview.container.querySelector(`[data-nginx-tile="${label}"]`))).not.toMatch(/次|个/);
    });

    const requestFocus = overview.container.querySelector('[data-nginx-focus="请求速率"]');
    expect(requestFocus?.querySelector('[data-nginx-hint-body]')?.getAttribute('data-nginx-hint-body')).not.toContain('单位：次/秒。');
    expect(requestFocus?.querySelector('[data-nginx-focus-title]')?.textContent).toContain('请求速率');
    expect(requestFocus?.querySelector('[data-nginx-unit]')).toBeNull();
    expect(requestFocus?.textContent).not.toMatch(/升|降/);
    expect(requestFocus?.querySelector('[data-nginx-sub]')).toBeNull();
    expect(requestFocus?.hasAttribute('data-nginx-axis-numbers')).toBe(false);
    expect(overview.container.querySelector('[data-nginx-focus="丢弃连接速率"] [data-nginx-focus-title]')?.textContent).not.toContain('次/秒');
    expect(overview.container.querySelector('[data-nginx-focus="丢弃连接速率"]')?.textContent).not.toContain('完成率');
    const thirdTitle = overview.container.querySelector('[data-nginx-focus="站点与上游异常"] [data-nginx-focus-title]');
    expect(thirdTitle?.textContent).not.toMatch(/\(次\)|\(个\)/);

    const connections = render(
      <ConnectionsPane
        model={flat}
        phases={readyPhases()}
        emptyText="暂无数据"
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
      />
    );
    const counts = connections.container.querySelector('[data-nginx-chart="读取、写入与等待"]');
    expect(counts?.querySelector('[data-nginx-unit]')).toBeNull();
    const countReadings = [...(counts?.querySelectorAll('[data-nginx-legend-reading]') || [])].map((node) => node.textContent || '');
    expect(countReadings.length).toBeGreaterThan(0);
    countReadings.forEach((reading) => {
      expect(reading).not.toMatch(/次|个/);
    });
    expect(connections.container.querySelector('[data-nginx-pie="连接构成"]')?.textContent).not.toMatch(/次|个/);

    const accept = connections.container.querySelector('[data-nginx-chart="连接接受与处理"]');
    expect(accept?.querySelector('[data-nginx-unit]')).toBeNull();
    expect(accept?.textContent).not.toContain('连接/秒');
    expect(accept?.querySelector('[data-nginx-legend-reading]')?.textContent).toContain('次/秒');
    expect(accept?.hasAttribute('data-nginx-axis-numbers')).toBe(false);
    expect(NGINX_HINTS.acceptHandled.body).toBe('新接受的连接与处理完成的连接。两条线重合，表示连接均已处理。');
    expect(connections.container.textContent).not.toContain('连接/秒');

    const sites = render(
      <SitesPane
        model={flat}
        phases={readyPhases()}
        emptyText="暂无数据"
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
      />
    );
    const status = sites.container.querySelector('[data-nginx-chart="状态码分布"]');
    expect(status?.querySelector('[data-nginx-unit]')).toBeNull();
    const pieLegend = [...(sites.container.querySelectorAll('[data-nginx-pie="状态码构成"] [data-nginx-pie-legend]') || [])]
      .map((node) => node.textContent || '');
    pieLegend.forEach((reading) => {
      expect(reading).not.toMatch(/次|个/);
    });
    expect(sites.container.querySelector('[data-nginx-chart="请求速率"] [data-nginx-hint-body]')?.getAttribute('data-nginx-hint-body')).not.toContain('单位：次/秒。');
    expect(sites.container.querySelector('[data-nginx-chart="请求速率"] [data-nginx-unit]')).toBeNull();
    expect(sites.container.querySelector('[data-nginx-chart="请求速率"] [data-nginx-legend]')).toBeNull();
    expect(sites.container.querySelector('[data-nginx-chart="入站与出站流量"] [data-nginx-unit]')).toBeNull();
    expect(sites.container.querySelector('[data-nginx-chart="平均处理时间趋势"] [data-nginx-unit]')).toBeNull();
    expect(sites.container.textContent).not.toContain('连接/秒');
  });
});
