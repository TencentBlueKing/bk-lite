import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { InstanceOptionLines } from '../../../shared/widgets/instance-selector';
import { LinkedHostSegment } from '../../../shared/widgets/linked-host-segment';
import type { LinkedHostCandidate } from '../../../shared/linked-host';
import { axisTickValues } from '../../host/layered/thin-time-series';
import { NginxChartCard, padFixedStatusSeries } from '../layered/nginx-card';
import ConnectionsPane from '../layered/connections-pane';
import OverviewPane from '../layered/overview-pane';
import SitesPane from '../layered/sites-pane';
import UpstreamPane from '../layered/upstream-pane';
import {
  nginxDrawerAlertParams,
  nginxOverviewAlertParams
} from '../layered/nginx-alert-query';
import { NGINX_CARD_QUERIES, type NginxQueryPhase } from '../layered/query-phase';
import {
  buildNginxDashboard,
  chartRows,
  latestPoint,
  rangeKpiText,
  readRangeSeries
} from '../layered/model';
import type { NginxSeriesItem } from '../layered/model';
import { formatDecimal, formatPerSecond } from '../layered/format';
import { NGINX_LINE } from '../layered/series-color';

const seen = vi.hoisted(() => ({ options: [] as Array<Record<string, any>> }));
const i18n = vi.hoisted(() => ({ locale: 'zh' as 'zh' | 'en' }));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: (option: Record<string, any> | null) => {
    if (option) seen.options.push(option);
    return { containerRef: () => undefined, getInstance: () => null };
  }
}));

vi.mock('../layered/nginx-hint', () => ({
  NginxHint: () => null
}));

vi.mock('../../host/layered/events-rail', () => ({
  default: () => <div data-events-rail="" />
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, fallback?: string) => {
      if (id === 'monitor.dashboards.text.hostIdentityName') {
        return i18n.locale === 'en' ? 'Hostname: ' : '主机名：';
      }
      if (id === 'monitor.dashboards.text.hostIdentityIp') {
        return i18n.locale === 'en' ? 'IP: ' : 'IP：';
      }
      return fallback ?? id;
    }
  })
}));

afterEach(() => {
  cleanup();
  seen.options.length = 0;
  i18n.locale = 'zh';
});

const now = 1_700_000_000;
const UNIT_IN_TITLE = /次\/秒|Bytes\/s|KiB\/s|KB\/s|毫秒|分钟|%/;

const readyPhases = (): Record<string, NginxQueryPhase> => ({
  ...Object.fromEntries(Object.values(NGINX_CARD_QUERIES).flat().map((key) => [key, 'ready' as const])),
  serverCap: 'ready',
  upstreamCap: 'ready'
});

const line = (id: string, label: string, color: string, value: number): NginxSeriesItem => ({
  id,
  label,
  color,
  reading: '',
  points: [
    { time: now, value },
    { time: now + 60, value }
  ]
});

const dashboard = () => buildNginxDashboard({
  onboarded: true,
  nowSeconds: now,
  intervalSeconds: 60,
  capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' },
  data: {
    range: {
      requestsRate: [{
        name: 'nginx_requests',
        labels: {},
        points: [{ time: now - 60, value: 1 }, { time: now, value: 2 }]
      }]
    },
    instant: {
      serverCap: [{ labels: { metric: 'nginx_vts_server_requests' }, value: 1 }],
      upstreamCap: [{ labels: { metric: 'nginx_vts_upstream_requests' }, value: 1 }],
      stubFresh: [{ labels: { metric: 'nginx_requests' }, value: now }]
    }
  }
});

const titlesOf = (root: ParentNode) => (
  [...root.querySelectorAll('[data-nginx-chart] [data-nginx-title], [data-nginx-focus-title]')]
    .map((node) => (node.textContent || '').replace(/\s+/g, ''))
);

const legendLabels = (root: ParentNode) => (
  [...root.querySelectorAll('[data-nginx-legend] [title]')].map((node) => node.getAttribute('title'))
);

const yAxisOf = () => {
  const option = seen.options.at(-1);
  const axis = option?.yAxis;
  expect(Array.isArray(axis)).toBe(false);
  return axis as {
    min: number;
    max: number;
    interval: number;
    minInterval?: number;
    axisLabel?: { formatter?: (value: number) => string };
  };
};

