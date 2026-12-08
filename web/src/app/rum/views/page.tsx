'use client';

import { useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { CaretDownOutlined, SearchOutlined, SwapOutlined } from '@ant-design/icons';
import { Empty, Input, Segmented, Select, type TableColumnsType } from 'antd';

import {
  useRumQueries,
  type RumViewAggregateRow,
  type RumViewListPage,
} from '@/app/rum/api';
import PipelineDegradedBanner, { RumDegradedEmpty } from '@/app/rum/components/pipeline-degraded';
import ExportButton from '@/app/rum/components/export-button';
import {
  RumDualWorkbench,
  RumFilterBlock,
} from '@/app/rum/components/rum-dual-workbench';
import RumRangeSegmented from '@/app/rum/components/rum-range-segmented';
import { RumTableSkeleton, rumSkeletonColumns } from '@/app/rum/components/rum-skeleton';
import TrafficScopeControl from '@/app/rum/components/traffic-scope';
import { cwvTone, formatMs, toneSemanticPalette, toneTextClass, type CwvTone } from '@/app/rum/lib/cwv';
import { countText } from '@/app/rum/lib/metrics';
import { AGGREGATE_OTHER_ROUTE, rumRouteLabel } from '@/app/rum/views/lib/route-label';
import SemanticBadge from '@/components/semantic-badge';
import { degradationBanners, listEmptyUsesAnalyticsCopy } from '@/app/rum/lib/degradation';
import { useRumSearchParams } from '@/app/rum/lib/search-params';
import { useRumAuthedEffect } from '@/app/rum/lib/use-authed-effect';
import { useRumClientPager } from '@/app/rum/lib/table-pagination';
import DeviceMixCell from '@/app/rum/views/ui/device-mix-cell';
import DistributionBar from '@/app/rum/views/ui/distribution-bar';
import MomCell from '@/app/rum/views/ui/mom-cell';
import CustomTable from '@/components/custom-table';
import { useTranslation } from '@/utils/i18n';

type SortKey = 'impact' | 'views' | 'lcp' | 'inp' | 'cls';
type Mode = 'route' | 'release';

function sortValue(value: number | null | undefined): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : Number.NEGATIVE_INFINITY;
}

function sortRows(rows: RumViewAggregateRow[], key: SortKey): RumViewAggregateRow[] {
  const field: Record<SortKey, (r: RumViewAggregateRow) => number> = {
    impact: (r) => r.impact,
    views: (r) => sortValue(r.views),
    lcp: (r) => sortValue(r.lcpP75),
    inp: (r) => sortValue(r.inpP75),
    cls: (r) => sortValue(r.clsP75),
  };
  return [...rows].sort((a, b) => field[key](b) - field[key](a));
}

function routeBadge(row: RumViewAggregateRow): { labelKey: string; tone: CwvTone; samples: number } | null {
  const lcp = cwvTone('lcp', row.lcpP75);
  const inp = cwvTone('inp', row.inpP75);
  const poor = lcp === 'danger' || inp === 'danger';
  const watch = !poor && (lcp === 'warning' || inp === 'warning');
  if (poor || watch) {
    const fromLcp = poor ? lcp === 'danger' : lcp === 'warning';
    const samples = Number((fromLcp ? row.lcpSamples : row.inpSamples) || 0);
    return { labelKey: poor ? 'poor' : 'watch', tone: poor ? 'danger' : 'warning', samples };
  }
  if ((row.views ?? 0) < 20) return { labelKey: 'lowSample', tone: 'neutral', samples: 0 };
  return null;
}

