'use client';

import { ProSection } from '../../host/layered/section-title';
import { formatCount, formatPerSecond } from './format';
import { NGINX_HINTS } from './hints';
import { NGINX_SPAN, NginxChartCard, NginxRetryBanner } from './nginx-card';
import { NginxCompositionCard, type NginxPiePart } from './nginx-composition';
import type { NginxDashboardModel } from './model';
import { NGINX_CARD_QUERIES, phaseOf, type NginxQueryPhase } from './query-phase';
import { NGINX_LINE } from './series-color';

const SHARE_COLORS = [
  { id: 'reading', label: '读取', color: NGINX_LINE.reading },
  { id: 'writing', label: '写入', color: NGINX_LINE.writing },
  { id: 'waiting', label: '等待', color: NGINX_LINE.waiting }
] as const;

export default function ConnectionsPane({
  model,
  phases,
  emptyText,
  onRetry,
  onRetryFailed
}: {
  model: NginxDashboardModel;
  phases: Readonly<Record<string, NginxQueryPhase>>;
  emptyText: string;
  onRetry: (keys: readonly string[]) => void;
  onRetryFailed: () => void;
}) {
  const gaugePhase = phaseOf(NGINX_CARD_QUERIES.connections, phases);
  const acceptPhase = phaseOf(NGINX_CARD_QUERIES.accept, phases);
  const dropPhase = phaseOf(NGINX_CARD_QUERIES.dropped, phases);
  const failures = [gaugePhase, gaugePhase, acceptPhase, dropPhase]
    .filter((item) => item === 'error').length;
  const { active, reading, writing, waiting } = model.ring;
  const pointsOf = (id: string) => model.connSeries.find((item) => item.id === id)?.points ?? [];
  const countText = (value: number) => formatCount(value, '个');
  const parts: NginxPiePart[] = [
    { ...SHARE_COLORS[0], value: reading },
    { ...SHARE_COLORS[1], value: writing },
    { ...SHARE_COLORS[2], value: waiting }
  ];
  const activeKnown = active != null;
  return (
    <div className="flex flex-col gap-6" data-nginx-pane="connections">
      <NginxRetryBanner visible={failures >= 3} onRetry={onRetryFailed} />
      <ProSection id="nginx-conn-mix-section" title="连接构成">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.quarter} data-nginx-width="1/4">
            <NginxCompositionCard
              anchor="nginx-conn-mix"
              title="连接构成"
              hint={NGINX_HINTS.composition}
              parts={parts}
              noun="个"
              shareOnly
              headline={activeKnown ? `活跃连接 ${formatCount(active ?? 0, '')}` : undefined}
              idleText={active === 0 ? '当前没有活跃连接' : undefined}
              phase={gaugePhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.connections)}
            />
          </div>
          <div className={NGINX_SPAN.threeQuarter} data-nginx-width="3/4">
            <NginxChartCard
              title="读取、写入与等待"
              hint={NGINX_HINTS.stateCounts}
              hideSingleLegend
              unfoldLegend
              unit="个"
              items={[
                { id: 'reading', label: '读取', color: NGINX_LINE.reading, points: pointsOf('reading'), reading: '' },
                { id: 'writing', label: '写入', color: NGINX_LINE.writing, points: pointsOf('writing'), reading: '' },
                { id: 'waiting', label: '等待', color: NGINX_LINE.waiting, points: pointsOf('waiting'), reading: '' }
              ]}
              floor={1}
              countAxis
              baselineEvenAxis
              formatReading={countText}
              phase={gaugePhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.connections)}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-conn-trend-section" title="连接趋势">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.half} data-nginx-width="1/2">
            <NginxChartCard
              title="连接接受与处理"
              hint={NGINX_HINTS.acceptHandled}
              hideSingleLegend
              unfoldLegend
              unit="次/秒"
              items={[
                { id: 'accepts', label: '接受速率', color: NGINX_LINE.accept, points: model.acceptPoints, reading: '' },
                { id: 'handled', label: '处理速率', color: NGINX_LINE.handled, points: model.handledPoints, reading: '' }
              ]}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatPerSecond(value, '次')}
              phase={acceptPhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.accept)}
            />
          </div>
          <div className={NGINX_SPAN.half} data-nginx-width="1/2">
            <NginxChartCard
              anchor="nginx-dropped"
              title="丢弃连接速率"
              hint={NGINX_HINTS.dropped}
              hideSingleLegend
              unit="次/秒"
              items={[{ id: 'dropped', label: '丢弃连接速率', color: NGINX_LINE.dropped, points: model.droppedPoints, reading: '' }]}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatPerSecond(value, '次')}
              phase={dropPhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.dropped)}
            />
          </div>
        </div>
      </ProSection>
    </div>
  );
}
