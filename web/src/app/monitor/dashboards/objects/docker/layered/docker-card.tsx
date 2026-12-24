'use client';

import { useMemo, useState, type ReactNode } from 'react';
import dayjs from 'dayjs';
import { ExclamationCircleOutlined, PushpinFilled, PushpinOutlined } from '@ant-design/icons';
import KeywordSearch from '@/components/keyword-search';
import { CHART_COLORS } from '@/app/monitor/constants';
import type { ChartData } from '@/app/monitor/types';
import type { MetricUnit } from '../../../shared/types';
import { dedupeAxisLabels } from '../../../shared/utils/axis-label';
import { integerCountAxis, formatIntegerTick } from '../../../shared/widgets/integer-count-axis';
import { useECharts } from '../../../shared/widgets/useECharts';
import { ProInfoHint } from '../../host/layered/alert-event-hint';
import type { ScopeHintLine } from '../../host/layered/alert-event-hint';
import { ProFocusCard, proChromeClass } from '../../host/layered/focus-card';
import host from '../../host/layered/layered.module.scss';
import ProDashLoading from '../../host/layered/pro-dash-loading';
import { useProTimeWindow } from '../../host/layered/pro-time-window';
import ThinTimeSeries, { baselineEvenAxisBounds } from '../../host/layered/thin-time-series';
import type { CardPhase, RankRow } from './view';
import { lastFinite } from './view';
import type { NamedPoint } from './samples';
import { trendFocusCaption } from './trend-session';

const CARD = 'flex h-full w-full min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2';
const LINE_AREA = 0.12;

export interface DockerSeriesItem {
  id: string;
  label: string;
  color: string;
  points: readonly NamedPoint[];
  /** 调用方显式淡出。排行单击聚焦不走淡出，而是不把其它容器放进这张图。 */
  muted?: boolean;
}

export interface DockerLegendOptions {
  unfold?: boolean;
  hideSingle?: boolean;
}

export interface DockerLegendLayout {
  hidden: boolean;
  showReadings: boolean;
  visible: number;
  /** 动态容器维不再使用。保留字段，固定为 0，避免再画出无名单的 +N。 */
  more: number;
  /** 已画容器放不进一行时，改可搜索名单，不收成 +N。 */
  roster: boolean;
}

/** 单线不画图例。固定维度全部展开。动态容器维改为全具名或名单浮层。 */
export const dockerLegendLayout = (
  count: number,
  options: DockerLegendOptions = {}
): DockerLegendLayout => {
  if (count <= 0 || (count === 1 && options.hideSingle !== false)) {
    return { hidden: true, showReadings: false, visible: 0, more: 0, roster: false };
  }
  const showReadings = count <= 3;
  if (options.unfold) {
    return { hidden: false, showReadings, visible: count, more: 0, roster: false };
  }
  const roster = count > 3;
  return {
    hidden: false,
    showReadings,
    visible: roster ? 0 : count,
    more: 0,
    roster
  };
};

export const dockerChartRows = (items: readonly DockerSeriesItem[]): ChartData[] => {
  const times = new Set<number>();
  items.forEach((item) => item.points.forEach((point) => times.add(point.time)));
  return Array.from(times).sort((left, right) => left - right).map((time) => {
    const row: ChartData = { time };
    items.forEach((item, index) => {
      const found = item.points.find((point) => point.time === time);
      if (!found) return;
      (row as Record<string, unknown>)[`value${index + 1}`] = found.value;
    });
    return row;
  });
};

const Hint = ({ kind, lines }: { kind: string; lines?: readonly ScopeHintLine[] }) => (
  lines?.length ? <ProInfoHint kind={kind} lines={lines} /> : null
);

function CardStatus({
  phase,
  emptyText,
  onRetry
}: {
  phase: CardPhase | 'loading';
  emptyText: string;
  onRetry?: () => void;
}) {
  if (phase === 'loading') {
    return <div className="flex h-full items-center justify-center"><ProDashLoading /></div>;
  }
  if (phase === 'error') {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-[14px] text-[var(--color-text-3)]">
        <ExclamationCircleOutlined className="text-[20px]" />
        加载失败
        {onRetry ? (
          <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button>
        ) : null}
      </div>
    );
  }
  return (
    <div className="flex h-full items-center justify-center text-center text-[14px] text-[var(--color-text-3)]">
      {emptyText}
    </div>
  );
}

