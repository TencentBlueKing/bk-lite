import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { message } from 'antd';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TimeValuesProps } from '@/app/monitor/types';
import enMessages from '../../../../locales/en.json';
import { dedupeAxisLabels } from '../../../shared/utils/axis-label';
import { InstanceOptionLines } from '../../../shared/widgets/instance-selector';
import { LinkedHostSegment } from '../../../shared/widgets/linked-host-segment';
import type { LinkedHostCandidate } from '../../../shared/linked-host';
import { axisTickValues } from '../../host/layered/thin-time-series';
import { buildHostAlertCenterHref } from '../../host/layered/host-alert-list';
import EventsRail, { type HostAlertRailEvent } from '../../host/layered/events-rail';
import { ProTimeWindowProvider } from '../../host/layered/pro-time-window';
import { DockerChartCard, dockerLegendLayout } from '../layered/docker-card';
import type { DockerSeriesItem } from '../layered/docker-card';
import { DockerInventory } from '../layered/docker-inventory';
import OverviewPane from '../layered/overview-pane';
import DockerCategoryLayout from '../layered/category-layout';
import DockerContainersPane from '../layered/containers-pane';
import DockerCpuMemoryPane from '../layered/cpu-memory-pane';
import DockerNetworkDiskPane from '../layered/network-disk-pane';
import { dockerText } from '../layered/copy';
import {
  DOCKER_ALERT_DRAWER_COPY,
  dockerDrawerAlertParams,
  dockerOverviewAlertParams
} from '../layered/docker-alert';
import { DOCKER_PRO_QUERY } from '../layered/queries';
import {
  DOCKER_TREND_CAP_TOAST,
  applyContainerTrendClick,
  emptyContainerTrendSession,
  pinContainerTrend,
  plottedWithPins,
  trendFocusCaption,
  visibleTrendNames
} from '../layered/trend-session';
import { buildSearchParams } from '../../../shared/utils';
import { connectWithinQueryStep, readInstantSamples, readNamedSeries, readPoints, readStatusSeries, statusSeriesFromInstant } from '../layered/samples';
import {
  buildDockerProView,
  bytesText,
  combineContainerRates,
  pinDockerQueryWindow,
  rankTrendNames,
  cpuRankRows,
  emptyPoints,
  emptyProbe,
  emptySeries,
  emptyStatus,
  lastFinite,
  plottedCpuNames,
  rankedCpuNames,
  rankedRateNames,
  readingClock,
  showDockerContainersTab,
  type DockerProInput,
  type DockerProView
} from '../layered/view';

if (typeof window.matchMedia !== 'function') {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false
    })
  });
}

const seen = vi.hoisted(() => ({ options: [] as Array<Record<string, any>> }));
const i18n = vi.hoisted(() => ({ locale: 'zh' as 'zh' | 'en' }));
const dockerHarness = vi.hoisted(() => ({
  phase: 'ready' as 'loading' | 'ready',
  view: null as DockerProView | null
}));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: (option: Record<string, any> | null) => {
    if (option) seen.options.push(option);
    return { containerRef: () => undefined, getInstance: () => null };
  }
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, fallback?: string, values?: Record<string, string | number>) => {
      let message = fallback ?? id;
      if (id === 'monitor.dashboards.text.hostIdentityName') {
        message = i18n.locale === 'en' ? 'Hostname: ' : '主机名：';
      } else if (id === 'monitor.dashboards.text.hostIdentityIp') {
        message = i18n.locale === 'en' ? 'IP: ' : 'IP：';
      } else if (i18n.locale === 'en' && id === 'monitor.dashboards.text.dockerUnreportedStopped') {
        message = '{count} more stopped containers have no reported detail';
      }
      if (!values) return message;
      return message.replace(/\{(\w+)\}/g, (match, key: string) => (
        values[key] == null ? match : String(values[key])
      ));
    }
  })
}));

