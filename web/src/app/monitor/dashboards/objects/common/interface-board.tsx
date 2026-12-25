'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { DownloadOutlined, SettingFilled } from '@ant-design/icons';
import { Alert, Button, Empty, Select, Spin, Table, Tag, message } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import FieldSettingModal, { type FieldModalRef } from '@/components/custom-table/fieldSettingModal';
import type { ColumnItem, GroupFieldItem } from '@/types';
import type { ColumnsType } from 'antd/es/table';
import { Dayjs } from 'dayjs';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import { monitorAlertListHref } from '@/utils/embeddedModuleHref';
import { calculateQueryStep } from '@/app/monitor/utils/queryStep';
import { renderChart } from '@/app/monitor/utils/common';
import { CHART_COLORS } from '@/app/monitor/constants';
import { ChartData, MetricItem } from '@/app/monitor/types';
import { MetricUnit, TrendLegendItem } from '../../shared/types';
import { TrendChartPanel, TrendChartPanelStyles } from '../../shared/widgets';
import {
  INTERFACE_TREND_METRICS,
  InterfaceBoardRow,
  OPER_STATUS_OPTIONS,
  TrendMetricSpec,
  chartUnitForSpec,
  formatBitRate,
  formatByteRate,
  formatCountRate,
  indexFilter,
  operStatusLabel
} from './interface-board-format';

export interface InterfaceBoardDashboard {
  monitorObjectId: React.Key;
  instanceId: string;
  timeValues: { timeRange: number[] };
  metricsRefreshSignal: number;
  onXRangeChange?: (range: [Dayjs, Dayjs]) => void;
}

interface InterfaceBoardProps {
  dashboard: InterfaceBoardDashboard;
  styles: TrendChartPanelStyles;
}

const COLUMN_STORAGE_KEY = 'monitor.interfaceBoard.columns';
const field = (title: string, key: string): ColumnItem => ({ title, key, dataIndex: key });
const COLUMN_GROUPS: GroupFieldItem[] = [
  {
    title: '基本信息',
    key: 'basic',
    child: [
      field('名称', 'if_descr'),
      field('索引', 'if_index'),
      field('带宽', 'bandwidth_bps'),
      field('状态', 'oper_status')
    ]
  },
  {
    title: '指标信息',
    key: 'metrics',
    child: [
      field('入流量', 'in_rate'),
      field('出流量', 'out_rate'),
      field('错包', 'error_rate'),
      field('丢包', 'discard_rate'),
      field('活跃告警', 'active_alert_count')
    ]
  }
];
const CHOOSABLE_FIELDS = COLUMN_GROUPS.flatMap((group) => group.child);
const ALL_COLUMN_KEYS = CHOOSABLE_FIELDS.map((item) => item.key);
const DEFAULT_COLUMN_KEYS = ALL_COLUMN_KEYS.filter((key) => key !== 'if_index');
const DEFAULT_FIXED_KEYS = ['if_descr'];
const COLUMN_PREF_VERSION = 2;
const PAGE_SIZE_OPTIONS = [10, 20];
const MIN_COLUMN_WIDTH = 72;

const columnSortValue = (row: InterfaceBoardRow, field: string): number | string | null => {
  if (field === 'if_descr') return row.if_descr;
  if (field === 'if_index') {
    const value = Number(row.if_index);
    return Number.isFinite(value) ? value : null;
  }
  if (field === 'error_rate') {
    if (row.in_errors == null && row.out_errors == null) return null;
    return (row.in_errors || 0) + (row.out_errors || 0);
  }
  if (field === 'discard_rate') {
    if (row.in_discards == null && row.out_discards == null) return null;
    return (row.in_discards || 0) + (row.out_discards || 0);
  }
  if (field === 'bandwidth_bps') return row.bandwidth_bps;
  if (field === 'oper_status') return row.oper_status;
  if (field === 'in_rate') return row.in_rate;
  if (field === 'out_rate') return row.out_rate;
  if (field === 'active_alert_count') return row.active_alert_count;
  return null;
};