function LegendName({
  item,
  reading
}: {
  item: DockerSeriesItem;
  reading: string;
}) {
  return (
    <span className="inline-flex min-w-0 items-center gap-1 text-[var(--color-text-1)]">
      <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: item.color }} />
      <span className="max-w-[140px] truncate" title={item.label}>{item.label}</span>
      {reading ? <span className="shrink-0 tabular-nums text-[var(--color-text-2)]" data-docker-legend-reading="">{reading}</span> : null}
    </span>
  );
}

function LegendRow({
  items,
  unfold,
  formatReading,
  hiddenNames,
  onToggleSeries
}: {
  items: readonly DockerSeriesItem[];
  unfold: boolean;
  formatReading: (value: number) => string;
  hiddenNames?: ReadonlySet<string>;
  onToggleSeries?: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const signature = items.map((item) => item.id).join('\n');
  const [tracked, setTracked] = useState(signature);
  if (tracked !== signature) {
    setTracked(signature);
    setQuery('');
  }
  const layout = dockerLegendLayout(items.length, { unfold, hideSingle: true });
  if (layout.hidden) return null;
  const visible = items.slice(0, layout.visible);
  const needle = query.trim().toLowerCase();
  const listed = items.filter((item) => item.label.toLowerCase().includes(needle));
  return (
    <div className="flex items-center justify-end gap-2 text-[12px]" data-docker-legend="" data-docker-legend-mode={layout.roster ? 'roster' : 'inline'}>
      {visible.map((item) => {
        const value = lastFinite(item.points);
        const reading = layout.showReadings && value != null ? formatReading(value) : '';
        return <LegendName key={item.id} item={item} reading={reading} />;
      })}
      {layout.roster ? (
        <span className="relative">
          <button
            type="button"
            className="text-[var(--color-text-2)]"
            data-docker-legend-roster=""
            aria-expanded={open}
            title={items.map((item) => item.label).join('、')}
            onClick={() => setOpen((value) => !value)}
          >
            {items.length} 个容器
          </button>
          {open ? (
            <span
              className="absolute right-0 top-5 z-10 flex w-[240px] flex-col gap-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-2 shadow-sm"
              data-docker-legend-panel=""
            >
              <KeywordSearch
                live
                size="small"
                data-docker-legend-search=""
                value={query}
                placeholder="搜索容器"
                aria-label="搜索容器"
                onChange={(event) => setQuery(event.target.value)}
                onSearch={setQuery}
                allowClear
              />
              <span className="flex max-h-[180px] flex-col gap-1 overflow-y-auto">
                {listed.length ? listed.map((item) => {
                  const shown = !hiddenNames?.has(item.id);
                  return (
                    <label key={item.id} className="inline-flex min-w-0 items-center gap-1 text-[var(--color-text-1)]" data-docker-legend-item={item.label}>
                      <input
                        type="checkbox"
                        checked={shown}
                        aria-label={item.label}
                        onChange={() => onToggleSeries?.(item.id)}
                      />
                      <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: item.color }} />
                      <span className="truncate" title={item.label}>{item.label}</span>
                    </label>
                  );
                }) : <span className="text-[var(--color-text-3)]">没有匹配的容器</span>}
              </span>
            </span>
          ) : null}
        </span>
      ) : null}
    </div>
  );
}

