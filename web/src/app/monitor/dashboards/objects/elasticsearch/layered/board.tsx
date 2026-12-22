'use client';

import type { ReactNode } from 'react';
import type { ChartData } from '@/app/monitor/types';
import { HorizontalBarPanel, TitleWithGuide } from '../../../shared/widgets';
import { mergeChartSeries } from '../../../shared/utils/chart-data';
import { ProFocusCard, proChromeClass } from '../../host/layered/focus-card';
import { ProInfoHint } from '../../host/layered/alert-event-hint';
import { ProCardStatus } from '../../host/layered/pro-card-status';
import { ProTrendFrame } from '../../host/layered/pro-trend-frame';
export { proChartSpan as spanClass } from '../../host/layered/pro-chart-span';
import { ThinTimeSeries } from '../../host/layered/pro-chrome';
import EsPlot from './line-chart';
import esStyles from '../index.module.scss';
import { ES_LINE_COLORS } from './palette';
import {
  type EsFocus,
  type EsKpi,
  type EsRank,
  type EsSeries,
  type EsTone,
  type EsTrend
} from './assemble';

const TONE_COLOR: Record<EsTone, string> = {
  success: 'var(--color-success)',
  warning: 'var(--color-warning)',
  fail: 'var(--color-fail)'
};

export const seriesColor = (index: number) => ES_LINE_COLORS[index % ES_LINE_COLORS.length];

/** 折线和排行按节点 id 共用一套颜色。先按折线顺序，排行里多出来的节点接在后面。 */
export const pairColorMap = (series: readonly EsSeries[], rows: readonly { id: string }[]) => {
  const map = new Map<string, string>();
  series.forEach((line, index) => {
    map.set(line.id, seriesColor(index));
  });
  let extra = series.length;
  rows.forEach((row) => {
    if (map.has(row.id)) return;
    map.set(row.id, seriesColor(extra));
    extra += 1;
  });
  return map;
};

export const chartOf = (series: readonly EsSeries[], colors?: ReadonlyMap<string, string>) => ({
  data: mergeChartSeries(series.map((line) => ({
    key: line.id,
    label: line.label,
    data: line.points.flatMap((point): ChartData[] => (
      typeof point.value === 'number' ? [{ time: point.time, value1: point.value }] : []
    ))
  }))),
  legends: series.map((line, index) => {
    const color = colors?.get(line.id) ?? seriesColor(index);
    return {
      label: line.label,
      color,
      labelColor: color
    };
  })
});

export function EsHintIcon({ title, body, kind }: { title: string; body: string; kind: string }) {
  return (
    <ProInfoHint
      kind={kind}
      label={`${title} ${body}`}
      content={(
        <div className="max-w-[380px] text-[13px] font-normal leading-[1.55] text-[var(--color-text-2)]">
          <div className="font-semibold text-[var(--color-text-1)]">{title}</div>
          <div className="mt-1 whitespace-pre-line">{body}</div>
        </div>
      )}
    />
  );
}

export function FocusCard({
  card,
  onOpen,
  onRetry
}: {
  card: EsFocus;
  onOpen: (target: EsFocus['target']) => void;
  onRetry: () => void;
}) {
  return (
    <ProFocusCard className="min-h-[168px]">
      <div
        className={`${proChromeClass.shortcutCopy} overflow-hidden`}
        style={{
          flex: '0 0 42%',
          width: '42%',
          maxWidth: '42%',
          ...(card.id === 'blocked' ? { gap: 2 } : {})
        }}
        data-es-card={card.id}
        data-es-card-state={card.status}
      >
        <div className={proChromeClass.quietTitle}>
          <span className="truncate">{card.title}</span>
          <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        </div>
        {card.status === 'value' ? (
          <>
            {card.id === 'blocked' ? (
              card.readings.map((reading, index) => {
                const color = ES_LINE_COLORS[index % ES_LINE_COLORS.length];
                return (
                  <div
                    key={reading.text}
                    className="flex min-w-0 max-w-full flex-col"
                    data-es-focus-reading=""
                    data-es-focus-color={color}
                  >
                    <span className="whitespace-nowrap" style={{ color }}>{reading.text}</span>
                    {reading.node ? (
                      <span
                        className={`${proChromeClass.shortcutMain} max-w-full whitespace-nowrap leading-4`}
                        data-es-focus-node={reading.node}
                      >{reading.node}</span>
                    ) : null}
                  </div>
                );
              })
            ) : (
              <>
                {card.node ? (
                  <div
                    className={`${proChromeClass.shortcutMain} min-h-5 max-w-full whitespace-nowrap`}
                    data-es-focus-node={card.node}
                  >
                    {card.node}
                  </div>
                ) : null}
                {card.primary ? (
                  <div
                    className="inline-flex items-baseline gap-1"
                    data-es-focus-primary=""
                  >
                    <span
                      className={proChromeClass.shortcutValue}
                      style={card.tone ? { color: TONE_COLOR[card.tone] } : undefined}
                    >
                      <span className="whitespace-nowrap">{card.primary}</span>
                    </span>
                    {card.id === 'pressure' ? (
                      <span className="text-[12px] font-normal text-[var(--color-text-3)]" data-es-focus-unit="">%</span>
                    ) : null}
                  </div>
                ) : null}
                {card.readings.map((reading) => (
                  <div
                    key={reading.text}
                    className={proChromeClass.shortcutSub}
                    data-es-focus-reading=""
                  >
                    <span className="whitespace-nowrap">{reading.text}</span>
                  </div>
                ))}
              </>
            )}
            <button
              type="button"
              className={proChromeClass.jumpBtn}
              style={{ marginTop: 'auto' }}
              data-es-jump={card.target}
              onClick={() => onOpen(card.target)}
            >
              {card.action}
            </button>
          </>
        ) : (
          <ProCardStatus status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
        )}
      </div>
      <div className={proChromeClass.focusChart}>
        {card.status === 'value' && card.series.length ? (
          <EsPlot
            input={{
              series: card.series.map((line) => ({
                name: line.label,
                points: line.points.map((point) => ({ time: point.time, value: point.value }))
              })),
              unit: card.metricUnit,
              curve: card.curve,
              kind: 'line',
              valueBounds: card.valueBounds,
              references: card.references,
              integerAxis: card.integerAxis,
              focusAxis: true
            }}
          />
        ) : null}
      </div>
    </ProFocusCard>
  );
}