describe('pro dashboard gates', () => {
  it('keeps units out of line chart titles', () => {
    const model = dashboard();
    const phases = readyPhases();
    const idle = {
      emptyText: '暂无数据',
      onRetry: () => undefined,
      onRetryFailed: () => undefined
    };
    const views = [
      render(<OverviewPane
        model={model}
        phases={phases}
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
      />),
      render(<ConnectionsPane model={model} phases={phases} {...idle} />),
      render(<SitesPane model={model} phases={phases} {...idle} />),
      render(<UpstreamPane model={model} phases={phases} {...idle} />)
    ];
    const titles = views.flatMap((view) => titlesOf(view.container));
    expect(titles.length).toBeGreaterThan(8);
    titles.forEach((title) => {
      expect(title).not.toMatch(UNIT_IN_TITLE);
    });
    views.forEach((view) => view.unmount());
  });

  it('hides a single-line legend and keeps a multi-line legend', () => {
    const single = render(
      <NginxChartCard
        title="请求速率"
        hideSingleLegend
        floor={1}
        items={[line('requests', '请求速率', NGINX_LINE.request, 1)]}
        formatReading={(value) => String(value)}
      />
    );
    expect(single.container.querySelector('[data-nginx-legend]')).toBeNull();
    expect(single.container.querySelector('[data-nginx-legend-reading]')).toBeNull();
    single.unmount();

    const multi = render(
      <NginxChartCard
        title="连接接受与处理"
        hideSingleLegend
        unfoldLegend
        floor={1}
        items={[
          line('accepts', '接受速率', NGINX_LINE.accept, 1),
          line('handled', '处理速率', NGINX_LINE.handled, 1)
        ]}
        formatReading={(value) => String(value)}
      />
    );
    expect(legendLabels(multi.container)).toEqual(['接受速率', '处理速率']);
    expect(multi.container.querySelector('[data-nginx-legend] button')).toBeNull();
    multi.unmount();
  });

  it('unfolds fixed legends instead of folding them into +N', () => {
    const status = render(
      <NginxChartCard
        title="状态码分布"
        kind="bar"
        unfoldLegend
        floor={1}
        items={padFixedStatusSeries([line('2xx', '2xx', '#27c274', 4)], { '2xx': '#27c274' })}
        formatReading={(value) => String(value)}
      />
    );
    expect(legendLabels(status.container)).toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);
    expect(status.container.querySelector('[data-nginx-legend] button')).toBeNull();
    status.unmount();

    const states = render(
      <NginxChartCard
        title="读取、写入与等待"
        hideSingleLegend
        unfoldLegend
        countAxis
        floor={1}
        items={[
          line('reading', '读取', NGINX_LINE.reading, 0),
          line('writing', '写入', NGINX_LINE.writing, 0),
          line('waiting', '等待', NGINX_LINE.waiting, 0)
        ]}
        formatReading={(value) => String(value)}
      />
    );
    expect(legendLabels(states.container)).toEqual(['读取', '写入', '等待']);
    expect(states.container.querySelector('[data-nginx-legend] button')).toBeNull();
    states.unmount();

    const traffic = render(
      <NginxChartCard
        title="入站与出站流量"
        hideSingleLegend
        unfoldLegend
        floor={1}
        items={[
          line('in', '入站', NGINX_LINE.inbound, 1),
          line('out', '出站', NGINX_LINE.outbound, 2)
        ]}
        formatReading={(value) => String(value)}
      />
    );
    expect(legendLabels(traffic.container)).toEqual(['入站', '出站']);
    expect(traffic.container.querySelector('[data-nginx-legend] button')).toBeNull();
    traffic.unmount();
  });

  it('draws one unshadowed zero line and keeps a zero baseline on rate cards', () => {
    const reading = render(
      <NginxChartCard
        title="读取、写入与等待"
        countAxis
        floor={1}
        items={[
          line('reading', '读取', NGINX_LINE.reading, 0),
          line('writing', '写入', NGINX_LINE.writing, 0),
          line('waiting', '等待', NGINX_LINE.waiting, 0)
        ]}
        formatReading={(value) => String(value)}
      />
    );
    const readSeries = seen.options.at(-1)?.series?.find((item: { name?: string }) => item.name === '读取');
    expect(readSeries?.showSymbol).toBe(false);
    expect(readSeries?.showAllSymbol).not.toBe(true);
    expect(readSeries?.symbol).toBe('circle');
    expect(readSeries?.lineStyle?.shadowOffsetY).toBeUndefined();
    expect(readSeries?.lineStyle?.shadowColor).toBeUndefined();
    reading.unmount();
    seen.options.length = 0;

    const site = render(
      <NginxChartCard
        title="站点请求速率"
        hideSingleLegend
        floor={1}
        items={[line('www', 'www', NGINX_LINE.request, 0)]}
        formatReading={(value) => String(value)}
      />
    );
    const siteSeries = seen.options.at(-1)?.series?.[0];
    expect(siteSeries?.showSymbol).toBe(false);
    expect(siteSeries?.showAllSymbol).not.toBe(true);
    expect(siteSeries?.lineStyle?.shadowOffsetY).toBeUndefined();
    site.unmount();
    seen.options.length = 0;

    const dropped = render(
      <NginxChartCard
        title="丢弃连接速率"
        hideSingleLegend
        baselineEvenAxis
        floor={1}
        items={[line('dropped', '丢弃连接速率', NGINX_LINE.dropped, 0)]}
        formatReading={(value) => String(value)}
      />
    );
    const zeroAxis = yAxisOf();
    expect(zeroAxis).toMatchObject({ min: 0, max: 1, interval: 0.5 });
    expect(axisTickValues(zeroAxis)).toEqual([0, 0.5, 1]);
    expect(zeroAxis.minInterval).toBeUndefined();
    dropped.unmount();
    seen.options.length = 0;

    const upstream = render(
      <NginxChartCard
        title="上游请求速率"
        hideSingleLegend
        baselineEvenAxis
        floor={1}
        items={[line('alpha', 'alpha', NGINX_LINE.request, 0)]}
        formatReading={(value) => String(value)}
      />
    );
    expect(axisTickValues(yAxisOf())).toEqual([0, 0.5, 1]);
    upstream.unmount();
    seen.options.length = 0;

    [0.13, 0.14, 0.3].forEach((value) => {
      seen.options.length = 0;
      const peaked = render(
        <NginxChartCard
          title="丢弃连接速率"
          hideSingleLegend
          baselineEvenAxis
          floor={1}
          items={[line('dropped', '丢弃连接速率', NGINX_LINE.dropped, value)]}
          formatReading={(sample) => formatPerSecond(sample, '次')}
        />
      );
      const axis = yAxisOf();
      const format = axis.axisLabel?.formatter;
      const labels = axisTickValues(axis).map((tick) => format?.(tick) ?? '').filter((label) => label !== '');
      expect(new Set(labels).size).toBe(labels.length);
      expect(axis.max).toBeGreaterThan(value);
      if (value === 0.3) expect(axis.max).toBeGreaterThan(0.3);
      peaked.unmount();
    });

    const model = dashboard();
    const phases = readyPhases();
    const idle = { emptyText: '暂无数据', onRetry: () => undefined, onRetryFailed: () => undefined };
    const connections = render(<ConnectionsPane model={model} phases={phases} {...idle} />);
    const upstreamPane = render(<UpstreamPane model={model} phases={phases} {...idle} />);
    const sites = render(<SitesPane model={model} phases={phases} {...idle} />);
    expect(connections.container.querySelector('[data-nginx-chart="丢弃连接速率"]')?.hasAttribute('data-nginx-baseline')).toBe(true);
    ['连接接受与处理', '读取、写入与等待'].forEach((title) => {
      expect(connections.container.querySelector(`[data-nginx-chart="${title}"]`)?.hasAttribute('data-nginx-baseline')).toBe(false);
    });
    expect(upstreamPane.container.querySelector('[data-nginx-chart="上游请求速率"]')?.hasAttribute('data-nginx-baseline')).toBe(true);
    ['请求速率', '站点请求速率', '入站与出站流量'].forEach((title) => {
      expect(sites.container.querySelector(`[data-nginx-chart="${title}"]`)?.hasAttribute('data-nginx-baseline')).toBe(false);
    });
    ['响应时间', '请求处理时间', '平均处理时间趋势'].forEach((title) => {
      const card = title === '平均处理时间趋势'
        ? sites.container.querySelector(`[data-nginx-chart="${title}"]`)
        : upstreamPane.container.querySelector(`[data-nginx-chart="${title}"]`);
      expect(card?.hasAttribute('data-nginx-baseline')).toBe(false);
    });
  });

  it('sends the top-bar time range with alert queries and the drawer', () => {
    const window = { startMs: Date.parse('2026-11-30T08:00:00.000Z'), endMs: Date.parse('2026-11-30T08:15:00.000Z') };
    const overview = nginxOverviewAlertParams('nginx-a', window);
    const drawer = nginxDrawerAlertParams('nginx-a', 1, 20, window);
    expect(overview.created_at_after).toBe(new Date(window.startMs).toISOString());
    expect(overview.created_at_before).toBe(new Date(window.endMs).toISOString());
    expect(drawer.created_at_after).toBe(overview.created_at_after);
    expect(drawer.created_at_before).toBe(overview.created_at_before);
    expect(overview).not.toHaveProperty('status_in');
    expect(drawer).not.toHaveProperty('status_in');
  });

  it('keeps null gaps as null and prints -- when the KPI is empty', () => {
    const points = readRangeSeries({
      data: { result: [{ metric: { __name__: 'nginx_requests' }, values: [[100, '2'], [200, null], [300, null]] }] }
    })[0].points;
    expect(points.map((point) => point.value)).toEqual([2, null, null]);
    expect(points.some((point) => point.value === 0)).toBe(false);
    expect(chartRows([{ points }]).map((row) => row.value01)).toEqual([2, null, null]);
    expect(latestPoint(points)).toBe(2);
    expect(rangeKpiText(points, formatDecimal)).toBe('2');
    expect(rangeKpiText(points.map((point) => ({ ...point, value: null })), formatDecimal)).toBe('--');
  });

  it('labels the instance dropdown and the linked host, and places the dropdown tip on the right', async () => {
    const option = render(
      <InstanceOptionLines label="nginx" hostName="web-01" address="10.0.0.8" />
    );
    await userEvent.hover(option.container.querySelector('[data-instance-option]') as Element);
    const tip = document.querySelector('[data-host-identity-tip]') as HTMLElement;
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(option.container.querySelector('[data-instance-option]')?.getAttribute('data-instance-tip-anchor')).toBe('row');
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('主机名：web-01');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：10.0.0.8');
    expect(tip.textContent).not.toContain('Host:');
    option.unmount();

    i18n.locale = 'en';
    const english = render(
      <InstanceOptionLines label="nginx" hostName="web-01" address="10.0.0.8" />
    );
    await userEvent.hover(english.container.querySelector('[data-instance-option]') as Element);
    const englishTip = document.querySelector('[data-host-identity-tip]') as HTMLElement;
    expect(englishTip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('Hostname: web-01');
    expect(englishTip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP: 10.0.0.8');
    english.unmount();

    i18n.locale = 'zh';
    const host: LinkedHostCandidate = {
      instanceId: 'host-1',
      name: 'web-01',
      nodeId: 'node-a',
      ip: '10.0.0.8',
      instanceIdValues: ['host-1'],
      instanceIdKeys: ['instance_id'],
      monitorObjectId: '9'
    };
    const linked = render(
      <LinkedHostSegment host={host} href="/monitor/view/dashboard/host?instance_id=host-1" pending={false} address="10.0.0.8" />
    );
    await userEvent.hover(linked.container.querySelector('[data-linked-host="linked"]') as Element);
    const linkedTip = document.querySelector('[data-host-identity-tip]') as HTMLElement;
    expect(linkedTip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('主机名：web-01');
    expect(linkedTip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：10.0.0.8');
  });

  it('does not write a rise or drop percent on focus cards', () => {
    const model = dashboard();
    expect(model.board.focusRequestSub).toBe('');
    const view = render(
      <OverviewPane
        model={model}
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
    const focus = view.container.querySelector('[data-nginx-focus-row]');
    expect(focus?.textContent ?? '').not.toMatch(/升\s*[\d.]+%|降\s*[\d.]+%/);
    expect(focus?.querySelector('[data-nginx-sub]')?.textContent ?? '').not.toMatch(/升|降/);
  });
});
