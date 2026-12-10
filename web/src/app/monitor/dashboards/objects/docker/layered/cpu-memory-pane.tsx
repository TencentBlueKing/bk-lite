'use client';

import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import DockerResourcePair from './resource-pair';
import type { NamedSeries } from './samples';
import {
  bytesText,
  percentText,
  plottedCpuNames,
  rankedCpuNames,
  type CardPhase,
  type DockerProView,
  type RankRow
} from './view';

const rankScale = (rows: readonly RankRow[], percent: boolean) => {
  const peak = rows.reduce((max, row) => Math.max(max, row.primary ?? 0, row.secondary ?? 0), 0);
  return percent ? Math.max(100, peak) : peak;
};

const rankPhaseOf = (
  loading: boolean,
  chart: CardPhase,
  rows: readonly RankRow[]
): CardPhase | 'loading' => {
  if (loading) return 'loading';
  if (rows.some((row) => !row.stale)) return 'ready';
  return chart === 'error' ? 'error' : 'empty';
};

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
  const cpuSeries: readonly NamedSeries[] = loading ? [] : view.cpuSeries;
  const memSeries: readonly NamedSeries[] = loading ? [] : view.memPercentSeries;
  const byteSeries: readonly NamedSeries[] = loading ? [] : view.memBytesSeries;
  const cpuRank = loading ? [] : view.cpuCandidates;
  const memRank = loading ? [] : view.memPercentRank;
  const byteRank = loading ? [] : view.memBytesRank;
  return (
    <div className="flex flex-col gap-4" data-docker-cpu-memory="">
      <ProSection title="CPU">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <DockerResourcePair
            chartTitle="容器 CPU 占用率趋势"
            rankTitle="CPU 占用率排行"
            hint={DOCKER_HINTS.cpu}
            series={cpuSeries}
            rows={cpuRank}
            selectNames={(pinned) => plottedCpuNames(cpuSeries, pinned)}
            rankNames={() => rankedCpuNames(cpuSeries)}
            formatReading={percentText}
            chartPhase={loading ? 'loading' : view.cpuPhase}
            rankPhase={rankPhaseOf(loading, view?.cpuPhase ?? 'empty', cpuRank)}
            scale={rankScale(cpuRank, true)}
            onRetry={onRetry}
            percent
          />
        </div>
      </ProSection>
      <ProSection title="内存">
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
            <DockerResourcePair
              chartTitle="容器内存使用率趋势"
              rankTitle="内存使用率排行"
              hint={DOCKER_HINTS.memPercent}
              series={memSeries}
              rows={memRank}
              selectNames={(pinned) => plottedCpuNames(memSeries, pinned)}
              rankNames={() => rankedCpuNames(memSeries)}
              formatReading={percentText}
              chartPhase={loading ? 'loading' : view.memPercentPhase}
              rankPhase={rankPhaseOf(loading, view?.memPercentPhase ?? 'empty', memRank)}
              scale={rankScale(memRank, true)}
              onRetry={onRetry}
              percent
            />
          </div>
          <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
            <DockerResourcePair
              chartTitle="容器内存使用量趋势"
              rankTitle="内存使用量排行"
              hint={DOCKER_HINTS.memBytes}
              series={byteSeries}
              rows={byteRank}
              selectNames={(pinned) => plottedCpuNames(byteSeries, pinned)}
              rankNames={() => rankedCpuNames(byteSeries)}
              formatReading={bytesText}
              chartPhase={loading ? 'loading' : view.memBytesPhase}
              rankPhase={rankPhaseOf(loading, view?.memBytesPhase ?? 'empty', byteRank)}
              scale={rankScale(byteRank, false)}
              onRetry={onRetry}
            />
          </div>
        </div>
      </ProSection>
    </div>
  );
}