vi.mock('../layered/use-docker-pro', () => ({
  useDockerPro: () => ({
    phase: dockerHarness.phase,
    view: dockerHarness.view,
    retry: () => undefined
  })
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    getMonitorAlert: () => Promise.resolve({ count: 0, results: [] })
  })
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (iso: string, pattern = 'YYYY-MM-DD HH:mm:ss') => {
      const date = new Date(iso);
      const pad = (value: number) => String(value).padStart(2, '0');
      const token: Record<string, string> = {
        YYYY: String(date.getUTCFullYear()),
        MM: pad(date.getUTCMonth() + 1),
        DD: pad(date.getUTCDate()),
        HH: pad(date.getUTCHours()),
        mm: pad(date.getUTCMinutes()),
        ss: pad(date.getUTCSeconds())
      };
      return pattern.replace(/YYYY|MM|DD|HH|mm|ss/g, (part) => token[part]);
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

const line = (id: string, label: string, value: number | null): DockerSeriesItem => ({
  id,
  label,
  color: '#2f6bff',
  points: [
    { time: now, value },
    { time: now + 60, value }
  ]
});

const yAxisOf = () => {
  const option = seen.options.at(-1);
  const axis = option?.yAxis;
  expect(Array.isArray(axis)).toBe(false);
  return axis as {
    min: number;
    max: number;
    interval: number;
    axisLabel?: { formatter?: (value: number) => string };
  };
};

const hostProbe = (value: number) => ({
  kind: 'ok' as const,
  samples: [{ labels: { instance: 'host' }, evalSec: now, sample: value }]
});

const hostTime = () => ({
  kind: 'ok' as const,
  samples: [{ labels: { instance: 'host' }, evalSec: now, sample: now }]
});

const namedProbe = (name: string, value: number, source = now) => ({
  kind: 'ok' as const,
  samples: [{ labels: { container_name: name }, evalSec: now, sample: value }, { labels: { container_name: name, source: 'time' }, evalSec: now, sample: source }]
});

const input = (patch: Partial<DockerProInput> = {}): DockerProInput => ({
  hasInstance: true,
  freshSec: 180,
  windowStart: now - 900,
  windowEnd: now,
  runningValue: hostProbe(2),
  runningTime: hostTime(),
  runningCapability: hostProbe(1),
  stoppedValue: hostProbe(1),
  stoppedTime: hostTime(),
  stoppedCapability: hostProbe(1),
  totalValue: hostProbe(3),
  totalTime: hostTime(),
  totalCapability: hostProbe(1),
  cpuValue: namedProbe('minio', 16),
  cpuTime: { kind: 'ok', samples: [{ labels: { container_name: 'minio' }, evalSec: now, sample: now }] },
  cpuCapability: hostProbe(1),
  cpuChart: {
    kind: 'ok',
    series: [{ name: 'minio', points: [{ time: now - 60, value: 10 }, { time: now, value: 16 }] }]
  },
  memPercentValue: namedProbe('minio', 40),
  memPercentTime: { kind: 'ok', samples: [{ labels: { container_name: 'minio' }, evalSec: now, sample: now }] },
  memPercentCapability: hostProbe(1),
  memPercentChart: {
    kind: 'ok',
    series: [{ name: 'minio', points: [{ time: now - 60, value: 40 }, { time: now, value: 40 }] }]
  },
  memBytesValue: namedProbe('minio', 1024 * 1024),
  memBytesTime: { kind: 'ok', samples: [{ labels: { container_name: 'minio' }, evalSec: now, sample: now }] },
  memBytesCapability: hostProbe(1),
  memBytesChart: emptySeries(),
  restartValue: namedProbe('minio', 0),
  restartTime: { kind: 'ok', samples: [{ labels: { container_name: 'minio' }, evalSec: now, sample: now }] },
  restartChart: emptySeries(),
  runningChart: { kind: 'ok', points: [{ time: now - 60, value: 2 }, { time: now, value: 2 }] },
  stoppedChart: { kind: 'ok', points: [{ time: now - 60, value: 1 }, { time: now, value: 1 }] },
  netRxChart: { kind: 'ok', points: [{ time: now - 60, value: 0 }, { time: now, value: 0 }] },
  netTxChart: { kind: 'ok', points: [{ time: now - 60, value: 0 }, { time: now, value: 0 }] },
  netRxValue: namedProbe('minio', 0),
  netTxValue: namedProbe('minio', 0),
  netRxSeries: emptySeries(),
  netTxSeries: emptySeries(),
  diskReadValue: namedProbe('minio', 0),
  diskWriteValue: namedProbe('minio', 0),
  diskReadSeries: emptySeries(),
  diskWriteSeries: emptySeries(),
  statusSeries: emptyStatus(),
  ...patch
});

const viewOf = (patch?: Partial<DockerProInput>): DockerProView => buildDockerProView(input(patch));

const titlesOf = (root: ParentNode) => (
  [...root.querySelectorAll('[data-docker-title], [data-docker-focus-title]')]
    .map((node) => (node.textContent || '').replace(/\s+/g, ''))
);

describe('docker pro dashboard gates', () => {
  it('keeps units out of line titles and drops rise or drop copy', () => {
    const view = render(
      <OverviewPane
        phase="ready"
        view={viewOf()}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const titles = titlesOf(view.container);
    expect(titles.length).toBeGreaterThan(3);
    titles.forEach((title) => {
      expect(title).not.toMatch(UNIT_IN_TITLE);
      expect(title).not.toMatch(/变化|是否/);
    });
    const focus = view.container.querySelector('[data-docker-focus-row]');
    expect(focus?.textContent ?? '').not.toMatch(/升\s*[\d.]+%|降\s*[\d.]+%/);
    expect(view.container.textContent).not.toContain('采集状态');
    expect(view.container.textContent).not.toContain('所属主机');
    expect(view.container.querySelector('[data-docker-jump="查看 CPU 与内存"]')).not.toBeNull();
    expect(view.container.querySelector('[data-docker-width="1/4"]')).not.toBeNull();
    expect(view.container.querySelector('[data-docker-pie]')).toBeNull();
    expect(view.container.querySelector('[data-docker-chart="运行与停止容器数"]')?.closest('[data-docker-width="1/2"]')).not.toBeNull();
    expect(view.container.querySelector('[data-docker-chart="网络收发 · 全部容器"]')?.closest('[data-docker-width="1/2"]')).not.toBeNull();
    expect(view.container.querySelector('[data-docker-focus-name]')?.textContent).toBe('minio');
    expect(view.container.querySelector('[data-docker-tile="运行中的容器"]')?.textContent).not.toContain('最近读数');
    expect(view.container.textContent).not.toContain('Last reading');
  });

  it('hides a single-line legend and unfolds a fixed two-line legend', () => {
    const single = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        items={[line('rx', '接收', 0)]}
        formatReading={(value) => String(value)}
      />
    );
    expect(single.container.querySelector('[data-docker-legend]')).toBeNull();
    single.unmount();

    const multi = render(
      <DockerChartCard
        title="运行与停止容器数"
        unfoldLegend
        items={[line('running', '运行', 1), line('stopped', '停止', 0)]}
        formatReading={(value) => String(value)}
      />
    );
    expect([...multi.container.querySelectorAll('[data-docker-legend] [title]')].map((node) => node.getAttribute('title')))
      .toEqual(['运行', '停止']);
    expect(multi.container.querySelector('[data-docker-legend] button')).toBeNull();
    expect(dockerLegendLayout(2, { unfold: true, hideSingle: true }).more).toBe(0);
    multi.unmount();
  });

  it('draws one unshadowed zero line and keeps an even baseline', () => {
    const rate = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        baselineEvenAxis
        items={[line('rx', '接收', 0)]}
        formatReading={(value) => String(value)}
      />
    );
    const series = seen.options.at(-1)?.series?.[0];
    expect(series?.showSymbol).toBe(false);
    expect(series?.showAllSymbol).not.toBe(true);
    expect(series?.lineStyle?.shadowOffsetY).toBeUndefined();
    expect(series?.lineStyle?.shadowColor).toBeUndefined();
    expect(axisTickValues(yAxisOf())).toEqual([0, 0.5, 1]);
    rate.unmount();
    seen.options.length = 0;

    const counts = render(
      <DockerChartCard
        title="运行与停止容器数"
        kind="step"
        countAxis
        baselineEvenAxis
        unfoldLegend
        items={[line('running', '运行', 0), line('stopped', '停止', 0)]}
        formatReading={(value) => String(value)}
      />
    );
    const countSeries = seen.options.at(-1)?.series?.[0];
    expect(countSeries?.showSymbol).toBe(false);
    expect(countSeries?.showAllSymbol).not.toBe(true);
    expect(countSeries?.lineStyle?.shadowOffsetY).toBeUndefined();
    expect(yAxisOf()).toMatchObject({ min: 0, max: 1, interval: 1 });
    counts.unmount();
    seen.options.length = 0;

    const peaked = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        baselineEvenAxis
        items={[line('rx', '接收', 0.3)]}
        formatReading={(value) => String(value)}
      />
    );
    const axis = yAxisOf();
    const format = axis.axisLabel?.formatter;
    const labels = axisTickValues(axis).map((tick) => format?.(tick) ?? String(tick));
    expect(new Set(labels).size).toBe(labels.length);
    expect(axis.max).toBeGreaterThan(0.3);
    expect(axis.min).toBe(0);
    peaked.unmount();
    seen.options.length = 0;

    const traffic = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        baselineEvenAxis
        items={[line('rx', '接收', 50_000)]}
        formatReading={(value) => String(value)}
      />
    );
    expect(yAxisOf().min).toBe(0);
    expect(axisTickValues(yAxisOf())[0]).toBe(0);
    expect(seen.options.at(-1)?.series?.[0]?.lineStyle?.shadowOffsetY).toBeUndefined();
    traffic.unmount();
  });

  it('draws the step count axis from zero and keeps the window prefix', () => {
    const rising = render(
      <DockerChartCard
        title="运行与停止容器数"
        kind="step"
        countAxis
        baselineEvenAxis
        items={[{
          id: 'running',
          label: '运行',
          color: '#2f6bff',
          points: [6, 8, 10, 12].map((value, index) => ({ time: now + index * 60, value }))
        }]}
        formatReading={(value) => String(value)}
      />
    );
    const risingAxis = yAxisOf() as { min: number; minInterval?: number };
    expect(risingAxis.min).toBe(0);
    expect(risingAxis.minInterval).toBe(1);
    expect(axisTickValues(yAxisOf())[0]).toBe(0);
    const tip = seen.options.at(-1)?.tooltip?.formatter?.([{
      axisValue: now,
      seriesName: '运行',
      color: '#2f6bff',
      value: [now, 12]
    }]);
    expect(tip).toContain('运行');
    expect(tip).toContain('12');
    expect(tip).toMatch(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/);
    expect(seen.options.at(-1)?.tooltip?.trigger).toBe('axis');
    rising.unmount();
    seen.options.length = 0;

    const end = Date.parse('2026-11-30T00:00:00Z') / 1000;
    const start = end - 7 * 24 * 3600;
    const first = start + 3 * 24 * 3600;
    render(
      <ProTimeWindowProvider
        timeValues={{ timeRange: [0, 0] } as TimeValuesProps}
        queryTimeRange={{ startMs: start * 1000, endMs: end * 1000 }}
      >
        <DockerChartCard
          title="运行与停止容器数"
          kind="step"
          countAxis
          baselineEvenAxis
          items={[{
            id: 'running',
            label: '运行',
            color: '#2f6bff',
            points: [{ time: first, value: 11 }, { time: end - 60, value: 11 }]
          }]}
          formatReading={(value) => String(value)}
        />
      </ProTimeWindowProvider>
    );
    const xAxis = seen.options.at(-1)?.xAxis;
    expect(xAxis.min).toBe(start);
    expect(xAxis.max).toBe(end);
    expect(xAxis.axisLabel.formatter(start)).toMatch(/^\d{2}-\d{2}$/);
    seen.options.length = 0;

    const shortEnd = Date.parse('2026-11-30T08:15:00Z') / 1000;
    const shortStart = shortEnd - 15 * 60;
    render(
      <ProTimeWindowProvider
        timeValues={{ timeRange: [0, 0] } as TimeValuesProps}
        queryTimeRange={{ startMs: shortStart * 1000, endMs: shortEnd * 1000 }}
      >
        <DockerChartCard
          title="运行与停止容器数"
          kind="step"
          countAxis
          baselineEvenAxis
          items={[line('running', '运行', 4)]}
          formatReading={(value) => String(value)}
        />
      </ProTimeWindowProvider>
    );
    expect(seen.options.at(-1)?.xAxis.axisLabel.formatter(shortStart)).toMatch(/^\d{2}:\d{2}$/);
  });

  it('gives focus cards a full-height split plot on a zero baseline', () => {
    const view = render(
      <OverviewPane
        phase="ready"
        view={viewOf()}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const row = view.container.querySelector('[data-docker-focus-row]');
    expect(row?.firstElementChild?.getAttribute('data-docker-focus-layout')).toBe('split');
    expect(row?.querySelector('[data-docker-focus-height="168"]')).not.toBeNull();
    expect(row?.querySelector('[data-docker-focus-plot]')).not.toBeNull();
    expect(row?.querySelector('[data-docker-width="1/2"]')).not.toBeNull();
    const focusOption = seen.options.filter((option) => option?.series?.length === 1).at(-1);
    expect(focusOption?.grid?.containLabel).toBe(true);
    expect(focusOption?.grid?.top).toBeGreaterThanOrEqual(8);
    expect(focusOption?.yAxis?.min).toBe(0);
    view.unmount();
  });

  it('sends the top-bar time range with alert queries', () => {
    const window = { startMs: Date.parse('2026-11-30T08:00:00.000Z'), endMs: Date.parse('2026-11-30T08:15:00.000Z') };
    const overview = dockerOverviewAlertParams('docker-a', window);
    const drawer = dockerDrawerAlertParams('docker-a', 1, 20, window);
    expect(overview.created_at_after).toBe(new Date(window.startMs).toISOString());
    expect(overview.created_at_before).toBe(new Date(window.endMs).toISOString());
    expect(drawer.created_at_after).toBe(overview.created_at_after);
    expect(drawer.created_at_before).toBe(overview.created_at_before);
    expect(overview).not.toHaveProperty('status_in');
    expect(drawer).not.toHaveProperty('status_in');
    const center = buildHostAlertCenterHref('docker-object', 'docker-a', window);
    expect(center).toContain('created_at_after=');
    expect(center).toContain(encodeURIComponent(overview.created_at_after));
    expect(center).toContain(encodeURIComponent(overview.created_at_before));
    expect(center).toContain('instanceId=docker-a');
  });

  it('keeps a null chart point null in the line and the tooltip', () => {
    render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        baselineEvenAxis
        items={[{
          id: 'rx',
          label: '接收',
          color: '#2f6bff',
          points: [{ time: now, value: 2 }, { time: now + 60, value: null }]
        }]}
        formatReading={(value) => String(value)}
      />
    );
    const lineOption = seen.options.at(-1);
    const lineData = lineOption?.series?.[0]?.data as Array<[number, number | null]>;
    expect(lineData.some((point) => point[1] === null)).toBe(true);
    expect(lineData.some((point) => point[1] === 0)).toBe(false);
    expect(lineOption?.series?.[0]?.showSymbol).toBe(false);
    expect(lineOption?.series?.[0]?.showAllSymbol).not.toBe(true);
    const lineTip = lineOption?.tooltip?.formatter?.([{
      axisValue: now + 60,
      seriesName: '接收',
      value: [now + 60, null]
    }]);
    expect(lineTip).toContain('--');
    expect(lineTip).not.toContain('>0<');
    seen.options.length = 0;

    render(
      <DockerChartCard
        title="运行与停止容器数"
        kind="step"
        countAxis
        baselineEvenAxis
        items={[{
          id: 'running',
          label: '运行',
          color: '#2f6bff',
          points: [{ time: now, value: 4 }, { time: now + 60, value: null }]
        }]}
        formatReading={(value) => String(value)}
      />
    );
    const stepData = seen.options.at(-1)?.series?.[0]?.data as Array<[number, number | null]>;
    expect(stepData).toContainEqual([now + 60, null]);
    expect(stepData.some((point) => point[1] === 0)).toBe(false);
    const stepTip = seen.options.at(-1)?.tooltip?.formatter?.([{
      axisValue: now + 60,
      seriesName: '运行',
      value: [now + 60, null]
    }]);
    expect(stepTip).toContain('--');
    expect(stepTip).not.toContain('>0<');
  });

  it('keeps null gaps as null and prints -- when the count is empty', () => {
    const points = readNamedSeries({
      data: { result: [{ metric: { container_name: 'minio' }, values: [[100, '2'], [200, null], [300, null]] }] }
    }, 'container_name')[0].points;
    expect(points.map((point) => point.value)).toEqual([2, null, null]);
    expect(points.some((point) => point.value === 0)).toBe(false);
    expect(readPoints({
      data: { result: [{ metric: {}, values: [[100, '1'], [160, null]] }] }
    }).map((point) => point.value)).toEqual([1, null]);
    expect(lastFinite(points)).toBe(2);
    expect(lastFinite(points.map((point) => ({ ...point, value: null })))).toBeNull();
    const empty = viewOf({
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: emptySeries(),
      memPercentChart: emptySeries(),
      runningChart: emptyPoints(),
      stoppedChart: emptyPoints(),
      netRxChart: emptyPoints(),
      netTxChart: emptyPoints()
    });
    expect(empty.running.text).toBe('--');
    expect(empty.running.text).not.toBe('0');
  });

  it('shows 加载失败 with retry instead of an empty zero', () => {
    const failed = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        phase="error"
        items={[]}
        formatReading={(value) => String(value)}
        onRetry={() => undefined}
      />
    );
    expect(failed.container.textContent).toContain('加载失败');
    expect(failed.container.textContent).toContain('重试');
    expect(failed.container.textContent).not.toContain('暂无数据');
    failed.unmount();

    const empty = render(
      <DockerChartCard
        title="网络收发 · 全部容器"
        phase="empty"
        items={[]}
        formatReading={(value) => String(value)}
      />
    );
    expect(empty.container.textContent).toContain('暂无数据');
    expect(empty.container.textContent).not.toContain('加载失败');
  });

  it('keeps the containers tab while capability is still loading', () => {
    expect(showDockerContainersTab('loading', false, false)).toBe(true);
    expect(showDockerContainersTab('ready', false, true)).toBe(true);
    expect(showDockerContainersTab('ready', true, false)).toBe(true);
    expect(showDockerContainersTab('ready', false, false)).toBe(true);
  });

  it('keeps all four tabs and opens CPU 与内存 from the focus card', () => {
    const layoutProps = {
      instanceId: 'docker-a',
      monitorObjectId: 'obj',
      idValues: ["('NzhiNmUzZmJlYTY2',)"],
      instanceIdKeys: ['instance_id'],
      timeValues: { timeRange: [0, 0], originValue: 0 } as TimeValuesProps,
      queryTimeRange: null,
      reloadKey: 0
    };
    dockerHarness.phase = 'loading';
    dockerHarness.view = null;
    const loading = render(<DockerCategoryLayout {...layoutProps} />);
    expect(loading.container.querySelector('[data-docker-tab="overview"]')).not.toBeNull();
    expect(loading.container.querySelector('[data-docker-tab="cpu-memory"]')).not.toBeNull();
    expect(loading.container.querySelector('[data-docker-tab="network-disk"]')).not.toBeNull();
    expect(loading.container.querySelector('[data-docker-tab="containers"]')).not.toBeNull();
    loading.unmount();

    dockerHarness.phase = 'ready';
    dockerHarness.view = viewOf({
      cpuCapability: emptyProbe(),
      memPercentCapability: emptyProbe(),
      memBytesCapability: emptyProbe()
    });
    const focused = render(<DockerCategoryLayout {...layoutProps} />);
    expect(focused.container.querySelector('[data-docker-overview]')).not.toBeNull();
    expect(focused.container.querySelector('[data-docker-focus-name]')?.textContent).toBe('minio');
    fireEvent.click(focused.container.querySelector('[data-docker-jump="查看 CPU 与内存"]') as Element);
    expect(focused.container.querySelector('[data-docker-cpu-memory]')).not.toBeNull();
    expect(focused.container.querySelector('[data-docker-overview]')).toBeNull();
    expect(focused.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"]')).not.toBeNull();
    expect(focused.container.querySelector('[data-docker-rank="CPU 占用率排行"]')).not.toBeNull();
    fireEvent.click(focused.container.querySelector('[data-docker-tab="network-disk"]') as Element);
    expect(focused.container.querySelector('[data-docker-network-disk]')).not.toBeNull();
    fireEvent.click(focused.container.querySelector('[data-docker-tab="containers"]') as Element);
    expect(focused.container.querySelector('[data-docker-containers]')).not.toBeNull();
    expect(focused.container.querySelector('[data-docker-table="容器清单"]')).not.toBeNull();
    expect(focused.container.querySelector('[data-docker-rank]')).toBeNull();
    focused.unmount();
  });

  it('writes MM-DD HH:mm for a previous day and HH:mm for today', () => {
    const formatUtc = (iso: string, pattern: string) => {
      const date = new Date(iso);
      const pad = (value: number) => String(value).padStart(2, '0');
      const token: Record<string, string> = {
        YYYY: String(date.getUTCFullYear()),
        MM: pad(date.getUTCMonth() + 1),
        DD: pad(date.getUTCDate()),
        HH: pad(date.getUTCHours()),
        mm: pad(date.getUTCMinutes())
      };
      return pattern.replace(/YYYY|MM|DD|HH|mm/g, (part) => token[part] ?? part);
    };
    const today = Date.parse('2026-12-03T07:12:00Z') / 1000;
    const yesterday = Date.parse('2026-12-02T17:50:00Z') / 1000;
    expect(readingClock(today, today, formatUtc)).toBe('07:12');
    expect(readingClock(yesterday, today, formatUtc)).toBe('12-02 17:50');
    const sameDay = viewOf({
      clockNowSec: today,
      formatClock: formatUtc,
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      runningChart: { kind: 'ok', points: [{ time: today, value: 11 }] },
      stoppedChart: { kind: 'ok', points: [{ time: today, value: 7 }] },
      cpuChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: today - 3600, value: 4 }, { time: today, value: 100.6 }] }]
      }
    });
    expect(sameDay.running.sub).toBe('');
    expect(sameDay.stopped.sub).toBe('');
    expect(sameDay.total.sub).toBe('');
    expect(sameDay.focusCpu.sub).toBe('');
    expect(sameDay.focusCpu.name).toBe('api');
    const previousDay = viewOf({
      clockNowSec: today,
      formatClock: formatUtc,
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      windowEnd: today,
      stepSeconds: 3600,
      runningChart: { kind: 'ok', points: [{ time: yesterday, value: 11 }] },
      stoppedChart: { kind: 'ok', points: [{ time: yesterday, value: 7 }] },
      cpuChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: yesterday - 3600, value: 4 }, { time: yesterday, value: 100.6 }] }]
      }
    });
    expect(previousDay.running.sub).toBe('');
    expect(previousDay.focusCpu.sub).toBe('');
    expect(previousDay.focusCpu.name).toBe('api');
  });

  it('puts units in table headers and exports CSV without unit suffixes in cells', () => {
    const view = render(
      <DockerInventory
        stoppedCount={2}
        rows={[{
          name: 'minio',
          cpu: 16,
          memPercent: 40,
          memBytes: 1024 * 1024,
          netRx: 2048,
          netTx: 1024,
          diskRead: 0,
          diskWrite: 0,
          restarts: 3,
          stale: false,
          sourceSec: now,
          status: 'running'
        }, {
          name: 'pause',
          cpu: 0,
          memPercent: 0.7,
          memBytes: 0,
          netRx: 0,
          netTx: 0,
          diskRead: 0,
          diskWrite: 0,
          restarts: 0,
          stale: false,
          sourceSec: now,
          status: 'running'
        }]}
      />
    );
    const text = view.container.textContent ?? '';
    expect(text).toContain('导出 CSV');
    expect(text).toContain('CPU (%)');
    expect(text).toContain('状态');
    expect(text).toContain('网络收');
    expect(view.container.querySelector('[data-docker-table-search]')).not.toBeNull();
    const cell = view.container.querySelector('td');
    expect(cell?.textContent ?? '').not.toMatch(/次\/秒|毫秒/);
    expect(text).toContain('另有 2 个已停止容器未上报明细');
    expect(text).toContain('16.0');
    expect(text).toContain('0.0');
    expect(text).toContain('3');
    expect(text).not.toMatch(/3\s*次/);
    const note = view.container.querySelector('[data-docker-unreported-stopped]');
    expect(note?.textContent).toBe('另有 2 个已停止容器未上报明细');
    expect(text).toContain('内存使用量 (MiB)');
    expect(text).toContain('网络收 (KiB/s)');
    fireEvent.change(view.container.querySelector('input') as HTMLInputElement, {
      target: { value: 'zzz-no-match' }
    });
    expect(view.container.textContent).toContain('没有匹配的容器');
    expect(view.container.textContent).not.toContain('另有 2 个已停止容器未上报明细');
    expect(view.container.textContent).toContain('内存使用量 (MiB)');
    expect(view.container.textContent).toContain('网络收 (KiB/s)');
  });

  it('fills the container list and the three ranks from the last point in a stopped 7d window', () => {
    const stoppedAt = Date.parse('2026-12-02T05:45:00Z') / 1000;
    const end = Date.parse('2026-12-03T07:15:00Z') / 1000;
    const quiet = {
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe()
    };
    const view = viewOf({
      ...quiet,
      windowStart: end - 7 * 24 * 3600,
      windowEnd: end,
      stepSeconds: 3600,
      cpuChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt - 3600, value: 10 }, { time: stoppedAt, value: 54 }, { time: end, value: null }] }]
      },
      memPercentChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 73.5 }, { time: end, value: null }] }]
      },
      memBytesChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 512 * 1024 * 1024 }, { time: end, value: null }] }]
      },
      restartChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 4 }, { time: end, value: null }] }]
      },
      netRxSeries: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 97.1 * 1024 }, { time: end, value: null }] }]
      },
      netTxSeries: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 88.7 * 1024 }, { time: end, value: null }] }]
      },
      diskReadSeries: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 4096 }, { time: end, value: null }] }]
      },
      diskWriteSeries: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 8192 }, { time: end, value: null }] }]
      }
    });
    const row = view.inventory[0];
    expect(row?.name).toBe('api');
    expect(row?.cpu).toBe(54);
    expect(row?.memPercent).toBe(73.5);
    expect(row?.memBytes).toBe(512 * 1024 * 1024);
    expect(row?.netRx).toBe(97.1 * 1024);
    expect(row?.netTx).toBe(88.7 * 1024);
    expect(row?.diskRead).toBe(4096);
    expect(row?.diskWrite).toBe(8192);
    expect(row?.restarts).toBe(4);
    expect(view.rankPhase.memBytes).toBe('ready');
    expect(view.rankPhase.net).toBe('ready');
    expect(view.rankPhase.disk).toBe('ready');
    expect(view.memBytesRank[0]?.text).toBe(bytesText(512 * 1024 * 1024));
    expect(view.netRank[0]?.text).toContain('收');
    expect(view.netRank[0]?.primary).toBe(97.1 * 1024);
    expect(view.diskRank[0]?.primary).toBe(4096);
    expect(view.diskRank[0]?.secondary).toBe(8192);
    const list = render(<DockerContainersPane phase="ready" view={view} onRetry={() => undefined} />);
    expect(list.container.querySelector('[data-docker-table="容器清单"]')?.textContent).toContain('54.0');
    expect(list.container.querySelector('[data-docker-table="容器清单"]')?.textContent).toContain('73.5');
    list.unmount();
    const memory = render(<DockerCpuMemoryPane phase="ready" view={view} onRetry={() => undefined} />);
    expect(memory.container.querySelector('[data-docker-rank="内存使用量排行"]')?.textContent).toContain(bytesText(512 * 1024 * 1024));
    expect(memory.container.querySelector('[data-docker-rank="内存使用量排行"]')?.textContent).not.toContain('暂无数据');
    memory.unmount();
    const network = render(<DockerNetworkDiskPane phase="ready" view={view} onRetry={() => undefined} />);
    expect(network.container.querySelector('[data-docker-rank="网络收发排行"]')?.textContent).not.toContain('暂无数据');
    expect(network.container.querySelector('[data-docker-rank="磁盘读写排行"]')?.textContent).not.toContain('暂无数据');
    expect(network.container.textContent).toContain('收');
    expect(network.container.textContent).toContain('读');
    network.unmount();
  });

  it('says 暂无数据 on an empty container list and the no-running line only when running is zero', () => {
    const quiet = {
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: emptySeries(),
      memPercentChart: emptySeries(),
      memBytesChart: emptySeries(),
      restartChart: emptySeries(),
      netRxSeries: emptySeries(),
      netTxSeries: emptySeries(),
      diskReadSeries: emptySeries(),
      diskWriteSeries: emptySeries(),
      runningChart: emptyPoints(),
      stoppedChart: emptyPoints(),
      netRxChart: emptyPoints(),
      netTxChart: emptyPoints()
    };
    const blank = viewOf(quiet);
    expect(blank.inventory).toEqual([]);
    expect(blank.inventoryEmptyText).toBe('暂无数据');
    expect(blank.rankPhase.memBytes).toBe('empty');
    expect(blank.rankPhase.net).toBe('empty');
    expect(blank.rankPhase.disk).toBe('empty');
    const emptyPane = render(<DockerContainersPane phase="ready" view={blank} onRetry={() => undefined} />);
    const emptyNote = emptyPane.container.querySelector('[data-docker-inventory-empty]');
    expect(emptyNote?.textContent).toBe('暂无数据');
    expect(emptyNote?.getAttribute('data-docker-inventory-align')).toBe('center');
    expect(emptyNote?.className).toContain('justify-center');
    expect(emptyPane.container.textContent).not.toContain('这台主机上没有运行中的容器');
    emptyPane.unmount();
    const emptyMemory = render(<DockerCpuMemoryPane phase="ready" view={blank} onRetry={() => undefined} />);
    expect(emptyMemory.container.querySelector('[data-docker-rank="内存使用量排行"]')?.textContent).toContain('暂无数据');
    emptyMemory.unmount();

    const idle = viewOf({
      ...quiet,
      runningValue: hostProbe(0),
      runningTime: hostTime(),
      stoppedValue: hostProbe(7),
      stoppedTime: hostTime(),
      runningChart: { kind: 'ok', points: [{ time: now, value: 0 }] },
      stoppedChart: { kind: 'ok', points: [{ time: now, value: 7 }] }
    });
    expect(idle.inventory).toEqual([]);
    expect(idle.stoppedCount).toBe(7);
    expect(idle.inventoryEmptyText).toBe('这台主机上没有运行中的容器');
    const idlePane = render(<DockerContainersPane phase="ready" view={idle} onRetry={() => undefined} />);
    expect(idlePane.container.querySelector('[data-docker-inventory-empty]')?.textContent).toBe('这台主机上没有运行中的容器');
    expect(idlePane.container.querySelector('[data-docker-inventory-empty]')?.getAttribute('data-docker-inventory-align')).toBe('center');
    idlePane.unmount();
  });

  it('queries cpu without topk and rates with the rate window', () => {
    expect(DOCKER_PRO_QUERY.cpuChart).not.toContain('topk');
    expect(DOCKER_PRO_QUERY.cpuChart).toContain('max by (container_name)');
    expect(DOCKER_PRO_QUERY.netRxValue).toContain('[__$rate_window__]');
    expect(DOCKER_PRO_QUERY.diskWriteValue).toContain('[__$rate_window__]');
    expect(DOCKER_PRO_QUERY.netRxChart).toContain('sum(rate(');
  });

  it('labels the instance dropdown and the linked host, and places the dropdown tip on the right', async () => {
    const longName = 'k8s-docker-very-long-instance-name-that-must-stay-whole';
    const wide = render(
      <InstanceOptionLines label={longName} hostName="" address="10.0.0.8" />
    );
    expect(wide.container.textContent).toContain(longName);
    expect(wide.container.querySelector('[data-instance-host]')).toBeNull();
    expect(wide.container.querySelector('[data-instance-lines]')?.getAttribute('data-instance-lines')).toBe('1');
    expect(wide.container.querySelector('.truncate')).toBeNull();
    wide.unmount();

    const option = render(
      <InstanceOptionLines label="docker" hostName="web-01" address="10.0.0.8" />
    );
    await userEvent.hover(option.container.querySelector('[data-instance-option]') as Element);
    const tip = document.querySelector('[data-host-identity-tip]') as HTMLElement;
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('主机名：web-01');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：10.0.0.8');
    option.unmount();

    i18n.locale = 'en';
    const english = render(
      <InstanceOptionLines label="docker" hostName="web-01" address="10.0.0.8" />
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
    linked.unmount();

    const unlinked = render(
      <LinkedHostSegment host={null} href="" pending={false} address="192.168.156.2" />
    );
    const slot = unlinked.container.querySelector('[data-linked-host="unlinked"]');
    expect(slot?.textContent).toBe('无所属主机');
    expect(slot?.getAttribute('data-linked-host-tip')).toBe('none');
    await userEvent.hover(slot as Element);
    expect(document.querySelector('[data-host-identity-tip]')).toBeNull();
    expect(unlinked.container.textContent).not.toContain('192.168.156.2');
    expect(unlinked.container.textContent).not.toContain('IP：');
  });

  it('picks the same top five containers for the cpu lines and the side rank', () => {
    const series = [
      { name: 'mock', points: [{ time: 1, value: 80 }, { time: 2, value: 0 }] },
      { name: 'postgres', points: [{ time: 1, value: 1 }, { time: 2, value: 99.8 }] },
      { name: 'conductor', points: [{ time: 2, value: 40 }] },
      { name: 'nats', points: [{ time: 2, value: 30 }] },
      { name: 'collector', points: [{ time: 2, value: 20 }] },
      { name: 'vm', points: [{ time: 2, value: 10 }] }
    ];
    const lines = plottedCpuNames(series, new Set());
    expect(lines).toEqual(['postgres', 'conductor', 'nats', 'collector', 'vm']);
    expect(lines).not.toContain('mock');
    expect(cpuRankRows(series).slice(0, 5).map((row) => row.name)).toEqual(lines);
  });

  it('renders an empty 15m window as 暂无数据 instead of a fake zero line', () => {
    const view = viewOf({
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: emptySeries(),
      memPercentChart: emptySeries(),
      runningChart: emptyPoints(),
      stoppedChart: emptyPoints(),
      netRxChart: emptyPoints(),
      netTxChart: emptyPoints(),
      stepSeconds: 9
    });
    expect(view.running.text).toBe('--');
    expect(view.running.sub).toBe('');
    expect(view.stopped.sub).toBe('');
    expect(view.total.sub).toBe('');
    expect(view.stopped.text).toBe('--');
    expect(view.total.text).toBe('--');
    expect(view.countPhase).toBe('empty');
    expect(view.netPhase).toBe('empty');
    expect(view.runningPoints).toEqual([]);
    expect(view.netRx).toEqual([]);
    expect(view.composition.phase).toBe('empty');
    expect(view.focusCpu.phase).toBe('empty');
    expect(view.focusCpu.emptyText).toBe('暂无数据');
    expect(view.focusMem.emptyText).toBe('暂无数据');
    const screen = render(
      <OverviewPane
        phase="ready"
        view={view}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const counts = screen.container.querySelector('[data-docker-chart="运行与停止容器数"]');
    const traffic = screen.container.querySelector('[data-docker-chart="网络收发 · 全部容器"]');
    expect(counts?.textContent).toContain('暂无数据');
    expect(counts?.textContent).not.toContain('运行 0');
    expect(counts?.querySelector('[data-docker-legend]')).toBeNull();
    expect(traffic?.textContent).toContain('暂无数据');
    expect(traffic?.textContent).not.toContain('0 Bytes/s');
    expect(traffic?.querySelector('[data-docker-legend]')).toBeNull();
    const emptyCopy = screen.container.querySelector('[data-docker-focus-empty]');
    expect(emptyCopy?.textContent).toBe('暂无数据');
    expect(emptyCopy?.getAttribute('data-docker-focus-align')).toBe('center');
    expect(emptyCopy?.className).toContain('text-center');
    expect(screen.container.textContent).not.toContain('这台主机上没有运行中的容器');
    screen.unmount();
  });

  it('keeps 7d step points connected and breaks only a real outage', () => {
    const step = 6048;
    const start = 1_700_000_000;
    const active = Array.from({ length: 6 }, (_, index) => ({ time: start + index * step, value: 11 }));
    const fenced = active.flatMap((point, index) => (
      index === 0 ? [point] : [{ time: point.time - 30, value: null }, point]
    ));
    const connected = connectWithinQueryStep(fenced, step, start + step * 5);
    expect(connected.map((point) => point.value)).toEqual([11, 11, 11, 11, 11, 11]);
    const stoppedAt = start + step * 5;
    const windowEnd = stoppedAt + step * 14;
    const outage = connectWithinQueryStep(active, step, windowEnd);
    expect(outage.filter((point) => point.value === 11)).toHaveLength(6);
    expect(outage.at(-1)?.value).toBeNull();
    const realZeros = connectWithinQueryStep(
      [{ time: start, value: 0 }, { time: start + step, value: 0 }],
      step,
      start + step
    );
    expect(realZeros.map((point) => point.value)).toEqual([0, 0]);

    render(
      <DockerChartCard
        title="运行与停止容器数"
        kind="step"
        countAxis
        baselineEvenAxis
        items={[{
          id: 'running',
          label: '运行',
          color: '#2f6bff',
          points: outage
        }]}
        formatReading={(value) => String(value)}
      />
    );
    const data = seen.options.at(-1)?.series?.[0]?.data as Array<[number, number | null]>;
    expect(data.filter((point) => point[1] === null)).toHaveLength(1);
    expect(data.filter((point) => point[1] === 11)).toHaveLength(6);
    const gap = data.find((point) => point[1] === null);
    const tip = seen.options.at(-1)?.tooltip?.formatter?.([{
      axisValue: gap?.[0],
      seriesName: '运行',
      value: gap
    }]);
    expect(tip).toContain('--');
    expect(tip).not.toContain('>0<');
  });

  it('fills 7d KPIs, the donut, and focus cards from the last point in range', () => {
    const step = 6048;
    const stoppedAt = now - 24 * 3600;
    const view = viewOf({
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      windowEnd: now,
      stepSeconds: step,
      runningChart: {
        kind: 'ok',
        points: [
          { time: stoppedAt - step, value: 11 },
          { time: stoppedAt, value: 11 },
          { time: now, value: null }
        ]
      },
      stoppedChart: {
        kind: 'ok',
        points: [
          { time: stoppedAt - step, value: 7 },
          { time: stoppedAt, value: 7 }
        ]
      },
      cpuChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt - step, value: 10 }, { time: stoppedAt, value: 22 }] }]
      },
      memPercentChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: stoppedAt, value: 40 }] }]
      }
    });
    expect(view.running.text).toBe('11');
    expect(view.stopped.text).toBe('7');
    expect(view.total.text).toBe('18');
    expect(view.running.phase).toBe('ready');
    expect(view.composition.phase).toBe('ready');
    expect(view.composition.running).toBe(11);
    expect(view.composition.stopped).toBe(7);
    expect(view.focusCpu.phase).toBe('ready');
    expect(view.focusCpu.name).toBe('api');
    expect(view.focusCpu.figure).toBe('22%');
    expect(view.focusMem.figure).toBe('40%');
    expect(view.focusCpu.emptyText).not.toContain('没有运行中的容器');
  });

  it('centers the no-running message only when running is really zero', () => {
    const idle = viewOf({
      runningValue: hostProbe(0),
      runningTime: hostTime(),
      stoppedValue: hostProbe(3),
      stoppedTime: hostTime(),
      totalValue: hostProbe(3),
      totalTime: hostTime(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      cpuChart: emptySeries(),
      memPercentChart: emptySeries(),
      runningChart: { kind: 'ok', points: [{ time: now - 60, value: 0 }, { time: now, value: 0 }] }
    });
    expect(idle.focusCpu.emptyText).toBe('这台主机上没有运行中的容器');
    expect(idle.focusMem.emptyText).toBe('这台主机上没有运行中的容器');
    const screen = render(
      <OverviewPane
        phase="ready"
        view={idle}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const note = screen.container.querySelector('[data-docker-focus-empty]');
    expect(note?.textContent).toBe('这台主机上没有运行中的容器');
    expect(note?.getAttribute('data-docker-focus-align')).toBe('center');
    expect(note?.className).toContain('justify-center');
    expect(note?.closest('[data-docker-focus-plot]')).toBeNull();
    screen.unmount();
  });

  it('does not print the same edge axis label twice', () => {
    const formatDay = dedupeAxisLabels((value) => {
      const date = new Date(value * 1000);
      const month = String(date.getUTCMonth() + 1).padStart(2, '0');
      const day = String(date.getUTCDate()).padStart(2, '0');
      return `${month}-${day}`;
    });
    const noon = Date.parse('2026-11-26T12:00:00Z') / 1000;
    expect(formatDay(noon)).toBe('11-26');
    expect(formatDay(noon + 3600)).toBe('');
    const formatClock = dedupeAxisLabels((value) => {
      const date = new Date(value * 1000);
      const hour = String(date.getUTCHours()).padStart(2, '0');
      const minute = String(date.getUTCMinutes()).padStart(2, '0');
      return `${hour}:${minute}`;
    });
    const end = Date.parse('2026-12-03T06:10:40Z') / 1000;
    expect(formatClock(end - 30)).toBe('06:10');
    expect(formatClock(end)).toBe('');
    expect(formatClock(end - 30, 0)).toBe('06:10');
    expect(formatClock(end, 1)).toBe('');

    const weekEnd = Date.parse('2026-11-30T00:00:00Z') / 1000;
    const weekStart = weekEnd - 7 * 24 * 3600;
    render(
      <ProTimeWindowProvider
        timeValues={{ timeRange: [0, 0] } as TimeValuesProps}
        queryTimeRange={{ startMs: weekStart * 1000, endMs: weekEnd * 1000 }}
      >
        <DockerChartCard
          title="运行与停止容器数"
          kind="step"
          countAxis
          items={[{ id: 'running', label: '运行', color: '#2f6bff', points: [{ time: weekStart, value: 11 }] }]}
          formatReading={(value) => String(value)}
        />
      </ProTimeWindowProvider>
    );
    const stepFormat = seen.options.at(-1)?.xAxis?.axisLabel?.formatter as (value: number) => string;
    const left = stepFormat(weekStart);
    expect(left).toMatch(/^\d{2}-\d{2}$/);
    expect(stepFormat(weekStart + 3600)).toBe('');
    seen.options.length = 0;

    const shortEnd = Date.parse('2026-12-03T06:10:40Z') / 1000;
    const shortStart = shortEnd - 15 * 60;
    render(
      <ProTimeWindowProvider
        timeValues={{ timeRange: [0, 0] } as TimeValuesProps}
        queryTimeRange={{ startMs: shortStart * 1000, endMs: shortEnd * 1000 }}
      >
        <DockerChartCard
          title="网络收发 · 全部容器"
          items={[{ id: 'rx', label: '接收', color: '#2f6bff', points: [{ time: shortEnd, value: 1 }] }]}
          formatReading={(value) => String(value)}
        />
      </ProTimeWindowProvider>
    );
    const lineFormat = seen.options.at(-1)?.xAxis?.axisLabel?.formatter as (value: number) => string;
    expect(lineFormat(shortEnd - 30)).toMatch(/^\d{2}:\d{2}$/);
    expect(lineFormat(shortEnd)).toBe('');
  });

  it('names the alert drawer empty state for the instance', () => {
    expect(DOCKER_ALERT_DRAWER_COPY.emptyHint).toBe('该实例在所选时间范围内没有告警');
    expect(dockerText((_id, fallback) => fallback ?? '', 'alertEmptyHint')).toBe('该实例在所选时间范围内没有告警');
    expect(enMessages.monitor.dashboards.text.dockerCategoryAlertEmptyHint).toBe(
      'No alerts for this instance in the selected time range'
    );
    expect(enMessages.monitor.dashboards.text.dockerCategoryViewCpuMemory).toBe('View CPU & Memory');
    expect(enMessages.monitor.dashboards.text.dockerCategoryTabContainers).toBe('Containers');
    expect(enMessages.monitor.dashboards.text.dockerCategoryTabCpuMemory).toBe('CPU & Memory');
    expect(enMessages.monitor.dashboards.text.dockerCategoryTabNetworkDisk).toBe('Network & Disk');
  });

  it('names the focus container on the card and in the sparkline series', () => {
    const screen = render(
      <OverviewPane
        phase="ready"
        view={viewOf()}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    const names = [...screen.container.querySelectorAll('[data-docker-focus-name]')].map((node) => node.textContent);
    expect(names).toContain('minio');
    names.forEach((name) => {
      expect(name).not.toBe('CPU 最高的容器');
      expect(name).not.toBe('内存使用率最高的容器');
    });
    const seriesNames = seen.options.flatMap((option) => (
      (option.series ?? []).map((series: { name?: string }) => series.name)
    ));
    expect(seriesNames).toContain('minio');
    expect(seriesNames).not.toContain('CPU 最高的容器');
    expect(seriesNames).not.toContain('内存使用率最高的容器');
    screen.container.querySelectorAll('[data-docker-tile]').forEach((tile) => {
      expect(tile.textContent).not.toContain('最近读数');
      expect(tile.textContent).not.toContain('Last reading');
    });
  });

  it('pairs trends with rankings and keeps an empty window blank', () => {
    const stoppedAt = Date.parse('2026-12-02T05:45:00Z') / 1000;
    const filled = viewOf({
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 54 }] }] },
      memPercentChart: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 73.5 }] }] },
      memBytesChart: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 512 * 1024 * 1024 }] }] },
      netRxSeries: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 1000 }] }] },
      netTxSeries: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 2000 }] }] },
      diskReadSeries: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 3000 }] }] },
      diskWriteSeries: { kind: 'ok', series: [{ name: 'api', points: [{ time: stoppedAt, value: 4000 }] }] }
    });
    expect(filled.netTotalSeries[0]?.name).toBe('api');
    expect(filled.netTotalSeries[0]?.points[0]?.value).toBe(3000);
    expect(filled.diskTotalSeries[0]?.points[0]?.value).toBe(7000);
    const cpu = render(<DockerCpuMemoryPane phase="ready" view={filled} onRetry={() => undefined} />);
    expect(cpu.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"]')?.closest('[data-docker-width="1/2"]')).not.toBeNull();
    expect(cpu.container.querySelector('[data-docker-rank="CPU 占用率排行"]')?.textContent).toContain('54%');
    expect(cpu.container.querySelector('[data-docker-chart="容器内存使用率趋势"]')).not.toBeNull();
    expect(cpu.container.querySelector('[data-docker-chart="容器内存使用量趋势"]')).not.toBeNull();
    expect(cpu.container.querySelector('[data-docker-title]')?.textContent).not.toMatch(UNIT_IN_TITLE);
    const cpuSeries = seen.options.at(-1)?.series?.[0];
    expect(cpuSeries?.showSymbol).toBe(false);
    expect(cpuSeries?.showAllSymbol).not.toBe(true);
    expect(cpu.container.querySelector('[data-docker-legend]')).toBeNull();
    cpu.unmount();
    seen.options.length = 0;

    const net = render(<DockerNetworkDiskPane phase="ready" view={filled} onRetry={() => undefined} />);
    expect(net.container.querySelector('[data-docker-chart="容器网络收发趋势"]')?.closest('[data-docker-width="1/2"]')).not.toBeNull();
    expect(net.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-dual-bar]')).not.toBeNull();
    expect(net.container.querySelector('[data-docker-chart="容器磁盘读写趋势"]')).not.toBeNull();
    expect(net.container.querySelector('[data-docker-rank="磁盘读写排行"]')?.textContent).not.toContain('暂无数据');
    net.unmount();

    const blank = viewOf({
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe(),
      totalValue: emptyProbe(),
      totalTime: emptyProbe(),
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: emptySeries(),
      memPercentChart: emptySeries(),
      memBytesChart: emptySeries(),
      restartChart: emptySeries(),
      netRxSeries: emptySeries(),
      netTxSeries: emptySeries(),
      diskReadSeries: emptySeries(),
      diskWriteSeries: emptySeries(),
      runningChart: emptyPoints(),
      stoppedChart: emptyPoints()
    });
    const emptyCpu = render(<DockerCpuMemoryPane phase="ready" view={blank} onRetry={() => undefined} />);
    expect(emptyCpu.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"]')?.textContent).toContain('暂无数据');
    expect(emptyCpu.container.querySelector('[data-docker-rank="内存使用量排行"]')?.textContent).toContain('暂无数据');
    emptyCpu.unmount();
    const emptyList = render(<DockerContainersPane phase="ready" view={blank} onRetry={() => undefined} />);
    expect(emptyList.container.querySelector('[data-docker-inventory-empty]')?.textContent).toBe('暂无数据');
    expect(emptyList.container.querySelector('[data-docker-table-search]')).not.toBeNull();
    expect(emptyList.container.textContent).toContain('导出 CSV');
    expect(emptyList.container.querySelector('[data-docker-inventory-fit]')?.getAttribute('data-docker-inventory-fit')).toBe('viewport');
    emptyList.unmount();

    const idle = viewOf({
      ...{
        cpuValue: emptyProbe(),
        cpuTime: emptyProbe(),
        memPercentValue: emptyProbe(),
        memPercentTime: emptyProbe(),
        memBytesValue: emptyProbe(),
        memBytesTime: emptyProbe(),
        restartValue: emptyProbe(),
        restartTime: emptyProbe(),
        netRxValue: emptyProbe(),
        netTxValue: emptyProbe(),
        diskReadValue: emptyProbe(),
        diskWriteValue: emptyProbe(),
        cpuChart: emptySeries(),
        memPercentChart: emptySeries()
      },
      runningValue: hostProbe(0),
      runningTime: hostTime(),
      runningChart: { kind: 'ok', points: [{ time: now, value: 0 }] }
    });
    const idleList = render(<DockerContainersPane phase="ready" view={idle} onRetry={() => undefined} />);
    expect(idleList.container.querySelector('[data-docker-inventory-empty]')?.textContent).toBe('这台主机上没有运行中的容器');
    idleList.unmount();

    const summed = combineContainerRates(
      [{ name: 'api', points: [{ time: 0, value: 10 }, { time: 20, value: null }] }],
      [{ name: 'api', points: [{ time: 0, value: 5 }, { time: 20, value: null }] }],
      10
    );
    expect(summed[0]?.points).toEqual([{ time: 0, value: 15 }, { time: 20, value: null }]);
  });

  it('aligns staggered rate points, matches rank top 5, and folds dynamic legends', () => {
    const staggered = combineContainerRates(
      [{ name: 'api', points: [{ time: 60, value: 10 }, { time: 120, value: 20 }, { time: 180, value: 30 }] }],
      [{ name: 'api', points: [{ time: 61, value: 0 }, { time: 121, value: 0 }, { time: 181, value: 0 }] }],
      60
    );
    expect(staggered[0]?.points).toHaveLength(3);
    expect(staggered[0]?.points.map((point) => point.value)).toEqual([10, 20, 30]);
    expect(staggered[0]?.points.every((point) => point.value !== 0)).toBe(true);
    const gap = combineContainerRates(
      [{ name: 'api', points: [{ time: 60, value: null }] }],
      [{ name: 'api', points: [{ time: 61, value: null }] }],
      60
    );
    expect(gap[0]?.points).toEqual([{ time: 60, value: null }]);

    const at = (name: string, rx: number, tx: number, rxTime = 100, txTime = 100) => ({
      netRxSeries: {
        kind: 'ok' as const,
        series: [] as { name: string; points: { time: number; value: number | null }[] }[]
      },
      name,
      rx,
      tx,
      rxTime,
      txTime
    });
    const specs = [
      at('collector', 1400 * 1024, 0, 100, 400),
      at('telegraf', 750 * 1024, 0, 100, 400),
      at('steady-a', 100, 100),
      at('steady-b', 80, 80),
      at('steady-c', 60, 60),
      at('steady-d', 40, 40)
    ];
    const ranked = viewOf({
      stepSeconds: 20,
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      cpuChart: {
        kind: 'ok',
        series: specs.map((item) => ({ name: item.name, points: [{ time: 100, value: 10 }] }))
      },
      netRxSeries: {
        kind: 'ok',
        series: specs.map((item) => ({ name: item.name, points: [{ time: item.rxTime, value: item.rx }] }))
      },
      netTxSeries: {
        kind: 'ok',
        series: specs.map((item) => ({ name: item.name, points: [{ time: item.txTime, value: item.tx }] }))
      },
      diskReadSeries: {
        kind: 'ok',
        series: [
          { name: 'wide', points: [{ time: 100, value: 100 }] },
          { name: 'mid', points: [{ time: 100, value: 80 }] },
          { name: 'low', points: [{ time: 100, value: 10 }] }
        ]
      },
      diskWriteSeries: {
        kind: 'ok',
        series: [
          { name: 'wide', points: [{ time: 100, value: 90 }] },
          { name: 'mid', points: [{ time: 100, value: 80 }] },
          { name: 'low', points: [{ time: 100, value: 10 }] }
        ]
      }
    });
    const expectedNet = rankTrendNames(ranked.netRank, ranked.netTotalSeries);
    expect(expectedNet).toEqual(['collector', 'telegraf', 'steady-a', 'steady-b', 'steady-c']);
    const netPane = render(<DockerNetworkDiskPane phase="ready" view={ranked} onRetry={() => undefined} />);
    const netNames = seen.options
      .map((option) => (option.series ?? []).map((series: { name?: string }) => series.name))
      .find((names: string[]) => names.includes('collector'));
    expect(netNames).toEqual(expectedNet);
    const diskBars = [...netPane.container.querySelectorAll('[data-docker-rank="磁盘读写排行"] [data-docker-dual-bar]')]
      .map((node) => Number.parseFloat((node as HTMLElement).style.width));
    expect(diskBars[0]).toBe(100);
    expect(diskBars[1]).toBeLessThan(100);
    expect(diskBars[2]).toBeLessThan(diskBars[1]);
    expect(netPane.container.querySelector('[data-docker-chart="容器网络收发趋势"] [data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    expect(netPane.container.querySelector('[data-docker-chart="容器磁盘读写趋势"] [data-docker-legend] button')).toBeNull();
    netPane.unmount();
    seen.options.length = 0;

    const cpuPane = render(<DockerCpuMemoryPane phase="ready" view={ranked} onRetry={() => undefined} />);
    expect(cpuPane.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"] [data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    expect(cpuPane.container.querySelector('[data-docker-chart="容器内存使用率趋势"] [data-docker-legend]')).toBeNull();
    cpuPane.unmount();

    const overview = render(
      <OverviewPane
        phase="ready"
        view={viewOf()}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    expect(overview.container.querySelector('[data-docker-chart="运行与停止容器数"] [data-docker-legend] button')).toBeNull();
    expect(overview.container.querySelector('[data-docker-chart="网络收发 · 全部容器"] [data-docker-legend] button')).toBeNull();
    expect(overview.container.querySelector('[data-docker-chart="运行与停止容器数"] [data-docker-legend]')).not.toBeNull();
    overview.unmount();

    const pinned = pinDockerQueryWindow({ originValue: 15, timeRange: [1, 2] }, 1_700_000_000_000);
    expect(pinned.originValue).toBeNull();
    expect(pinned.timeRange).toEqual([1_700_000_000_000 - 15 * 60_000, 1_700_000_000_000]);
    const context = { monitorObjectId: 'obj', instanceId: 'docker-a' };
    const first = buildSearchParams('max(up{__$labels__})', 'none', [], [], pinned, undefined, false, 60, context);
    const second = buildSearchParams('max(up{__$labels__})', 'none', [], [], pinned, undefined, false, 60, context);
    expect(first.start).toBe(pinned.timeRange[0]);
    expect(first.end).toBe(pinned.timeRange[1]);
    expect(second.start).toBe(first.start);
    expect(second.end).toBe(first.end);
  });

  it('lists non-running containers with status, and leaves the CPU focus caption empty', async () => {
    expect(DOCKER_PRO_QUERY.statusSeries).toBe(
      'tlast_over_time(docker_container_status_container_id{__$labels__}[__$window__])'
    );
    const status = readStatusSeries({
      data: {
        result: [
          {
            metric: { container_name: 'old', container_status: 'running' },
            values: [[100, '0'], [200, '0']]
          },
          {
            metric: { container_name: 'old', container_status: 'exited' },
            values: [[300, '0']]
          },
          {
            metric: { container_name: 'paused-box', container_status: 'paused' },
            values: [[300, '1']]
          },
          {
            metric: { container_name: 'loop', container_status: 'restarting' },
            values: [[300, '1']]
          },
          {
            metric: { container_name: 'api', container_status: 'running' },
            values: [[300, '1']]
          },
          {
            metric: { container_name: 'ghost', container_status: 'running' },
            values: [[300, '1']]
          },
          {
            metric: { container_name: 'low', container_status: 'running' },
            values: [[300, '1']]
          }
        ]
      }
    });
    expect(status.find((item) => item.name === 'old' && item.status === 'exited')?.points).toHaveLength(1);
    const quiet = {
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe()
    };
    const view = viewOf({
      ...quiet,
      stoppedChart: { kind: 'ok', points: [{ time: now, value: 5 }] },
      cpuChart: {
        kind: 'ok',
        series: [
          { name: 'api', points: [{ time: now, value: 20 }] },
          { name: 'ghost', points: [{ time: now, value: 5 }] },
          { name: 'low', points: [{ time: now, value: 1 }] }
        ]
      },
      memPercentChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: now, value: 40 }] }]
      },
      memBytesValue: namedProbe('api', 1024 * 1024),
      memBytesTime: { kind: 'ok', samples: [{ labels: { container_name: 'api' }, evalSec: now, sample: now }] },
      memBytesChart: {
        kind: 'ok',
        series: [{ name: 'api', points: [{ time: now, value: 1024 * 1024 }] }]
      },
      statusSeries: { kind: 'ok', series: status }
    });
    expect(view.focusCpu.sub).toBe('');
    expect(view.focusCpu.name).toBe('api');
    expect(view.focusMem.sub).toContain('已用');
    expect(view.inventory.map((row) => row.name)).toEqual(['api', 'ghost', 'low', 'loop', 'old', 'paused-box']);
    expect(view.inventory.find((row) => row.name === 'ghost')?.status).toBe('running');
    expect(view.inventory.find((row) => row.name === 'old')).toMatchObject({
      status: 'exited',
      cpu: null,
      memPercent: null,
      memBytes: null,
      netRx: null,
      netTx: null,
      diskRead: null,
      diskWrite: null,
      restarts: null
    });
    expect(view.cpuCandidates.map((row) => row.name)).not.toContain('old');
    expect(view.memPercentRank.map((row) => row.name)).not.toContain('old');
    expect(view.netRank.map((row) => row.name)).not.toContain('paused-box');
    expect(view.diskRank.map((row) => row.name)).not.toContain('loop');
    const overview = render(
      <OverviewPane
        phase="ready"
        view={view}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    expect(overview.container.textContent).not.toContain('这段时间最高');
    expect(overview.container.querySelector('[data-docker-focus-name]')?.textContent).toBe('api');
    expect(overview.container.textContent).toContain('已用');
    expect(overview.container.querySelector('[data-docker-jump="查看 CPU 与内存"]')).not.toBeNull();
    overview.unmount();

    const list = render(<DockerInventory rows={view.inventory} stoppedCount={view.stoppedCount} />);
    const rowNames = () => [...list.container.querySelectorAll('tbody tr')]
      .filter((row) => row.querySelector('[data-docker-status]'))
      .map((row) => row.querySelector('td')?.textContent);
    expect(rowNames()).toEqual(['api', 'ghost', 'low', 'loop', 'old', 'paused-box']);
    const oldRow = [...list.container.querySelectorAll('tbody tr')].find((row) => row.textContent?.includes('old'));
    expect(oldRow?.querySelector('[data-docker-status]')?.getAttribute('data-docker-status')).toBe('exited');
    expect(oldRow?.textContent).toContain('已停止');
    expect(oldRow?.textContent).toContain('—');
    expect(oldRow?.textContent).not.toContain('0.0');
    expect(list.container.textContent).toContain('已暂停');
    expect(list.container.textContent).toContain('重启中');
    expect(list.container.querySelector('[data-docker-unreported-stopped]')?.textContent)
      .toBe('另有 2 个已停止容器未上报明细');

    const cpuHeader = [...list.container.querySelectorAll('th')].find((cell) => cell.textContent?.includes('CPU'));
    const sortCpu = () => fireEvent.click(cpuHeader?.querySelector('.ant-table-column-sorters') as Element);
    sortCpu();
    if (cpuHeader?.getAttribute('aria-sort') !== 'ascending') sortCpu();
    expect(cpuHeader?.getAttribute('aria-sort')).toBe('ascending');
    expect(rowNames()).toEqual(['low', 'ghost', 'api', 'loop', 'old', 'paused-box']);

    const blobs: Blob[] = [];
    if (typeof URL.createObjectURL !== 'function') {
      Object.defineProperty(URL, 'createObjectURL', { configurable: true, writable: true, value: () => 'blob:csv' });
    }
    if (typeof URL.revokeObjectURL !== 'function') {
      Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, writable: true, value: () => undefined });
    }
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
      blobs.push(blob as Blob);
      return 'blob:docker-csv';
    });
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    fireEvent.click(list.getByText('导出 CSV'));
    const csv = await blobs[0].text();
    expect(csv.split('\n')[0]).toContain('状态');
    expect(csv).toContain('已停止');
    expect(csv).toContain('运行中');
    createUrl.mockRestore();
    revokeUrl.mockRestore();
    click.mockRestore();

    const statusHeader = [...list.container.querySelectorAll('th')].find((cell) => cell.textContent?.includes('状态'));
    fireEvent.click(statusHeader?.querySelector('.ant-table-filter-trigger') as Element);
    fireEvent.click(screen.getByRole('menuitem', { name: '运行中' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '已暂停' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '重启中' }));
    fireEvent.click(screen.getByRole('button', { name: /确\s*定|OK/ }));
    expect(rowNames()).toEqual(['old']);

    list.unmount();
    const covered = render(<DockerInventory rows={view.inventory} stoppedCount={3} />);
    expect(covered.container.querySelector('[data-docker-unreported-stopped]')).toBeNull();
    covered.unmount();

    i18n.locale = 'en';
    const english = render(<DockerInventory rows={view.inventory} stoppedCount={5} />);
    expect(english.container.querySelector('[data-docker-unreported-stopped]')?.textContent)
      .toBe('2 more stopped containers have no reported detail');
    english.unmount();
    i18n.locale = 'zh';
  });

  it('keeps a short exited status across a coarse 7d step and does not call zero samples running', () => {
    const end = now;
    const hour = 3600;
    const exitedAt = end - 120;
    const samples = readInstantSamples({
      data: {
        result: [
          { metric: { container_name: 'old', container_status: 'running' }, value: [end, String(end - 6 * 86400)] },
          { metric: { container_name: 'old', container_status: 'exited' }, value: [end, String(exitedAt)] },
          { metric: { container_name: 'api', container_status: 'running' }, value: [end, String(end - 30)] }
        ]
      }
    });
    const status = statusSeriesFromInstant(samples);
    expect(status.find((item) => item.name === 'old' && item.status === 'exited')?.points[0]?.time).toBe(exitedAt);
    const quiet = {
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      restartValue: emptyProbe(),
      restartTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      memPercentChart: emptySeries(),
      memBytesChart: emptySeries(),
      runningValue: emptyProbe(),
      runningTime: emptyProbe(),
      stoppedValue: emptyProbe(),
      stoppedTime: emptyProbe()
    };
    const hourly = (name: string, value: number) => ({
      name,
      points: [
        { time: end - 2 * hour, value },
        { time: end - hour, value },
        { time: end, value }
      ]
    });
    const coarse = viewOf({
      ...quiet,
      stepSeconds: hour,
      windowStart: end - 7 * 24 * hour,
      windowEnd: end,
      runningChart: { kind: 'ok', points: [{ time: end, value: 1 }] },
      stoppedChart: { kind: 'ok', points: [{ time: end, value: 1 }] },
      cpuChart: { kind: 'ok', series: [hourly('api', 22), hourly('old', 0)] },
      memPercentChart: { kind: 'ok', series: [hourly('api', 40)] },
      memBytesValue: namedProbe('api', 2 * 1024 * 1024),
      memBytesTime: { kind: 'ok', samples: [{ labels: { container_name: 'api' }, evalSec: end, sample: end }] },
      restartChart: { kind: 'ok', series: [hourly('old', 0)] },
      statusSeries: { kind: 'ok', series: status }
    });
    expect(coarse.focusCpu.sub).toBe('');
    expect(coarse.focusCpu.name).toBe('api');
    expect(coarse.focusMem.sub).toContain('已用');
    expect(coarse.inventory.find((row) => row.name === 'old')).toMatchObject({
      status: 'exited',
      cpu: null,
      memPercent: null,
      restarts: null
    });
    expect(coarse.cpuCandidates.map((row) => row.name)).not.toContain('old');
    expect(coarse.focusCpu.name).not.toBe('old');

    const stoppedNames = ['s1', 's2', 's3', 's4', 's5', 's6', 's7'];
    const missing = viewOf({
      ...quiet,
      stepSeconds: hour,
      windowEnd: end,
      stoppedChart: { kind: 'ok', points: [{ time: end, value: 7 }] },
      cpuChart: { kind: 'ok', series: stoppedNames.map((name) => hourly(name, 0)) },
      restartChart: { kind: 'ok', series: stoppedNames.map((name) => hourly(name, 0)) },
      statusSeries: emptyStatus()
    });
    expect(missing.inventory.map((row) => row.status)).toEqual(stoppedNames.map(() => 'exited'));
    expect(missing.inventory.every((row) => row.cpu == null && row.restarts == null)).toBe(true);
    expect(missing.focusCpu.phase).toBe('empty');
    expect(missing.cpuCandidates).toEqual([]);
    const listed = render(<DockerInventory rows={missing.inventory} stoppedCount={7} />);
    expect(listed.container.textContent).toContain('已停止');
    expect(listed.container.textContent).not.toContain('运行中');
    expect(listed.container.textContent).toContain('—');
    expect(listed.container.textContent).not.toContain('0.0');
    expect(listed.container.querySelector('[data-docker-unreported-stopped]')).toBeNull();
    listed.unmount();
    const extra = render(<DockerInventory rows={missing.inventory} stoppedCount={9} />);
    expect(extra.container.querySelector('[data-docker-unreported-stopped]')?.textContent).toBe('另有 2 个已停止容器未上报明细');
    extra.unmount();
    const runningOnly = Array.from({ length: 11 }, (_, index) => ({
      name: `run-${index}`,
      status: 'running',
      cpu: 30 - index,
      memPercent: null,
      memBytes: null,
      netRx: null,
      netTx: null,
      diskRead: null,
      diskWrite: null,
      restarts: null,
      stale: false,
      sourceSec: end
    }));
    const gap = render(<DockerInventory rows={runningOnly} stoppedCount={7} />);
    expect(gap.container.querySelector('[data-docker-unreported-stopped]')?.textContent)
      .toBe('另有 7 个已停止容器未上报明细');
    gap.unmount();

    const runningNames = Array.from({ length: 11 }, (_, index) => `run-${index}`);
    const happyStatus = statusSeriesFromInstant(readInstantSamples({
      data: {
        result: [
          ...runningNames.map((name) => ({
            metric: { container_name: name, container_status: 'running' },
            value: [end, String(end - 30)]
          })),
          ...stoppedNames.map((name) => ({
            metric: { container_name: name, container_status: 'exited' },
            value: [end, String(end - 90)]
          }))
        ]
      }
    }));
    const happy = viewOf({
      ...quiet,
      stepSeconds: 60,
      windowStart: end - 15 * 60,
      windowEnd: end,
      runningChart: { kind: 'ok', points: [{ time: end, value: 11 }] },
      stoppedChart: { kind: 'ok', points: [{ time: end, value: 7 }] },
      cpuChart: {
        kind: 'ok',
        series: [
          ...runningNames.map((name, index) => ({ name, points: [{ time: end, value: 30 - index }] })),
          ...stoppedNames.map((name) => ({ name, points: [{ time: end, value: 0 }] }))
        ]
      },
      memPercentChart: { kind: 'ok', series: [{ name: 'run-0', points: [{ time: end, value: 40 }] }] },
      memBytesValue: namedProbe('run-0', 3 * 1024 * 1024),
      memBytesTime: { kind: 'ok', samples: [{ labels: { container_name: 'run-0' }, evalSec: end, sample: end }] },
      statusSeries: { kind: 'ok', series: happyStatus }
    });
    expect(happy.focusCpu.sub).toBe('');
    expect(happy.focusCpu.name).toBe('run-0');
    expect(happy.focusMem.sub).toContain('已用');
    expect(happy.inventory.filter((row) => row.status === 'running').map((row) => row.name)).toEqual(runningNames);
    expect(happy.inventory.filter((row) => row.status === 'exited')).toHaveLength(7);
    expect(happy.inventory.find((row) => row.name === 's1')?.cpu).toBeNull();
    const pane = render(
      <OverviewPane
        phase="ready"
        view={happy}
        alertPhase="ready"
        alertCount={0}
        alertEvents={[]}
        onOpenAlerts={() => undefined}
        onOpenCpuMemory={() => undefined}
        onRetry={() => undefined}
        onRetryAlerts={() => undefined}
      />
    );
    expect(pane.container.textContent).not.toContain('这段时间最高');
    expect(pane.container.textContent).toContain('已用');
    pane.unmount();
    const inventory = render(<DockerInventory rows={happy.inventory} stoppedCount={7} />);
    const names = [...inventory.container.querySelectorAll('tbody tr')]
      .filter((row) => row.querySelector('[data-docker-status]'))
      .map((row) => row.querySelector('td')?.textContent);
    expect(names.slice(0, 11)).toEqual(runningNames);
    expect(names.slice(11)).toEqual(stoppedNames);
    expect(inventory.container.querySelector('[data-docker-unreported-stopped]')).toBeNull();
    const stoppedRow = [...inventory.container.querySelectorAll('tbody tr')].find((row) => row.textContent?.includes('s1'));
    expect(stoppedRow?.textContent).toContain('已停止');
    expect(stoppedRow?.textContent).toContain('—');
    expect(stoppedRow?.textContent).not.toContain('0.0');
    inventory.unmount();
  });

  it('keeps fixed legends unfolded and pins dynamic container series inside one tab', () => {
    const ranked = ['c01', 'c02', 'c03', 'c04', 'c05', 'c06', 'c07', 'c08', 'c09', 'c10'];
    expect(plottedWithPins(ranked, new Set())).toEqual(['c01', 'c02', 'c03', 'c04', 'c05']);
    expect(plottedWithPins(ranked, new Set(['c06']))).toEqual(['c06']);
    expect(plottedWithPins(ranked, new Set(['c06', 'c07', 'c08', 'c09']))).toEqual([
      'c06', 'c07', 'c08', 'c09'
    ]);
    expect(plottedWithPins(ranked, new Set(['c03', 'c06', 'c07', 'c08', 'c09', 'c10']))).toEqual([
      'c03', 'c06', 'c07', 'c08', 'c09', 'c10'
    ]);
    expect(visibleTrendNames(['c01', 'c02', 'c03', 'c04', 'c05'], 'c01')).toEqual(['c01']);
    expect(visibleTrendNames(['c01', 'c02', 'c03', 'c04', 'c05', 'c06'], null)).toEqual([
      'c01', 'c02', 'c03', 'c04', 'c05', 'c06'
    ]);
    expect(visibleTrendNames(['c01', 'c02', 'c03', 'c04', 'c05'], 'c06')).toEqual(['c06']);
    expect(visibleTrendNames(['c01', 'c02'], 'missing')).toEqual(['missing']);
    expect(trendFocusCaption('bklite-local-nats')).toBe('聚焦：bklite-local-nats');
    expect(trendFocusCaption('bklite-local-nats')).not.toMatch(/\d+\s*个容器/);
    const session = emptyContainerTrendSession();
    const highlighted = applyContainerTrendClick(session, 'c01');
    expect(highlighted.toast).toBeNull();
    expect(highlighted.session.highlight).toBe('c01');
    expect(highlighted.session.pinned.size).toBe(0);
    const cleared = applyContainerTrendClick(highlighted.session, 'c01');
    expect(cleared.session.highlight).toBeNull();
    expect(cleared.session.pinned.size).toBe(0);
    const outside = applyContainerTrendClick(session, 'c06');
    expect(outside.toast).toBeNull();
    expect(outside.session.highlight).toBe('c06');
    expect(outside.session.pinned.size).toBe(0);
    expect(visibleTrendNames(plottedWithPins(ranked, outside.session.pinned), outside.session.highlight)).toEqual(['c06']);
    expect(trendFocusCaption('c06')).toBe('聚焦：c06');
    expect(trendFocusCaption('c06')).not.toMatch(/\d+\s*个容器/);
    const pinned = pinContainerTrend(session, 'c06', ranked);
    expect(pinned.toast).toBeNull();
    expect(pinned.session.pinned.has('c06')).toBe(true);
    expect(pinned.session.highlight).toBeNull();
    expect(plottedWithPins(ranked, pinned.session.pinned)).toEqual(['c06']);
    const focusedOverPins = applyContainerTrendClick(pinned.session, 'c01');
    expect(focusedOverPins.session.highlight).toBe('c01');
    expect(focusedOverPins.session.pinned.has('c06')).toBe(true);
    expect(visibleTrendNames(plottedWithPins(ranked, focusedOverPins.session.pinned), focusedOverPins.session.highlight)).toEqual(['c01']);
    const stillOne = applyContainerTrendClick(pinned.session, 'c06');
    expect(stillOne.session.highlight).toBe('c06');
    expect(stillOne.session.pinned.has('c06')).toBe(true);
    expect(visibleTrendNames(plottedWithPins(ranked, stillOne.session.pinned), stillOne.session.highlight)).toEqual(['c06']);
    const pinsAgain = applyContainerTrendClick(focusedOverPins.session, 'c01');
    expect(pinsAgain.session.highlight).toBeNull();
    expect(plottedWithPins(ranked, pinsAgain.session.pinned)).toEqual(['c06']);
    const unpinned = pinContainerTrend(pinned.session, 'c06', ranked);
    expect(unpinned.session.pinned.has('c06')).toBe(false);
    const clickDoesNotPin = applyContainerTrendClick(session, 'c06');
    expect(clickDoesNotPin.session.pinned.size).toBe(0);
    let full = emptyContainerTrendSession();
    ['c06', 'c07', 'c08', 'c09', 'c10', 'c11', 'c12', 'c13'].forEach((name) => {
      const next = pinContainerTrend(full, name, [...ranked, 'c11', 'c12', 'c13']);
      expect(next.toast).toBeNull();
      full = next.session;
    });
    const blocked = pinContainerTrend(full, 'c05', [...ranked, 'c11', 'c12', 'c13']);
    expect(blocked.toast).toBe(DOCKER_TREND_CAP_TOAST);
    expect(blocked.session).toBe(full);
    const focusedWhenFull = applyContainerTrendClick(full, 'c05');
    expect(focusedWhenFull.toast).toBeNull();
    expect(focusedWhenFull.session.highlight).toBe('c05');
    expect(focusedWhenFull.session.pinned).toBe(full.pinned);
    expect(visibleTrendNames(plottedWithPins([...ranked, 'c11', 'c12', 'c13'], full.pinned), 'c05')).toEqual(['c05']);
    expect(DOCKER_TREND_CAP_TOAST).toBe('最多同时对比 8 个容器');

    expect(dockerLegendLayout(5, { unfold: true, hideSingle: true })).toMatchObject({
      hidden: false,
      visible: 5,
      more: 0,
      roster: false
    });
    expect(dockerLegendLayout(6, { hideSingle: true })).toMatchObject({ more: 0, roster: true, visible: 0 });
    expect(dockerLegendLayout(1, { hideSingle: true }).hidden).toBe(true);
    const fixed = render(
      <DockerChartCard
        title="状态码分布"
        unfoldLegend
        items={['1xx', '2xx', '3xx', '4xx', '5xx'].map((label) => line(label, label, 1))}
        formatReading={(value) => String(value)}
      />
    );
    expect([...fixed.container.querySelectorAll('[data-docker-legend] [title]')].map((node) => node.getAttribute('title')))
      .toEqual(['1xx', '2xx', '3xx', '4xx', '5xx']);
    expect(fixed.container.querySelector('[data-docker-legend] button')).toBeNull();
    expect(fixed.container.querySelector('[data-docker-legend-roster]')).toBeNull();
    expect(fixed.container.textContent).not.toMatch(/\+\d/);
    fixed.unmount();

    const crowd = Array.from({ length: 13 }, (_, index) => ({
      name: `c${String(index + 1).padStart(2, '0')}`,
      points: [{ time: now, value: (13 - index) * 10 }]
    }));
    const view = viewOf({
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      cpuChart: { kind: 'ok', series: crowd },
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memPercentChart: { kind: 'ok', series: crowd },
      memBytesChart: { kind: 'ok', series: crowd }
    });
    expect(rankedCpuNames(view.cpuSeries).slice(0, 5)).toEqual(['c01', 'c02', 'c03', 'c04', 'c05']);
    expect(plottedCpuNames(view.cpuSeries, new Set(['c06']))).toEqual(['c06']);
    const pane = render(<DockerCpuMemoryPane phase="ready" view={view} onRetry={() => undefined} />);
    const cpuChart = () => pane.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"]') as HTMLElement;
    const cpuRow = (name: string) => pane.container.querySelector(`[data-docker-rank="CPU 占用率排行"] [data-docker-rank-row="${name}"]`) as HTMLElement;
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    expect(cpuChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    expect(cpuChart().querySelector('[data-docker-restore]')?.textContent).toBe('恢复默认 Top5');
    const memChart = () => pane.container.querySelector('[data-docker-chart="容器内存使用率趋势"]') as HTMLElement;
    const byteChart = () => pane.container.querySelector('[data-docker-chart="容器内存使用量趋势"]') as HTMLElement;
    expect(memChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    expect(byteChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');

    fireEvent.click(cpuRow('c01'));
    expect(cpuRow('c01').getAttribute('data-docker-rank-selected')).toBe('highlight');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01');
    expect(cpuChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c01');
    expect(cpuChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(cpuChart().querySelector('[data-docker-legend-roster]')).toBeNull();
    const highlightedOption = [...seen.options].reverse().find((option) => (
      (option.series ?? []).some((series: { name?: string }) => series.name === 'c01')
        && (option.series ?? []).length === 1
    ));
    const highlightedSeries = highlightedOption?.series as Array<{ name?: string; lineStyle?: { opacity?: number }; showSymbol?: boolean }>;
    expect(highlightedSeries.map((series) => series.name)).toEqual(['c01']);
    expect(highlightedSeries[0]?.lineStyle?.opacity ?? 1).toBeGreaterThan(0.08);
    expect(highlightedSeries.every((series) => series.showSymbol === false)).toBe(true);
    expect(memChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    fireEvent.click(cpuChart().querySelector('[data-docker-restore]') as Element);
    expect(cpuRow('c01').getAttribute('data-docker-rank-selected')).toBeNull();
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    expect(cpuChart().querySelector('[data-docker-series-caption]')).toBeNull();
    expect(cpuChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    fireEvent.click(cpuRow('c01'));
    fireEvent.click(cpuRow('c01'));
    expect(cpuRow('c01').getAttribute('data-docker-rank-selected')).toBeNull();
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');

    fireEvent.click(pane.container.querySelector('[data-docker-rank="内存使用率排行"] [data-docker-rank-row="c02"]') as Element);
    expect(memChart().getAttribute('data-docker-plotted')).toBe('c02');
    expect(memChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c02');
    expect(memChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    fireEvent.click(memChart().querySelector('[data-docker-restore]') as Element);
    fireEvent.click(pane.container.querySelector('[data-docker-rank="内存使用量排行"] [data-docker-rank-row="c03"]') as Element);
    expect(byteChart().getAttribute('data-docker-plotted')).toBe('c03');
    expect(byteChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c03');
    expect(byteChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(memChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    fireEvent.click(byteChart().querySelector('[data-docker-restore]') as Element);

    fireEvent.click(cpuRow('c06'));
    expect(cpuRow('c06').getAttribute('data-docker-rank-selected')).toBe('highlight');
    expect(cpuRow('c06').querySelector('[data-docker-rank-pin]')?.getAttribute('aria-pressed')).toBe('false');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06');
    expect(cpuChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c06');
    expect(cpuChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(cpuChart().querySelector('[data-docker-legend-roster]')).toBeNull();
    const sixthFocus = [...seen.options].reverse().find((option) => (
      (option.series ?? []).length === 1 && (option.series ?? [])[0]?.name === 'c06'
    ));
    expect((sixthFocus?.series ?? []).map((series: { name?: string }) => series.name)).toEqual(['c06']);
    expect(pane.container.querySelector('[data-docker-rank="内存使用率排行"] [data-docker-rank-row="c06"]')?.getAttribute('data-docker-rank-selected')).toBeNull();
    fireEvent.click(cpuRow('c06'));
    expect(cpuRow('c06').getAttribute('data-docker-rank-selected')).toBeNull();
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    expect(cpuChart().querySelector('[data-docker-series-caption]')).toBeNull();
    const pinCpu = (name: string) => {
      fireEvent.click(cpuRow(name).querySelector('[data-docker-rank-pin]') as Element);
    };
    pinCpu('c06');
    expect(cpuRow('c06').getAttribute('data-docker-rank-selected')).toBe('pinned');
    expect(cpuRow('c06').querySelector('[data-docker-rank-pin]')?.getAttribute('aria-pressed')).toBe('true');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06');
    expect(cpuChart().querySelector('[data-docker-series-caption]')).toBeNull();
    pinCpu('c07');
    pinCpu('c08');
    pinCpu('c09');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06,c07,c08,c09');
    expect(cpuChart().querySelector('[data-docker-series-caption]')).toBeNull();
    expect(cpuChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('4 个容器');
    expect(cpuChart().textContent).not.toMatch(/聚焦：/);
    fireEvent.click(cpuRow('c06'));
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06');
    expect(cpuChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c06');
    expect(cpuChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(cpuRow('c06').querySelector('[data-docker-rank-pin]')?.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(cpuRow('c06'));
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06,c07,c08,c09');
    pinCpu('c06');
    pinCpu('c07');
    pinCpu('c08');
    pinCpu('c09');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');

    fireEvent.click(cpuChart().querySelector('[data-docker-legend-roster]') as Element);
    const panel = cpuChart().querySelector('[data-docker-legend-panel]') as HTMLElement;
    expect([...panel.querySelectorAll('[data-docker-legend-item]')].map((node) => node.getAttribute('data-docker-legend-item')))
      .toEqual(['c01', 'c02', 'c03', 'c04', 'c05']);
    fireEvent.change(panel.querySelector('[data-docker-legend-search]') as HTMLInputElement, { target: { value: 'c03' } });
    expect([...panel.querySelectorAll('[data-docker-legend-item]')].map((node) => node.getAttribute('data-docker-legend-item')))
      .toEqual(['c03']);
    fireEvent.click(panel.querySelector('[data-docker-legend-item="c03"] input') as Element);
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    const hiddenOption = [...seen.options].reverse().find((option) => (
      (option.series ?? []).some((series: { name?: string }) => series.name === 'c01')
    ));
    expect((hiddenOption?.series ?? []).map((series: { name?: string }) => series.name)).toEqual(['c01', 'c02', 'c04', 'c05']);
    fireEvent.click(cpuChart().querySelector('[data-docker-restore]') as Element);
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');

    ['c06', 'c07', 'c08', 'c09', 'c10', 'c11', 'c12', 'c13'].forEach((name) => {
      fireEvent.click(cpuRow(name).querySelector('[data-docker-rank-pin]') as Element);
    });
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06,c07,c08,c09,c10,c11,c12,c13');
    expect(cpuChart().querySelector('[data-docker-legend-roster]')?.textContent).toBe('8 个容器');
    expect(cpuChart().querySelector('[data-docker-series-caption]')).toBeNull();
    expect(cpuChart().textContent).not.toMatch(/\+\d/);
    fireEvent.click(cpuRow('c05'));
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c05');
    expect(cpuChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c05');
    expect(cpuChart().textContent).not.toMatch(/\d+\s*个容器/);
    expect(cpuRow('c05').querySelector('[data-docker-rank-pin]')?.getAttribute('aria-pressed')).toBe('false');
    const warn = vi.spyOn(message, 'warning').mockImplementation(() => ({}) as ReturnType<typeof message.warning>);
    fireEvent.click(cpuRow('c05').querySelector('[data-docker-rank-pin]') as Element);
    expect(warn).toHaveBeenCalledWith(DOCKER_TREND_CAP_TOAST);
    warn.mockRestore();
    expect(cpuRow('c05').querySelector('[data-docker-rank-pin]')?.getAttribute('aria-pressed')).toBe('false');
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c05');
    fireEvent.click(cpuRow('c05'));
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c06,c07,c08,c09,c10,c11,c12,c13');
    fireEvent.click(cpuChart().querySelector('[data-docker-restore]') as Element);
    expect(cpuChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    expect(pane.container.querySelector('[data-docker-rank-selected]')).toBeNull();
    pane.unmount();
    message.destroy();

    const netSeries = crowd.slice(0, 6).map((item) => ({
      name: item.name,
      points: [{ time: now, value: item.points[0]?.value ?? 0 }]
    }));
    const netView = viewOf({
      cpuValue: emptyProbe(),
      cpuTime: emptyProbe(),
      memPercentValue: emptyProbe(),
      memPercentTime: emptyProbe(),
      memBytesValue: emptyProbe(),
      memBytesTime: emptyProbe(),
      netRxValue: emptyProbe(),
      netTxValue: emptyProbe(),
      diskReadValue: emptyProbe(),
      diskWriteValue: emptyProbe(),
      netRxSeries: { kind: 'ok', series: netSeries },
      netTxSeries: {
        kind: 'ok',
        series: netSeries.map((item) => ({ name: item.name, points: [{ time: now, value: 0 }] }))
      },
      diskReadSeries: { kind: 'ok', series: netSeries },
      diskWriteSeries: {
        kind: 'ok',
        series: netSeries.map((item) => ({ name: item.name, points: [{ time: now, value: 0 }] }))
      }
    });
    expect(rankedRateNames(netView.netRank, netView.netTotalSeries).slice(0, 5)).toEqual(['c01', 'c02', 'c03', 'c04', 'c05']);
    expect(rankTrendNames(netView.netRank, netView.netTotalSeries, new Set(['c06']))).toEqual(['c06']);
    const netPane = render(<DockerNetworkDiskPane phase="ready" view={netView} onRetry={() => undefined} />);
    const netChart = netPane.container.querySelector('[data-docker-chart="容器网络收发趋势"]') as HTMLElement;
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c06"]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c06');
    expect(netChart.querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c06');
    expect(netChart.textContent).not.toMatch(/\d+\s*个容器/);
    const netSixth = [...seen.options].reverse().find((option) => (
      (option.series ?? []).length === 1 && (option.series ?? [])[0]?.name === 'c06'
    ));
    expect((netSixth?.series ?? []).map((series: { name?: string }) => series.name)).toEqual(['c06']);
    expect(netPane.container.querySelector('[data-docker-rank="磁盘读写排行"] [data-docker-rank-selected]')).toBeNull();
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c06"] [data-docker-rank-pin]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c06');
    expect(netChart.querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c06');
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c06"]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c06');
    expect(netChart.querySelector('[data-docker-series-caption]')).toBeNull();
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c05"] [data-docker-rank-pin]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c05,c06');
    expect(netChart.querySelector('[data-docker-series-caption]')).toBeNull();
    expect(netChart.querySelector('[data-docker-legend-roster]')).toBeNull();
    expect(netPane.container.querySelector('[data-docker-rank="磁盘读写排行"] [data-docker-rank-selected]')).toBeNull();
    fireEvent.click(netChart.querySelector('[data-docker-restore]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c01"]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c01');
    expect(netChart.querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c01');
    expect(netChart.textContent).not.toMatch(/\d+\s*个容器/);
    const netFocus = [...seen.options].reverse().find((option) => (
      (option.series ?? []).length === 1 && (option.series ?? [])[0]?.name === 'c01'
    ));
    expect((netFocus?.series ?? []).map((series: { name?: string }) => series.name)).toEqual(['c01']);
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="网络收发排行"] [data-docker-rank-row="c01"]') as Element);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    const diskChart = netPane.container.querySelector('[data-docker-chart="容器磁盘读写趋势"]') as HTMLElement;
    expect(diskChart.querySelector('[data-docker-legend-roster]')?.textContent).toBe('5 个容器');
    fireEvent.click(netPane.container.querySelector('[data-docker-rank="磁盘读写排行"] [data-docker-rank-row="c02"]') as Element);
    expect(diskChart.getAttribute('data-docker-plotted')).toBe('c02');
    expect(diskChart.querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c02');
    expect(diskChart.textContent).not.toMatch(/\d+\s*个容器/);
    expect(netChart.getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    fireEvent.click(diskChart.querySelector('[data-docker-restore]') as Element);
    expect(diskChart.getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    netPane.unmount();

    dockerHarness.phase = 'ready';
    dockerHarness.view = view;
    const layoutProps = {
      instanceId: 'docker-a',
      monitorObjectId: 'obj',
      idValues: ["('NzhiNmUzZmJlYTY2',)"],
      instanceIdKeys: ['instance_id'],
      timeValues: { timeRange: [0, 0], originValue: 0 } as TimeValuesProps,
      queryTimeRange: null,
      reloadKey: 0
    };
    const layout = render(<DockerCategoryLayout {...layoutProps} />);
    fireEvent.click(layout.container.querySelector('[data-docker-tab="cpu-memory"]') as Element);
    const laidChart = () => layout.container.querySelector('[data-docker-chart="容器 CPU 占用率趋势"]') as HTMLElement;
    fireEvent.click(layout.container.querySelector('[data-docker-rank="CPU 占用率排行"] [data-docker-rank-row="c06"]') as Element);
    expect(laidChart().getAttribute('data-docker-plotted')).toBe('c06');
    expect(laidChart().querySelector('[data-docker-series-caption]')?.textContent).toBe('聚焦：c06');
    expect(laidChart().textContent).not.toMatch(/\d+\s*个容器/);
    fireEvent.click(layout.container.querySelector('[data-docker-tab="network-disk"]') as Element);
    expect(layout.container.querySelector('[data-docker-cpu-memory]')).toBeNull();
    fireEvent.click(layout.container.querySelector('[data-docker-tab="cpu-memory"]') as Element);
    expect(laidChart().getAttribute('data-docker-plotted')).toBe('c01,c02,c03,c04,c05');
    expect(layout.container.querySelector('[data-docker-rank-selected]')).toBeNull();
    fireEvent.click(layout.container.querySelector('[data-docker-tab="overview"]') as Element);
    expect(layout.container.querySelector('[data-docker-chart="运行与停止容器数"] [data-docker-legend] button')).toBeNull();
    expect(layout.container.querySelector('[data-docker-chart="网络收发 · 全部容器"] [data-docker-legend] button')).toBeNull();
    expect(layout.container.querySelector('[data-docker-chart="运行与停止容器数"] [data-docker-legend]')?.textContent).toContain('运行');
    expect(layout.container.querySelector('[data-docker-chart="运行与停止容器数"] [data-docker-legend]')?.textContent).toContain('停止');
    layout.unmount();
  });
});

describe('docker event rail clock', () => {
  const events: HostAlertRailEvent[] = [
    {
      id: 'today',
      alertId: 'today',
      at: '2026-11-30T08:05:00.000Z',
      action: 'triggered',
      level: 'warning',
      status: 'new',
      summary: '当天',
      detail: '当天'
    },
    {
      id: 'day',
      alertId: 'day',
      at: '2026-11-29T08:05:00.000Z',
      action: 'triggered',
      level: 'warning',
      status: 'closed',
      summary: '跨天',
      detail: '跨天'
    },
    {
      id: 'year',
      alertId: 'year',
      at: '2025-12-31T23:10:00.000Z',
      action: 'triggered',
      level: 'warning',
      status: 'closed',
      summary: '跨年',
      detail: '跨年'
    }
  ];

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-30T15:04:00.000Z'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows a clock today, a month-day across days, and a year across years', () => {
    const view = render(<EventsRail events={events} firstSeenClock />);
    const text = view.container.textContent ?? '';
    expect(text).toContain('08:05');
    expect(text).toContain('11-29 08:05');
    expect(text).toContain('2025-12-31 23:10');
  });
});