const rankItems = (card: EsRank, colors?: ReadonlyMap<string, string>) => {
  const peak = card.rows.reduce((max, row) => Math.max(max, row.value ?? 0), 0);
  return card.rows.map((row, index) => {
    const color = colors?.get(row.id) ?? seriesColor(index);
    return {
      label: row.label,
      value: row.stale || row.value == null ? 0 : row.value,
      display: row.stale ? row.text : `${row.text}${card.unit ? ` ${card.unit}` : ''}`,
      color,
      labelColor: color,
      max: Math.max(peak, card.full, 1)
    };
  });
};

export function RankCard({
  card,
  onRetry,
  colors,
  fill = false,
  onPick,
  onPin,
  isPinned,
  rowState
}: {
  card: EsRank;
  onRetry: () => void;
  colors?: ReadonlyMap<string, string>;
  fill?: boolean;
  onPick?: (id: string) => void;
  onPin?: (id: string) => void;
  isPinned?: (id: string) => boolean;
  rowState?: (id: string) => 'highlight' | 'pinned' | undefined;
}) {
  const waiting = card.status === 'loading' || card.status === 'error';
  if (onPick || onPin) {
    return (
      <section
        className={`flex min-h-[280px] min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 ${fill ? 'h-full w-full' : 'h-[280px]'}`}
        data-es-card={card.id}
        data-es-card-state={card.status}
      >
        <div className="flex h-5 min-w-0 items-center gap-1">
          <span className="truncate text-[14px] font-semibold text-[var(--color-text-1)]">{card.title}</span>
          <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        </div>
        {waiting || card.status === 'empty' ? (
          <ProCardStatus status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
        ) : (
          <ul className="mt-2 mb-0 min-h-0 flex-1 list-none overflow-y-auto p-0">
            {card.rows.map((row, index) => {
              const state = rowState?.(row.id);
              const color = colors?.get(row.id) ?? seriesColor(index);
              const peak = Math.max(card.full, 1);
              const ratio = row.stale || row.value == null || row.value <= 0 ? 0 : Math.min(1, row.value / peak);
              return (
                <li key={row.id}>
                  <div className={`grid h-7 items-center gap-2 ${onPin ? 'grid-cols-[auto_minmax(0,34%)_minmax(0,1fr)_auto]' : 'grid-cols-[minmax(0,34%)_minmax(0,1fr)_auto]'}`}>
                    {onPin ? (
                      <button
                        type="button"
                        aria-label={`钉选 ${row.fullName}`}
                        aria-pressed={isPinned?.(row.id) ? 'true' : 'false'}
                        data-es-rank-pin={row.id}
                        className="border-0 bg-transparent p-0 text-[12px] text-[var(--color-text-3)]"
                        onClick={() => onPin(row.id)}
                      >
                        {isPinned?.(row.id) ? '已钉' : '钉'}
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="contents"
                      data-es-rank-row={row.id}
                      data-es-rank-state={state || ''}
                      title={row.fullName}
                      onClick={onPick ? () => onPick(row.id) : undefined}
                    >
                      <span className={`truncate text-left text-[12px] ${state === 'highlight' ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'}`}>
                        {row.label}
                      </span>
                      <span className="h-1.5 overflow-hidden rounded-full bg-[var(--color-fill-2)]">
                        <span className="block h-full rounded-full" style={{ width: `${ratio * 100}%`, background: color }} />
                      </span>
                      <span className="shrink-0 whitespace-nowrap text-right text-[12px] tabular-nums text-[var(--color-text-1)]" data-es-rank-value="">
                        {row.text}
                        {!row.stale && card.unit ? (
                          <span className="ml-0.5 text-[var(--color-text-3)]" data-es-rank-unit={card.unit}>{card.unit}</span>
                        ) : null}
                      </span>
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    );
  }
  return (
    <div className={fill ? 'flex h-full min-h-0 w-full' : undefined} data-es-card={card.id} data-es-card-state={card.status}>
      <HorizontalBarPanel
        styles={esStyles}
        className={`${esStyles.esRank}${fill ? ' h-full w-full' : ''}`}
        title={(
          <TitleWithGuide
            styles={esStyles}
            title={card.title}
            items={[{ label: card.hint.title, detail: card.hint.body }]}
            className={esStyles.panelTitleWithGuide}
          />
        )}
        items={card.status === 'value' ? rankItems(card, colors) : []}
        isEmpty={card.status === 'empty' || (card.status === 'value' && card.rows.length === 0)}
        emptyDescription={card.emptyText || '暂无数据'}
        placeholder={waiting ? <ProCardStatus status={card.status} onRetry={onRetry} /> : undefined}
      />
    </div>
  );
}

export function TrendFrame({
  card,
  onRetry,
  extra,
  children,
  fill = false
}: {
  card: EsTrend;
  onRetry: () => void;
  extra?: ReactNode;
  children?: ReactNode;
  /** 和右侧排行拉成一样高，图区吃满剩余高度。 */
  fill?: boolean;
}) {
  return (
    <ProTrendFrame
      title={card.title}
      titleClassName={esStyles.cardTitle}
      hint={<EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />}
      extra={extra}
      fill={fill}
      status={card.status}
      emptyText={card.emptyText}
      onRetry={onRetry}
      overlay={card.zeroOverlay}
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      {children}
    </ProTrendFrame>
  );
}

/** 最忙节点：左侧读数，右侧只画这个节点的折线。节点名在折线维度里，不再另起一行。 */
export function BusiestNodeCard({ card, trend }: { card: EsKpi; trend?: EsTrend }) {
  const line = card.spark;
  const series = line ? [line] : [];
  const colorIndex = line && trend ? Math.max(0, trend.series.findIndex((item) => item.id === line.id)) : 0;
  const chart = chartOf(series, line ? new Map([[line.id, seriesColor(colorIndex)]]) : undefined);
  const unit = card.sparkUnit ?? trend?.metricUnit;
  const tone = card.tone ? TONE_COLOR[card.tone] : undefined;
  return (
    <ProFocusCard className="min-h-[132px]" data-es-card={card.id} data-es-card-state={card.status}>
      <div className={`${proChromeClass.shortcutCopy} !w-auto !max-w-none shrink-0`}>
        <div className={`${proChromeClass.quietTitle} !min-w-max`}>
          <span className="whitespace-nowrap">{card.title}</span>
          <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        </div>
        {card.status === 'value' ? (
          <span className="inline-flex items-baseline gap-1">
            <span className={`${proChromeClass.shortcutValue} !mt-0`} style={tone ? { color: tone } : undefined}>
              {card.value}
            </span>
            {card.unit ? <span className="text-[12px] font-normal text-[var(--color-text-3)]">{card.unit}</span> : null}
          </span>
        ) : (
          <ProCardStatus status={card.status} emptyText={card.emptyText} />
        )}
      </div>
      <div className={proChromeClass.focusChart}>
        {card.status === 'value' && line && unit ? (
          <ThinTimeSeries
            bare
            hideLegend
            numericAxis={unit === 'percent'}
            className="min-w-0"
            title=""
            unit={unit}
            valueBounds={card.sparkBounds ?? trend?.valueBounds}
            pinAxisZero={unit !== 'percent'}
            data={chart.data}
            legends={chart.legends}
          />
        ) : null}
      </div>
    </ProFocusCard>
  );
}

export function TrendCard({ card, onRetry }: { card: EsTrend; onRetry: () => void }) {
  const showNames = card.legend === 'fixed' && card.series.length > 1;
  return (
    <TrendFrame
      card={card}
      onRetry={onRetry}
      fill
      extra={showNames ? (
        <div className="ml-auto flex min-w-0 flex-wrap justify-end gap-2 text-[12px] text-[var(--color-text-2)]">
          {card.series.map((line) => (
            <span key={line.id} data-es-series-name={line.label}>{line.label}</span>
          ))}
        </div>
      ) : null}
    >
      {card.status === 'value' ? (
        <div className="absolute inset-0" data-es-trend-plot="">
          <EsPlot
            input={{
              series: card.series.map((line) => ({
                name: line.label,
                points: line.points.map((point) => ({ time: point.time, value: point.value }))
              })),
              unit: card.metricUnit,
              curve: card.curve,
              kind: card.kind,
              stacked: card.stacked,
              valueBounds: card.valueBounds,
              references: card.references,
              integerAxis: card.integerAxis
            }}
          />
        </div>
      ) : null}
    </TrendFrame>
  );
}
