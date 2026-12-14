'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Empty, Input, Select, Spin, Table } from 'antd';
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
  formatBitRate,
  formatByteRate,
  formatPair,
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

const SORT_FIELDS = new Set(['if_descr', 'in_rate', 'out_rate', 'error_rate', 'discard_rate']);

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

  const columns: ColumnsType<InterfaceBoardRow> = useMemo(() => [
    { title: '名称', dataIndex: 'if_descr', key: 'if_descr', sorter: true },
    { title: '索引', dataIndex: 'if_index', key: 'if_index', width: 88 },
    {
      title: '带宽',
      dataIndex: 'bandwidth_bps',
      key: 'bandwidth_bps',
      render: (value: number | null) => formatBitRate(value)
    },
    {
      title: '状态',
      dataIndex: 'oper_status',
      key: 'oper_status',
      width: 140,
      render: (value: number | null) => operStatusLabel(value)
    },
    {
      title: '入流量',
      dataIndex: 'in_rate',
      key: 'in_rate',
      sorter: true,
      render: (value: number | null) => formatByteRate(value)
    },
    {
      title: '出流量',
      dataIndex: 'out_rate',
      key: 'out_rate',
      sorter: true,
      render: (value: number | null) => formatByteRate(value)
    },
    {
      title: '错包',
      key: 'error_rate',
      sorter: true,
      render: (_value, row) => formatPair(row.in_errors, row.out_errors)
    },
    {
      title: '丢包',
      key: 'discard_rate',
      sorter: true,
      render: (_value, row) => formatPair(row.in_discards, row.out_discards)
    },
    {
      title: '未结束告警',
      dataIndex: 'active_alert_count',
      key: 'active_alert_count',
      width: 120,
      render: (value: number) => value > 0 && alertHref
        ? <a href={alertHref}>{value}</a>
        : value
    }
  ], [alertHref]);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Input.Search
          allowClear
          placeholder="接口名称"
          value={keyword}
          onChange={(event) => setKeyword(event.target.value)}
          onSearch={(value) => setAppliedKeyword(value.trim())}
          className="w-[240px]"
        />
        <Select
          mode="multiple"
          allowClear
          placeholder="操作状态"
          value={operStatuses}
          options={OPER_STATUS_OPTIONS.map((item) => ({ value: item.value, label: item.label }))}
          onChange={setOperStatuses}
          className="min-w-[220px]"
          maxTagCount="responsive"
        />
        <Checkbox checked={hasError} onChange={(event) => setHasError(event.target.checked)}>有错包</Checkbox>
        <Checkbox checked={hasDiscard} onChange={(event) => setHasDiscard(event.target.checked)}>有丢包</Checkbox>
      </div>
      {listError ? <Alert type="error" showIcon message={listError} /> : null}
      <Table<InterfaceBoardRow>
        size="small"
        rowKey="if_index"
        loading={listLoading}
        columns={columns}
        dataSource={rows}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        rowSelection={{
          selectedRowKeys: selectedKeys,
          onChange: (keys) => setSelectedKeys(keys.map(String))
        }}
        onRow={(record) => ({
          onClick: () => setSelectedKeys([record.if_index])
        })}
        onChange={(_pagination, _filters, sorter) => {
          const current = Array.isArray(sorter) ? sorter[0] : sorter;
          const field = String(current?.columnKey || current?.field || '');
          if (!SORT_FIELDS.has(field) || !current?.order) return;
          setOrderBy(field);
          setOrderDir(current.order === 'ascend' ? 'asc' : 'desc');
        }}
        locale={{ emptyText: listLoading ? <Spin /> : <Empty description="未采集到接口指标" /> }}
      />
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
        <a href={alertHref}>该接口有 {selected[0].active_alert_count} 条未结束告警</a>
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
          查看该设备的未结束告警
        </Button>
      ) : null}
    </div>
  );
}