export default function RumViewsPage() {
  const { t } = useTranslation();
  const router = useRouter();
  const {
    range,
    setRange,
    application,
    setApplication,
    traffic,
    searchParams,
    setParams,
  } = useRumSearchParams();
  const { listViews, listApplications, authReady } = useRumQueries();

  const mode = ((searchParams.get('mode') as Mode) || 'route') === 'release' ? 'release' : 'route';
  const release = searchParams.get('release') || '';
  const [sort, setSort] = useState<SortKey>('impact');
  const [routeQuery, setRouteQuery] = useState('');
  const [page, setPage] = useState<RumViewListPage | null>(null);
  const [apps, setApps] = useState<string[]>([]);
  const [pending, setPending] = useState(true);

  const query = useMemo(() => {
    const out: Record<string, string> = { range, mode, traffic };
    if (application) out.application = application;
    if (mode === 'release' && release) out.release = release;
    return out;
  }, [range, mode, traffic, application, release]);

  useRumAuthedEffect(
    authReady,
    (isCancelled) => {
      setPending(true);
      void listViews(query)
        .then((next) => {
          if (!isCancelled()) setPage(next);
        })
        .catch(() => {
          if (!isCancelled()) {
            setPage({
              mode,
              summary: { lcpP75: null, inpP75: null, clsP75: null, lcpSamples: 0, inpSamples: 0, clsSamples: 0 },
              releases: [],
              rows: [],
              analyticsUnavailable: true,
            });
          }
        })
        .finally(() => {
          if (!isCancelled()) setPending(false);
        });
    },
    [listViews, query],
  );

  useRumAuthedEffect(
    authReady,
    (isCancelled) => {
      void listApplications(true)
        .then((items) => {
          if (!isCancelled()) setApps(items.map((item) => item.application).filter(Boolean));
        })
        .catch(() => {
          if (!isCancelled()) setApps([]);
        });
    },
    [listApplications],
  );

  const rows = page?.rows || [];
  const filteredRows = useMemo(() => {
    const needle = routeQuery.trim().toLowerCase();
    if (!needle) return rows;
    return rows.filter((r) => {
      const key = String(r.key || '').toLowerCase();
      const route = String(r.route || '').toLowerCase();
      const label = rumRouteLabel(r.route || r.key, t).toLowerCase();
      const releaseName = String(r.release || '').toLowerCase();
      return key.includes(needle) || route.includes(needle) || label.includes(needle) || releaseName.includes(needle);
    });
  }, [rows, routeQuery, t]);
  const sorted = useMemo(() => sortRows(filteredRows, sort), [filteredRows, sort]);
  const table = useRumClientPager(sorted, `${range}|${application}|${mode}|${release}|${sort}|${routeQuery}|${traffic}`);
  const summary = page?.summary || {
    lcpP75: null,
    inpP75: null,
    clsP75: null,
    lcpSamples: 0,
    inpSamples: 0,
    clsSamples: 0,
  };
  const showErrors = rows.some((row) => row.errors !== undefined);
  function vitalLabel(metric: 'lcp' | 'inp' | 'cls', value: number | null | undefined, samples: number | null | undefined) {
    if (value == null || samples === 0) {
      return { text: '—', tone: 'neutral' as CwvTone, count: 0 };
    }
    const count = samples == null ? 0 : samples;
    const text = metric === 'cls' ? Number(value).toFixed(3) : formatMs(value);
    const tone = metric === 'cls' && value === 0 ? 'success' : cwvTone(metric, value);
    return { text, tone, count };
  }

  const banners = degradationBanners(page);
  const analyticsEmpty = listEmptyUsesAnalyticsCopy(page);

  function SortHead({ label, k }: { label: string; k: SortKey }) {
    const active = sort === k;
    return (
      <button
        type="button"
        className={`inline-flex items-center gap-1 ${
          active ? 'text-[var(--color-text-1)]' : 'text-[var(--color-text-3)]'
        }`}
        onClick={() => setSort(k)}
      >
        {label}
        {active ? <CaretDownOutlined className="text-[10px]" /> : <SwapOutlined className="text-[10px] opacity-50" />}
      </button>
    );
  }

  const routeColumns: TableColumnsType<RumViewAggregateRow> = [
    {
      title: t('rum.views.route', '路由'),
      key: 'route',
      render: (_, r) => {
        const label = rumRouteLabel(r.key, t);
        const badge = routeBadge(r);
        return (
          <div className="flex min-w-0 flex-col gap-0.5">
            <code
              className="truncate font-medium text-[var(--color-text-1)] transition-colors group-hover:text-[var(--color-primary)] group-hover:underline"
              title={label}
            >
              {label}
            </code>
            {badge ? (
              <span className="inline-flex min-w-0 items-center gap-1">
                <SemanticBadge
                  label={t(`rum.views.rootCause.${badge.labelKey}`)}
                  {...toneSemanticPalette(
                    badge.tone === 'danger' ? 'danger' : badge.tone === 'warning' ? 'warning' : 'neutral',
                  )}
                />
                {badge.samples > 0 ? (
                  <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{badge.samples}</span>
                ) : null}
              </span>
            ) : null}
          </div>
        );
      },
    },
    {
      title: t('rum.views.dist.label', 'LCP 分布'),
      key: 'dist',
      width: 140,
      render: (_, r) => <DistributionBar dist={r.dist} />,
    },
    {
      title: t('rum.analytics.kpiViews', '打开次数'),
      key: 'views',
      width: 88,
      render: (_, r) => <span className="tabular-nums">{countText(r.views)}</span>,
    },
    ...(showErrors
      ? [{
        title: t('rum.analytics.kpiErrors', '错误'),
        key: 'errors',
        width: 72,
        render: (_: unknown, r: RumViewAggregateRow) => <span className="tabular-nums">{countText(r.errors)}</span>,
      }]
      : []),
    {
      title: t('rum.analytics.kpiSessions', '会话'),
      key: 'sessions',
      width: 72,
      render: (_, r) => <span className="tabular-nums">{countText(r.sessions)}</span>,
    },
    {
      title: <SortHead k="lcp" label="LCP P75" />,
      key: 'lcp',
      width: 120,
      render: (_, r) => {
        const vital = vitalLabel('lcp', r.lcpP75, r.lcpSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
    {
      title: <SortHead k="inp" label="INP P75" />,
      key: 'inp',
      width: 120,
      render: (_, r) => {
        const vital = vitalLabel('inp', r.inpP75, r.inpSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
    {
      title: <SortHead k="cls" label="CLS P75" />,
      key: 'cls',
      width: 108,
      render: (_, r) => {
        const vital = vitalLabel('cls', r.clsP75, r.clsSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
    {
      title: t('rum.views.mom.viewsDelta', '走势'),
      key: 'mom',
      width: 96,
      render: (_, r) => <MomCell mom={r.mom} />,
    },
    {
      title: t('rum.views.device.label', '终端占比'),
      key: 'device',
      width: 168,
      render: (_, r) => <DeviceMixCell mix={r.deviceMix} />,
    },
  ];

  const releaseColumns: TableColumnsType<RumViewAggregateRow> = [
    {
      title: t('rum.views.release', '发布版本'),
      key: 'release',
      width: 180,
      ellipsis: true,
      render: (_, r) => {
        const release = (r.release || '').trim();
        if (!release) {
          return (
            <span className="block truncate text-[var(--color-text-4)]">
              {t('rum.applications.metadataNotReported', '未上报')}
            </span>
          );
        }
        return (
          <code className="block max-w-full truncate font-mono" title={release}>
            {release}
          </code>
        );
      },
    },
    {
      title: t('rum.views.route', '路由'),
      key: 'route',
      ellipsis: true,
      render: (_, r) => {
        const label = rumRouteLabel(r.route, t);
        return (
          <span className="block min-w-0 max-w-full truncate" title={label}>
            {label}
          </span>
        );
      },
    },
    {
      title: t('rum.analytics.kpiViews', '打开次数'),
      key: 'views',
      width: 96,
      render: (_, r) => <span className="tabular-nums">{countText(r.views)}</span>,
    },
    {
      title: t('rum.analytics.kpiSessions', '会话'),
      key: 'sessions',
      width: 88,
      render: (_, r) => <span className="tabular-nums">{countText(r.sessions)}</span>,
    },
    {
      title: <SortHead k="lcp" label="LCP P75" />,
      key: 'lcp',
      width: 120,
      render: (_, r) => {
        const vital = vitalLabel('lcp', r.lcpP75, r.lcpSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
    {
      title: <SortHead k="inp" label="INP P75" />,
      key: 'inp',
      width: 120,
      render: (_, r) => {
        const vital = vitalLabel('inp', r.inpP75, r.inpSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
    {
      title: <SortHead k="cls" label="CLS P75" />,
      key: 'cls',
      width: 108,
      render: (_, r) => {
        const vital = vitalLabel('cls', r.clsP75, r.clsSamples);
        return (
          <span className="inline-flex items-baseline gap-1" title={vital.count ? t('rum.views.samples', '{n} 个样本', { n: vital.count }) : t('rum.views.noSample', '无样本')}>
            <span className={`font-mono tabular-nums ${toneTextClass(vital.tone)}`}>{vital.text}</span>
            {vital.count > 0 ? <span className="text-[11px] tabular-nums text-[var(--color-text-3)]">{vital.count}</span> : null}
          </span>
        );
      },
    },
  ];

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <h1 className="sr-only">{t('rum.views.title', '视图与性能')}</h1>

      {banners.length > 0 ? (
        <div className="mb-2 shrink-0">
          {banners.map((reason) => (
            <PipelineDegradedBanner key={reason} reason={reason} />
          ))}
        </div>
      ) : null}

      <RumDualWorkbench
        asideTitle={t('rum.views.dimensionTitle', '视图维度')}
        aside={
          <>
            <RumFilterBlock title={t('rum.views.aggregate', '聚合')}>
              <Segmented
                block
                size="small"
                value={mode}
                onChange={(value) => setParams({ mode: String(value), release: null })}
                options={[
                  { value: 'route', label: t('rum.views.mode.route', '按路由') },
                  { value: 'release', label: t('rum.views.mode.release', '按版本') },
                ]}
              />
            </RumFilterBlock>
            <RumFilterBlock title={t('rum.common.timeWindow', '时间')}>
              <RumRangeSegmented block size="small" value={range} loading={pending} onChange={setRange} />
            </RumFilterBlock>
            <RumFilterBlock title={t('rum.applications.application', '应用')}>
              <Select
                allowClear
                showSearch
                size="small"
                className="w-full"
                placeholder={t('rum.filter.allApps', '全部应用')}
                value={application || undefined}
                onChange={(value) => setApplication(value || '')}
                options={apps.map((name) => ({ value: name, label: name }))}
              />
            </RumFilterBlock>
            {mode === 'release' ? (
              <RumFilterBlock title={t('rum.views.release', '发布版本')}>
                <Select
                  allowClear
                  size="small"
                  className="w-full"
                  placeholder={t('rum.views.allReleases', '全部版本')}
                  value={release || undefined}
                  onChange={(value) => setParams({ release: value || null })}
                  options={(page?.releases || []).map((item) => ({ value: item, label: item }))}
                />
              </RumFilterBlock>
            ) : null}
            <RumFilterBlock title={t('rum.traffic.label', '流量')}>
              <TrafficScopeControl block size="small" />
            </RumFilterBlock>
          </>
        }
        mainTitle={
          mode === 'release'
            ? t('rum.views.releaseDetail', '版本明细')
            : t('rum.views.routeDetail', '路由明细')
        }
        mainExtra={
          page ? (
            <>
              {(
                [
                  ['lcp', summary.lcpP75, summary.lcpSamples],
                  ['inp', summary.inpP75, summary.inpSamples],
                  ['cls', summary.clsP75, summary.clsSamples],
                ] as const
              ).map(([metric, value, samples]) => {
                const vital = vitalLabel(metric, value, samples ?? 0);
                const active = sort === metric;
                return (
                  <button
                    key={metric}
                    type="button"
                    className={`inline-flex items-baseline gap-1 rounded-md px-1.5 py-0.5 tabular-nums transition-colors ${
                      active ? 'bg-[var(--color-fill-2)]' : 'hover:bg-[var(--color-fill-1)]'
                    }`}
                    onClick={() => setSort(metric)}
                    title={vital.count
                      ? t('rum.views.samples', '{n} 个样本', { n: vital.count })
                      : t('rum.views.noSample', '无样本')}
                  >
                    <span className={`font-mono text-[13px] font-semibold ${toneTextClass(vital.tone)}`}>
                      {vital.text}
                    </span>
                    <span className="text-[11px] text-[var(--color-text-3)]">
                      {t(`rum.views.cwv.${metric}`, metric.toUpperCase())}
                      {vital.count > 0 ? ` · ${t('rum.views.samples', '{n} 个样本', { n: vital.count })}` : ''}
                    </span>
                  </button>
                );
              })}
              <span className="tabular-nums text-[var(--color-text-3)]">
                {t('rum.views.rowCount', '{n} 条', { n: sorted.length })}
              </span>
            </>
          ) : null
        }
        main={
          <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
            <div className="flex h-8 shrink-0 flex-wrap items-center justify-end gap-2">
              <Input
                allowClear
                className="!h-8 w-60 !items-center !py-0"
                placeholder={t('rum.views.searchPlaceholder', '搜索路由')}
                prefix={<SearchOutlined className="text-[var(--color-text-3)]" />}
                value={routeQuery}
                onChange={(e) => setRouteQuery(e.target.value)}
              />
              <ExportButton
                rows={sorted as unknown as Record<string, unknown>[]}
                filename="rum-views"
              />
            </div>

            {pending ? (
              <RumTableSkeleton
                size="middle"
                columns={rumSkeletonColumns(mode === 'release' ? releaseColumns : routeColumns)}
              />
            ) : sorted.length === 0 ? (
              <div className="flex min-h-0 flex-1 items-center justify-center">
                {analyticsEmpty ? (
                  <RumDegradedEmpty reason="analytics" />
                ) : (
                  <Empty
                    description={
                      <div>
                        <p className="m-0 text-sm font-semibold">{t('rum.views.empty', '没有视图样本')}</p>
                        <p className="mt-1 text-xs text-[var(--color-text-3)]">
                          {t('rum.views.emptyHint', '选择应用与时间范围后再试。')}
                        </p>
                      </div>
                    }
                  />
                )}
              </div>
            ) : sorted.length > 0 ? (
              <div className="min-h-0 min-w-0 flex-1">
                <CustomTable<RumViewAggregateRow>
                  rowKey="key"
                  dataSource={table.rows}
                  pagination={{
                    current: table.pagination.current,
                    pageSize: table.pagination.pageSize,
                    total: table.pagination.total,
                    showSizeChanger: table.pagination.showSizeChanger,
                    onChange: table.pagination.onChange,
                  }}
                  tableLayout="fixed"
                  size="middle"
                  autoScrollX={false}
                  columns={mode === 'release' ? releaseColumns : routeColumns}
                  onRow={(r) => ({
                    onClick: () => {
                      if (mode === 'release') {
                        router.push(
                          `/rum/releases?application=${encodeURIComponent(application)}&range=${range}`,
                        );
                      } else {
                        const route = r.route || r.key;
                        const routeQuery = route && route !== AGGREGATE_OTHER_ROUTE
                          ? `&route=${encodeURIComponent(route)}`
                          : '';
                        router.push(
                          `/rum/sessions?range=${range}${routeQuery}${
                            application ? `&application=${encodeURIComponent(application)}` : ''
                          }`,
                        );
                      }
                    },
                    className: 'group cursor-pointer transition-colors hover:bg-[var(--color-fill-2)]',
                  })}
                />
              </div>
            ) : null}
          </div>
        }
      />
    </div>
  );
}