function StepLines({
  items,
  baselineEvenAxis,
  formatReading
}: {
  items: readonly DockerSeriesItem[];
  baselineEvenAxis: boolean;
  formatReading: (value: number) => string;
}) {
  const proTime = useProTimeWindow();
  const chartWindow = proTime?.window ?? null;
  const option = useMemo(() => {
    if (proTime?.suspend) return null;
    const samples = items.flatMap((item) => item.points.flatMap((point) => (
      typeof point.value === 'number' ? [point.value] : []
    )));
    const even = baselineEvenAxis ? baselineEvenAxisBounds(samples, true) : null;
    const laid = even ?? integerCountAxis(samples.length ? samples : [0]);
    let minTime = chartWindow?.startSec ?? Number.POSITIVE_INFINITY;
    let maxTime = chartWindow?.endSec ?? Number.NEGATIVE_INFINITY;
    if (!chartWindow) {
      items.forEach((item) => item.points.forEach((point) => {
        if (!Number.isFinite(point.time)) return;
        if (point.time < minTime) minTime = point.time;
        if (point.time > maxTime) maxTime = point.time;
      }));
    }
    const timeSpan = Number.isFinite(minTime) && Number.isFinite(maxTime) ? maxTime - minTime : 0;
    const formatAxisTime = dedupeAxisLabels((value: number) => {
      const stamp = dayjs(value * 1000);
      if (!stamp.isValid()) return '';
      return timeSpan <= 36 * 3600 ? stamp.format('HH:mm') : stamp.format('MM-DD');
    });
    return {
      animation: false,
      grid: { left: 8, right: 12, top: 16, bottom: 8, containLabel: true },
      xAxis: {
        type: 'value' as const,
        min: chartWindow ? chartWindow.startSec : undefined,
        max: chartWindow ? chartWindow.endSec : undefined,
        axisLabel: {
          hideOverlap: true,
          showMinLabel: true,
          showMaxLabel: true,
          formatter: (value: number, index?: number) => formatAxisTime(value, index)
        }
      },
      yAxis: {
        type: 'value' as const,
        min: laid.min,
        max: laid.max,
        interval: laid.interval,
        minInterval: 1,
        axisLabel: { formatter: (value: number) => formatIntegerTick(value) }
      },
      tooltip: {
        show: true,
        trigger: 'axis' as const,
        confine: true,
        backgroundColor: 'var(--color-bg)',
        borderColor: 'var(--color-border)',
        textStyle: { fontSize: 12, color: 'var(--color-text-1)' },
        axisPointer: { type: 'line' as const },
        formatter: (params: any) => {
          const rowsIn = (Array.isArray(params) ? params : [params]) as Array<{
            axisValue?: number;
            seriesName?: string;
            color?: string;
            value?: unknown;
          }>;
          if (!rowsIn.length) return '';
          const time = dayjs(Number(rowsIn[0].axisValue) * 1000).format('YYYY-MM-DD HH:mm:ss');
          const rows = rowsIn.map((item) => {
            const raw = Array.isArray(item.value) ? item.value[1] : item.value;
            const numeric = typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
            const reading = numeric == null ? '--' : formatReading(numeric);
            const color = item.color || 'var(--color-text-1)';
            return `<div style="display:flex;align-items:center;justify-content:space-between;gap:16px"><span style="display:flex;align-items:center;gap:6px"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${color}"></span><span>${item.seriesName || ''}</span></span><span style="font-variant-numeric:tabular-nums;font-weight:600">${reading}</span></div>`;
          }).join('');
          return `<div style="min-width:160px"><div style="margin-bottom:6px;color:var(--color-text-3)">${time}</div>${rows}</div>`;
        }
      },
      series: items.map((item) => ({
        type: 'line' as const,
        name: item.label,
        step: 'end' as const,
        showSymbol: false,
        showAllSymbol: false,
        symbol: 'circle' as const,
        smooth: false,
        connectNulls: false,
        data: item.points.map((point) => [point.time, point.value]),
        lineStyle: { width: 2, color: item.color },
        itemStyle: { color: item.color },
        areaStyle: { color: item.color, opacity: LINE_AREA }
      }))
    };
  }, [baselineEvenAxis, chartWindow, formatReading, items, proTime?.suspend]);
  const { containerRef } = useECharts(option);
  return <div ref={containerRef} className="h-full min-h-[160px] w-full" />;
}

