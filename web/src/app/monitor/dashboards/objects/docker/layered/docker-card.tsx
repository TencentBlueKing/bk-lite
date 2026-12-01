'use client';

import { useMemo, useState, type ReactNode } from 'react';
import { ExclamationCircleOutlined } from '@ant-design/icons';
import { CHART_COLORS } from '@/app/monitor/constants';
import type { ChartData } from '@/app/monitor/types';
import type { MetricUnit } from '../../../shared/types';
import { useECharts } from '../../../shared/widgets/useECharts';
import { ProInfoHint } from '../../host/layered/alert-event-hint';
import type { ScopeHintLine } from '../../host/layered/alert-event-hint';
import { ProFocusCard, proChromeClass } from '../../host/layered/focus-card';
import ProDashLoading from '../../host/layered/pro-dash-loading';
import ThinTimeSeries, { baselineEvenAxisBounds, layoutValueAxis } from '../../host/layered/thin-time-series';
import type { CardPhase, RankRow } from './view';
import { integerText, lastFinite } from './view';
import type { NamedPoint } from './samples';

const CARD = 'flex h-full w-full min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2';
const LINE_AREA = 0.12;

export interface DockerSeriesItem {
  id: string;
  label: string;
  color: string;
  points: readonly NamedPoint[];
}

export interface DockerLegendOptions {
  unfold?: boolean;
  hideSingle?: boolean;
}

/** 单线不画图例。固定维度全部展开，不收成 +N。 */
export const dockerLegendLayout = (
  count: number,
  options: DockerLegendOptions = {}
) => {
  if (count <= 0 || (count === 1 && options.hideSingle !== false)) {
    return { hidden: true, showReadings: false, visible: 0, more: 0 };
  }
  const showReadings = count <= 3;
  const visible = options.unfold ? count : Math.min(count, 4);
  return { hidden: false, showReadings, visible, more: Math.max(0, count - visible) };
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

function LegendRow({
  items,
  unfold,
  formatReading
}: {
  items: readonly DockerSeriesItem[];
  unfold: boolean;
  formatReading: (value: number) => string;
}) {
  const [open, setOpen] = useState(false);
  const layout = dockerLegendLayout(items.length, { unfold, hideSingle: true });
  if (layout.hidden) return null;
  const visible = items.slice(0, layout.visible);
  const rest = items.slice(layout.visible);
  return (
    <div className="flex items-center justify-end gap-2 text-[12px]" data-docker-legend="">
      {visible.map((item) => {
        const value = lastFinite(item.points);
        const reading = layout.showReadings && value != null ? formatReading(value) : '';
        return (
          <span key={item.id} className="inline-flex min-w-0 items-center gap-1 text-[var(--color-text-1)]">
            <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: item.color }} />
            <span className="max-w-[140px] truncate" title={item.label}>{item.label}</span>
            {reading ? <span className="shrink-0 tabular-nums text-[var(--color-text-2)]" data-docker-legend-reading="">{reading}</span> : null}
          </span>
        );
      })}
      {rest.length ? (
        <span className="relative">
          <button type="button" className="text-[var(--color-text-2)]" onClick={() => setOpen((value) => !value)}>+{rest.length}</button>
          {open ? (
            <span className="absolute right-0 top-5 z-10 flex w-max max-w-[240px] flex-col gap-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-2 shadow-sm">
              {rest.map((item) => (
                <span key={item.id} className="inline-flex items-center gap-1">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ background: item.color }} />
                  {item.label}
                </span>
              ))}
            </span>
          ) : null}
        </span>
      ) : null}
    </div>
  );
}