const sortBoardRows = (rows: InterfaceBoardRow[], field: string, direction: 'asc' | 'desc') => {
  const present: InterfaceBoardRow[] = [];
  const missing: InterfaceBoardRow[] = [];
  rows.forEach((row) => {
    (columnSortValue(row, field) == null ? missing : present).push(row);
  });
  present.sort((left, right) => {
    const a = columnSortValue(left, field);
    const b = columnSortValue(right, field);
    const base = typeof a === 'string' || typeof b === 'string'
      ? String(a).localeCompare(String(b))
      : Number(a) - Number(b);
    return direction === 'asc' ? base : -base;
  });
  return [...present, ...missing];
};

const csvCell = (row: InterfaceBoardRow, key: string) => {
  if (key === 'if_descr') return row.if_descr;
  if (key === 'if_index') return row.if_index;
  if (key === 'bandwidth_bps') return formatBitRate(row.bandwidth_bps);
  if (key === 'oper_status') return operStatusLabel(row.oper_status);
  if (key === 'in_rate') return formatByteRate(row.in_rate);
  if (key === 'out_rate') return formatByteRate(row.out_rate);
  if (key === 'error_rate') return `入 ${formatCountRate(row.in_errors)} 出 ${formatCountRate(row.out_errors)}`;
  if (key === 'discard_rate') return `入 ${formatCountRate(row.in_discards)} 出 ${formatCountRate(row.out_discards)}`;
  if (key === 'active_alert_count') return String(row.active_alert_count || 0);
  return '';
};