export function DockerChartCard({
  title,
  hint,
  items,
  formatReading,
  phase = 'ready',
  emptyText = '暂无数据',
  onRetry,
  height = 280,
  kind = 'line',
  countAxis = false,
  baselineEvenAxis = false,
  unfoldLegend = false,
  percent = false,
  focusName = null,
  hiddenNames,
  onToggleSeries,
  onRestoreDefault
}: {
  title: string;
  hint?: readonly ScopeHintLine[];
  items: readonly DockerSeriesItem[];
  formatReading: (value: number) => string;
  phase?: CardPhase | 'loading';
  emptyText?: string;
  onRetry?: () => void;
  height?: number;
  kind?: 'line' | 'step';
  countAxis?: boolean;
  baselineEvenAxis?: boolean;
  unfoldLegend?: boolean;
  percent?: boolean;
  /** 单击排行后的唯一可见容器。有值时系列指示写成「聚焦：容器名」。 */
  focusName?: string | null;
  hiddenNames?: ReadonlySet<string>;
  onToggleSeries?: (id: string) => void;
  onRestoreDefault?: () => void;
}) {
  const visibleItems = focusName
    ? items.filter((item) => item.id === focusName || item.label === focusName)
    : items;
  const finite = visibleItems.some((item) => item.points.some((point) => typeof point.value === 'number'));
  const chartPhase: CardPhase | 'loading' = phase === 'ready' && !finite ? 'empty' : phase;
  const drawn = visibleItems.filter((item) => !hiddenNames?.has(item.id));
  const unit: MetricUnit = countAxis ? 'counts' : percent ? 'percent' : 'none';
  return (
    <section
      className={CARD}
      style={{ height }}
      data-docker-chart={title}
      data-docker-baseline={baselineEvenAxis ? '' : undefined}
      data-docker-kind={kind}
      data-docker-plotted={visibleItems.map((item) => item.label).join(',')}
    >
      <div className="flex items-center gap-1">
        <div className="flex min-w-0 items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]" data-docker-title="">
          {title}
          <Hint kind={title} lines={hint} />
        </div>
        {onRestoreDefault ? (
          <button
            type="button"
            className="ml-auto shrink-0 text-[12px] font-normal text-[var(--color-primary)]"
            data-docker-restore=""
            onClick={onRestoreDefault}
          >
            恢复默认 Top5
          </button>
        ) : null}
      </div>
      {focusName ? (
        <div className="flex items-center justify-end text-[12px] font-normal text-[var(--color-text-1)]" data-docker-series-caption="">
          <span className="max-w-[240px] truncate" title={focusName}>{trendFocusCaption(focusName)}</span>
        </div>
      ) : (
        <LegendRow
          items={chartPhase === 'ready' ? items : []}
          unfold={unfoldLegend}
          formatReading={formatReading}
          hiddenNames={hiddenNames}
          onToggleSeries={onToggleSeries}
        />
      )}
      <div className="min-h-0 flex-1">
        {chartPhase === 'ready' && kind === 'line' ? (
          drawn.length ? (
            <ThinTimeSeries
              bare
              hideLegend
              axisNumbersOnly={countAxis || percent}
              pinAxisZero
              baselineEvenAxis={baselineEvenAxis}
              areaOpacity={LINE_AREA}
              unit={unit}
              title=""
              data={dockerChartRows(drawn)}
              legends={drawn.map((item) => ({ label: item.label, color: item.color, muted: item.muted }))}
              formatReading={formatReading}
              plotHeight={Math.max(120, height - 72)}
              className="flex h-full min-h-0 w-full flex-col"
            />
          ) : (
            <div className="flex h-full items-center justify-center text-[14px] text-[var(--color-text-3)]">系列已全部隐藏</div>
          )
        ) : chartPhase === 'ready' ? (
          <StepLines items={visibleItems} baselineEvenAxis={baselineEvenAxis} formatReading={formatReading} />
        ) : (
          <CardStatus phase={chartPhase} emptyText={emptyText} onRetry={onRetry} />
        )}
      </div>
    </section>
  );
}

export function DockerKpiTile({
  label,
  hint,
  figure,
  sub,
  phase = 'ready',
  tone,
  onActivate,
  onRetry
}: {
  label: string;
  hint?: readonly ScopeHintLine[];
  figure: string;
  sub?: string;
  phase?: CardPhase | 'loading';
  tone?: string;
  onActivate?: () => void;
  onRetry?: () => void;
}) {
  const body = phase === 'loading' || phase === 'error' ? (
    <CardStatus phase={phase} emptyText={figure || '暂无数据'} onRetry={onRetry} />
  ) : (
    <>
      <div
        className="text-[28px] font-semibold leading-none tabular-nums text-[var(--color-text-1)]"
        data-docker-figure=""
        style={tone ? { color: tone } : undefined}
      >
        {figure}
      </div>
      {sub ? <div className="truncate text-[12px] text-[var(--color-text-3)]">{sub}</div> : null}
    </>
  );
  const frame = `${CARD} h-[72px] justify-center gap-1`;
  const title = (
    <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]">
      {label}
      <Hint kind={label} lines={hint} />
    </div>
  );
  if (onActivate && phase === 'ready') {
    return (
      <button type="button" className={`${frame} cursor-pointer text-left`} data-docker-tile={label} data-docker-kpi-height="72" onClick={onActivate}>
        {title}
        {body}
      </button>
    );
  }
  return (
    <section className={frame} data-docker-tile={label} data-docker-kpi-height="72">
      {title}
      {body}
    </section>
  );
}

