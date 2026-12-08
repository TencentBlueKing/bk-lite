'use client';

import { useState, type ReactNode } from 'react';
import { message } from 'antd';
import type { ScopeHintLine } from '../../host/layered/alert-event-hint';
import { DockerChartCard, DockerRankCard, dockerSeriesColor } from './docker-card';
import type { NamedSeries } from './samples';
import {
  applyContainerTrendClick,
  emptyContainerTrendSession,
  pinContainerTrend,
  toggleTrendVisibility,
  visibleTrendNames
} from './trend-session';
import type { CardPhase, RankRow } from './view';

const Half = ({ children }: { children: ReactNode }) => (
  <div className="min-w-0" data-docker-width="1/2">{children}</div>
);

/**
 * 左趋势 + 右排行。钉选和高亮只活在这张卡的本次挂载里，切签卸载即清。
 */
export default function DockerResourcePair({
  chartTitle,
  rankTitle,
  hint,
  series,
  rows,
  selectNames,
  rankNames,
  formatReading,
  chartPhase,
  rankPhase,
  scale,
  onRetry,
  percent = false,
  dual = false
}: {
  chartTitle: string;
  rankTitle: string;
  hint?: readonly ScopeHintLine[];
  series: readonly NamedSeries[];
  rows: readonly RankRow[];
  selectNames: (pinned: ReadonlySet<string>) => readonly string[];
  rankNames: () => readonly string[];
  formatReading: (value: number) => string;
  chartPhase: CardPhase | 'loading';
  rankPhase: CardPhase | 'loading';
  scale: number;
  onRetry: () => void;
  percent?: boolean;
  dual?: boolean;
}) {
  const [session, setSession] = useState(emptyContainerTrendSession);
  const plotted = chartPhase === 'loading' ? [] : selectNames(session.pinned);
  const focusName = chartPhase === 'loading' ? null : session.highlight;
  const shown = visibleTrendNames(plotted, focusName);
  const lines = shown.map((name) => ({
    id: name,
    label: name,
    color: dockerSeriesColor(Math.max(0, plotted.indexOf(name))),
    points: series.find((item) => item.name === name)?.points ?? []
  }));
  const rankedFor = (name: string) => {
    const ranked = rankNames();
    if (!ranked.includes(name) && !session.pinned.has(name)) return null;
    return ranked;
  };
  const pick = (name: string) => {
    if (!rankedFor(name)) return;
    setSession(applyContainerTrendClick(session, name).session);
  };
  const pin = (name: string) => {
    const ranked = rankedFor(name);
    if (!ranked) return;
    const next = pinContainerTrend(session, name, ranked);
    if (next.toast) {
      message.warning(next.toast);
      return;
    }
    setSession(next.session);
  };
  return (
    <>
      <Half>
        <DockerChartCard
          title={chartTitle}
          hint={hint}
          items={lines}
          formatReading={formatReading}
          phase={chartPhase}
          emptyText="暂无数据"
          onRetry={onRetry}
          percent={percent}
          baselineEvenAxis
          focusName={focusName}
          hiddenNames={session.hidden}
          onToggleSeries={(name) => setSession((current) => toggleTrendVisibility(current, name))}
          onRestoreDefault={() => setSession(emptyContainerTrendSession())}
        />
      </Half>
      <Half>
        <DockerRankCard
          title={rankTitle}
          hint={hint}
          rows={rows}
          phase={rankPhase}
          scale={scale}
          dual={dual}
          onRetry={onRetry}
          onPick={pick}
          onPin={pin}
          isPinned={(name) => session.pinned.has(name)}
          rowState={(name) => {
            if (session.highlight === name) return 'highlight';
            if (session.pinned.has(name)) return 'pinned';
            return undefined;
          }}
        />
      </Half>
    </>
  );
}
