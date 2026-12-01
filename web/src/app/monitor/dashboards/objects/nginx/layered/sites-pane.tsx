'use client';

import { useMemo, useState, type ReactNode } from 'react';
import { ProSection } from '../../host/layered/section-title';
import {
  byteScale,
  columnPeak,
  durationUnitLabel,
  formatBytesPerSecond,
  formatCount,
  formatDuration,
  formatDurationValue,
  formatPerSecond,
  formatTableCount,
  formatTableNumber,
  pickDurationUnit,
  tableByteHeading
} from './format';
import { NGINX_HINTS } from './hints';
import { NGINX_SPAN, NginxChartCard, NginxRankCard, NginxRetryBanner, padFixedStatusSeries } from './nginx-card';
import { NginxCompositionCard } from './nginx-composition';
import { NginxHint } from './nginx-hint';
import {
  NGINX_SITE_TOTAL_KEY,
  NginxMetricTable,
  nginxTableColumn,
  nginxTableRow,
  readNginxColumnSort,
  sortNginxRows,
  type NginxColumnSort
} from './nginx-metric-table';
import { filterPlotted } from './selection';
import type { FilterTableRow, NginxDashboardModel, ZoneTableRow } from './model';
import { NGINX_CARD_QUERIES, phaseOf, type NginxQueryPhase } from './query-phase';
import { NGINX_LINE } from './series-color';
import { getStoredLocale } from '@/utils/userPreferences';

export const NGINX_NO_MATCHING_SITES = {
  en: 'No matching sites',
  'zh-Hans': '没有匹配的站点'
} as const;

export const nginxNoMatchingSites = (locale = getStoredLocale()) => (
  locale === 'en' ? NGINX_NO_MATCHING_SITES.en : NGINX_NO_MATCHING_SITES['zh-Hans']
);

const STATUS_COLORS: Record<string, string> = {
  '1xx': '#8c8c8c',
  '2xx': '#27c274',
  '3xx': '#2f6bff',
  '4xx': '#ff8a1f',
  '5xx': '#ff4d4f'
};

const STATUS_ORDER = ['1xx', '2xx', '3xx', '4xx', '5xx'] as const;
const SITE_EMPTY_DETAIL = '窗口内没有请求';

const zoneNumber = (row: ZoneTableRow, key: string) => {
  if (key === 'zone') return row.zone;
  if (key === 'rate') return row.requestRate;
  if (key === 'window') return row.windowRequests ?? null;
  if (key === 'in') return row.windowBytesIn ?? null;
  if (key === 'out') return row.windowBytesOut ?? null;
  if (key === 'time') return row.timeMs;
  return row.windowCodes?.[key] ?? null;
};

const filterNumber = (row: FilterTableRow, key: string) => {
  if (key === 'name') return row.filterName;
  if (key === 'key') return row.filterKey;
  if (key === 'rate') return row.requestRate;
  if (key === 'window') return row.windowRequests ?? null;
  if (key === 'in') return row.windowBytesIn ?? null;
  if (key === 'out') return row.windowBytesOut ?? null;
  if (key === 'time') return row.timeMs;
  if (key === '2xx' || key === '4xx' || key === '5xx') return row.windowCodes?.[key] ?? null;
  return null;
};

const durationHeading = (label: string, values: readonly (number | null | undefined)[]) => {
  const unit = pickDurationUnit(columnPeak(values));
  return { unit, title: `${label} (${durationUnitLabel(unit)})` };
};

const nameCell = (text: string, strong = false) => (
  <span className={`block max-w-[240px] truncate ${strong ? 'font-semibold' : ''}`} title={text}>{text}</span>
);

const tableStatus = (
  phase: NginxQueryPhase,
  emptyText: string,
  onRetry: () => void,
  noMatch: boolean,
  noMatchCopy = '没有匹配的记录'
): ReactNode => {
  if (phase === 'error') {
    return (
      <div className="flex flex-col items-center justify-center gap-2 text-[14px] text-[var(--color-text-3)]">
        加载失败
        <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button>
      </div>
    );
  }
  return (
    <div className="text-[14px] text-[var(--color-text-3)]">
      {noMatch ? noMatchCopy : emptyText}
    </div>
  );
};