export function DockerFocusCard({
  label,
  containerName = '',
  hint,
  figure,
  sub,
  points,
  color,
  phase = 'ready',
  emptyText = '暂无数据',
  formatReading,
  onRetry,
  onOpen,
  openLabel = '查看 CPU 与内存'
}: {
  label: string;
  containerName?: string;
  hint?: readonly ScopeHintLine[];
  figure: string;
  sub?: string;
  points: readonly NamedPoint[];
  color: string;
  phase?: CardPhase | 'loading';
  emptyText?: string;
  formatReading: (value: number) => string;
  onRetry?: () => void;
  onOpen?: () => void;
  openLabel?: string;
}) {
  const finite = points.some((point) => typeof point.value === 'number');
  const seriesName = containerName || label;
  const item: DockerSeriesItem = { id: seriesName, label: seriesName, color, points };
  const title = (
    <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]" data-docker-focus-title="">
      {label}
      <Hint kind={label} lines={hint} />
    </div>
  );
  if (phase !== 'ready') {
    return (
      <ProFocusCard
        className={`${host.focusCard168} h-[168px] w-full`}
        data-docker-focus={label}
        data-docker-focus-layout="empty"
        data-docker-focus-height="168"
        data-docker-width="1/2"
      >
        <div className="flex h-full min-h-0 w-full min-w-0 flex-1 basis-full flex-col">
          {title}
          <div
            className="flex flex-1 items-center justify-center px-3 text-center text-[14px] text-[var(--color-text-3)]"
            data-docker-focus-empty=""
            data-docker-focus-align="center"
          >
            {phase === 'loading' ? <ProDashLoading /> : phase === 'error' ? (
              <DockerFail onRetry={onRetry} />
            ) : emptyText}
          </div>
        </div>
      </ProFocusCard>
    );
  }
  return (
    <ProFocusCard
      className={`${host.focusCard168} h-[168px] w-full`}
      data-docker-focus={label}
      data-docker-focus-layout="split"
      data-docker-focus-height="168"
      data-docker-width="1/2"
    >
      <div className={proChromeClass.shortcutCopy} data-docker-focus-copy="">
        {title}
        {phase === 'ready' ? (
          <>
            {containerName ? (
              <div
                className="truncate text-[13px] font-medium text-[var(--color-text-1)]"
                title={containerName}
                data-docker-focus-name=""
              >
                {containerName}
              </div>
            ) : null}
            <div className={proChromeClass.shortcutValue} data-docker-figure="">{figure}</div>
            {sub ? <div className={proChromeClass.shortcutSub} data-docker-sub="">{sub}</div> : null}
            {onOpen ? (
              <button
                type="button"
                className={proChromeClass.jumpBtn}
                data-docker-jump={openLabel}
                onClick={(event) => {
                  event.stopPropagation();
                  onOpen();
                }}
              >
                {openLabel}
              </button>
            ) : null}
          </>
        ) : null}
      </div>
      <div className={`${proChromeClass.focusChart} h-full min-h-0`} data-docker-focus-plot="">
        {phase === 'ready' && finite ? (
          <ThinTimeSeries
            bare
            hideLegend
            pinAxisZero
            baselineEvenAxis
            areaOpacity={LINE_AREA}
            unit="percent"
            title=""
            data={dockerChartRows([item])}
            legends={[{ label: seriesName, color }]}
            formatReading={formatReading}
            className="flex h-full min-h-0 w-full flex-col"
          />
        ) : (
          <CardStatus phase={phase === 'ready' ? 'empty' : phase} emptyText={emptyText} onRetry={onRetry} />
        )}
      </div>
    </ProFocusCard>
  );
}

const barWidth = (value: number, scale: number, single: boolean) => {
  if (!(scale > 0) || !(value > 0)) return 0;
  const ratio = Math.min(1, value / scale);
  return (single ? 60 : 100) * ratio;
};

