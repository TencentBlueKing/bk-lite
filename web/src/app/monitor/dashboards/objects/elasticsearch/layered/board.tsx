'use client';

import type { ReactNode } from 'react';
import { ProFocusCard, proChromeClass } from '../../host/layered/focus-card';
import { ProInfoHint } from '../../host/layered/alert-event-hint';
import EsPlot from './line-chart';
import {
  type EsFocus,
  type EsKpi,
  type EsRank,
  type EsRankRow,
  type EsTone,
  type EsTrend
} from './assemble';

const TONE_COLOR: Record<EsTone, string> = {
  success: 'var(--color-success)',
  warning: 'var(--color-warning)',
  fail: 'var(--color-fail)'
};

const DOT_COLOR = {
  green: 'var(--color-success)',
  yellow: 'var(--color-warning)',
  red: 'var(--color-fail)'
} as const;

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
  height = 80
}: {
  card: EsKpi;
  onOpenAlerts: () => void;
  onRetry: () => void;
  height?: number;
}) {
  return (
    <section
      className="flex w-full min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-left"
      style={{ height }}
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      <div className="flex h-5 min-w-0 items-center gap-1">
        <span className={`truncate ${proChromeClass.kpiLabel}`}>{card.title}</span>
        <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
      </div>
      <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
      {card.status === 'value' ? (
        <button
          type="button"
          className="mt-1 min-w-0 border-0 bg-transparent p-0 text-left"
          onClick={card.opensAlerts ? onOpenAlerts : undefined}
        >
          <div className={proChromeClass.kpiValueRow}>
            <div
              className={proChromeClass.kpiValue}
              style={card.tone ? { color: TONE_COLOR[card.tone] } : undefined}
              data-es-kpi-value={card.value}
            >
              {card.dot ? (
                <span
                  aria-hidden
                  className="mr-2 inline-block h-2.5 w-2.5 rounded-full align-middle"
                  style={{ background: DOT_COLOR[card.dot] }}
                />
              ) : null}
              {card.value}
            </div>
            {card.unit ? (
              <span className="shrink-0 text-[12px] leading-4 text-[var(--color-text-3)]" data-es-kpi-unit={card.unit}>
                {card.unit}
              </span>
            ) : null}
          </div>
          {card.note ? (
            <div className="truncate text-[12px] leading-4 text-[var(--color-text-3)]" data-es-kpi-note="">
              {card.note}
            </div>
          ) : null}
        </button>
      ) : null}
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
        style={{
          flex: '0 0 42%',
          width: '42%',
          maxWidth: '42%',
          ...(card.id === 'blocked' ? { gap: 2 } : {})
        }}
        data-es-card={card.id}
        data-es-card-state={card.status}
      >
        <div className="flex min-w-0 items-center gap-1 text-[12px] leading-4 text-[var(--color-text-3)]">
          <span className="truncate">{card.title}</span>
          <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
          {card.id === 'pressure' ? (
            <span className="shrink-0 text-[11px] font-normal text-[var(--color-text-4)]" data-es-focus-unit="">(%)</span>
          ) : null}
        </div>
        {card.status === 'value' ? (
          <>
            {card.id === 'blocked' ? (
              card.readings.map((reading) => (
                <div
                  key={reading.text}
                  className="flex min-w-0 max-w-full flex-col"
                  data-es-focus-reading=""
                >
                  <span className="whitespace-nowrap text-[13px] font-semibold leading-4 text-[var(--color-text-1)]">{reading.text}</span>
                  {reading.node ? (
                    <span
                      className={`${proChromeClass.shortcutMain} max-w-full whitespace-nowrap leading-4`}
                      data-es-focus-node={reading.node}
                    >{reading.node}</span>
                  ) : null}
                </div>
              ))
            ) : (
              <>
                <div
                  className={`${proChromeClass.shortcutMain} min-h-5 max-w-full whitespace-nowrap`}
                  data-es-focus-node={card.node || ''}
                >
                  {card.node || '\u00a0'}
                </div>
                {card.primary ? (
                  <div
                    className={proChromeClass.shortcutValue}
                    style={card.tone ? { color: TONE_COLOR[card.tone] } : undefined}
                    data-es-focus-primary=""
                  >
                    <span className="whitespace-nowrap">{card.primary}</span>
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
          <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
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

function barWidth(row: EsRankRow, card: EsRank): string {
  if (row.stale || row.value == null || row.value <= 0 || card.full <= 0) return '0%';
  const ratio = Math.min(1, row.value / card.full);
  const width = card.single ? ratio * 0.6 : ratio;
  return `${Math.max(0, width * 100)}%`;
}

export function RankCard({
  card,
  onRetry,
  onPick,
  onPin,
  isPinned,
  rowState
}: {
  card: EsRank;
  onRetry: () => void;
  onPick?: (id: string) => void;
  onPin?: (id: string) => void;
  isPinned?: (id: string) => boolean;
  rowState?: (id: string) => 'highlight' | 'pinned' | undefined;
}) {
  return (
    <section
      className="flex h-[280px] min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2"
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      <div className="flex h-5 min-w-0 items-center gap-1">
        <span className="truncate text-[14px] font-semibold text-[var(--color-text-1)]">{card.title}</span>
        <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
      </div>
      <CardState status={card.status} emptyText={card.emptyText} onRetry={onRetry} />
      {card.status === 'value' ? (
        <ul className="mt-2 mb-0 min-h-0 flex-1 list-none overflow-y-auto p-0">
          {card.rows.map((row) => {
            const state = rowState?.(row.id);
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
                    title={row.stale
                      ? `${row.fullName} 最近读数 ${row.sourceClock}`
                      : `${row.fullName} ${row.text} ${card.unit}`}
                    onClick={onPick ? () => onPick(row.id) : undefined}
                  >
                    <span className={`truncate text-left text-[12px] ${row.stale ? 'text-[var(--color-text-4)]' : state === 'highlight' ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'}`}>
                      {row.label}
                    </span>
                    <span className="h-1.5 overflow-hidden rounded-full bg-[var(--color-fill-2)]">
                      <span
                        className="block h-full rounded-full bg-[var(--color-primary)]"
                        style={{ width: barWidth(row, card), background: row.tone ? TONE_COLOR[row.tone] : undefined }}
                      />
                    </span>
                    <span className={`shrink-0 whitespace-nowrap text-right text-[12px] tabular-nums ${row.stale ? 'text-[var(--color-text-4)]' : 'text-[var(--color-text-1)]'}`} data-es-rank-value="">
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
      ) : null}
      {card.status === 'value' && card.allZero ? <div className="text-[12px] text-[var(--color-text-3)]">各节点均为 0</div> : null}
    </section>
  );
}

export function TrendFrame({
  card,
  onRetry,
  extra,
  children
}: {
  card: EsTrend;
  onRetry: () => void;
  extra?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <section
      className="flex h-[280px] min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2"
      data-es-card={card.id}
      data-es-card-state={card.status}
    >
      <div className="flex h-5 min-w-0 items-center gap-2">
        <span className="truncate text-[14px] font-semibold text-[var(--color-text-1)]">{card.title}</span>
        <EsHintIcon title={card.hint.title} body={card.hint.body} kind={`es-${card.id}`} />
        {extra}
      </div>
      <div className="relative min-h-0 flex-1">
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
  const showNames = card.legend === 'fixed' && card.series.length > 1;
  return (
    <TrendFrame
      card={card}
      onRetry={onRetry}
      extra={showNames ? (
        <div className="ml-auto flex min-w-0 flex-wrap justify-end gap-2 text-[12px] text-[var(--color-text-2)]">
          {card.series.map((line) => (
            <span key={line.id} data-es-series-name={line.label}>{line.label}</span>
          ))}
        </div>
      ) : null}
    >
      {card.status === 'value' ? (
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
      ) : null}
    </TrendFrame>
  );
}

export function spanClass(kind: 'quarter' | 'third' | 'half' | 'full', width: number): string {
  if (width > 0 && width < 1024) return 'col-span-12';
  if (width > 0 && width < 1280) {
    if (kind === 'quarter') return 'col-span-6';
    return 'col-span-12';
  }
  if (kind === 'quarter') return 'col-span-3';
  if (kind === 'third') return 'col-span-4';
  if (kind === 'half') return 'col-span-6';
  return 'col-span-12';
}