export default function SitesPane({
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
  const [zoneSort, setZoneSort] = useState<NginxColumnSort>({ key: 'rate', order: 'descend' });
  const [filterSort, setFilterSort] = useState<NginxColumnSort>({ key: 'rate', order: 'descend' });
  const [zoneQuery, setZoneQuery] = useState('');
  const [filterQuery, setFilterQuery] = useState('');
  const [zone, setZone] = useState<string | null>(null);
  const board = model.board;
  const requestPhase = phaseOf(NGINX_CARD_QUERIES.request, phases);
  const statusPhase = phaseOf(NGINX_CARD_QUERIES.sitesStatus, phases);
  const trafficPhase = phaseOf(NGINX_CARD_QUERIES.sitesTraffic, phases);
  const timePhase = phaseOf(NGINX_CARD_QUERIES.sitesTime, phases);
  const rankPhase = phaseOf(NGINX_CARD_QUERIES.sitesRank, phases);
  const tablePhase = phaseOf(NGINX_CARD_QUERIES.sitesTable, phases);
  const filterPhase = phaseOf(NGINX_CARD_QUERIES.filterTable, phases);
  const cardPhases = [statusPhase, statusPhase, requestPhase, trafficPhase, timePhase, rankPhase, rankPhase, tablePhase];
  if (model.showFilter) cardPhases.push(filterPhase);
  const failures = cardPhases.filter((item) => item === 'error').length;
  const zoneTerm = zoneQuery.trim().toLowerCase();
  const filterTerm = filterQuery.trim().toLowerCase();
  const rows = useMemo(() => sortNginxRows(
    model.zoneRows.filter((row) => !zoneTerm || row.zone.toLowerCase().includes(zoneTerm)),
    zoneSort,
    (row) => zoneNumber(row, zoneSort.key)
  ), [model.zoneRows, zoneSort, zoneTerm]);
  const filterRows = useMemo(() => sortNginxRows(
    model.filterRows.filter((row) => !filterTerm || `${row.filterName} ${row.filterKey}`.toLowerCase().includes(filterTerm)),
    filterSort,
    (row) => filterNumber(row, filterSort.key)
  ), [filterSort, filterTerm, model.filterRows]);
  const show1xx = [...model.zoneRows, model.zoneSummary].some((row) => (row?.windowCodes?.['1xx'] ?? 0) > 0);
  const trend = zone ? filterPlotted(model.zoneRequest, new Set([zone])) : board.siteTrend;
  const bytePeak = board.trafficSeries.reduce((peak, item) => Math.max(peak, ...item.points.map((point) => Math.abs(point.value ?? 0))), 0);
  const scale = byteScale(bytePeak);
  const zoneShown = [...rows, ...(model.zoneSummary ? [model.zoneSummary] : [])];
  const zoneScaleRows = [...model.zoneRows, ...(model.zoneSummary ? [model.zoneSummary] : [])];
  const zoneTime = durationHeading('平均处理时间', zoneShown.map((row) => row.timeMs));
  const zoneIn = tableByteHeading('入站', zoneScaleRows.map((row) => row.windowBytesIn));
  const zoneOut = tableByteHeading('出站', zoneScaleRows.map((row) => row.windowBytesOut));
  const filterTime = durationHeading('平均处理时间', filterRows.map((row) => row.timeMs));
  const filterIn = tableByteHeading('入站', model.filterRows.map((row) => row.windowBytesIn));
  const filterOut = tableByteHeading('出站', model.filterRows.map((row) => row.windowBytesOut));
  const zoneLabels = (row: ZoneTableRow, name: string) => ({
    zone: name,
    rate: formatTableNumber(row.requestRate),
    window: formatTableCount(row.windowRequests),
    '1xx': formatTableCount(row.windowCodes?.['1xx']),
    '2xx': formatTableCount(row.windowCodes?.['2xx']),
    '3xx': formatTableCount(row.windowCodes?.['3xx']),
    '4xx': formatTableCount(row.windowCodes?.['4xx']),
    '5xx': formatTableCount(row.windowCodes?.['5xx']),
    in: formatTableNumber(row.windowBytesIn, zoneIn.scale.div),
    out: formatTableNumber(row.windowBytesOut, zoneOut.scale.div),
    time: row.timeMs == null ? '--' : formatDurationValue(row.timeMs, zoneTime.unit)
  });
  const zoneColumns = [
    nginxTableColumn({
      key: 'zone',
      title: '站点',
      align: 'left',
      sort: zoneSort,
      minWidth: 160,
      render: (row) => nameCell(row.labels.zone || '--', row.key === NGINX_SITE_TOTAL_KEY)
    }),
    nginxTableColumn({ key: 'rate', title: '请求速率 (次/秒)', align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: 'window', title: '窗口请求数', align: 'right', sort: zoneSort }),
    ...(show1xx ? [nginxTableColumn({ key: '1xx', title: '1xx', align: 'right' as const, sort: zoneSort })] : []),
    nginxTableColumn({ key: '2xx', title: '2xx', align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: '3xx', title: '3xx', align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: '4xx', title: '4xx', align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: '5xx', title: '5xx', align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: 'in', title: zoneIn.title, align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: 'out', title: zoneOut.title, align: 'right', sort: zoneSort }),
    nginxTableColumn({ key: 'time', title: zoneTime.title, align: 'right', sort: zoneSort })
  ];
  const zoneTableRows = rows.map((row) => nginxTableRow(row.zone, zoneLabels(row, row.zone), {
    rate: row.requestRate,
    window: row.windowRequests ?? null,
    time: row.timeMs
  }));
  const zoneUnmatched = zoneTerm.length > 0 && zoneTableRows.length === 0;
  const zoneSummaryRow = model.zoneSummary && !zoneUnmatched
    ? nginxTableRow(NGINX_SITE_TOTAL_KEY, zoneLabels(model.zoneSummary, '全部站点'), {
      rate: model.zoneSummary.requestRate,
      window: model.zoneSummary.windowRequests ?? null,
      time: model.zoneSummary.timeMs
    })
    : undefined;
  const filterColumns = [
    nginxTableColumn({
      key: 'name',
      title: '过滤器',
      align: 'left',
      sort: filterSort,
      minWidth: 160,
      render: (row) => nameCell(row.labels.name || '--')
    }),
    nginxTableColumn({ key: 'key', title: '过滤键', align: 'left', sort: filterSort, minWidth: 120 }),
    nginxTableColumn({ key: 'rate', title: '请求速率 (次/秒)', align: 'right', sort: filterSort }),
    nginxTableColumn({ key: 'window', title: '窗口请求数', align: 'right', sort: filterSort }),
    nginxTableColumn({ key: '2xx', title: '2xx', align: 'right', sort: filterSort }),
    nginxTableColumn({ key: '4xx', title: '4xx', align: 'right', sort: filterSort }),
    nginxTableColumn({ key: '5xx', title: '5xx', align: 'right', sort: filterSort }),
    nginxTableColumn({ key: 'in', title: filterIn.title, align: 'right', sort: filterSort }),
    nginxTableColumn({ key: 'out', title: filterOut.title, align: 'right', sort: filterSort }),
    nginxTableColumn({ key: 'time', title: filterTime.title, align: 'right', sort: filterSort })
  ];
  const filterTableRows = filterRows.map((row) => nginxTableRow(`${row.filterName}|${row.filterKey}`, {
    name: row.filterName,
    key: row.filterKey || '--',
    rate: formatTableNumber(row.requestRate),
    window: formatTableCount(row.windowRequests),
    '2xx': formatTableCount(row.windowCodes?.['2xx']),
    '4xx': formatTableCount(row.windowCodes?.['4xx']),
    '5xx': formatTableCount(row.windowCodes?.['5xx']),
    in: formatTableNumber(row.windowBytesIn, filterIn.scale.div),
    out: formatTableNumber(row.windowBytesOut, filterOut.scale.div),
    time: row.timeMs == null ? '--' : formatDurationValue(row.timeMs, filterTime.unit)
  }));
  const statusBlocked = board.windowRequests === '暂无数据' || board.windowRequests === '0';
  const statusParts = STATUS_ORDER.map((code) => ({
    id: code,
    label: code,
    color: STATUS_COLORS[code],
    value: statusBlocked ? null : (board.statusParts.find((part) => part.code === code)?.count ?? 0)
  }));
  const zoneEmpty = tableStatus(
    tablePhase,
    emptyText,
    () => onRetry(NGINX_CARD_QUERIES.sitesTable),
    tablePhase === 'ready' && model.zoneRows.length > 0 && rows.length === 0,
    nginxNoMatchingSites()
  );
  const filterEmpty = tableStatus(
    filterPhase,
    emptyText,
    () => onRetry(NGINX_CARD_QUERIES.filterTable),
    filterPhase === 'ready' && model.filterRows.length > 0 && filterRows.length === 0
  );

  return (
    <div className="flex flex-col gap-6" data-nginx-pane="sites">
      <NginxRetryBanner visible={failures >= 3} onRetry={onRetryFailed} />
      <ProSection id="nginx-status-section" title="状态码">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.threeQuarter} data-nginx-width="3/4">
            <NginxChartCard
              anchor="nginx-status-dist"
              title="状态码分布"
              hint={NGINX_HINTS.statusDist}
              unit="次"
              unfoldLegend
              items={statusBlocked ? [] : padFixedStatusSeries(board.statusSteps, STATUS_COLORS)}
              floor={1}
              kind="bar"
              countAxis
              formatReading={(value) => formatCount(value, '次')}
              phase={statusPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? SITE_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesStatus)}
            />
          </div>
          <div className={NGINX_SPAN.quarter} data-nginx-width="1/4">
            <NginxCompositionCard
              title="状态码构成"
              hint={NGINX_HINTS.statusMix}
              parts={statusParts}
              noun="次"
              phase={statusPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? SITE_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesStatus)}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-traffic-section" title="流量与处理">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              anchor="nginx-request-trend"
              title="请求速率"
              hint={NGINX_HINTS.request}
              hideSingleLegend
              unit="次/秒"
              items={model.requestPoints.length ? [{
                id: 'requests',
                label: '请求速率',
                color: NGINX_LINE.request,
                points: model.requestPoints,
                reading: ''
              }] : []}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatPerSecond(value, '次')}
              phase={requestPhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.request)}
            />
          </div>
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              title="入站与出站流量"
              hint={NGINX_HINTS.bytes}
              hideSingleLegend
              unfoldLegend
              unit={scale.suffix}
              items={board.trafficSeries}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatBytesPerSecond(value, scale)}
              phase={trafficPhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesTraffic)}
            />
          </div>
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              title="平均处理时间趋势"
              hint={NGINX_HINTS.avgTime}
              hideSingleLegend
              unit={durationUnitLabel(model.requestTimeUnit)}
              items={model.requestTimePoints.length ? [{
                id: 'star',
                label: '平均处理时间',
                color: NGINX_LINE.time,
                points: model.requestTimePoints,
                reading: ''
              }] : []}
              floor={10}
              formatReading={(value) => formatDuration(value, model.requestTimeUnit)}
              phase={timePhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesTime)}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-sites-section" title="站点">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.half} data-nginx-width="1/2">
            <NginxChartCard
              title="站点请求速率"
              hint={NGINX_HINTS.siteRate}
              hideSingleLegend
              unit="次/秒"
              items={trend}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatPerSecond(value, '次')}
              phase={rankPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? SITE_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesRank)}
            />
          </div>
          <div className={NGINX_SPAN.half} data-nginx-width="1/2">
            <NginxRankCard
              title="站点请求排行"
              hint={NGINX_HINTS.siteRank}
              rows={board.siteRank.map((row) => ({ id: row.zone, label: row.zone, value: row.count }))}
              selected={zone}
              onSelect={(id) => setZone((current) => (current === id ? null : id))}
              phase={rankPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? SITE_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.sitesRank)}
              formatValue={(value) => formatCount(value, '次')}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-sites-table-section" title="站点明细" hint={<NginxHint copy={NGINX_HINTS.sites} />}>
        <div data-nginx-sites-table="">
          <NginxMetricTable
            name="站点"
            searchPlaceholder="搜索站点"
            query={zoneQuery}
            onQuery={setZoneQuery}
            columns={zoneColumns}
            rows={tablePhase === 'ready' ? zoneTableRows : []}
            summaryRow={tablePhase === 'ready' ? zoneSummaryRow : undefined}
            loading={tablePhase === 'loading'}
            empty={zoneEmpty}
            exportSlug="请求与站点-站点"
            onSort={(_pagination, _filters, sorter) => {
              setZoneSort(readNginxColumnSort(sorter) ?? { key: 'rate', order: 'descend' });
            }}
          />
        </div>
      </ProSection>
      {model.showFilter ? (
        <ProSection id="nginx-filter-section" title="过滤器" hint={<NginxHint copy={NGINX_HINTS.filter} />}>
          <div data-nginx-filter-table="">
            <NginxMetricTable
              name="过滤器"
              searchPlaceholder="搜索过滤器"
              query={filterQuery}
              onQuery={setFilterQuery}
              columns={filterColumns}
              rows={filterPhase === 'ready' ? filterTableRows : []}
              loading={filterPhase === 'loading'}
              empty={filterEmpty}
              exportSlug="请求与站点-过滤器"
              onSort={(_pagination, _filters, sorter) => {
                setFilterSort(readNginxColumnSort(sorter) ?? { key: 'rate', order: 'descend' });
              }}
            />
          </div>
        </ProSection>
      ) : null}
    </div>
  );
}