export function DockerRankCard({
  title,
  hint,
  rows,
  phase = 'ready',
  emptyText = '暂无数据',
  scale,
  onRetry,
  dual = false,
  onPick,
  onPin,
  isPinned,
  rowState
}: {
  title: string;
  hint?: readonly ScopeHintLine[];
  rows: readonly RankRow[];
  phase?: CardPhase | 'loading';
  emptyText?: string;
  scale: number;
  onRetry?: () => void;
  dual?: boolean;
  onPick?: (name: string) => void;
  onPin?: (name: string) => void;
  isPinned?: (name: string) => boolean;
  rowState?: (name: string) => 'pinned' | 'highlight' | undefined;
}) {
  const live = rows.filter((row) => !row.stale);
  const allZero = live.length > 0 && live.every((row) => (row.primary ?? 0) === 0 && (row.secondary ?? 0) === 0);
  return (
    <section className={CARD} style={{ height: 280 }} data-docker-rank={title}>
      <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]">
        {title}
        <Hint kind={title} lines={hint} />
      </div>
      {phase !== 'ready' ? (
        <CardStatus phase={phase} emptyText={emptyText} onRetry={onRetry} />
      ) : (
        <div className="mt-2 flex min-h-0 flex-1 flex-col">
          <ul className="m-0 flex-1 list-none overflow-y-auto p-0">
            {rows.map((row) => {
              const primary = row.stale ? 0 : Math.max(0, row.primary ?? 0);
              const secondary = row.stale ? 0 : Math.max(0, row.secondary ?? 0);
              const amount = primary + (dual ? secondary : 0);
              const width = barWidth(amount, scale, rows.length === 1);
              const leftShare = amount > 0 ? (primary / amount) * 100 : 0;
              const rightShare = amount > 0 ? (secondary / amount) * 100 : 0;
              const state = rowState?.(row.name);
              const pinned = isPinned?.(row.name) ?? state === 'pinned';
              return (
                <li
                  key={row.name}
                  className={`flex h-7 items-center gap-2 text-[13px] ${onPick ? 'cursor-pointer' : ''} ${state ? 'rounded bg-[var(--color-fill-2)]' : ''}`}
                  title={row.name}
                  data-docker-rank-row={row.name}
                  data-docker-rank-selected={state}
                  tabIndex={onPick ? 0 : undefined}
                  onClick={() => onPick?.(row.name)}
                  onKeyDown={(event) => {
                    if (!onPick) return;
                    if (event.key !== 'Enter' && event.key !== ' ') return;
                    event.preventDefault();
                    onPick(row.name);
                  }}
                >
                  <span className="min-w-[200px] max-w-[40%] truncate text-[var(--color-text-1)]">{row.name}</span>
                  <span className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-[var(--color-fill-2)]">
                    {dual ? (
                      <span className="flex h-full overflow-hidden" style={{ width: `${width}%` }} data-docker-dual-bar="">
                        <span className="h-full bg-[#2f6bff]" style={{ width: `${leftShare}%` }} />
                        <span className="h-full bg-[#27c274]" style={{ width: `${rightShare}%` }} />
                      </span>
                    ) : (
                      <span className="block h-full bg-[var(--color-primary)]" style={{ width: `${width}%` }} />
                    )}
                  </span>
                  <span className="shrink-0 tabular-nums text-[var(--color-text-2)]">{row.text}</span>
                  {onPin ? (
                    <button
                      type="button"
                      className={`inline-flex h-5 w-5 shrink-0 items-center justify-center text-[12px] ${pinned ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-3)]'}`}
                      data-docker-rank-pin={row.name}
                      aria-pressed={pinned}
                      aria-label={pinned ? `取消钉选 ${row.name}` : `钉选 ${row.name}`}
                      title={pinned ? '取消钉选' : '钉选到趋势'}
                      onClick={(event) => {
                        event.stopPropagation();
                        onPin(row.name);
                      }}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      {pinned ? <PushpinFilled /> : <PushpinOutlined />}
                    </button>
                  ) : null}
                </li>
              );
            })}
          </ul>
          {allZero ? <div className="pt-1 text-[12px] text-[var(--color-text-3)]">各容器均为 0</div> : null}
        </div>
      )}
    </section>
  );
}

export function dockerSeriesColor(index: number) {
  return CHART_COLORS[index % CHART_COLORS.length];
}

export function DockerFail({ onRetry, children }: { onRetry?: () => void; children?: ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 text-[14px] text-[var(--color-text-3)]">
      {children}
      <ExclamationCircleOutlined className="text-[20px]" />
      加载失败
      {onRetry ? <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button> : null}
    </div>
  );
}
