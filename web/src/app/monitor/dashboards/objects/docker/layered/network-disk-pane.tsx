'use client';

import type { ReactNode } from 'react';
import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import { DockerChartCard, DockerRankCard, dockerSeriesColor } from './docker-card';
import type { DockerSeriesItem } from './docker-card';
import type { NamedSeries } from './samples';
import {
  plottedCpuNames,
  rateText,
  type CardPhase,
  type DockerProView,
  type RankRow
} from './view';

const rankScale = (rows: readonly RankRow[]) => (
  rows.reduce((max, row) => Math.max(max, row.primary ?? 0, row.secondary ?? 0), 0)
);

const linesOf = (series: readonly NamedSeries[], names: readonly string[]): DockerSeriesItem[] => (
  names.map((name, index) => ({
    id: name,
    label: name,
    color: dockerSeriesColor(index),
    points: series.find((item) => item.name === name)?.points ?? []
  }))
);

const rankPhaseOf = (
  loading: boolean,
  chart: CardPhase,
  rows: readonly RankRow[]
): CardPhase | 'loading' => {
  if (loading) return 'loading';
  if (rows.some((row) => !row.stale)) return 'ready';
  return chart === 'error' ? 'error' : 'empty';
};

const Half = ({ children }: { children: ReactNode }) => (
  <div className="min-w-0" data-docker-width="1/2">{children}</div>
);

export default function DockerNetworkDiskPane({
  phase,
  view,
  onRetry
}: {
  phase: 'loading' | 'ready';
  view: DockerProView | null;
  onRetry: () => void;
}) {
  const loading = phase !== 'ready' || !view;
  const netLines = loading ? [] : linesOf(view.netTotalSeries, plottedCpuNames(view.netTotalSeries, new Set()));
  const diskLines = loading ? [] : linesOf(view.diskTotalSeries, plottedCpuNames(view.diskTotalSeries, new Set()));
  const netRank = loading ? [] : view.netRank;
  const diskRank = loading ? [] : view.diskRank;
  return (
    <div className="flex flex-col gap-4" data-docker-network-disk="">
      <ProSection title="网络">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <Half>
            <DockerChartCard
              title="容器网络收发趋势"
              hint={DOCKER_HINTS.netRank}
              items={netLines}
              formatReading={rateText}
              phase={loading ? 'loading' : view.netTotalPhase}
              emptyText="暂无数据"
              onRetry={onRetry}
              baselineEvenAxis
              unfoldLegend
            />
          </Half>
          <Half>
            <DockerRankCard
              title="网络收发排行"
              hint={DOCKER_HINTS.netRank}
              rows={netRank}
              phase={rankPhaseOf(loading, view?.netTotalPhase ?? 'empty', netRank)}
              scale={rankScale(netRank)}
              dual
              onRetry={onRetry}
            />
          </Half>
        </div>
      </ProSection>
      <ProSection title="磁盘">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <Half>
            <DockerChartCard
              title="容器磁盘读写趋势"
              hint={DOCKER_HINTS.diskRank}
              items={diskLines}
              formatReading={rateText}
              phase={loading ? 'loading' : view.diskTotalPhase}
              emptyText="暂无数据"
              onRetry={onRetry}
              baselineEvenAxis
              unfoldLegend
            />
          </Half>
          <Half>
            <DockerRankCard
              title="磁盘读写排行"
              hint={DOCKER_HINTS.diskRank}
              rows={diskRank}
              phase={rankPhaseOf(loading, view?.diskTotalPhase ?? 'empty', diskRank)}
              scale={rankScale(diskRank)}
              dual
              onRetry={onRetry}
            />
          </Half>
        </div>
      </ProSection>
    </div>
  );
}
