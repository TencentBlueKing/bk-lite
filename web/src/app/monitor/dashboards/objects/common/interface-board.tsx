'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Empty, Input, Select, Spin } from 'antd';
import type { TableProps } from 'antd/es/table';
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
import type { EntityTableRow } from '../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../host/layered/entity-table';
import {
  INTERFACE_TREND_METRICS,
  InterfaceBoardRow,
  OPER_STATUS_OPTIONS,
  TrendMetricSpec,
  bitColumnScale,
  bitUnit,
  byteColumnScale,
  byteUnit,
  columnFlagOn,
  formatCountPair,
  formatScaledNumber,
  indexFilter,
  operStatusCodes,
  operStatusLabel
} from './interface-board-format';
import board from './interface-board.module.scss';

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

const SORT_FIELDS = new Set(['if_descr', 'in_rate', 'out_rate', 'error_rate', 'discard_rate']);
const STATUS_FILTERS = OPER_STATUS_OPTIONS.map((item) => ({
  text: item.label,
  value: String(item.value)
}));
const ERROR_FILTER = 'has_error';
const DISCARD_FILTER = 'has_discard';
const SELECTION_COLUMN_WIDTH = 32;

const pickMetric = (catalog: MetricItem[], spec: TrendMetricSpec) =>
  spec.names.map((name) => catalog.find((item) => item.name === name)).find(Boolean);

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
    unit={(metric.unit || 'none') as MetricUnit}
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
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [operStatuses, setOperStatuses] = useState<number[]>([]);
  const [hasError, setHasError] = useState(false);
  const [hasDiscard, setHasDiscard] = useState(false);
  const [orderBy, setOrderBy] = useState('in_rate');
  const [orderDir, setOrderDir] = useState<'asc' | 'desc'>('desc');
  const [rows, setRows] = useState<InterfaceBoardRow[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [catalog, setCatalog] = useState<MetricItem[]>([]);
  const [compareKey, setCompareKey] = useState(INTERFACE_TREND_METRICS[0].key);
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
    post('/monitor/api/metrics_instance/interface_board', {
      monitor_object_id: dashboard.monitorObjectId,
      instance_id: dashboard.instanceId,
      keyword: appliedKeyword,
      oper_statuses: operStatuses,
      has_error: hasError,
      has_discard: hasDiscard,
      order_by: orderBy,
      order_dir: orderDir
    }).then((data: { items?: InterfaceBoardRow[] }) => {
      if (cancelled) return;
      const items = Array.isArray(data?.items) ? data.items : [];
      setRows(items);
      setSelectedKeys((current) => {
        const kept = current.filter((key) => items.some((row) => row.if_index === key));
        if (kept.length) return kept;
        return items[0] ? [items[0].if_index] : [];
      });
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
    hasDiscard,
    hasError,
    operStatuses,
    orderBy,
    orderDir,
    post
  ]);

  const visibleSpecs = selected.length > 1
    ? INTERFACE_TREND_METRICS.filter((item) => item.key === compareKey)
    : selected.length === 1
      ? INTERFACE_TREND_METRICS
      : [];

  useEffect(() => {
    const start = dashboard.timeValues?.timeRange?.[0];
    const end = dashboard.timeValues?.timeRange?.[1];
    const picked = rowsRef.current.filter((row) => selectedKeys.includes(row.if_index));
    const specs = picked.length > 1
      ? INTERFACE_TREND_METRICS.filter((item) => item.key === compareKey)
      : picked.length === 1
        ? INTERFACE_TREND_METRICS
        : [];
    if (!picked.length || !dashboard.instanceId || !start || !end) {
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
    compareKey,
    dashboard.instanceId,
    dashboard.metricsRefreshSignal,
    dashboard.monitorObjectId,
    dashboard.timeValues,
    post,
    selectedKeys,
    selectionKey
  ]);

  const entities = useMemo<EntityTableRow[]>(() => rows.map((row) => ({
    key: row.if_index,
    labels: {
      if_descr: row.if_descr,
      if_index: row.if_index,
      oper_status: operStatusLabel(row.oper_status)
    },
    values: {
      bandwidth_bps: row.bandwidth_bps,
      in_rate: row.in_rate,
      out_rate: row.out_rate,
      in_errors: row.in_errors,
      out_errors: row.out_errors,
      in_discards: row.in_discards,
      out_discards: row.out_discards,
      active_alert_count: row.active_alert_count
    },
    series: {}
  })), [rows]);

  const columns: LayeredColumn[] = useMemo(() => {
    const bandwidthIndex = bitColumnScale(rows.map((row) => row.bandwidth_bps));
    const inIndex = byteColumnScale(rows.map((row) => row.in_rate));
    const outIndex = byteColumnScale(rows.map((row) => row.out_rate));
    const rateText = (value: number | null, index: number) => formatScaledNumber(value, index);
    return [
      {
        key: 'if_descr',
        title: '名称',
        align: 'left',
        ellipsis: false,
        remoteSort: true,
        render: (row) => row.labels.if_descr
      },
      {
        key: 'if_index',
        title: '索引',
        width: 88,
        align: 'left',
        ellipsis: false,
        render: (row) => row.labels.if_index
      },
      {
        key: 'bandwidth_bps',
        title: `带宽（${bitUnit(bandwidthIndex)}）`,
        align: 'right',
        ellipsis: false,
        render: (row) => rateText(row.values.bandwidth_bps, bandwidthIndex)
      },
      {
        key: 'oper_status',
        title: '状态',
        width: 140,
        align: 'left',
        ellipsis: false,
        filters: STATUS_FILTERS,
        filterMultiple: true,
        filteredValue: operStatuses.length ? operStatuses.map(String) : null,
        render: (row) => row.labels.oper_status
      },
      {
        key: 'in_rate',
        title: `入流量（${byteUnit(inIndex)}）`,
        align: 'right',
        ellipsis: false,
        remoteSort: true,
        render: (row) => rateText(row.values.in_rate, inIndex)
      },
      {
        key: 'out_rate',
        title: `出流量（${byteUnit(outIndex)}）`,
        align: 'right',
        ellipsis: false,
        remoteSort: true,
        render: (row) => rateText(row.values.out_rate, outIndex)
      },
      {
        key: 'error_rate',
        title: '错包（入/出，/s）',
        align: 'right',
        ellipsis: false,
        remoteSort: true,
        filters: [{ text: '有错包', value: ERROR_FILTER }],
        filteredValue: hasError ? [ERROR_FILTER] : null,
        render: (row) => formatCountPair(row.values.in_errors, row.values.out_errors)
      },
      {
        key: 'discard_rate',
        title: '丢包（入/出，/s）',
        align: 'right',
        ellipsis: false,
        remoteSort: true,
        filters: [{ text: '有丢包', value: DISCARD_FILTER }],
        filteredValue: hasDiscard ? [DISCARD_FILTER] : null,
        render: (row) => formatCountPair(row.values.in_discards, row.values.out_discards)
      },
      {
        key: 'active_alert_count',
        title: '告警数量',
        width: 120,
        align: 'right',
        ellipsis: false,
        render: (row) => {
          const value = row.values.active_alert_count ?? 0;
          return value > 0 && alertHref
            ? <a href={alertHref}>{value}</a>
            : value;
        }
      }
    ];
  }, [alertHref, hasDiscard, hasError, operStatuses, rows]);

  const onTableChange: TableProps<EntityTableRow>['onChange'] = (_pagination, filters, sorter, extra) => {
    if (extra.action === 'filter') {
      setOperStatuses(operStatusCodes(filters.oper_status));
      setHasError(columnFlagOn(filters.error_rate, ERROR_FILTER));
      setHasDiscard(columnFlagOn(filters.discard_rate, DISCARD_FILTER));
      return;
    }
    if (extra.action !== 'sort') return;
    const current = Array.isArray(sorter) ? sorter[0] : sorter;
    const field = String(current?.columnKey || current?.field || '');
    if (!SORT_FIELDS.has(field) || !current?.order) return;
    setOrderBy(field);
    setOrderDir(current.order === 'ascend' ? 'asc' : 'desc');
  };

  return (
    <div className="flex flex-col gap-3">
      {listError ? <Alert type="error" showIcon message={listError} /> : null}
      <div className={board.tableChrome}>
        <LayeredEntityTable
          title="接口列表"
          rows={entities}
          columns={columns}
          loading={false}
          spinning={listLoading}
          selectedKey={selectedKeys[0] || ''}
          activeKeys={selectedKeys}
          onSelect={(key) => setSelectedKeys([key])}
          onChange={onTableChange}
          emptyText={<Empty description="未采集到接口指标" />}
          rowSelection={{
            selectedRowKeys: selectedKeys,
            columnWidth: SELECTION_COLUMN_WIDTH,
            onChange: (keys) => setSelectedKeys(keys.map(String))
          }}
          toolbar={(
            <Input.Search
              allowClear
              size="small"
              enterButton
              placeholder="接口名称"
              aria-label="接口名称"
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              onSearch={(value) => setAppliedKeyword(value.trim())}
              className="w-60 max-w-full"
            />
          )}
        />
      </div>
      {selected.length > 1 ? (
        <Select
          value={compareKey}
          options={INTERFACE_TREND_METRICS.map((item) => ({ value: item.key, label: item.title }))}
          onChange={setCompareKey}
          className="w-[200px]"
        />
      ) : null}
      {chartError ? <Alert type="warning" showIcon message={chartError} /> : null}
      {selected.length === 1 && selected[0].active_alert_count > 0 && alertHref ? (
        <a href={alertHref}>该接口有 {selected[0].active_alert_count} 条活跃告警</a>
      ) : null}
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
      {selected.length > 1 ? (
        <Button type="link" href={alertHref} className="self-start px-0">
          查看该设备的活跃告警
        </Button>
      ) : null}
    </div>
  );
}
