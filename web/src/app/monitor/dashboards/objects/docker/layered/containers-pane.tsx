'use client';

import { useState } from 'react';
import { Input } from 'antd';
import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import { DockerChartCard, DockerRankCard, dockerSeriesColor } from './docker-card';
import type { DockerSeriesItem } from './docker-card';
import { DockerInventory } from './docker-inventory';
import {
  cpuUsesSideReadout,
  percentText,
  plottedCpuNames,
  type DockerProView
} from './view';

const { Search } = Input;

const rankScale = (rows: DockerProView['memPercentRank'], percent: boolean) => {
  const peak = rows.reduce((max, row) => Math.max(max, row.primary ?? 0, row.secondary ?? 0), 0);
  if (percent) return Math.max(100, peak);
  return peak;
};

export default function DockerContainersPane({
  phase,
  view,
  onRetry
}: {
  phase: 'loading' | 'ready';
  view: DockerProView | null;
  onRetry: () => void;
}) {
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [needle, setNeedle] = useState('');
  const loading = phase !== 'ready' || !view;
  const candidates = loading ? [] : view.cpuCandidates;
  const side = cpuUsesSideReadout(candidates.length);
  const plotted = loading ? [] : plottedCpuNames(view.cpuSeries, selected);
  const cpuItems: DockerSeriesItem[] = plotted.map((name, index) => {
    const item = view?.cpuSeries.find((series) => series.name === name);
    return {
      id: name,
      label: name,
      color: dockerSeriesColor(index),
      points: item?.points ?? []
    };
  });
  const visibleCandidates = candidates.filter((row) => (
    !needle.trim() || row.name.toLowerCase().includes(needle.trim().toLowerCase())
  ));
  return (
    <div className="flex flex-col gap-4" data-docker-containers="">
      <ProSection title="CPU">
        <div data-docker-width="1/1" data-docker-cpu-side={side ? 'yes' : 'no'}>
          <div className={side ? 'grid grid-cols-1 items-stretch gap-3 min-[1100px]:grid-cols-[minmax(0,2fr)_minmax(220px,1fr)]' : ''}>
            <DockerChartCard
              title="容器 CPU 占用率"
              hint={DOCKER_HINTS.cpu}
              items={cpuItems}
              formatReading={percentText}
              phase={loading ? 'loading' : view.cpuPhase}
              emptyText="暂无数据"
              onRetry={onRetry}
              percent
              baselineEvenAxis
              unfoldLegend={cpuItems.length <= 5}
            />
            {side ? (
              <div className="flex h-[280px] min-h-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)]" data-docker-side-readout="">
                {candidates.length > 8 ? (
                  <Search
                    allowClear
                    size="small"
                    value={needle}
                    placeholder="搜索容器"
                    aria-label="搜索容器"
                    onChange={(event) => setNeedle(event.target.value)}
                    className="m-2 w-[calc(100%-16px)]"
                  />
                ) : null}
                {selected.size > 0 ? (
                  <button type="button" className="px-3 py-1 text-left text-[12px] text-[var(--color-primary)]" onClick={() => setSelected(new Set())}>
                    清空
                  </button>
                ) : null}
                <ul className="m-0 flex-1 list-none overflow-y-auto p-0">
                  {visibleCandidates.map((row) => {
                    const on = selected.has(row.name);
                    return (
                      <li key={row.name}>
                        <button
                          type="button"
                          className="flex h-7 w-full items-center justify-between gap-2 px-3 text-left text-[13px]"
                          aria-pressed={on}
                          data-docker-candidate={row.name}
                          onClick={() => {
                            setSelected((current) => {
                              const next = new Set(current);
                              if (next.has(row.name)) next.delete(row.name);
                              else next.add(row.name);
                              return next;
                            });
                          }}
                        >
                          <span className="min-w-0 truncate" title={row.name}>{row.name}</span>
                          <span className="shrink-0 tabular-nums">{row.text}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : null}
          </div>
        </div>
      </ProSection>
      <ProSection title="内存">
        <div className="grid grid-cols-1 gap-3 min-[1280px]:grid-cols-2">
          <div data-docker-width="1/2">
            <DockerRankCard
              title="内存使用率排行"
              hint={DOCKER_HINTS.memPercent}
              rows={loading ? [] : view.memPercentRank}
              phase={loading ? 'loading' : view.rankPhase.memPercent}
              scale={loading ? 100 : rankScale(view.memPercentRank, true)}
              onRetry={onRetry}
            />
          </div>
          <div data-docker-width="1/2">
            <DockerRankCard
              title="内存使用量排行"
              hint={DOCKER_HINTS.memBytes}
              rows={loading ? [] : view.memBytesRank}
              phase={loading ? 'loading' : view.rankPhase.memBytes}
              scale={loading ? 0 : rankScale(view.memBytesRank, false)}
              onRetry={onRetry}
            />
          </div>
        </div>
      </ProSection>
      <ProSection title="网络与磁盘">
        <div className="grid grid-cols-1 gap-3 min-[1280px]:grid-cols-2">
          <div data-docker-width="1/2">
            <DockerRankCard
              title="网络收发排行"
              hint={DOCKER_HINTS.netRank}
              rows={loading ? [] : view.netRank}
              phase={loading ? 'loading' : view.rankPhase.net}
              scale={loading ? 0 : rankScale(view.netRank, false)}
              dual
              onRetry={onRetry}
            />
          </div>
          <div data-docker-width="1/2">
            <DockerRankCard
              title="磁盘读写排行"
              hint={DOCKER_HINTS.diskRank}
              rows={loading ? [] : view.diskRank}
              phase={loading ? 'loading' : view.rankPhase.disk}
              scale={loading ? 0 : rankScale(view.diskRank, false)}
              dual
              onRetry={onRetry}
            />
          </div>
        </div>
      </ProSection>
      <ProSection title="容器清单">
        <DockerInventory
          rows={loading ? [] : view.inventory}
          stoppedCount={loading ? null : view.stoppedCount}
          loading={loading}
          emptyText={loading ? '暂无数据' : view.inventoryEmptyText}
        />
      </ProSection>
    </div>
  );
}
