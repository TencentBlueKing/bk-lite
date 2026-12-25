import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { buildNginxDashboard, type RangeSeries } from '../layered/model';
import ConnectionsPane from '../layered/connections-pane';
import OverviewPane from '../layered/overview-pane';
import { NGINX_LINE_AREA, NginxChartCard } from '../layered/nginx-card';
import SitesPane from '../layered/sites-pane';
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

vi.mock('../layered/nginx-hint', () => ({
  NginxHint: () => null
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

const readyPhases = (): Record<string, NginxQueryPhase> => ({
  ...Object.fromEntries(Object.values(NGINX_CARD_QUERIES).flat().map((key) => [key, 'ready' as const])),
  serverCap: 'ready',
  upstreamCap: 'ready'
});

const lineItem = (id: string, label: string) => ({
  id,
  label,
  color: '#2f6bff',
  points: [{ time: now, value: 2 }],
  reading: ''
});

const plottedModel = (vts: boolean) => buildNginxDashboard({
  onboarded: true,
  nowSeconds: now,
  intervalSeconds: 60,
  data: {
    range: {
      requestsRate: [series('nginx_requests', {}, [{ time: now - 60, value: 1 }, { time: now, value: 4 }])],
      acceptsRate: [series('nginx_accepts', {}, [{ time: now, value: 3 }])],
      handledRate: [series('nginx_handled', {}, [{ time: now, value: 1 }])],
      conn: [
        series('nginx_connections', { status: 'active' }, [{ time: now, value: 4 }]),
        series('nginx_connections', { status: 'reading' }, [{ time: now, value: 1 }]),
        series('nginx_connections', { status: 'writing' }, [{ time: now, value: 1 }]),
        series('nginx_connections', { status: 'waiting' }, [{ time: now, value: 2 }])
      ],
      starBytes: [series('nginx_vts_server_bytes', { direction: 'in', zone: '*' }, [{ time: now, value: 128 }])],
      starStatusStep: [series('nginx_vts_server_response_2xx_count', { code: '2xx', zone: '*' }, [{ time: now, value: 2 }])]
    },
    instant: {
      serverCap: vts ? [{ labels: { metric: 'nginx_vts_server_requests' }, value: 1 }] : [],
      upstreamCap: vts ? [{ labels: { metric: 'nginx_vts_upstream_requests' }, value: 1 }] : [],
      stubFresh: [
        fresh('nginx_requests'),
        fresh('nginx_active'),
        fresh('nginx_reading'),
        fresh('nginx_writing'),
        fresh('nginx_waiting'),
        fresh('nginx_accepts'),
        fresh('nginx_handled')
      ],
      starWindowRequests: vts ? [{ labels: { zone: '*' }, value: 10 }] : [],
      starWindowStatus: vts ? [{ labels: { zone: '*', code: '5xx' }, value: 1 }] : []
    }
  },
  capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
});

const jumpLabels = (root: ParentNode, card: string) => (
  [...root.querySelectorAll(`[data-nginx-focus="${card}"] [data-nginx-jump]`)].map((node) => node.getAttribute('data-nginx-jump'))
);

describe('nginx v2.3 connection lines and focus jumps', () => {
  it('draws connection lines with the same area fill as other tabs', () => {
    expect(NGINX_LINE_AREA).toBeGreaterThanOrEqual(0.08);
    expect(NGINX_LINE_AREA).toBeLessThanOrEqual(0.14);

    const stepped = render(
      <NginxChartCard
        title="连接数"
        items={[lineItem('active', '活跃连接'), lineItem('reading', '读取连接'), lineItem('writing', '写入连接'), lineItem('waiting', '等待连接')]}
        floor={1}
        kind="step"
        countAxis
        formatReading={(value) => String(value)}
      />
    );
    expect(stepped.container.querySelector('[data-nginx-line-skin="shared"]')?.getAttribute('data-nginx-line-area')).toBe(String(NGINX_LINE_AREA));
    expect(stepped.container.querySelector('[data-nginx-plot]')).toBeNull();
    expect(stepped.container.querySelector('[data-nginx-count-axis]')).toBeTruthy();
    cleanup();

    const bars = render(
      <NginxChartCard
        title="状态码分布"
        items={[lineItem('2xx', '2xx')]}
        floor={1}
        kind="bar"
        countAxis
        formatReading={(value) => String(value)}
      />
    );
    expect(bars.container.querySelector('[data-nginx-line-skin]')).toBeNull();
    expect(bars.container.querySelector('[data-nginx-plot]')).toBeTruthy();
    cleanup();

    const model = plottedModel(false);
    const connections = render(
      <ConnectionsPane model={model} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    ['读取、写入与等待', '连接接受与处理', '丢弃连接速率'].forEach((title) => {
      const card = connections.container.querySelector(`[data-nginx-chart="${title}"]`);
      expect(card?.getAttribute('data-nginx-line-skin')).toBe('shared');
      expect(card?.getAttribute('data-nginx-line-area')).toBe(String(NGINX_LINE_AREA));
      expect(card?.querySelector('[data-nginx-plot]')).toBeNull();
    });
    expect(connections.container.querySelectorAll('[data-nginx-chart="读取、写入与等待"] [data-nginx-legend-reading]')).toHaveLength(3);
    expect(connections.container.querySelector('[data-nginx-chart="连接占比趋势"]')).toBeNull();
    expect(connections.container.querySelector('[data-nginx-chart="连接数"]')).toBeNull();
    cleanup();

    const sites = render(
      <SitesPane model={plottedModel(true)} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    expect(sites.container.querySelector('[data-nginx-chart="入站与出站流量"]')?.getAttribute('data-nginx-line-area')).toBe(String(NGINX_LINE_AREA));
    expect(sites.container.querySelector('[data-nginx-chart="状态码分布"] [data-nginx-plot]')).toBeTruthy();
    expect(sites.container.querySelector('[data-nginx-chart="状态码分布"]')?.hasAttribute('data-nginx-line-skin')).toBe(false);
  });

  it('shows professional focus titles and visible jump buttons', () => {
    const opened: Array<[string, string | undefined]> = [];
    const stub = render(
      <OverviewPane
        model={plottedModel(false)}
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
    expect(jumpLabels(stub.container, '请求速率')).toEqual(['查看趋势']);
    expect(jumpLabels(stub.container, '丢弃连接速率')).toEqual(['查看连接']);
    expect(jumpLabels(stub.container, '连接结构')).toEqual(['查看连接']);
    expect(stub.container.textContent).not.toContain('请求是否骤变');
    expect(stub.container.textContent).not.toContain('是否在丢连接');
    expect(stub.container.querySelector('[data-nginx-focus="丢弃连接速率"]')?.textContent).not.toContain('完成率');

    stub.container.querySelector<HTMLButtonElement>('[data-nginx-jump="查看趋势"]')?.click();
    stub.container.querySelector('[data-nginx-focus="丢弃连接速率"] [data-nginx-jump="查看连接"]')?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    stub.container.querySelector('[data-nginx-focus="连接结构"] [data-nginx-jump="查看连接"]')?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    expect(opened).toEqual([
      ['overview', 'nginx-request-trend'],
      ['connections', 'nginx-dropped'],
      ['connections', 'nginx-conn-mix']
    ]);
    cleanup();

    const vtsOpened: Array<[string, string | undefined]> = [];
    const vts = render(
      <OverviewPane
        model={plottedModel(true)}
        phases={readyPhases()}
        alertPhase="ready"
        emptyText="暂无数据"
        alertCount={0}
        alertEvents={[]}
        nodeId=""
        ip=""
        onOpenAlerts={() => undefined}
        onFocusAlert={() => undefined}
        onOpen={(tab, anchor) => vtsOpened.push([tab, anchor])}
        onRetry={() => undefined}
        onRetryFailed={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    expect(vts.container.querySelector('#nginx-trends')).toBeNull();
    expect(vts.container.querySelector('[data-nginx-focus="站点与上游异常"]')).toBeTruthy();
    expect(jumpLabels(vts.container, '站点与上游异常')).toEqual(['查看站点', '查看上游']);
    vts.container.querySelector<HTMLButtonElement>('[data-nginx-jump="查看趋势"]')?.click();
    vts.container.querySelector<HTMLButtonElement>('[data-nginx-jump="查看站点"]')?.click();
    vts.container.querySelector<HTMLButtonElement>('[data-nginx-jump="查看上游"]')?.click();
    expect(vtsOpened).toEqual([
      ['sites', 'nginx-request-trend'],
      ['sites', 'nginx-status-section'],
      ['upstream', 'nginx-upstream-members-section']
    ]);
  });
});
