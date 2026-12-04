'use client';

import type { ReactNode } from 'react';
import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import { DockerChartCard, DockerRankCard, dockerSeriesColor } from './docker-card';
import type { DockerSeriesItem } from './docker-card';
import type { NamedSeries } from './samples';
import {
  bytesText,
  percentText,
  plottedCpuNames,
  type CardPhase,
  type DockerProView,
  type RankRow
} from './view';

const rankScale = (rows: readonly RankRow[], percent: boolean) => {
  const peak = rows.reduce((max, row) => Math.max(max, row.primary ?? 0, row.secondary ?? 0), 0);
  return percent ? Math.max(100, peak) : peak;
};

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

export default function DockerCpuMemoryPane({
  phase,
  view,
  onRetry
}: {
  phase: 'loading' | 'ready';
  view: DockerProView | null;
  onRetry: () => void;
}) {
  const loading = phase !== 'ready' || !view;
  const cpuLines = loading ? [] : linesOf(view.cpuSeries, plottedCpuNames(view.cpuSeries, new Set()));
  const memLines = loading ? [] : linesOf(view.memPercentSeries, plottedCpuNames(view.memPercentSeries, new Set()));
  const byteLines = loading ? [] : linesOf(view.memBytesSeries, plottedCpuNames(view.memBytesSeries, new Set()));
  const cpuRank = loading ? [] : view.cpuCandidates;
  const memRank = loading ? [] : view.memPercentRank;
  const byteRank = loading ? [] : view.memBytesRank;
  return (
    <div className="flex flex-col gap-4" data-docker-cpu-memory="">
      <ProSection title="CPU">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <Half>
            <DockerChartCard
              title="容器 CPU 占用率趋势"
              hint={DOCKER_HINTS.cpu}
              items={cpuLines}
              formatReading={percentText}
              phase={loading ? 'loading' : view.cpuPhase}
              emptyText="暂无数据"
              onRetry={onRetry}
              percent
              baselineEvenAxis
              unfoldLegend
            />
          </Half>
          <Half>
            <DockerRankCard
              title="CPU 占用率排行"
              hint={DOCKER_HINTS.cpu}
              rows={cpuRank}
              phase={rankPhaseOf(loading, view?.cpuPhase ?? 'empty', cpuRank)}
              scale={rankScale(cpuRank, true)}
              onRetry={onRetry}
            />
          </Half>
        </div>
      </ProSection>
      <ProSection title="内存">
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
            <Half>
              <DockerChartCard
                title="容器内存使用率趋势"
                hint={DOCKER_HINTS.memPercent}
                items={memLines}
                formatReading={percentText}
                phase={loading ? 'loading' : view.memPercentPhase}
                emptyText="暂无数据"
                onRetry={onRetry}
                percent
                baselineEvenAxis
                unfoldLegend
              />
            </Half>
            <Half>
              <DockerRankCard
                title="内存使用率排行"
                hint={DOCKER_HINTS.memPercent}
                rows={memRank}
                phase={rankPhaseOf(loading, view?.memPercentPhase ?? 'empty', memRank)}
                scale={rankScale(memRank, true)}
                onRetry={onRetry}
              />
            </Half>
          </div>
          <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
            <Half>
              <DockerChartCard
                title="容器内存使用量趋势"
                hint={DOCKER_HINTS.memBytes}
                items={byteLines}
                formatReading={bytesText}
                phase={loading ? 'loading' : view.memBytesPhase}
                emptyText="暂无数据"
                onRetry={onRetry}
                baselineEvenAxis
                unfoldLegend
              />
            </Half>
            <Half>
              <DockerRankCard
                title="内存使用量排行"
                hint={DOCKER_HINTS.memBytes}
                rows={byteRank}
                phase={rankPhaseOf(loading, view?.memBytesPhase ?? 'empty', byteRank)}
                scale={rankScale(byteRank, false)}
                onRetry={onRetry}
              />
            </Half>
          </div>
        </div>
      </ProSection>
    </div>
  );
}
