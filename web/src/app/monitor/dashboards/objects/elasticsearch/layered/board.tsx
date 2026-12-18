'use client';

import type { ReactNode } from 'react';
import type { ChartData } from '@/app/monitor/types';
import { HorizontalBarPanel, TitleWithGuide } from '../../../shared/widgets';
import { mergeChartSeries } from '../../../shared/utils/chart-data';
import { ProFocusCard, proChromeClass } from '../../host/layered/focus-card';
import { ALERT_KPI_HINT_LINES, ProInfoHint } from '../../host/layered/alert-event-hint';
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

function CardState({
  status,
  emptyText,
  onRetry
}: {
  status: EsKpi['status'];
  emptyText?: string;
  onRetry?: () => void;
}) {
  if (status === 'loading') {
    return <div className="flex flex-1 items-center justify-center text-[13px] text-[var(--color-text-3)]">加载中</div>;
  }
  if (status === 'error') {
    return (
      <div className="flex flex-1 items-center justify-center gap-2 text-[13px] text-[var(--color-text-3)]">
        <span>加载失败</span>
        {onRetry ? (
          <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button>
        ) : null}
      </div>
    );
  }
  if (status === 'empty') {
    return (
      <div className="flex flex-1 items-center justify-center px-2 text-center text-[13px] text-[var(--color-text-3)]">
        {emptyText || '暂无数据'}
      </div>
    );
  }
  return null;
}

export function KpiCard({
  card,
  onOpenAlerts,
  onRetry,
  split = false
}: {
  card: EsKpi;
  onOpenAlerts: () => void;
  onRetry: () => void;
  /** 最忙节点：节点名在左，数字在右。 */
  split?: boolean;
}) {
  const body = (
    <>
      <div className={split
        ? 'flex min-w-0 items-center gap-1 text-[12px] font-normal leading-4 text-[var(--color-text-3)]'
        : `${proChromeClass.kpiLabel} inline-flex max-w-full items-center gap-1 !overflow-visible`}>
        <span className="min-w-0 truncate">{card.title}</span>
        {card.id === 'alerts' ? (
          <ProInfoHint kind="alert" lines={ALERT_KPI_HINT_LINES} />
        ) : (
          <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        )}
      </div>
      <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
      {card.status === 'value' ? (
        split ? (
          <div className="mt-1 flex w-full min-w-0 items-baseline justify-between gap-3">
            <span className="min-w-0 truncate text-[13px] font-medium leading-5 text-[var(--color-text-1)]" data-es-kpi-note="">
              {card.note || '—'}
            </span>
            <span className="inline-flex shrink-0 items-baseline gap-1">
              <span
                className={`${proChromeClass.kpiValue} !mt-0`}
                style={card.tone ? { color: TONE_COLOR[card.tone] } : undefined}
                data-es-kpi-value={card.value}
              >
                {card.value}
              </span>
              {card.unit ? (
                <span className={proChromeClass.kpiAside} data-es-kpi-unit={card.unit}>{card.unit}</span>
              ) : null}
            </span>
          </div>
        ) : (
          <>
            <div className={card.unit ? proChromeClass.kpiValueRow : undefined}>
              <div
                className={proChromeClass.kpiValue}
                style={card.tone ? { color: TONE_COLOR[card.tone] } : undefined}
                data-es-kpi-value={card.value}
              >
                {card.value}
              </div>
              {card.unit ? (
                <div className={proChromeClass.kpiAside} data-es-kpi-unit={card.unit}>{card.unit}</div>
              ) : null}
            </div>
            {card.note ? (
              <div className="truncate text-[13px] font-medium leading-5 text-[var(--color-text-1)]" data-es-kpi-note="">{card.note}</div>
            ) : null}
          </>
        )
      ) : null}
    </>
  );
  if (card.opensAlerts) {
    return (
      <button
        type="button"
        className={proChromeClass.kpiCard}
        data-es-card={card.id}
        data-es-card-state={card.status}
        onClick={onOpenAlerts}
      >
        {body}
      </button>
    );
  }
  return (
    <section
      className={proChromeClass.kpiCard}
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      {body}
    </section>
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
        <div className="flex min-w-0 items-center gap-1 text-[12px] leading-4 text-[var(--color-text-3)]">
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
          <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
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
        placeholder={waiting ? <CardState status={card.status} onRetry={onRetry} /> : undefined}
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
    <section
      className={`flex min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 ${fill ? 'h-full w-full' : ''}`}
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      <div className="flex h-5 min-w-0 items-center gap-2">
        <span className={`truncate ${esStyles.cardTitle}`}>{card.title}</span>
        <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        {extra}
      </div>
      <div className={fill ? 'relative mt-1 min-h-[156px] flex-1' : 'relative mt-1'}>
        <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
        {children}
        {card.status === 'value' && card.zeroOverlay ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-[13px] text-[var(--color-text-3)]">
            {card.zeroOverlay}
          </div>
        ) : null}
      </div>
    </section>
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

export function spanClass(kind: 'quarter' | 'third' | 'half' | 'full', width: number): string {
  if (kind === 'half') {
    if (width > 0 && width < 720) return 'col-span-12';
    return 'col-span-6';
  }
  if (width > 0 && width < 1024) return 'col-span-12';
  if (width > 0 && width < 1280) {
    if (kind === 'quarter') return 'col-span-6';
    return 'col-span-12';
  }
  if (kind === 'quarter') return 'col-span-3';
  if (kind === 'third') return 'col-span-4';
  return 'col-span-12';
}
