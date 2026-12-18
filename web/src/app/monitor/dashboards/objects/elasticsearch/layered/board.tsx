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
        style={card.id === 'blocked' ? { gap: 2 } : undefined}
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
                    <span className={`${proChromeClass.shortcutSub} whitespace-nowrap`} style={{ color }}>{reading.text}</span>
                  </div>
                );
              })
            ) : (
              <>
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
          <ThinTimeSeries
            bare
            numericAxis={card.metricUnit === 'percent'}
            hideLegend
            className={proChromeClass.focusChart}
            title=""
            unit={card.metricUnit}
            valueBounds={card.valueBounds}
            {...chartOf(card.series)}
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
  fill = false
}: {
  card: EsRank;
  onRetry: () => void;
  colors?: ReadonlyMap<string, string>;
  fill?: boolean;
}) {
  const waiting = card.status === 'loading' || card.status === 'error';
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
  const chart = chartOf(card.series);
  const multi = card.legend !== 'hidden' && card.series.length > 1;
  return (
    <TrendFrame card={card} onRetry={onRetry}>
      {card.status === 'value' ? (
        <ThinTimeSeries
          bare
          hideLegend={!multi}
          keepLegend={multi}
          className="min-w-0"
          title=""
          unit={card.metricUnit}
          valueBounds={card.valueBounds}
          pinAxisZero={card.metricUnit !== 'percent'}
          data={chart.data}
          legends={chart.legends}
        />
      ) : null}
    </TrendFrame>
  );
}