const escapeCsv = (value: string) => (
  /[",\n\r]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
);

const ResizeHeaderCell = ({
  width,
  resizeHandler,
  children,
  style,
  ...rest
}: React.ThHTMLAttributes<HTMLTableCellElement> & {
  width?: number;
  resizeHandler?: (width: number) => void;
}) => {
  const startResize = (event: React.MouseEvent) => {
    if (!resizeHandler || !width) return;
    event.preventDefault();
    event.stopPropagation();
    const startX = event.clientX;
    const startWidth = width;
    const move = (ev: MouseEvent) => {
      resizeHandler(Math.max(MIN_COLUMN_WIDTH, startWidth + ev.clientX - startX));
    };
    const stop = () => {
      document.removeEventListener('mousemove', move);
      document.removeEventListener('mouseup', stop);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', stop);
  };
  return (
    <th {...rest} style={{ ...style, position: 'relative' }}>
      {children}
      {width && resizeHandler ? (
        <span
          className="group absolute bottom-0 right-[-5px] z-[2] h-full w-2.5 cursor-col-resize"
          onMouseDown={startResize}
          onClick={(event) => event.stopPropagation()}
        >
          <span className="absolute right-1 top-0 h-full w-px bg-[var(--color-border)] group-hover:bg-[var(--color-primary)]" />
        </span>
      ) : null}
    </th>
  );
};

const SectionHeading = ({ children }: { children: string }) => (
  <div className="flex items-center gap-2 text-[13px] font-semibold text-[var(--color-text-1)]">
    <span className="h-3 w-[3px] shrink-0 rounded-sm bg-[var(--color-primary)]" aria-hidden="true" />
    {children}
  </div>
);

const ratePair = (left: number | null, right: number | null) => (
  <span className="inline-flex flex-col whitespace-nowrap leading-5">
    <span className="text-[var(--color-primary)]">入 {formatCountRate(left)}</span>
    <span className="text-[color:color-mix(in_srgb,var(--color-cyan-600)_78%,var(--color-text-1))]">出 {formatCountRate(right)}</span>
  </span>
);

const readColumnPreference = () => {
  const fallback = { keys: DEFAULT_COLUMN_KEYS, fixed: DEFAULT_FIXED_KEYS };
  if (typeof window === 'undefined') return fallback;
  try {
    const saved = window.localStorage.getItem(COLUMN_STORAGE_KEY);
    const parsed = saved ? JSON.parse(saved) : null;
    if (!parsed || parsed.version !== COLUMN_PREF_VERSION) return fallback;
    const rawKeys = parsed.keys;
    const rawFixed = parsed.fixed;
    const allowed = new Set(ALL_COLUMN_KEYS);
    const keys = (Array.isArray(rawKeys) ? rawKeys : [])
      .filter((item) => typeof item === 'string' && allowed.has(item));
    const fixed = (Array.isArray(rawFixed) ? rawFixed : DEFAULT_FIXED_KEYS)
      .filter((item) => typeof item === 'string' && allowed.has(item));
    const ordered = keys.includes('if_descr')
      ? ['if_descr', ...keys.filter((key) => key !== 'if_descr')]
      : keys;
    return {
      keys: ordered.length ? ordered : DEFAULT_COLUMN_KEYS,
      fixed
    };
  } catch {
    return fallback;
  }
};

const operStatusTag = (code: number | null) => {
  if (code == null) return '--';
  const color = code === 1
    ? 'success'
    : code === 2 || code === 7
      ? 'error'
      : code === 3 || code === 5
        ? 'warning'
        : 'default';
  return <Tag color={color} className="m-0">{operStatusLabel(code)}</Tag>;
};

const pickMetric = (catalog: MetricItem[], spec: TrendMetricSpec) =>
  spec.names.map((name) => catalog.find((item) => item.name === name)).find(Boolean);

const trendUnit = (metric: MetricItem): MetricUnit => {
  const name = metric.name || '';
  const specKey = name.includes('Speed')
    ? 'bandwidth'
    : name.includes('Octets')
      ? 'in_rate'
      : name.includes('Ucast')
        ? 'in_ucast'
        : name.includes('Errors')
          ? 'in_errors'
          : name.includes('Discards')
            ? 'in_discards'
            : '';
  if (!specKey) return (metric.unit || 'none') as MetricUnit;
  return chartUnitForSpec(specKey) as MetricUnit;
};

const legendItems = (data: ChartData[]): TrendLegendItem[] => {
  const details = data[data.length - 1]?.details || {};
  return Object.keys(details).map((key, index) => {
    const dims = details[key] || [];
    const name = dims.find((item) => item.name === 'ifDescr')?.value
      || dims.find((item) => item.name === 'ifIndex')?.value
      || key;
    return {
      label: String(name),
      color: CHART_COLORS[index % CHART_COLORS.length],
      primary: index === 0
    };
  });
};

const InterfaceTrend = ({
  title,
  metric,
  data,
  loading,
  styles,
  onXRangeChange
}: {
  title: string;
  metric: MetricItem;
  data: ChartData[];
  loading: boolean;
  styles: TrendChartPanelStyles;
  onXRangeChange?: (range: [Dayjs, Dayjs]) => void;
}) => (
  <TrendChartPanel
    title={title}
    legends={legendItems(data)}
    data={data}
    metric={metric}
    unit={trendUnit(metric)}
    loading={loading}
    styles={styles}
    allowSelect
    onXRangeChange={onXRangeChange}
    className="min-h-[280px]"
  />
);

export default function InterfaceBoard({ dashboard, styles }: InterfaceBoardProps) {
  const { post } = useApiClient();
  const { getMonitorMetrics } = useMonitorApi();
  const columnSettingRef = useRef<FieldModalRef>(null);
  const initialColumns = useRef(readColumnPreference());
  const [visibleColumnKeys, setVisibleColumnKeys] = useState<string[]>(initialColumns.current.keys);
  const [fixedColumnKeys, setFixedColumnKeys] = useState<string[]>(initialColumns.current.fixed);
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [operStatuses, setOperStatuses] = useState<number[]>([]);
  const [orderBy, setOrderBy] = useState('in_rate');
  const [orderDir, setOrderDir] = useState<'asc' | 'desc'>('desc');
  const [pageSize, setPageSize] = useState(PAGE_SIZE_OPTIONS[0]);
  const [columnWidths, setColumnWidths] = useState<Record<string, number>>({});
  const [rows, setRows] = useState<InterfaceBoardRow[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [catalog, setCatalog] = useState<MetricItem[]>([]);
  const [compareKeys, setCompareKeys] = useState(() => INTERFACE_TREND_METRICS.map((item) => item.key));
  const [charts, setCharts] = useState<Record<string, { data: ChartData[]; metric: MetricItem }>>({});
  const [chartLoading, setChartLoading] = useState(false);
  const [chartError, setChartError] = useState('');

  const selected = rows.filter((row) => selectedKeys.includes(row.if_index));
  const rowsRef = useRef(rows);
  rowsRef.current = rows;
  const selectionKey = selectedKeys.join(',');
  const alertHref = monitorAlertListHref(
    String(dashboard.instanceId || ''),
    String(dashboard.monitorObjectId || '')
  );

  useEffect(() => {
    const names = INTERFACE_TREND_METRICS.flatMap((item) => item.names).join(',');
    let cancelled = false;
    getMonitorMetrics({
      monitor_object_id: dashboard.monitorObjectId,
      name_in: names,
      include_ifmib: true,
      is_ifmib: true,
      page: 1,
      page_size: 50
    }).then((page) => {
      if (!cancelled) setCatalog(page?.items || []);
    }).catch(() => {
      if (!cancelled) setCatalog([]);
    });
    return () => {
      cancelled = true;
    };
  }, [dashboard.monitorObjectId, getMonitorMetrics]);

  useEffect(() => {
    if (!dashboard.instanceId || !dashboard.monitorObjectId) return undefined;
    let cancelled = false;
    setListLoading(true);
    setListError('');
    const applyRows = (items: InterfaceBoardRow[]) => {
      setRows(items);
      return items;
    };
    post('/monitor/api/metrics_instance/interface_board', {
      monitor_object_id: dashboard.monitorObjectId,
      instance_id: dashboard.instanceId,
      keyword: appliedKeyword,
      oper_statuses: operStatuses,
      order_by: 'in_rate',
      order_dir: 'desc'
    }).then((data: { items?: InterfaceBoardRow[] }) => {
      if (cancelled) return;
      const items = applyRows(Array.isArray(data?.items) ? data.items : []);
      setSelectedKeys((current) => current.filter((key) => items.some((row) => row.if_index === key)));
    }).catch((error: Error) => {
      if (cancelled) return;
      setRows([]);
      setListError(error?.message || '接口清单查询失败');
    }).finally(() => {
      if (!cancelled) setListLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [
    appliedKeyword,
    dashboard.instanceId,
    dashboard.metricsRefreshSignal,
    dashboard.monitorObjectId,
    operStatuses,
    post
  ]);

  const visibleSpecs = selected.length
    ? INTERFACE_TREND_METRICS.filter((item) => compareKeys.includes(item.key))
    : [];

  useEffect(() => {
    const now = Date.now();
    const start = dashboard.timeValues?.timeRange?.[0] || now - 15 * 60 * 1000;
    const end = dashboard.timeValues?.timeRange?.[1] || now;
    const picked = rowsRef.current.filter((row) => selectedKeys.includes(row.if_index));
    const specs = picked.length
      ? INTERFACE_TREND_METRICS.filter((item) => compareKeys.includes(item.key))
      : [];
    if (!picked.length || !dashboard.instanceId || start >= end) {
      setCharts({});
      return undefined;
    }
    let cancelled = false;
    setChartLoading(true);
    setChartError('');
    const indexes = picked.map((row) => row.if_index);
    Promise.all(specs.map(async (spec) => {
      const metric = pickMetric(catalog, spec);
      if (!metric) return [spec.key, null] as const;
      const payload = await post('/monitor/api/metrics_instance/query_by_metric_range', {
        monitor_object_id: dashboard.monitorObjectId,
        metric_id: metric.id,
        instance_ids: [dashboard.instanceId],
        start,
        end,
        step: calculateQueryStep(start, end),
        filters: indexFilter(indexes),
        source_unit: metric.unit,
        auto_convert_unit: true
      });
      const series = payload?.data?.result || [];
      const data = renderChart(series, [{
        dimensions: metric.dimensions || [],
        instance_id_keys: metric.instance_id_keys || ['instance_id'],
        instance_id_values: [],
        instance_name: '',
        title: spec.title
      }]);
      return [spec.key, { data, metric }] as const;
    })).then((entries) => {
      if (cancelled) return;
      const next: Record<string, { data: ChartData[]; metric: MetricItem }> = {};
      entries.forEach(([key, value]) => {
        if (value) next[key] = value;
      });
      setCharts(next);
      if (!entries.some(([, value]) => value)) {
        setChartError('当前对象还没有这些接口指标');
      }
    }).catch((error: Error) => {
      if (cancelled) return;
      setCharts({});
      setChartError(error?.message || '接口趋势查询失败');
    }).finally(() => {
      if (!cancelled) setChartLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [
    catalog,
    compareKeys,
    dashboard.instanceId,
    dashboard.metricsRefreshSignal,
    dashboard.monitorObjectId,
    dashboard.timeValues,
    post,
    selectedKeys,
    selectionKey
  ]);

  const sortColumn = (key: string) => ({
    sorter: { compare: () => 0 },
    sortOrder: (orderBy === key ? (orderDir === 'asc' ? 'ascend' : 'descend') : null) as 'ascend' | 'descend' | null
  });
  const columns: ColumnsType<InterfaceBoardRow> = useMemo(() => [
    { title: '名称', dataIndex: 'if_descr', key: 'if_descr', width: 200, ...sortColumn('if_descr') },
    { title: '索引', dataIndex: 'if_index', key: 'if_index', width: 88, ...sortColumn('if_index') },
    {
      title: '带宽',
      dataIndex: 'bandwidth_bps',
      key: 'bandwidth_bps',
      width: 120,
      ...sortColumn('bandwidth_bps'),
      render: (value: number | null) => formatBitRate(value)
    },
    {
      title: '状态',
      dataIndex: 'oper_status',
      key: 'oper_status',
      width: 140,
      ...sortColumn('oper_status'),
      filters: OPER_STATUS_OPTIONS.map((item) => ({ text: item.label, value: item.value })),
      filteredValue: operStatuses,
      filterMultiple: true,
      render: (value: number | null) => operStatusTag(value)
    },
    {
      title: '入流量',
      dataIndex: 'in_rate',
      key: 'in_rate',
      width: 140,
      ...sortColumn('in_rate'),
      render: (value: number | null) => formatByteRate(value)
    },
    {
      title: '出流量',
      dataIndex: 'out_rate',
      key: 'out_rate',
      width: 140,
      ...sortColumn('out_rate'),
      render: (value: number | null) => formatByteRate(value)
    },
    {
      title: '错包',
      key: 'error_rate',
      width: 128,
      ...sortColumn('error_rate'),
      render: (_value, row) => ratePair(row.in_errors, row.out_errors)
    },
    {
      title: '丢包',
      key: 'discard_rate',
      width: 128,
      ...sortColumn('discard_rate'),
      render: (_value, row) => ratePair(row.in_discards, row.out_discards)
    },
    {
      title: '活跃告警',
      dataIndex: 'active_alert_count',
      key: 'active_alert_count',
      width: 120,
      ...sortColumn('active_alert_count'),
      render: (value: number) => {
        if (!value) return <span className="text-[var(--color-text-3)]">0</span>;
        const badge = <Tag color="error" className="m-0">{value}</Tag>;
        return alertHref ? <a href={alertHref}>{badge}</a> : badge;
      }
    }
  ], [alertHref, operStatuses, orderBy, orderDir]);
  const shownColumns = visibleColumnKeys.flatMap((key) => {
    const column = columns.find((item) => String(item.key) === key);
    if (!column) return [];
    const width = columnWidths[key];
    const isLast = key === visibleColumnKeys[visibleColumnKeys.length - 1];
    const { width: definedWidth, ...rest } = column;
    return [{
      ...rest,
      ...(width ? { width } : {}),
      fixed: fixedColumnKeys.includes(key) ? 'left' as const : column.fixed,
      onHeaderCell: () => ({
        width: width || Number(definedWidth) || 120,
        ...(isLast ? {} : {
          resizeHandler: (next: number) => setColumnWidths((current) => ({ ...current, [key]: next }))
        })
      })
    }];
  });
  const sortedRows = useMemo(
    () => sortBoardRows(rows, orderBy, orderDir),
    [orderBy, orderDir, rows]
  );
  const alertCount = selected.reduce((sum, row) => sum + (row.active_alert_count || 0), 0);
  const exportCsv = () => {
    if (!sortedRows.length) {
      message.info('暂无数据可导出');
      return;
    }
    const headers = shownColumns.map((column) => String(column.title || ''));
    const lines = [
      headers.map(escapeCsv).join(','),
      ...sortedRows.map((row) => shownColumns
        .map((column) => escapeCsv(csvCell(row, String(column.key))))
        .join(','))
    ];
    const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    const stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15);
    link.href = url;
    link.download = `interfaces_${stamp}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <SectionHeading>接口清单</SectionHeading>
      <div className="overflow-hidden rounded-md bg-[var(--color-bg)]">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <KeywordSearch
          allowClear
          placeholder="接口名称"
          value={keyword}
          onChange={(event) => {
            setKeyword(event.target.value);
          }}
          onSearch={(value) => {
            setKeyword(value);
            setAppliedKeyword(value.trim());
          }}
          className="w-60"
        />
        {selected.length > 0 ? (
          <Button size="small" onClick={() => setSelectedKeys([])}>
            清空选择
          </Button>
        ) : null}
        <Button
          type="text"
          size="small"
          icon={<DownloadOutlined aria-hidden="true" />}
          className="ml-auto !h-auto shrink-0 !px-1 !text-[13px] !text-[var(--color-text-2)] hover:!text-[var(--color-primary)]"
          onClick={exportCsv}
        >
          导出 CSV
        </Button>
        <FieldSettingModal
          ref={columnSettingRef}
          choosableFields={CHOOSABLE_FIELDS}
          displayFieldKeys={visibleColumnKeys}
          groupFields={COLUMN_GROUPS}
          searchable
          width={900}
          enableFixedFields
          fixedFieldKeys={fixedColumnKeys}
          defaultFixedFieldKeys={DEFAULT_FIXED_KEYS}
          onConfirm={(keys, fixed) => {
            const nextFixed = fixed || [];
            setVisibleColumnKeys(keys);
            setFixedColumnKeys(nextFixed);
            window.localStorage.setItem(COLUMN_STORAGE_KEY, JSON.stringify({
              version: COLUMN_PREF_VERSION,
              keys,
              fixed: nextFixed
            }));
          }}
        />
      </div>
      {listError ? <Alert type="error" showIcon message={listError} /> : null}
      <div className="relative overflow-x-hidden px-3 pb-2">
      <Button
        type="text"
        size="small"
        icon={<SettingFilled />}
        aria-label="列表字段设置"
        title="列表字段设置"
        className="absolute right-3 top-0 z-20 !h-[37px] !w-8 !bg-[var(--color-fill-1)]"
        onClick={() => columnSettingRef.current?.showModal()}
      />
      <Table<InterfaceBoardRow>
        size="small"
        rowKey="if_index"
        loading={listLoading}
        tableLayout="fixed"
        className="[&_.ant-table]:!bg-[var(--color-bg)] [&_.ant-table-content>table]:!w-full [&_.ant-table-thead>tr>th]:!bg-[var(--color-fill-1)] [&_.ant-table-thead>tr>th]:!text-[var(--color-text-3)] [&_.ant-table-thead>tr>th:last-child]:!pr-9 [&_.ant-table-tbody>tr.ant-table-row-selected>td]:!bg-[color-mix(in_srgb,var(--color-primary)_12%,transparent)] [&_.ant-table-tbody>tr.ant-table-row-selected:hover>td]:!bg-[color-mix(in_srgb,var(--color-primary)_12%,transparent)] [&_.ant-table-tbody>tr.ant-table-row-selected>td:first-child]:![box-shadow:inset_3px_0_0_var(--color-primary)]"
        scroll={Object.keys(columnWidths).length ? { x: 'max-content' } : undefined}
        columns={shownColumns}
        dataSource={sortedRows}
        components={{ header: { cell: ResizeHeaderCell } }}
        pagination={{
          pageSize,
          showSizeChanger: true,
          pageSizeOptions: PAGE_SIZE_OPTIONS.map(String),
          showTotal: (total) => `共 ${total} 条`
        }}
        rowClassName={(record) => (
          selectedKeys.includes(record.if_index) ? 'ant-table-row-selected' : ''
        )}
        onRow={(record) => ({
          onClick: (event) => {
            const target = event.target as HTMLElement;
            if (target.closest('a, button')) return;
            setSelectedKeys((current) => (
              current.includes(record.if_index)
                ? current.filter((key) => key !== record.if_index)
                : [...current, record.if_index]
            ));
          }
        })}
        onChange={(pagination, tableFilters, sorter) => {
          const nextSize = Number(pagination.pageSize);
          if (PAGE_SIZE_OPTIONS.includes(nextSize)) setPageSize(nextSize);
          const status = tableFilters.oper_status;
          setOperStatuses(Array.isArray(status) ? status.map((item) => Number(item)) : []);
          const current = Array.isArray(sorter) ? sorter[0] : sorter;
          const field = String(current?.columnKey || current?.field || '');
          if (!field) return;
          if (!current?.order) {
            setOrderBy('in_rate');
            setOrderDir('desc');
            return;
          }
          setOrderBy(field);
          setOrderDir(current.order === 'ascend' ? 'asc' : 'desc');
        }}
        locale={{ emptyText: listLoading ? <Spin /> : <Empty description="未采集到接口指标" /> }}
      />
      </div>
      </div>
      {selected.length > 0 ? (
        <>
          <SectionHeading>接口趋势</SectionHeading>
          {chartError ? <Alert type="warning" showIcon message={chartError} /> : null}
          <div className="flex flex-wrap items-center gap-3">
            <Select
              mode="multiple"
              value={compareKeys}
              maxTagCount={0}
              maxTagPlaceholder={() => `已选 ${compareKeys.length} 个指标`}
              options={INTERFACE_TREND_METRICS.map((item) => ({ value: item.key, label: item.title }))}
              onChange={setCompareKeys}
              className="w-[160px]"
            />
            <span className="inline-flex flex-wrap items-center gap-3 text-[13px]">
              <span>已选 {selected.length} 个接口</span>
              {alertHref ? (
                <a href={alertHref} className="text-[var(--color-primary)]">
                  活跃告警 {alertCount} 条
                </a>
              ) : (
                <span>活跃告警 {alertCount} 条</span>
              )}
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            {visibleSpecs.map((spec) => {
              const chart = charts[spec.key];
              if (!chart) {
                return chartLoading ? <Spin key={spec.key} /> : null;
              }
              return (
                <InterfaceTrend
                  key={spec.key}
                  title={spec.title}
                  metric={chart.metric}
                  data={chart.data}
                  loading={chartLoading}
                  styles={styles}
                  onXRangeChange={dashboard.onXRangeChange}
                />
              );
            })}
          </div>
        </>
      ) : null}
    </div>
  );
}
