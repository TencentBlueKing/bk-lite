'use client';

import { useMemo } from 'react';
import { ThinTimeSeries } from '../../host/layered/pro-chrome';
import { RankCard, TrendFrame, spanClass, chartOf, pairColorMap } from './board';
import esStyles from '../index.module.scss';
import type { EsRank, EsSeries, EsTrend } from './assemble';
import { plottedNodeIds } from './trend-session';

const peakOf = (line: EsSeries) => line.points.reduce(
  (best, point) => (typeof point.value === 'number' ? Math.max(best, point.value) : best),
  Number.NEGATIVE_INFINITY
);

/** 左趋势、右排行。趋势画峰值最高的节点，排行走共享横条。 */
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
  const shown = useMemo(() => {
    if (trend.legend !== 'node') return trend.series;
    const ranked = [...trend.series]
      .sort((left, right) => peakOf(right) - peakOf(left) || left.id.localeCompare(right.id))
      .map((line) => line.id);
    const ids = new Set(plottedNodeIds(ranked, new Set()));
    return trend.series.filter((line) => ids.has(line.id));
  }, [trend.legend, trend.series]);
  const colors = useMemo(() => pairColorMap(shown, rank.rows), [rank.rows, shown]);
  const chart = chartOf(shown, colors);
  return (
    <div className="grid grid-cols-12 items-stretch gap-4" data-es-pair={trend.id}>
      <div className={`${spanClass('half', width)} flex min-h-0`} data-es-width="1/2">
        <TrendFrame card={trend} onRetry={onRetry} fill>
          {trend.status === 'value' ? (
            <ThinTimeSeries
              bare
              hideLegend={shown.length < 2}
              keepLegend={shown.length > 1}
              className={esStyles.esTrendFill}
              title=""
              unit={trend.metricUnit}
              valueBounds={trend.valueBounds}
              pinAxisZero={trend.metricUnit !== 'percent'}
              data={chart.data}
              legends={chart.legends}
            />
          ) : null}
        </TrendFrame>
      </div>
      <div className={`${spanClass('half', width)} flex min-h-0`} data-es-width="1/2">
        <RankCard card={rank} onRetry={onRetry} colors={colors} fill />
      </div>
    </div>
  );
}
