'use client';

import EventsRail, { type HostAlertRailEvent } from '../../host/layered/events-rail';
import { ProSection } from '../../host/layered/section-title';
import { DOCKER_HINTS } from './copy';
import { DockerChartCard, DockerFocusCard, DockerKpiTile, DockerPie } from './docker-card';
import type { DockerSeriesItem } from './docker-card';
import { integerText, percentText, rateText, type DockerProView } from './view';

const RUNNING = '#2f6bff';
const STOPPED = '#8c95a8';
const RECEIVE = '#2f6bff';
const SEND = '#27c274';

const line = (
  id: string,
  label: string,
  color: string,
  points: DockerSeriesItem['points']
): DockerSeriesItem => ({ id, label, color, points });

export default function DockerOverviewPane({
  phase,
  view,
  alertPhase,
  alertCount,
  alertEvents,
  onOpenAlerts,
  onOpenContainers,
  onRetry,
  onRetryAlerts
}: {
  phase: 'loading' | 'ready';
  view: DockerProView | null;
  alertPhase: 'loading' | 'ready' | 'error';
  alertCount: number | null;
  alertEvents: HostAlertRailEvent[];
  onOpenAlerts: () => void;
  onOpenContainers: () => void;
  onRetry: () => void;
  onRetryAlerts: () => void;
}) {
  const loading = phase !== 'ready' || !view;
  const alertFigure = alertPhase === 'error' ? '' : alertCount == null ? '--' : String(alertCount);
  const counts = !loading && view.countPhase === 'ready'
    ? [
      line('running', '运行', RUNNING, view.runningPoints),
      line('stopped', '停止', STOPPED, view.stoppedPoints)
    ]
    : [];
  const traffic = !loading && view.netPhase === 'ready'
    ? [
      line('rx', '接收', RECEIVE, view.netRx),
      line('tx', '发送', SEND, view.netTx)
    ]
    : [];
  return (
    <div className="flex flex-col gap-4" data-docker-overview="">
      <ProSection title="健康概览">
        <div className="grid grid-cols-1 gap-3 min-[1024px]:grid-cols-2 min-[1280px]:grid-cols-4" data-docker-health-row="">
          <div data-docker-width="1/4">
            <DockerKpiTile
              label="运行中的容器"
              hint={DOCKER_HINTS.running}
              figure={loading ? '' : view.running.text}
              sub={loading ? undefined : view.running.sub}
              phase={loading ? 'loading' : view.running.phase}
              onRetry={onRetry}
            />
          </div>
          <div data-docker-width="1/4">
            <DockerKpiTile
              label="已停止的容器"
              hint={DOCKER_HINTS.stopped}
              figure={loading ? '' : view.stopped.text}
              sub={loading ? undefined : view.stopped.sub}
              phase={loading ? 'loading' : view.stopped.phase}
              onRetry={onRetry}
            />
          </div>
          <div data-docker-width="1/4">
            <DockerKpiTile
              label="容器总数"
              hint={DOCKER_HINTS.total}
              figure={loading ? '' : view.total.text}
              sub={loading ? undefined : view.total.sub}
              phase={loading ? 'loading' : view.total.phase}
              onRetry={onRetry}
            />
          </div>
          <div data-docker-width="1/4">
            <DockerKpiTile
              label="告警数量"
              hint={DOCKER_HINTS.alerts}
              figure={alertFigure}
              phase={alertPhase === 'error' ? 'error' : alertPhase === 'loading' ? 'loading' : 'ready'}
              tone={alertCount != null && alertCount > 0 ? 'var(--color-fail)' : undefined}
              onActivate={onOpenAlerts}
              onRetry={onRetryAlerts}
            />
          </div>
        </div>
      </ProSection>
      <ProSection title="事件">
        <div className="h-[72px]" data-docker-events="">
          {alertPhase === 'error' ? (
            <div className="flex h-[72px] items-center justify-center gap-3 rounded-xl border border-[var(--color-border)] text-[14px] text-[var(--color-text-3)]">
              加载失败
              <button type="button" className="text-[var(--color-primary)]" onClick={onRetryAlerts}>重试</button>
            </div>
          ) : (
            <EventsRail
              className="box-border !h-[72px] !min-h-[72px] w-full"
              events={alertEvents}
              loading={alertPhase === 'loading'}
              firstSeenClock
            />
          )}
        </div>
      </ProSection>
      <ProSection title="重点关注">
        <div className="grid grid-cols-1 gap-3 min-[1280px]:grid-cols-2" data-docker-focus-row="">
          <div data-docker-width="1/2">
            <DockerFocusCard
              label="CPU 最高的容器"
              hint={DOCKER_HINTS.cpuFocus}
              figure={loading ? '' : view.focusCpu.figure}
              sub={loading ? '' : view.focusCpu.sub}
              points={loading ? [] : view.focusCpu.points}
              color={RUNNING}
              phase={loading ? 'loading' : view.focusCpu.phase}
              emptyText={loading ? '暂无数据' : view.focusCpu.emptyText}
              formatReading={percentText}
              onRetry={onRetry}
              onOpen={onOpenContainers}
            />
          </div>
          <div data-docker-width="1/2">
            <DockerFocusCard
              label="内存使用率最高的容器"
              hint={DOCKER_HINTS.memFocus}
              figure={loading ? '' : view.focusMem.figure}
              sub={loading ? '' : view.focusMem.sub}
              points={loading ? [] : view.focusMem.points}
              color="#8a5cff"
              phase={loading ? 'loading' : view.focusMem.phase}
              emptyText={loading ? '暂无数据' : view.focusMem.emptyText}
              formatReading={percentText}
              onRetry={onRetry}
              onOpen={onOpenContainers}
            />
          </div>
        </div>
      </ProSection>
      <ProSection title="趋势">
        <div className="grid grid-cols-1 gap-3 min-[1280px]:grid-cols-4">
          <div className="min-[1280px]:col-span-1" data-docker-width="1/4">
            <DockerPie
              phase={loading ? 'loading' : view.composition.phase}
              running={view?.composition.running ?? null}
              stopped={view?.composition.stopped ?? null}
              allRunning={view?.composition.allRunning ?? false}
              hint={DOCKER_HINTS.composition}
              onRetry={onRetry}
            />
          </div>
          <div className="min-[1280px]:col-span-3" data-docker-width="3/4">
            <DockerChartCard
              title="运行与停止容器数"
              hint={DOCKER_HINTS.counts}
              items={counts}
              formatReading={integerText}
              phase={loading ? 'loading' : view.countPhase}
              emptyText="暂无数据"
              onRetry={onRetry}
              kind="step"
              countAxis
              baselineEvenAxis
              unfoldLegend
            />
          </div>
          <div className="min-[1280px]:col-span-4" data-docker-width="1/1">
            <DockerChartCard
              title="网络收发 · 全部容器"
              hint={DOCKER_HINTS.traffic}
              items={traffic}
              formatReading={rateText}
              phase={loading ? 'loading' : view.netPhase}
              emptyText={loading ? '暂无数据' : '暂无数据'}
              onRetry={onRetry}
              baselineEvenAxis
              unfoldLegend
            />
          </div>
        </div>
      </ProSection>
    </div>
  );
}