function StepLines({
  items,
  countAxis,
  baselineEvenAxis
}: {
  items: readonly DockerSeriesItem[];
  countAxis: boolean;
  baselineEvenAxis: boolean;
}) {
  const option = useMemo(() => {
    const samples = items.flatMap((item) => item.points.flatMap((point) => (
      typeof point.value === 'number' ? [point.value] : []
    )));
    const even = baselineEvenAxis ? baselineEvenAxisBounds(samples, countAxis) : null;
    const laid = even ?? layoutValueAxis({
      samples,
      unit: countAxis ? 'counts' : 'none',
      pinAxisZero: true,
      numericAxis: countAxis
    }) ?? { min: 0, max: 1, interval: countAxis ? 1 : 0.5 };
    return {
      animation: false,
      grid: { left: 36, right: 12, top: 12, bottom: 24 },
      xAxis: {
        type: 'time' as const,
        axisLabel: {
          formatter: (value: number) => {
            const date = new Date(value);
            const pad = (part: number) => String(part).padStart(2, '0');
            return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
          }
        }
      },
      yAxis: {
        type: 'value' as const,
        min: laid.min,
        max: laid.max,
        interval: laid.interval,
        axisLabel: { formatter: (value: number) => String(value) }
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
        data: item.points.map((point) => [point.time * 1000, point.value]),
        lineStyle: { width: 2, color: item.color },
        itemStyle: { color: item.color },
        areaStyle: { color: item.color, opacity: LINE_AREA }
      }))
    };
  }, [baselineEvenAxis, countAxis, items]);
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
  percent = false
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
}) {
  const finite = items.some((item) => item.points.some((point) => typeof point.value === 'number'));
  const chartPhase: CardPhase | 'loading' = phase === 'ready' && !finite ? 'empty' : phase;
  const unit: MetricUnit = countAxis ? 'counts' : percent ? 'percent' : 'none';
  return (
    <section
      className={CARD}
      style={{ height }}
      data-docker-chart={title}
      data-docker-baseline={baselineEvenAxis ? '' : undefined}
      data-docker-kind={kind}
    >
      <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]" data-docker-title="">
        {title}
        <Hint kind={title} lines={hint} />
      </div>
      <LegendRow items={chartPhase === 'ready' ? items : []} unfold={unfoldLegend} formatReading={formatReading} />
      <div className="min-h-0 flex-1">
        {chartPhase === 'ready' && kind === 'line' ? (
          <ThinTimeSeries
            bare
            hideLegend
            axisNumbersOnly={countAxis || percent}
            pinAxisZero
            floorStrokeLiftPx={8}
            padValueAxis={baselineEvenAxis}
            baselineEvenAxis={baselineEvenAxis}
            areaOpacity={LINE_AREA}
            unit={unit}
            title=""
            data={dockerChartRows(items)}
            legends={items.map((item) => ({ label: item.label, color: item.color }))}
            formatReading={formatReading}
            plotHeight={Math.max(120, height - 72)}
            className="flex h-full min-h-0 w-full flex-col"
          />
        ) : chartPhase === 'ready' ? (
          <StepLines items={items} countAxis={countAxis} baselineEvenAxis={baselineEvenAxis} />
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
  hint,
  figure,
  sub,
  points,
  color,
  phase = 'ready',
  emptyText = '暂无数据',
  formatReading,
  onRetry,
  onOpen
}: {
  label: string;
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
}) {
  const finite = points.some((point) => typeof point.value === 'number');
  const allZero = finite && points.every((point) => point.value == null || point.value === 0);
  const item: DockerSeriesItem = { id: label, label, color, points };
  return (
    <ProFocusCard className="h-[168px] w-full" data-docker-focus={label} data-docker-focus-layout="split">
      <div className={proChromeClass.shortcutCopy} data-docker-focus-copy="">
        <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]" data-docker-focus-title="">
          {label}
          <Hint kind={label} lines={hint} />
        </div>
        {phase === 'ready' ? (
          <>
            <div className={proChromeClass.shortcutValue} data-docker-figure="">{figure}</div>
            {sub ? <div className={proChromeClass.shortcutSub} data-docker-sub="">{sub}</div> : null}
            {onOpen ? (
              <button
                type="button"
                className={proChromeClass.jumpBtn}
                data-docker-jump="查看容器"
                onClick={(event) => {
                  event.stopPropagation();
                  onOpen();
                }}
              >
                查看容器
              </button>
            ) : null}
          </>
        ) : null}
      </div>
      <div className={`${proChromeClass.focusChart} h-full min-h-0`}>
        {phase === 'ready' && finite ? (
          <ThinTimeSeries
            bare
            hideLegend
            numericAxis
            pinAxisZero
            floorStrokeLiftPx={8}
            padValueAxis={!allZero}
            areaOpacity={LINE_AREA}
            unit="percent"
            title=""
            data={dockerChartRows([item])}
            legends={[{ label, color }]}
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

export function DockerPie({
  phase,
  running,
  stopped,
  allRunning,
  hint,
  onRetry
}: {
  phase: CardPhase | 'loading';
  running: number | null;
  stopped: number | null;
  allRunning: boolean;
  hint?: readonly ScopeHintLine[];
  onRetry?: () => void;
}) {
  const total = (running ?? 0) + (stopped ?? 0);
  const sweep = total > 0 ? ((running ?? 0) / total) * 360 : 0;
  return (
    <section className={CARD} style={{ height: 280 }} data-docker-pie="" data-docker-chart="容器构成">
      <div className="flex items-center gap-1 text-[14px] font-semibold text-[var(--color-text-1)]" data-docker-title="">
        容器构成
        <Hint kind="容器构成" lines={hint} />
      </div>
      {phase === 'ready' ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3">
          <div
            className="h-32 w-32 rounded-full"
            style={{ background: `conic-gradient(#2f6bff 0deg ${sweep}deg, #c5c8ce ${sweep}deg 360deg)` }}
          />
          <div className="text-[13px] text-[var(--color-text-2)]">
            {allRunning ? '全部运行中' : `运行 ${integerText(running ?? 0)} · 停止 ${integerText(stopped ?? 0)}`}
          </div>
        </div>
      ) : (
        <CardStatus phase={phase} emptyText="暂无数据" onRetry={onRetry} />
      )}
    </section>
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
  dual = false
}: {
  title: string;
  hint?: readonly ScopeHintLine[];
  rows: readonly RankRow[];
  phase?: CardPhase | 'loading';
  emptyText?: string;
  scale: number;
  onRetry?: () => void;
  dual?: boolean;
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
              const amount = (row.primary ?? 0) + (dual ? (row.secondary ?? 0) : 0);
              const width = barWidth(row.stale ? 0 : amount, scale, rows.length === 1);
              return (
                <li key={row.name} className="flex h-7 items-center gap-2 text-[13px]" title={row.name}>
                  <span className="min-w-[200px] max-w-[40%] truncate text-[var(--color-text-1)]">{row.name}</span>
                  <span className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-[var(--color-fill-2)]">
                    <span className="block h-full bg-[var(--color-primary)]" style={{ width: `${width}%` }} />
                  </span>
                  <span className="shrink-0 tabular-nums text-[var(--color-text-2)]">{row.text}</span>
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
