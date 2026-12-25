import './install-match-media';
import { cleanup, fireEvent, render, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { formatTableCount, formatTableNumber, tableByteHeading } from '../layered/format';
import { nginxHeaderMinWidth } from '../layered/nginx-metric-table';
import { nginxLegendLayout, NginxChartCard, padFixedStatusSeries } from '../layered/nginx-card';
import { buildNginxDashboard, type NginxSeriesItem, type RangeSeries } from '../layered/model';
import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import ConnectionsPane from '../layered/connections-pane';
import SitesPane, { NGINX_NO_MATCHING_SITES } from '../layered/sites-pane';
import UpstreamPane, {
  NGINX_UPSTREAM_MEMBERS,
  upstreamGroupCellSpan
} from '../layered/upstream-pane';
import { NGINX_CARD_QUERIES, type NginxQueryPhase } from '../layered/query-phase';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, fallback?: string) => fallback ?? id,
  }),
}));

vi.mock('../layered/nginx-plot', () => ({
  NginxPlot: () => <div data-nginx-plot="" />
}));

vi.mock('../../host/layered/thin-time-series', () => ({
  default: () => <div data-thin="" />
}));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: () => ({ containerRef: () => undefined, getInstance: () => null })
}));

vi.mock('../layered/nginx-hint', () => ({
  NginxHint: () => null
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const now = 1_700_000_000;

const readyPhases = (): Record<string, NginxQueryPhase> => ({
  ...Object.fromEntries(Object.values(NGINX_CARD_QUERIES).flat().map((key) => [key, 'ready' as const])),
  serverCap: 'ready',
  upstreamCap: 'ready'
});

const series = (
  name: string,
  labels: Record<string, string>,
  value: number
): RangeSeries => ({ name, labels, points: [{ time: now, value }] });

const fresh = (metric: string, extra: Record<string, string> = {}) => ({
  labels: { metric, ...extra },
  value: now
});

const point = (id: string, value = 1): NginxSeriesItem => ({
  id,
  label: id,
  color: '#2f6bff',
  points: [{ time: now, value }],
  reading: ''
});

const legendLabels = (root: ParentNode) => (
  [...root.querySelectorAll('[data-nginx-legend] [title]')].map((node) => node.getAttribute('title'))
);

const bodyRowsOf = (table: ParentNode) => (
  [...table.querySelectorAll('tbody tr')].filter((row) => !row.classList.contains('ant-table-measure-row'))
);

const captureCsv = () => {
  const blobs: Blob[] = [];
  if (typeof URL.createObjectURL !== 'function') {
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, writable: true, value: () => 'blob:csv' });
  }
  if (typeof URL.revokeObjectURL !== 'function') {
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, writable: true, value: () => undefined });
  }
  vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
    blobs.push(blob as Blob);
    return 'blob:csv';
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  return blobs;
};

