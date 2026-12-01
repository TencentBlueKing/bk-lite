'use client';

import { useMemo, useState, type ReactNode } from 'react';
import { Switch } from 'antd';
import { ProSection } from '../../host/layered/section-title';
import {
  columnPeak,
  durationUnitLabel,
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
import { NGINX_SPAN, NginxChartCard, NginxRetryBanner, padFixedStatusSeries } from './nginx-card';
import { NginxCompositionCard } from './nginx-composition';
import { NginxHint } from './nginx-hint';
import {
  NginxMetricTable,
  nginxTableColumn,
  nginxTableRow,
  readNginxColumnSort,
  sortNginxRows,
  type NginxColumnSort
} from './nginx-metric-table';
import type { EntityTableRow } from '../../host/entity-series';
import type { NginxDashboardModel, NginxSeriesItem, UpstreamGroupRow, UpstreamMemberRow } from './model';
import { NGINX_CARD_QUERIES, phaseOf, type NginxQueryPhase } from './query-phase';
import { getStoredLocale } from '@/utils/userPreferences';

/** 分组行浅灰与站点合计行同一套：`--color-fill-2`（浅色主题 #F4F5F8）。 */
export const UPSTREAM_GROUP_LEAD_SPAN = 3;

const SUMMED_GROUP_KEYS = new Set(['rate', 'window', '4xx', '5xx']);

export const NGINX_UPSTREAM_MEMBERS = {
  en: '{count} members',
  'zh-Hans': '{count} 个成员'
} as const;

export const nginxUpstreamMemberCount = (count: number, locale = getStoredLocale()) => {
  const template = locale === 'en' ? NGINX_UPSTREAM_MEMBERS.en : NGINX_UPSTREAM_MEMBERS['zh-Hans'];
  return template.replace('{count}', String(count));
};

/** 分组行不参与排序。前 3 列合并，第 2、3 列 colSpan 0，后面的列保持原位。 */
export const upstreamGroupCellSpan = (columnIndex: number, group: boolean) => {
  if (!group) return {};
  if (columnIndex === 0) return { colSpan: UPSTREAM_GROUP_LEAD_SPAN };
  if (columnIndex < UPSTREAM_GROUP_LEAD_SPAN) return { colSpan: 0 };
  return {};
};

const STATUS_COLORS: Record<string, string> = {
  '1xx': '#8c8c8c',
  '2xx': '#27c274',
  '3xx': '#2f6bff',
  '4xx': '#ff8a1f',
  '5xx': '#ff4d4f'
};
const STATUS_ORDER = ['1xx', '2xx', '3xx', '4xx', '5xx'] as const;
const UPSTREAM_EMPTY_DETAIL = '窗口内上游没有请求';

const topSeries = (items: readonly NginxSeriesItem[]) => [...items]
  .sort((left, right) => (right.points[right.points.length - 1]?.value ?? 0) - (left.points[left.points.length - 1]?.value ?? 0))
  .slice(0, 5);

const memberState = (member: UpstreamMemberRow) => {
  if (member.down === 1) return { label: '已下线', className: 'bg-[color-mix(in_srgb,var(--color-fail)_14%,transparent)] text-[var(--color-fail)]' };
  if (member.backup === 1) return { label: '备份', className: 'bg-[var(--color-fill-2)] text-[var(--color-text-3)]' };
  return { label: '在线', className: 'bg-[color-mix(in_srgb,var(--color-success)_14%,transparent)] text-[var(--color-success)]' };
};

const stateTag = (label: string) => {
  const className = label === '已下线'
    ? 'bg-[color-mix(in_srgb,var(--color-fail)_14%,transparent)] text-[var(--color-fail)]'
    : label === '备份'
      ? 'bg-[var(--color-fill-2)] text-[var(--color-text-3)]'
      : 'bg-[color-mix(in_srgb,var(--color-success)_14%,transparent)] text-[var(--color-success)]';
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[12px] ${className}`}>{label}</span>;
};

export default function UpstreamPane({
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
  const [downOnly, setDownOnly] = useState(false);
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<NginxColumnSort>({ key: 'rate', order: 'descend' });
  const board = model.board;
  const trendPhase = phaseOf(NGINX_CARD_QUERIES.upstreamTrend, phases);
  const statusPhase = phaseOf(NGINX_CARD_QUERIES.upstreamStatus, phases);
  const timePhase = phaseOf(NGINX_CARD_QUERIES.upstreamTime, phases);
  const tablePhase = phaseOf(NGINX_CARD_QUERIES.upstreamTable, phases);
  const failures = [trendPhase, timePhase, timePhase, statusPhase, statusPhase, tablePhase]
    .filter((item) => item === 'error').length;
  const memberMetric = (member: UpstreamMemberRow, key: string): number | string | null => {
    if (key === 'status') return memberState(member).label;
    if (key === 'address') return member.addressLabel || member.address;
    if (key === 'weight') return member.weight;
    if (key === 'rate') return member.requestRate;
    if (key === 'window') return member.windowRequests ?? null;
    if (key === '4xx') return member.windowCodes?.['4xx'] ?? null;
    if (key === '5xx') return member.windowCodes?.['5xx'] ?? null;
    if (key === 'in') return member.windowBytesIn ?? null;
    if (key === 'out') return member.windowBytesOut ?? null;
    if (key === 'request') return member.requestMs;
    if (key === 'response') return member.responseMs;
    if (key === 'maxFails') return member.maxFails;
    if (key === 'failTimeout') return member.failTimeout;
    return null;
  };
  const term = query.trim().toLowerCase();
  const groups = useMemo(() => {
    const visible = model.upstreamGroups
      .map((group) => {
        const members = (downOnly ? group.members.filter((member) => member.down === 1) : group.members)
          .filter((member) => {
            if (!term) return true;
            const address = (member.addressLabel || member.address).toLowerCase();
            return group.upstream.toLowerCase().includes(term) || address.includes(term);
          });
        if (downOnly && members.length === 0) return null;
        if (term && !group.upstream.toLowerCase().includes(term) && members.length === 0) return null;
        return { ...group, members };
      })
      .filter((group): group is UpstreamGroupRow => group != null);
    return visible.map((group) => ({
      ...group,
      members: sortNginxRows(group.members, sort, (member) => memberMetric(member, sort.key))
    }));
  }, [downOnly, model.upstreamGroups, sort, term]);
  const members = groups.flatMap((group) => group.members);
  const scaleMembers = model.upstreamGroups.flatMap((group) => group.members);
  const requestTime = pickDurationUnit(columnPeak(members.map((member) => member.requestMs)));
  const responseTime = pickDurationUnit(columnPeak(members.map((member) => member.responseMs)));
  const inbound = tableByteHeading('入站', scaleMembers.map((member) => member.windowBytesIn));
  const outbound = tableByteHeading('出站', scaleMembers.map((member) => member.windowBytesOut));
  const durationText = (value: number | null, unit: ReturnType<typeof pickDurationUnit>) => (
    value == null ? '--' : formatDurationValue(value, unit)
  );
  const memberLabels = (member: UpstreamMemberRow) => ({
    status: memberState(member).label,
    address: member.addressLabel || member.address,
    weight: formatTableNumber(member.weight),
    rate: formatTableNumber(member.requestRate),
    window: formatTableCount(member.windowRequests),
    '4xx': formatTableCount(member.windowCodes?.['4xx']),
    '5xx': formatTableCount(member.windowCodes?.['5xx']),
    in: formatTableNumber(member.windowBytesIn, inbound.scale.div),
    out: formatTableNumber(member.windowBytesOut, outbound.scale.div),
    request: durationText(member.requestMs, requestTime),
    response: durationText(member.responseMs, responseTime),
    maxFails: formatTableCount(member.maxFails),
    failTimeout: formatTableNumber(member.failTimeout)
  });
  const tableRows = groups.flatMap((group) => {
    const head = nginxTableRow(`group:${group.upstream}`, {
      status: '',
      address: group.upstream,
      members: String(group.members.length),
      weight: '',
      rate: formatTableNumber(group.requestRate),
      window: formatTableCount(group.windowRequests),
      '4xx': formatTableCount(group.windowCodes?.['4xx']),
      '5xx': formatTableCount(group.windowCodes?.['5xx']),
      in: '',
      out: '',
      request: '',
      response: '',
      maxFails: '',
      failTimeout: ''
    });
    const body = group.members.map((member) => {
      const address = member.addressLabel || member.address;
      return nginxTableRow(`${member.upstream}|${address}`, memberLabels(member));
    });
    return [head, ...body];
  });
  const groupHead = (row: EntityTableRow) => (
    <div className="flex min-w-0 items-baseline gap-2" data-nginx-group-head="">
      <span className="font-semibold text-[var(--color-text-1)]">{row.labels.address}</span>
      <span className="text-[var(--color-text-3)]">
        {nginxUpstreamMemberCount(Number(row.labels.members || '0'))}
      </span>
    </div>
  );
  const columnDefs = [
    nginxTableColumn({
      key: 'status',
      title: '状态',
      align: 'left',
      sort,
      render: (row) => (row.key.startsWith('group:') ? groupHead(row) : row.labels.status ? stateTag(row.labels.status) : '')
    }),
    nginxTableColumn({
      key: 'address',
      title: '地址',
      align: 'left',
      sort,
      minWidth: 160,
      render: (row) => (
        <span className="block max-w-[220px] truncate" title={row.labels.address}>
          {row.labels.address}
        </span>
      )
    }),
    nginxTableColumn({ key: 'weight', title: '权重', align: 'right', sort }),
    nginxTableColumn({ key: 'rate', title: '请求速率 (次/秒)', align: 'right', sort }),
    nginxTableColumn({ key: 'window', title: '窗口请求数', align: 'right', sort }),
    nginxTableColumn({ key: '4xx', title: '4xx', align: 'right', sort }),
    nginxTableColumn({ key: '5xx', title: '5xx', align: 'right', sort }),
    nginxTableColumn({ key: 'in', title: inbound.title, align: 'right', sort }),
    nginxTableColumn({ key: 'out', title: outbound.title, align: 'right', sort }),
    nginxTableColumn({ key: 'request', title: `请求处理时间 (${durationUnitLabel(requestTime)})`, align: 'right', sort }),
    nginxTableColumn({ key: 'response', title: `响应时间 (${durationUnitLabel(responseTime)})`, align: 'right', sort }),
    nginxTableColumn({ key: 'maxFails', title: '最大失败次数', align: 'right', sort }),
    nginxTableColumn({ key: 'failTimeout', title: '失败暂停时长 (秒)', align: 'right', sort })
  ];
  const columns = columnDefs.map((column, index) => ({
    ...column,
    onCell: (row: EntityTableRow) => upstreamGroupCellSpan(index, row.key.startsWith('group:')),
    ...(SUMMED_GROUP_KEYS.has(column.key) ? {
      render: (row: EntityTableRow) => {
        const text = row.labels[column.key] ?? '';
        if (row.key.startsWith('group:')) {
          if (!text) return '';
          return <span className="font-semibold tabular-nums">{text}</span>;
        }
        return <span className="tabular-nums">{text || '--'}</span>;
      }
    } : {})
  }));
  const tableEmpty: ReactNode = tablePhase === 'error' ? (
    <div className="flex flex-col items-center justify-center gap-2 text-[14px] text-[var(--color-text-3)]">
      加载失败
      <button type="button" className="text-[var(--color-primary)]" onClick={() => onRetry(NGINX_CARD_QUERIES.upstreamTable)}>重试</button>
    </div>
  ) : (
    <div className="text-[14px] text-[var(--color-text-3)]">
      {term && model.upstreamGroups.length ? '没有匹配的记录' : emptyText}
    </div>
  );
  const statusBlocked = board.up5xx === '暂无数据';
  const statusParts = STATUS_ORDER.map((code) => ({
    id: code,
    label: code,
    color: STATUS_COLORS[code],
    value: statusBlocked ? null : (board.upstreamStatusParts.find((part) => part.code === code)?.count ?? 0)
  }));

  return (
    <div className="flex flex-col gap-6" data-nginx-pane="upstream">
      <NginxRetryBanner visible={failures >= 3} onRetry={onRetryFailed} />
      <ProSection id="nginx-upstream-trend-section" title="上游趋势">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              title="上游请求速率"
              hint={NGINX_HINTS.upRate}
              hideSingleLegend
              unit="次/秒"
              items={board.upstreamGroupTrend}
              floor={1}
              baselineEvenAxis
              formatReading={(value) => formatPerSecond(value, '次')}
              phase={trendPhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.upstreamTrend)}
            />
          </div>
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              title="响应时间"
              hint={NGINX_HINTS.upResponse}
              hideSingleLegend
              unit={durationUnitLabel(model.upstreamTimeUnit)}
              items={topSeries(model.upstreamResponseTime)}
              floor={10}
              formatReading={(value) => formatDuration(value, model.upstreamTimeUnit)}
              phase={timePhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.upstreamTime)}
            />
          </div>
          <div className={NGINX_SPAN.third} data-nginx-width="1/3">
            <NginxChartCard
              title="请求处理时间"
              hint={NGINX_HINTS.upRequestTime}
              hideSingleLegend
              unit={durationUnitLabel(model.upstreamTimeUnit)}
              items={topSeries(model.upstreamRequestTime)}
              floor={10}
              formatReading={(value) => formatDuration(value, model.upstreamTimeUnit)}
              phase={timePhase}
              emptyText={emptyText}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.upstreamTime)}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-upstream-status-section" title="上游状态码">
        <div className="grid grid-cols-1 gap-4 min-[1100px]:grid-cols-12">
          <div className={NGINX_SPAN.threeQuarter} data-nginx-width="3/4">
            <NginxChartCard
              title="上游状态码分布"
              hint={NGINX_HINTS.upStatus}
              unit="次"
              unfoldLegend
              items={statusBlocked ? [] : padFixedStatusSeries(board.upstreamStatusSteps, STATUS_COLORS)}
              floor={1}
              kind="bar"
              countAxis
              formatReading={(value) => formatCount(value, '次')}
              phase={statusPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? UPSTREAM_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.upstreamStatus)}
            />
          </div>
          <div className={NGINX_SPAN.quarter} data-nginx-width="1/4">
            <NginxCompositionCard
              title="上游状态码构成"
              hint={NGINX_HINTS.upStatusMix}
              parts={statusParts}
              noun="次"
              phase={statusPhase}
              emptyText={emptyText}
              emptyDetail={statusBlocked ? UPSTREAM_EMPTY_DETAIL : undefined}
              onRetry={() => onRetry(NGINX_CARD_QUERIES.upstreamStatus)}
            />
          </div>
        </div>
      </ProSection>
      <ProSection id="nginx-upstream-members-section" title="上游成员" hint={<NginxHint copy={NGINX_HINTS.upstream} />}>
        <div id="nginx-upstream-table">
          <NginxMetricTable
            name="上游"
            searchPlaceholder="搜索上游"
            query={query}
            onQuery={setQuery}
            columns={columns}
            rows={tablePhase === 'ready' ? tableRows : []}
            loading={tablePhase === 'loading'}
            empty={tableEmpty}
            exportSlug="上游-上游"
            extra={model.upstreamDownOnly ? (
              <label className="inline-flex items-center gap-2 text-[13px] text-[var(--color-text-1)]">
                仅看已下线
                <Switch size="small" checked={downOnly} onChange={setDownOnly} />
              </label>
            ) : null}
            onSort={(_pagination, _filters, sorter) => {
              setSort(readNginxColumnSort(sorter) ?? { key: 'rate', order: 'descend' });
            }}
          />
        </div>
      </ProSection>
    </div>
  );
}
