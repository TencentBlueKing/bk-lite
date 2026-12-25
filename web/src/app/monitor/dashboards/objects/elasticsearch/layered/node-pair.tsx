'use client';

import { useMemo, useState } from 'react';
import KeywordSearch from '@/components/keyword-search';
import { ES_LINE_COLORS } from './palette';
import EsPlot from './line-chart';
import { RankCard, TrendFrame, spanClass } from './board';
import type { EsRank, EsSeries, EsTrend } from './assemble';
import {
  applyNodeTrendClick,
  emptyNodeTrendSession,
  pinNodeTrend,
  plottedNodeIds,
  trendFocusCaption,
  visibleNodeIds
} from './trend-session';

const peakOf = (line: EsSeries) => line.points.reduce(
  (best, point) => (typeof point.value === 'number' ? Math.max(best, point.value) : best),
  Number.NEGATIVE_INFINITY
);

/**
 * 左趋势、右排行。聚焦和钉选只活在这张卡的本次挂载里。
 */
export default function NodePair({
  trend,
  rank,
  onRetry,
  width
}: {
  trend: EsTrend;
  rank: EsRank;
  onRetry: () => void;
  width: number;
}) {
  const [session, setSession] = useState(emptyNodeTrendSession);
  const [toast, setToast] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false);
  const [query, setQuery] = useState('');
  const ranked = useMemo(() => {
    const ids = [...trend.series]
      .sort((left, right) => peakOf(right) - peakOf(left) || left.id.localeCompare(right.id))
      .map((line) => line.id);
    rank.rows.forEach((row) => {
      if (!ids.includes(row.id)) ids.push(row.id);
    });
    return ids;
  }, [rank.rows, trend.series]);
  const plotted = plottedNodeIds(ranked, session.pinned);
  const shownIds = visibleNodeIds(plotted, session.highlight);
  const shown = shownIds.map((id) => {
    const found = trend.series.find((line) => line.id === id);
    const row = rank.rows.find((item) => item.id === id);
    return found ?? {
      id,
      label: row?.label || id,
      fullName: row?.fullName || id,
      points: []
    };
  });
  const focusLabel = session.highlight
    ? (rank.rows.find((row) => row.id === session.highlight)?.label
      || trend.series.find((line) => line.id === session.highlight)?.label
      || session.highlight)
    : null;
  const names = shown.map((line) => line.label).filter((label, index, all) => all.indexOf(label) === index);
  const filtered = names.filter((label) => label.toLowerCase().includes(query.trim().toLowerCase()));
  const reset = () => {
    setSession(emptyNodeTrendSession());
    setToast(null);
    setListOpen(false);
  };
  return (
    <div className="grid grid-cols-12 gap-4" data-es-pair={trend.id}>
      <div className={`${spanClass('half', width)} h-full`} data-es-width="1/2">
        <TrendFrame
          card={trend}
          onRetry={onRetry}
          fill
          extra={trend.status === 'value' ? (
            <div className="ml-auto flex min-w-0 items-center justify-end gap-2">
              {focusLabel ? <span data-es-focus-caption="">{trendFocusCaption(focusLabel)}</span> : null}
              {session.highlight || session.pinned.size ? (
                <button type="button" className="shrink-0 text-[12px] text-[var(--color-primary)]" onClick={reset}>
                  恢复默认 Top5
                </button>
              ) : null}
              {shown.length > 1 ? (
                <div className="relative flex min-w-0 items-center gap-2">
                  <div className="flex min-w-0 gap-2 overflow-hidden">
                    {shown.map((line) => (
                      <span key={line.id} data-es-series-name={line.label} className="max-w-[88px] truncate text-[12px] text-[var(--color-text-2)]" title={line.fullName}>
                        {line.label}
                      </span>
                    ))}
                  </div>
                  <button
                    type="button"
                    className="shrink-0 text-[12px] text-[var(--color-text-2)]"
                    data-es-series-list=""
                    onClick={() => setListOpen((open) => !open)}
                  >
                    系列
                  </button>
                  {listOpen ? (
                    <div className="absolute right-0 z-10 mt-1 w-44 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-2 shadow-sm">
                      <KeywordSearch
                        live
                        size="small"
                        aria-label="搜索节点"
                        placeholder="搜索节点"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        onSearch={setQuery}
                        allowClear
                        className="mb-1 w-full"
                      />
                      <ul className="mb-0 max-h-40 list-none overflow-y-auto p-0">
                        {filtered.map((label) => (
                          <li key={label} data-es-series-name={label} className="truncate py-0.5 text-[12px] text-[var(--color-text-1)]">
                            {label}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}
        >
          {trend.status === 'value' ? (
            <div className="absolute inset-0" data-es-trend-plot="">
              <EsPlot
                input={{
                  series: shown.map((line) => ({
                    name: line.label,
                    points: line.points.map((point) => ({ time: point.time, value: point.value })),
                    color: ES_LINE_COLORS[Math.max(0, trend.series.findIndex((item) => item.id === line.id)) % ES_LINE_COLORS.length]
                  })),
                  unit: trend.metricUnit,
                  curve: trend.curve,
                  kind: 'line',
                  valueBounds: trend.valueBounds,
                  references: trend.references,
                  integerAxis: trend.integerAxis
                }}
              />
            </div>
          ) : null}
          {toast ? <div data-es-trend-toast="" className="relative z-10 text-[12px] text-[var(--color-warning)]">{toast}</div> : null}
        </TrendFrame>
      </div>
      <div className={`${spanClass('half', width)} h-full`} data-es-width="1/2">
        <RankCard
          card={rank}
          onRetry={onRetry}
          fill
          onPick={(id) => {
            setSession((current) => applyNodeTrendClick(current, id).session);
            setToast(null);
          }}
          onPin={(id) => {
            const next = pinNodeTrend(session, id, ranked);
            setToast(next.toast);
            setSession(next.session);
          }}
          isPinned={(id) => session.pinned.has(id)}
          rowState={(id) => {
            if (session.highlight === id) return 'highlight';
            if (session.pinned.has(id)) return 'pinned';
            return undefined;
          }}
        />
      </div>
    </div>
  );
}
