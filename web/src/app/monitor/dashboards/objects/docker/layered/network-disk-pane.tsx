'use client';

import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import DockerResourcePair from './resource-pair';
import type { NamedSeries } from './samples';
import {
  rankTrendNames,
  rankedRateNames,
  rateText,
  type CardPhase,
  type DockerProView,
  type RankRow
} from './view';

const rankScale = (rows: readonly RankRow[]) => (
  rows.reduce((max, row) => Math.max(max, (row.primary ?? 0) + (row.secondary ?? 0)), 0)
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
  const netSeries: readonly NamedSeries[] = loading ? [] : view.netTotalSeries;
  const diskSeries: readonly NamedSeries[] = loading ? [] : view.diskTotalSeries;
  const netRank = loading ? [] : view.netRank;
  const diskRank = loading ? [] : view.diskRank;
  return (
    <div className="flex flex-col gap-4" data-docker-network-disk="">
      <ProSection title="网络">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <DockerResourcePair
            chartTitle="容器网络收发趋势"
            rankTitle="网络收发排行"
            hint={DOCKER_HINTS.netRank}
            series={netSeries}
            rows={netRank}
            selectNames={(pinned) => rankTrendNames(netRank, netSeries, pinned)}
            rankNames={() => rankedRateNames(netRank, netSeries)}
            formatReading={rateText}
            chartPhase={loading ? 'loading' : view.netTotalPhase}
            rankPhase={rankPhaseOf(loading, view?.netTotalPhase ?? 'empty', netRank)}
            scale={rankScale(netRank)}
            onRetry={onRetry}
            dual
          />
        </div>
      </ProSection>
      <ProSection title="磁盘">
        <div className="grid grid-cols-1 items-stretch gap-3 min-[1280px]:grid-cols-2">
          <DockerResourcePair
            chartTitle="容器磁盘读写趋势"
            rankTitle="磁盘读写排行"
            hint={DOCKER_HINTS.diskRank}
            series={diskSeries}
            rows={diskRank}
            selectNames={(pinned) => rankTrendNames(diskRank, diskSeries, pinned)}
            rankNames={() => rankedRateNames(diskRank, diskSeries)}
            formatReading={rateText}
            chartPhase={loading ? 'loading' : view.diskTotalPhase}
            rankPhase={rankPhaseOf(loading, view?.diskTotalPhase ?? 'empty', diskRank)}
            scale={rankScale(diskRank)}
            onRetry={onRetry}
            dual
          />
        </div>
      </ProSection>
    </div>
  );
}