const model = (extraZone?: string) => buildNginxDashboard({
  onboarded: true,
  nowSeconds: now,
  intervalSeconds: 60,
  data: {
    range: {
      requestsRate: [series('nginx_requests', {}, 4)],
      acceptsRate: [series('nginx_accepts', {}, 3)],
      handledRate: [series('nginx_handled', {}, 1)],
      conn: [
        series('nginx_connections', { status: 'reading' }, 1),
        series('nginx_connections', { status: 'writing' }, 1),
        series('nginx_connections', { status: 'waiting' }, 1)
      ],
      zoneRequestRate: [
        series('nginx_vts_server_requests', { zone: 'www', code: 'total' }, 2.37),
        series('nginx_vts_server_requests', { zone: 'api', code: 'total' }, 1),
        ...(extraZone ? [series('nginx_vts_server_requests', { zone: extraZone, code: 'total' }, 0.5)] : [])
      ],
      starRequestRate: [series('nginx_vts_server_requests', { zone: '*', code: 'total' }, 9)],
      zoneTime: [series('nginx_vts_server_request_time', { zone: 'www' }, 2.37)],
      starTime: [series('nginx_vts_server_request_time', { zone: '*' }, 2.37)],
      starStatusStep: ['1xx', '2xx', '3xx', '4xx', '5xx'].map((code) => (
        series('nginx_vts_server_response', { code, zone: '*' }, code === '2xx' ? 4 : 0)
      )),
      upStatusStep: ['1xx', '2xx', '3xx', '4xx', '5xx'].map((code) => (
        series('nginx_vts_upstream_response', { code, upstream: 'alpha' }, code === '5xx' ? 2 : 0)
      )),
      upRequestSum: [
        series('nginx_vts_upstream_requests', { upstream: 'zeta' }, 9),
        series('nginx_vts_upstream_requests', { upstream: 'alpha' }, 1)
      ],
      upRequestRate: [
        series('nginx_vts_upstream_requests', { upstream: 'alpha', upstream_address: '10.0.0.1:80', code: 'total' }, 1),
        series('nginx_vts_upstream_requests', { upstream: 'zeta', upstream_address: '10.0.0.2:80', code: 'total' }, 9)
      ]
    },
    instant: {
      serverCap: [{ labels: { metric: 'nginx_vts_server_requests' }, value: 1 }],
      upstreamCap: [{ labels: { metric: 'nginx_vts_upstream_requests' }, value: 1 }],
      serverFresh: [
        fresh('nginx_vts_server_requests', { zone: 'www' }),
        fresh('nginx_vts_server_requests', { zone: 'api' }),
        fresh('nginx_vts_server_requests', { zone: '*' }),
        fresh('nginx_vts_server_request_time', { zone: 'www' }),
        fresh('nginx_vts_server_request_time', { zone: '*' })
      ],
      zoneWindowRequests: [
        { labels: { zone: 'www' }, value: 8.6 },
        { labels: { zone: 'api' }, value: 1.2 }
      ],
      starWindowRequests: [{ labels: { zone: '*' }, value: 10 }],
      zoneWindowBytes: [
        { labels: { zone: 'www', direction: 'in' }, value: 1536 },
        { labels: { zone: 'www', direction: 'out' }, value: 0 },
        { labels: { zone: 'api', direction: 'in' }, value: 0 },
        { labels: { zone: 'api', direction: 'out' }, value: 0 }
      ],
      starWindowBytes: [
        { labels: { zone: '*', direction: 'in' }, value: 1536 },
        { labels: { zone: '*', direction: 'out' }, value: 0 }
      ],
      upstreamFresh: [
        fresh('nginx_vts_upstream_requests', { upstream: 'alpha', upstream_address: '10.0.0.1:80' }),
        fresh('nginx_vts_upstream_requests', { upstream: 'zeta', upstream_address: '10.0.0.2:80' }),
        fresh('nginx_vts_upstream_requests', { upstream: 'alpha' }),
        fresh('nginx_vts_upstream_requests', { upstream: 'zeta' })
      ],
      upMemberWindowRequests: [
        { labels: { upstream: 'alpha', upstream_address: '10.0.0.1:80' }, value: 2.37 }
      ],
      upMemberWindowBytes: [
        { labels: { upstream: 'zeta', upstream_address: '10.0.0.2:80', direction: 'in' }, value: 3 * 1024 * 1024 },
        { labels: { upstream: 'alpha', upstream_address: '10.0.0.1:80', direction: 'in' }, value: 100 }
      ],
      upWindowRequests: [{ labels: {}, value: 12 }],
      upWindow5xx: [{ labels: {}, value: 2 }],
      upGroupWindowRequests: [
        { labels: { upstream: 'alpha' }, value: 4 },
        { labels: { upstream: 'zeta' }, value: 8 }
      ],
      upGroupWindowStatus: [
        { labels: { upstream: 'alpha', code: '4xx' }, value: 1 },
        { labels: { upstream: 'zeta', code: '5xx' }, value: 2 }
      ]
    }
  },
  capabilityPhases: { serverCap: 'ready', upstreamCap: 'ready' }
});

describe('table byte heading and counts', () => {
  it('uses one B/KB/MB/GB scale and leaves rates unrounded', () => {
    expect(formatTableCount(2.37)).toBe('2');
    expect(formatTableCount(null)).toBe('--');
    expect(formatTableNumber(2.37)).toBe('2.37');
    const zero = tableByteHeading('入站', [0, null]);
    const kilo = tableByteHeading('入站', [1536]);
    expect(zero).toEqual({ scale: { div: 1, label: 'B' }, title: '入站 (B)' });
    expect(kilo.title).toBe('入站 (KB)');
    expect(formatTableNumber(1536, kilo.scale.div)).toBe('1.5');
    expect(tableByteHeading('入站', [3 * 1024 * 1024]).title).toBe('入站 (MB)');
    expect(kilo.title).not.toMatch(/KiB|Bytes/);
  });
});

describe('nginx site total and upstream group', () => {
  it('pins 全部站点, rounds counts, and shares the byte heading', async () => {
    const built = model();
    expect(built.zoneSummary?.requestRate).toBe(9);
    expect(built.zoneRows.reduce((sum, row) => sum + (row.requestRate ?? 0), 0)).not.toBe(9);

    const sites = render(
      <SitesPane model={built} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const table = sites.container.querySelector('[data-nginx-table="站点"]') as HTMLElement;
    const headers = [...table.querySelectorAll('th')].map((cell) => cell.textContent || '');
    expect(headers).toContain('入站 (KB)');
    expect(headers).toContain('出站 (B)');
    expect(headers.join(' ')).not.toMatch(/KiB|Bytes/);
    expect(table.getAttribute('data-nginx-header')).toBe('nowrap');
    const bodyRows = bodyRowsOf(table);
    const total = table.querySelector('.ant-table-summary tr.nginx-total-row') as HTMLElement;
    expect(bodyRows.some((row) => row.textContent?.includes('全部站点'))).toBe(false);
    expect(total).toBeTruthy();
    expect(total.textContent).toContain('全部站点');
    expect(total.textContent).toContain('9');
    expect(within(total).getByText('9')).toBeTruthy();
    expect(table.textContent).toContain('2.37');
    expect(table.textContent).toContain('1.5');
    const www = [...table.querySelectorAll('tbody tr')].find((row) => row.textContent?.includes('www'));
    expect(www?.textContent).toContain('2.37');
    expect(www?.textContent).toContain('1.5');
    expect(www?.textContent).not.toContain('8.6');

    const blobs = captureCsv();
    fireEvent.click(sites.getByText('导出 CSV'));
    const csv = await blobs[0].text();
    expect(csv.split('\n')[0]).toContain('入站 (KB)');
    expect(csv).toContain('全部站点');
    expect(csv).toContain('1.5');
    expect(csv).not.toMatch(/KiB|Bytes|1\.5 KB/);

    window.localStorage.setItem('locale', 'zh-Hans');
    fireEvent.change(table.querySelector('input') as HTMLInputElement, { target: { value: 'zzz' } });
    expect(table.querySelector('.ant-table-summary')).toBeNull();
    expect(table.textContent).toContain('没有匹配的站点');
    expect(bodyRowsOf(table).some((row) => row.textContent?.includes('全部站点'))).toBe(false);
    sites.unmount();
  });

  it('uses the english empty copy when the locale is en', () => {
    expect(zh.monitor.nginx.noMatchingSites).toBe(NGINX_NO_MATCHING_SITES['zh-Hans']);
    expect(en.monitor.nginx.noMatchingSites).toBe(NGINX_NO_MATCHING_SITES.en);
    window.localStorage.setItem('locale', 'en');
    const sites = render(
      <SitesPane model={model()} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const table = sites.container.querySelector('[data-nginx-table="站点"]') as HTMLElement;
    fireEvent.change(table.querySelector('input') as HTMLInputElement, { target: { value: 'zzz' } });
    expect(table.textContent).toContain('No matching sites');
    expect(table.querySelector('.ant-table-summary')).toBeNull();
    sites.unmount();
  });

  it('keeps a site named total distinct from the summary row', () => {
    const sites = render(
      <SitesPane model={model('total')} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const table = sites.container.querySelector('[data-nginx-table="站点"]') as HTMLElement;
    const summary = table.querySelector('.ant-table-summary tr.nginx-total-row');
    const named = table.querySelector('[data-row-key="total"]');
    expect(summary).toBeTruthy();
    expect(named).toBeTruthy();
    expect(summary).not.toBe(named);
    expect(summary?.className).toContain('nginx-total-row');
    expect(summary?.textContent).toContain('全部站点');
    expect(named?.className).not.toContain('nginx-total-row');
    expect(named?.textContent).toContain('total');
    sites.unmount();
  });

  it('renders upstream groups as banners and keeps every header', async () => {
    window.localStorage.setItem('locale', 'zh-Hans');
    const view = render(
      <UpstreamPane model={model()} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const table = view.container.querySelector('[data-nginx-table="上游"]') as HTMLElement;
    const headers = [...table.querySelectorAll('th')].map((cell) => (cell.textContent || '').trim());
    expect(headers[headers.length - 1]).toContain('失败暂停时长 (秒)');
    expect(headers.join(' ')).not.toMatch(/KiB|Bytes/);
    expect(headers).toContain('入站 (MB)');
    expect(nginxHeaderMinWidth('失败暂停时长 (秒)')).toBeGreaterThan(nginxHeaderMinWidth('权重'));
    const heads = [...table.querySelectorAll('[data-nginx-group-head]')].map((node) => node.textContent || '');
    expect(heads).toHaveLength(2);
    expect(heads[0]).toContain('alpha');
    expect(heads[0]).toContain('1 个成员');
    expect(heads[1]).toContain('zeta');
    expect(heads[0].indexOf('alpha')).toBeLessThan(heads[1].indexOf('zeta') + heads[0].length);
    expect(heads[0]).not.toContain('zeta');
    expect(heads.join('')).not.toMatch(/次\/秒|毫秒|---/);
    const zeta = [...table.querySelectorAll('tbody tr')].find((row) => row.textContent?.includes('10.0.0.2:80'));
    expect(zeta?.textContent).toContain('3');
    expect(zeta?.textContent).not.toContain('MB');

    const blobs = captureCsv();
    fireEvent.click(view.getByText('导出 CSV'));
    const csv = await blobs[0].text();
    expect(csv.split('\n')[0]).toContain('失败暂停时长 (秒)');
    expect(csv.split('\n')[0]).toContain('入站 (MB)');
    expect(csv).not.toMatch(/KiB|Bytes/);
  });

  it('aligns an upstream group row under the headers', () => {
    expect(zh.monitor.nginx.upstreamMembers).toBe(NGINX_UPSTREAM_MEMBERS['zh-Hans']);
    expect(en.monitor.nginx.upstreamMembers).toBe(NGINX_UPSTREAM_MEMBERS.en);
    expect(upstreamGroupCellSpan(0, true)).toEqual({ colSpan: 3 });
    expect(upstreamGroupCellSpan(1, true)).toEqual({ colSpan: 0 });
    expect(upstreamGroupCellSpan(2, true)).toEqual({ colSpan: 0 });
    expect(upstreamGroupCellSpan(3, true)).toEqual({});
    expect(upstreamGroupCellSpan(0, false)).toEqual({});

    window.localStorage.setItem('locale', 'zh-Hans');
    const view = render(
      <UpstreamPane model={model()} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const table = view.container.querySelector('[data-nginx-table="上游"]') as HTMLElement;
    expect(table.className).toContain('nginx-group-row>td]:!bg-[var(--color-fill-2)]');
    const headers = [...table.querySelectorAll('thead th')].map((cell) => (cell.textContent || '').trim());
    const group = bodyRowsOf(table).find((row) => (
      row.classList.contains('nginx-group-row') && row.textContent?.includes('alpha')
    )) as HTMLTableRowElement;
    const cells = [...group.querySelectorAll('td')];
    const cellFor = (title: string) => {
      const headerIndex = headers.findIndex((text) => text.includes(title));
      return cells[headerIndex - 2];
    };
    expect(cells[0].getAttribute('colspan')).toBe('3');
    expect(cells[0].textContent).toContain('alpha');
    expect(cells[0].textContent).toContain('1 个成员');
    expect(cells[0].textContent).not.toMatch(/请求速率|窗口请求数/);
    expect(cellFor('请求速率').textContent?.trim()).toBe('1');
    expect(cellFor('请求速率').textContent).not.toContain('请求速率');
    expect(cellFor('请求速率').querySelector('span')?.className).toContain('tabular-nums');
    expect(cellFor('请求速率').querySelector('span')?.className).toContain('font-semibold');
    expect(cellFor('窗口请求数').textContent?.trim()).toBe('4');
    expect(cellFor('窗口请求数').textContent).not.toContain('窗口请求数');
    expect(cellFor('4xx').textContent?.trim()).toBe('1');
    expect(cellFor('4xx').textContent).not.toContain('4xx');
    expect(cellFor('5xx').textContent).not.toContain('5xx');
    ['入站', '出站', '请求处理时间', '响应时间', '最大失败次数', '失败暂停时长'].forEach((title) => {
      const text = cellFor(title).textContent?.trim() ?? '';
      expect(text).toBe('');
      expect(text).not.toMatch(/--|---/);
    });
    expect(group.querySelector('input[type="checkbox"]')).toBeNull();
    fireEvent.click(group);
    expect(group.className).not.toMatch(/rowActive/);

    view.unmount();
    window.localStorage.setItem('locale', 'en');
    const english = render(
      <UpstreamPane model={model()} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const englishTable = english.container.querySelector('[data-nginx-table="上游"]') as HTMLElement;
    const englishGroup = bodyRowsOf(englishTable).find((row) => row.textContent?.includes('alpha'));
    expect(englishGroup?.textContent).toContain('1 members');
    expect(englishGroup?.textContent).not.toContain('个成员');
    english.unmount();
  });
});

describe('nginx legend fold', () => {
  it('keeps the old fold when the new flags are omitted', () => {
    expect(nginxLegendLayout(5, 'bar')).toEqual({ hidden: false, showReadings: false, visible: 4, more: 1 });
    expect(nginxLegendLayout(1, 'line')).toEqual({ hidden: false, showReadings: true, visible: 1, more: 0 });
    expect(nginxLegendLayout(6, 'line')).toMatchObject({ visible: 4, more: 2 });
    const folded = render(
      <NginxChartCard
        title="折叠"
        kind="bar"
        items={['1xx', '2xx', '3xx', '4xx', '5xx'].map((code) => point(code))}
        floor={1}
        formatReading={(value) => String(value)}
      />
    );
    expect(folded.container.querySelector('[data-nginx-legend] button')?.textContent).toBe('+1');
    expect(legendLabels(folded.container)).toEqual(['1xx', '2xx', '3xx', '4xx']);
  });

  it('expands fixed status legends and hides a single line', () => {
    expect(nginxLegendLayout(5, 'bar', { unfold: true })).toMatchObject({ visible: 5, more: 0 });
    expect(nginxLegendLayout(1, 'line', { hideSingle: true }).hidden).toBe(true);
    expect(nginxLegendLayout(2, 'line', { hideSingle: true })).toMatchObject({ hidden: false, visible: 2, more: 0, showReadings: true });
    const padded = padFixedStatusSeries([point('2xx')], { '2xx': '#27c274' });
    expect(padded.map((item) => item.label)).toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);

    const open = render(
      <NginxChartCard
        title="状态码分布"
        kind="bar"
        unfoldLegend
        items={padded}
        floor={1}
        formatReading={(value) => `${value} 次`}
      />
    );
    expect(legendLabels(open.container)).toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);
    expect(open.container.querySelector('[data-nginx-legend] button')).toBeNull();
    expect(open.container.textContent).not.toMatch(/\+\d/);
    open.unmount();

    const single = render(
      <NginxChartCard
        title="请求速率"
        hideSingleLegend
        items={[point('requests', 4)]}
        floor={1}
        formatReading={(value) => `${value} 次/秒`}
      />
    );
    expect(single.container.querySelector('[data-nginx-legend]')).toBeNull();
    expect(single.container.querySelector('[data-nginx-unit]')).toBeNull();
    single.unmount();

    const pair = render(
      <NginxChartCard
        title="入站与出站流量"
        hideSingleLegend
        unfoldLegend
        items={[point('in', 1), point('out', 2)]}
        floor={1}
        formatReading={(value) => `${value} KB/s`}
      />
    );
    expect(legendLabels(pair.container)).toEqual(['in', 'out']);
    expect(pair.container.querySelectorAll('[data-nginx-legend-reading]')).toHaveLength(2);
  });

  it('shows all five status names on the site and upstream charts', () => {
    const built = model();
    const sites = render(
      <SitesPane model={built} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const status = sites.container.querySelector('[data-nginx-chart="状态码分布"]') as HTMLElement;
    expect(legendLabels(status)).toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);
    expect(status.querySelector('[data-nginx-legend] button')).toBeNull();
    expect(sites.container.querySelector('[data-nginx-chart="请求速率"] [data-nginx-legend]')).toBeNull();
    expect(sites.container.querySelector('[data-nginx-chart="平均处理时间趋势"] [data-nginx-legend]')).toBeNull();
    const traffic = sites.container.querySelector('[data-nginx-chart="入站与出站流量"]');
    expect(traffic?.querySelector('[data-nginx-unit]')).toBeNull();
    sites.unmount();

    const upstream = render(
      <UpstreamPane model={built} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    const upStatus = upstream.container.querySelector('[data-nginx-chart="上游状态码分布"]') as HTMLElement;
    expect(legendLabels(upStatus)).toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);
    expect(upStatus.querySelector('[data-nginx-legend] button')).toBeNull();
    const upRate = upstream.container.querySelector('[data-nginx-chart="上游请求速率"]') as HTMLElement;
    expect(legendLabels(upRate).sort()).toEqual(['alpha', 'zeta']);
    expect(upRate.querySelector('[data-nginx-legend] button')).toBeNull();
    expect(upstream.container.querySelector('[data-nginx-chart="响应时间"] [data-nginx-legend]')).toBeNull();
    expect(upstream.container.querySelector('[data-nginx-chart="请求处理时间"] [data-nginx-legend]')).toBeNull();
    upstream.unmount();

    const connections = render(
      <ConnectionsPane model={built} phases={readyPhases()} emptyText="暂无数据" onRetry={() => undefined} onRetryFailed={() => undefined} />
    );
    expect(legendLabels(connections.container.querySelector('[data-nginx-chart="读取、写入与等待"]') as HTMLElement)).toEqual(['读取', '写入', '等待']);
    expect(legendLabels(connections.container.querySelector('[data-nginx-chart="连接接受与处理"]') as HTMLElement)).toEqual(['接受速率', '处理速率']);
    expect(connections.container.querySelector('[data-nginx-chart="丢弃连接速率"] [data-nginx-legend]')).toBeNull();
    expect(connections.container.querySelector('[data-nginx-chart="丢弃连接速率"] [data-nginx-unit]')).toBeNull();
  });
});
