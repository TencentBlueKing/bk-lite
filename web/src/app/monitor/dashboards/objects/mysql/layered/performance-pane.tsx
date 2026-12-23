'use client';

import React, { useMemo } from 'react';
import type { MetricUnit } from '../../../shared/types';
import type { ThinLegend } from '../../host/layered/thin-time-series';
import type { ChartData } from '@/app/monitor/types';
import { useDashboardText } from '../../../shared/utils/content-i18n';
import { mergeChartSeries, mergeChartSeriesAligned } from '../../../shared/utils/chart-data';
import type { MetricSeries } from '../types';
import { formatMetricValue } from '../../../shared/utils/format';
import { GrayTabEmptyState, ProSection, ThinTimeSeries } from '../../host/layered/pro-chrome';
import { HOST_PALETTE, HOST_SERIES_COLOR } from '../../host/config';
import { latestChartNumber, latestNumber, numericValue, primaryChartSeries } from '../../host/layered/readings';
import { innodbHasLoad } from './ia';
import { mysqlCategoryText } from './mysql-copy';
import pro from './pro.module.scss';

interface PerformancePaneProps {
  metricMap: Record<string, MetricSeries | undefined>;
  pendingMetricNames: ReadonlySet<string>;
}

const seriesOf = (metric: MetricSeries | undefined) => primaryChartSeries(metric?.viewData);

/** 数字 0 与数字字符串 "0" 都是采点。只有 null、空串和非有限值才算没有这个点。 */
const finiteChartValue = (point: ChartData | undefined): number | null => {
  if (!point) return null;
  const numeric = numericValue(point);
  if (numeric != null) return numeric;
  let bestIndex = Number.POSITIVE_INFINITY;
  let best: number | null = null;
  Object.entries(point).forEach(([key, raw]) => {
    if (!/^value\d+$/.test(key) || typeof raw !== 'string' || !raw.trim()) return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    const index = Number(key.slice(5));
    if (index < bestIndex) {
      bestIndex = index;
      best = parsed;
    }
  });
  return best;
};

const latestFiniteSample = (metric: MetricSeries | undefined): number | null => {
  if (!metric?.viewData?.length || metric.loadState === 'error') return null;
  for (let index = metric.viewData.length - 1; index >= 0; index -= 1) {
    const value = finiteChartValue(metric.viewData[index]);
    if (value != null) return value;
  }
  return null;
};

/** 全 0、单点 0 都留下。不要求至少两个点。 */
const chartPoints = (metric: MetricSeries | undefined): ChartData[] => {
  if (!metric?.viewData?.length || metric.loadState === 'error') return [];
  const result: ChartData[] = [];
  metric.viewData.forEach((point) => {
    const time = Number(point.time);
    const value = finiteChartValue(point);
    if (!Number.isFinite(time) || value == null) return;
    result.push({ time, value1: value });
  });
  return result;
};

const sumSeries = (parts: ChartData[][]): ChartData[] => {
  const buckets = new Map<number, number>();
  parts.forEach((points) => {
    points.forEach((point) => {
      const time = Number(point.time);
      const value = numericValue(point);
      if (!Number.isFinite(time) || value == null) return;
      buckets.set(time, (buckets.get(time) || 0) + value);
    });
  });
  return Array.from(buckets.entries())
    .sort((left, right) => left[0] - right[0])
    .map(([time, value]) => ({ time, value1: value }));
};

const rateReading = (metric: MetricSeries | undefined) => {
  const value = latestFiniteSample(metric);
  if (value == null) {
    if (metric?.loadState === 'success' || metric?.loadState === 'error') return '--';
    return undefined;
  }
  const formatted = formatMetricValue(value, 'cps');
  return `${formatted.value}${formatted.unit || ''}`;
};

/** 图例当前值跟已绘序列走。没有采点时用 `--`，名仍然留下。 */
const seriesReading = (points: ChartData[], unit: 'counts' | 'cps') => {
  const value = latestChartNumber(points);
  if (value == null) return '--';
  const formatted = formatMetricValue(value, unit);
  return `${formatted.value}${formatted.unit || ''}`;
};

const durationReading = (metric: MetricSeries | undefined) => {
  const value = latestNumber(metric);
  if (value == null) return undefined;
  const formatted = formatMetricValue(value, 'ms');
  return `${formatted.value}${formatted.unit || ''}`;
};

const percentReading = (metric: MetricSeries | undefined) => {
  const value = latestNumber(metric);
  if (value == null) return undefined;
  const formatted = formatMetricValue(value, 'percent');
  return `${formatted.value}${formatted.unit || ''}`;
};

function usePrimarySeries(metric: MetricSeries | undefined) {
  const data = metric?.viewData;
  return useMemo(() => primaryChartSeries(data), [data]);
}

export default function PerformancePane({ metricMap, pendingMetricNames }: PerformancePaneProps) {
  const { t } = useDashboardText();
  const maxUsed = usePrimarySeries(metricMap.mysql_max_used_connections);
  const threadsCreated = usePrimarySeries(metricMap.mysql_threads_created_rate);
  const connection = useMemo(() => mergeChartSeriesAligned([
    { key: 'connected', label: mysqlCategoryText(t, 'currentConnections'), data: seriesOf(metricMap.mysql_threads_connected) },
    { key: 'running', label: mysqlCategoryText(t, 'activeSessions'), data: seriesOf(metricMap.mysql_threads_running) }
  ]), [
    metricMap.mysql_threads_connected?.viewData,
    metricMap.mysql_threads_running?.viewData,
    t
  ]);

  const writes = useMemo(() => ({
    insert: seriesOf(metricMap.mysql_com_insert_rate),
    update: seriesOf(metricMap.mysql_com_update_rate),
    delete: seriesOf(metricMap.mysql_com_delete_rate)
  }), [
    metricMap.mysql_com_insert_rate?.viewData,
    metricMap.mysql_com_update_rate?.viewData,
    metricMap.mysql_com_delete_rate?.viewData
  ]);

  const tpsParts = useMemo(() => ({
    commit: chartPoints(metricMap.mysql_com_commit_rate),
    rollback: chartPoints(metricMap.mysql_com_rollback_rate),
    total: chartPoints(metricMap.mysql_tps_rate)
  }), [
    metricMap.mysql_com_commit_rate?.viewData,
    metricMap.mysql_com_rollback_rate?.viewData,
    metricMap.mysql_tps_rate?.viewData
  ]);

  const tpsTotal = tpsParts.total.length
    ? tpsParts.total
    : sumSeries([tpsParts.commit, tpsParts.rollback]);

  const throughput = useMemo(() => mergeChartSeriesAligned([
    { key: 'qps', label: mysqlCategoryText(t, 'qps'), data: seriesOf(metricMap.mysql_queries_rate) },
    { key: 'tps', label: mysqlCategoryText(t, 'tps'), data: tpsTotal }
  ]), [metricMap.mysql_queries_rate?.viewData, t, tpsTotal]);

  const tpsMix = useMemo(() => mergeChartSeriesAligned([
    { key: 'commit', label: mysqlCategoryText(t, 'commit'), data: tpsParts.commit },
    { key: 'rollback', label: mysqlCategoryText(t, 'rollback'), data: tpsParts.rollback }
  ]), [t, tpsParts.commit, tpsParts.rollback]);

  const statementMix = useMemo(() => mergeChartSeries([
    { key: 'insert', label: 'INSERT', data: writes.insert },
    { key: 'update', label: 'UPDATE', data: writes.update },
    { key: 'delete', label: 'DELETE', data: writes.delete }
  ]), [writes]);

  const innodb = useMemo(() => mergeChartSeries([
    { key: 'read', label: mysqlCategoryText(t, 'innodbRead'), data: seriesOf(metricMap.mysql_innodb_data_reads_rate) },
    { key: 'write', label: mysqlCategoryText(t, 'innodbWrite'), data: seriesOf(metricMap.mysql_innodb_data_writes_rate) },
    { key: 'redo', label: mysqlCategoryText(t, 'innodbRedo'), data: seriesOf(metricMap.mysql_innodb_os_log_fsyncs_rate) }
  ]), [
    metricMap.mysql_innodb_data_reads_rate?.viewData,
    metricMap.mysql_innodb_data_writes_rate?.viewData,
    metricMap.mysql_innodb_os_log_fsyncs_rate?.viewData,
    t
  ]);

  const innodbRows = useMemo(() => mergeChartSeries([
    { key: 'read', label: mysqlCategoryText(t, 'rowsRead'), data: seriesOf(metricMap.mysql_innodb_rows_read_rate) },
    { key: 'insert', label: mysqlCategoryText(t, 'rowsInserted'), data: seriesOf(metricMap.mysql_innodb_rows_inserted_rate) },
    { key: 'update', label: mysqlCategoryText(t, 'rowsUpdated'), data: seriesOf(metricMap.mysql_innodb_rows_updated_rate) },
    { key: 'delete', label: mysqlCategoryText(t, 'rowsDeleted'), data: seriesOf(metricMap.mysql_innodb_rows_deleted_rate) }
  ]), [
    metricMap.mysql_innodb_rows_read_rate?.viewData,
    metricMap.mysql_innodb_rows_inserted_rate?.viewData,
    metricMap.mysql_innodb_rows_updated_rate?.viewData,
    metricMap.mysql_innodb_rows_deleted_rate?.viewData,
    t
  ]);

  const buffer = useMemo(() => mergeChartSeries([
    { key: 'hit', label: mysqlCategoryText(t, 'hitRate'), data: seriesOf(metricMap.mysql_buffer_pool_hit_ratio) }
  ]), [metricMap.mysql_buffer_pool_hit_ratio?.viewData, t]);
  const dirty = usePrimarySeries(metricMap.mysql_buffer_pool_dirty_ratio);
  const deadlocks = usePrimarySeries(metricMap.mysql_innodb_deadlocks_rate);

  const abortedConnects = usePrimarySeries(metricMap.mysql_aborted_connects_rate);
  const abortedClients = usePrimarySeries(metricMap.mysql_aborted_clients_rate);
  const slowQueries = usePrimarySeries(metricMap.mysql_slow_queries_rate);
  const selectScan = usePrimarySeries(metricMap.mysql_select_scan_rate);
  const rowLockWaits = usePrimarySeries(metricMap.mysql_innodb_row_lock_waits_rate);
  const rowLockTime = usePrimarySeries(metricMap.mysql_innodb_row_lock_time_avg);
  const scanSeries = useMemo(() => mergeChartSeriesAligned([
    { key: 'slow', label: mysqlCategoryText(t, 'kpiSlow'), data: slowQueries },
    { key: 'selectScan', label: mysqlCategoryText(t, 'selectScan'), data: selectScan }
  ]), [slowQueries, selectScan, t]);
  const lockSeries = useMemo(() => mergeChartSeriesAligned([
    { key: 'rowLockWaits', label: mysqlCategoryText(t, 'rowLockWaits'), data: rowLockWaits },
    { key: 'deadlocks', label: mysqlCategoryText(t, 'deadlocks'), data: deadlocks }
  ]), [rowLockWaits, deadlocks, t]);
  const lockWaitThreads = usePrimarySeries(metricMap.mysql_process_list_threads_waiting_for_lock);
  const tmpDisk = usePrimarySeries(metricMap.mysql_tmp_disk_table_ratio);
  const tableLockWaits = usePrimarySeries(metricMap.mysql_table_locks_waited_rate);
  const logWaits = usePrimarySeries(metricMap.mysql_innodb_log_waits_rate);
  const dirtyPages = usePrimarySeries(metricMap.mysql_innodb_buffer_pool_pages_dirty);
  const dataFsyncs = usePrimarySeries(metricMap.mysql_innodb_data_fsyncs_rate);

  const empty = mysqlCategoryText(t, 'noCollectData');
  type ChartProps = React.ComponentProps<typeof ThinTimeSeries>;
  interface Line {
    name: string;
    legend: ThinLegend;
  }
  const line = (name: string, label: string, color: string, reading?: string): Line =>
    ({ name, legend: { label, color, reading } });
  const copy = (key: Parameters<typeof mysqlCategoryText>[1]) => mysqlCategoryText(t, key);
  const rateLine = (name: string, label: string, color: string) =>
    line(name, label, color, rateReading(metricMap[name]));
  const count = (points: ChartData[]) => seriesReading(points, 'counts');
  const single = (points: ChartData[]) => points.map((point) => ({ time: point.time, value1: point.value1 }));
  const resolve = (
    title: string,
    unit: MetricUnit,
    data: ChartData[],
    lines: Line[],
    options: {
      hint?: string;
      visibility?: 'always' | 'withData';
      keepLegend?: boolean;
      pendingNames?: string[];
      loadingData?: ChartData[];
      className?: string;
    } = {}
  ) => {
    const needsSamples = options.visibility === 'withData';
    const awaiting = !needsSamples && (options.loadingData ?? data).length === 0 && (
      lines.some(({ name }) => pendingMetricNames.has(name)) ||
      !!options.pendingNames?.some((name) => pendingMetricNames.has(name))
    );
    return {
      visible: options.visibility === 'always' || awaiting || data.length > 0,
      props: {
        title,
        unit,
        data,
        loading: needsSamples ? undefined : awaiting,
        emptyText: empty,
        hint: options.hint,
        keepLegend: options.keepLegend,
        className: options.className,
        legends: lines.map(({ legend }) => legend)
      } satisfies ChartProps
    };
  };
  const connections = resolve(copy('connectionsAndSessions'), 'counts', connection, [
    line('mysql_threads_connected', copy('currentConnections'), HOST_SERIES_COLOR.memUsed,
      seriesReading(seriesOf(metricMap.mysql_threads_connected), 'counts')),
    line('mysql_threads_running', copy('activeSessions'), HOST_SERIES_COLOR.load1,
      seriesReading(seriesOf(metricMap.mysql_threads_running), 'counts'))
  ], { hint: copy('connectionsHint'), keepLegend: true });
  const throughputChart = resolve(copy('qpsTps'), 'cps', throughput, [
    line('mysql_queries_rate', copy('qps'), HOST_SERIES_COLOR.memAvailable,
      seriesReading(seriesOf(metricMap.mysql_queries_rate), 'cps')),
    line('mysql_tps_rate', copy('tps'), HOST_PALETTE.orange, seriesReading(tpsTotal, 'cps'))
  ], { hint: copy('qpsTpsHint'), keepLegend: true,
    pendingNames: ['mysql_com_commit_rate', 'mysql_com_rollback_rate'] });
  const max = resolve(copy('maxUsedConnections'), 'counts', single(maxUsed), [
    line('mysql_max_used_connections', copy('maxUsedConnections'), HOST_PALETTE.neutral, count(maxUsed))
  ], { hint: copy('maxUsedConnectionsHint'), visibility: 'withData' });
  const created = resolve(copy('threadsCreated'), 'cps', single(threadsCreated), [
    rateLine('mysql_threads_created_rate', copy('threadsCreated'), HOST_SERIES_COLOR.load5)
  ], { visibility: 'withData' });
  // TPS 可回退到总速率序列，等待状态仍取决于提交和回滚两条明细曲线。
  const tps = resolve(copy('tpsChart'), 'cps', tpsMix.length ? tpsMix : mergeChartSeries([
    { key: 'tps', label: copy('tps'), data: tpsTotal }
  ]), tpsMix.length ? [
    rateLine('mysql_com_commit_rate', copy('commit'), HOST_SERIES_COLOR.memAvailable),
    rateLine('mysql_com_rollback_rate', copy('rollback'), HOST_PALETTE.rose)
  ] : [rateLine('mysql_tps_rate', copy('tps'), HOST_PALETTE.orange)],
  { hint: copy('tpsHint'), keepLegend: true,
    pendingNames: ['mysql_tps_rate', 'mysql_com_commit_rate', 'mysql_com_rollback_rate'],
    loadingData: tpsMix });
  const rows = resolve(copy('innodbRows'), 'cps', innodbRows, [
    rateLine('mysql_innodb_rows_read_rate', copy('rowsRead'), HOST_SERIES_COLOR.memUsed),
    rateLine('mysql_innodb_rows_inserted_rate', copy('rowsInserted'), HOST_PALETTE.orange),
    rateLine('mysql_innodb_rows_updated_rate', copy('rowsUpdated'), HOST_SERIES_COLOR.load5),
    rateLine('mysql_innodb_rows_deleted_rate', copy('rowsDeleted'), HOST_PALETTE.rose)
  ], { hint: copy('innodbRowsHint') });
  const writesChart = resolve(copy('writeStatements'), 'cps', statementMix, [
    rateLine('mysql_com_insert_rate', 'INSERT', HOST_PALETTE.orange),
    rateLine('mysql_com_update_rate', 'UPDATE', HOST_SERIES_COLOR.load5),
    rateLine('mysql_com_delete_rate', 'DELETE', HOST_PALETTE.rose)
  ]);
  const innodbChart = resolve(copy('innodbRw'), 'cps', innodb, [
    rateLine('mysql_innodb_data_reads_rate', copy('innodbRead'), HOST_SERIES_COLOR.diskRead),
    rateLine('mysql_innodb_data_writes_rate', copy('innodbWrite'), HOST_SERIES_COLOR.diskWrite),
    rateLine('mysql_innodb_os_log_fsyncs_rate', copy('innodbRedoShort'), HOST_SERIES_COLOR.load1)
  ], { hint: copy('innodbRwHint'), className: pro.pairFill });
  const bufferChart = resolve(copy('bufferHit'), 'percent', buffer, [
    line('mysql_buffer_pool_hit_ratio', copy('hitRate'), HOST_SERIES_COLOR.cpu)
  ], { hint: copy('bufferHitHint'), visibility: 'always' });
  const dirtyChart = resolve(copy('dirtyRatio'), 'percent', single(dirty), [
    line('mysql_buffer_pool_dirty_ratio', copy('dirtyRatio'), HOST_PALETTE.amber,
      percentReading(metricMap.mysql_buffer_pool_dirty_ratio))
  ], { hint: copy('dirtyRatioHint') });
  const dirtyPagesChart = resolve(copy('dirtyPages'), 'counts', single(dirtyPages), [
    line('mysql_innodb_buffer_pool_pages_dirty', copy('dirtyPages'), HOST_PALETTE.amber, count(dirtyPages))
  ], { hint: copy('dirtyPagesHint') });
  const fsyncChart = resolve(copy('dataFsyncs'), 'cps', single(dataFsyncs), [
    rateLine('mysql_innodb_data_fsyncs_rate', copy('dataFsyncs'), HOST_SERIES_COLOR.diskWrite)
  ], { hint: copy('dataFsyncsHint') });
  const abortedConnectChart = resolve(copy('abortedConnects'), 'cps', single(abortedConnects), [
    line('mysql_aborted_connects_rate', copy('abortedConnects'), HOST_PALETTE.rose)
  ], { hint: copy('abortedConnectsHint'), visibility: 'withData' });
  const abortedClientChart = resolve(copy('abortedClients'), 'cps', single(abortedClients), [
    line('mysql_aborted_clients_rate', copy('abortedClients'), HOST_PALETTE.orange)
  ], { hint: copy('abortedClientsHint'), visibility: 'withData' });
  const lockWait = resolve(copy('lockWaitSessions'), 'counts', single(lockWaitThreads), [
    line('mysql_process_list_threads_waiting_for_lock', copy('lockWaitSessions'), HOST_PALETTE.orange,
      count(lockWaitThreads))
  ], { hint: copy('lockWaitSessionsHint'), visibility: 'always' });
  const tmp = resolve(copy('tmpDiskRatio'), 'percent', single(tmpDisk), [
    line('mysql_tmp_disk_table_ratio', copy('tmpDiskRatio'), HOST_SERIES_COLOR.load5,
      percentReading(metricMap.mysql_tmp_disk_table_ratio))
  ], { hint: copy('tmpDiskRatioHint'), visibility: 'always' });
  const tableLock = resolve(copy('tableLockWaits'), 'cps', single(tableLockWaits), [
    rateLine('mysql_table_locks_waited_rate', copy('tableLockWaits'), HOST_PALETTE.amber)
  ], { hint: copy('tableLockWaitsHint'), visibility: 'always' });
  const logWait = resolve(copy('logWaits'), 'cps', single(logWaits), [
    rateLine('mysql_innodb_log_waits_rate', copy('logWaits'), HOST_PALETTE.orange)
  ], { hint: copy('logWaitsHint') });
  const scan = resolve(copy('scan'), 'cps', scanSeries, [
    rateLine('mysql_slow_queries_rate', copy('kpiSlow'), HOST_SERIES_COLOR.load1),
    rateLine('mysql_select_scan_rate', copy('selectScan'), HOST_SERIES_COLOR.memAvailable)
  ], { hint: copy('scanHint'), keepLegend: true });
  const locks = resolve(copy('locks'), 'cps', lockSeries, [
    rateLine('mysql_innodb_row_lock_waits_rate', copy('rowLockWaits'), HOST_PALETTE.orange),
    rateLine('mysql_innodb_deadlocks_rate', copy('deadlocks'), HOST_PALETTE.rose)
  ], { hint: copy('locksHint'), keepLegend: true });
  const rowLockTimeChart = resolve(copy('rowLockTime'), 'ms', single(rowLockTime), [
    line('mysql_innodb_row_lock_time_avg', copy('rowLockTime'), HOST_PALETTE.rose,
      durationReading(metricMap.mysql_innodb_row_lock_time_avg))
  ], { hint: copy('rowLockTimeHint'), visibility: 'withData' });

  const connectionCharts = [connections, throughputChart, max].filter((chart) => chart.visible);
  const tpsCharts = [tps, rows].filter((chart) => chart.visible);
  const bufferCharts = [bufferChart, dirtyChart, dirtyPagesChart, fsyncChart].filter((chart) => chart.visible);
  const qualityCharts = [abortedConnectChart, abortedClientChart].filter((chart) => chart.visible);
  const scanCharts = [scan, locks, rowLockTimeChart].filter((chart) => chart.visible);
  const cardClass = (wide: boolean) => (wide ? `min-w-0 ${pro.perfWide}` : 'min-w-0');
  const card = (chart: typeof connections, id?: string, wide = false) => (
    <div id={id} className={cardClass(wide)}>
      <ThinTimeSeries {...chart.props} />
    </div>
  );
  const pair = writesChart.visible && innodbChart.visible;

  return (
    <>
      {connectionCharts.length > 0 || created.visible ? (
        <ProSection title={copy('connectionsAndThroughput')}>
          {connectionCharts.length > 0 ? (
            <div className={connectionCharts.length >= 3 ? pro.perfGrid3 : `${pro.perfGrid} ${pro.perfFill}`}
              data-perf-section="connections" data-perf-count={connectionCharts.length}>
              {connections.visible ? card(connections, 'mysql-perf-connections', connectionCharts.length === 1) : null}
              {throughputChart.visible ? card(throughputChart, 'mysql-perf-throughput', connectionCharts.length === 1) : null}
              {max.visible ? card(max, 'mysql-perf-max-used', connectionCharts.length === 1) : null}
            </div>
          ) : null}
          {created.visible ? (
            <div className={`${pro.perfGrid} ${pro.perfFill}`} data-perf-section="threads-created">
              {card(created, undefined, true)}
            </div>
          ) : null}
        </ProSection>
      ) : null}
      {tpsCharts.length > 0 ? (
        <ProSection title={tps.visible ? copy('tpsChart') : copy('innodbRows')}>
          <div className={`${pro.perfGrid} ${pro.perfFill}`}>
            {tps.visible ? card(tps, 'mysql-perf-tps', tpsCharts.length === 1) : null}
            {rows.visible ? card(rows, 'mysql-perf-rows', tpsCharts.length === 1) : null}
          </div>
        </ProSection>
      ) : null}
      {writesChart.visible || innodbChart.visible ? (
        <div className={pair ? pro.pairRowSide : pro.pairRow} data-perf-pair={pair ? 'side' : 'single'}>
          {writesChart.visible ? (
            <ProSection className={pro.pairCol} title={copy('writesAndStatements')}>
              <ThinTimeSeries {...writesChart.props} className={pair ? pro.pairFill : undefined} />
            </ProSection>
          ) : null}
          {innodbChart.visible ? (
            <ProSection id="mysql-perf-innodb" className={pro.pairCol} title={copy('innodb')}>
              {innodbHasLoad(metricMap) || innodbChart.props.loading ? (
                <ThinTimeSeries {...innodbChart.props} emptyText={undefined} />
              ) : (
                <div className={pro.innodbEmpty}>
                  <GrayTabEmptyState title={innodb.length > 0 ? copy('innodbQuiet') : empty}
                    hint={copy('innodbQuietHint')} />
                </div>
              )}
            </ProSection>
          ) : null}
        </div>
      ) : null}
      <ProSection title={copy('bufferPool')}>
        <div className={`${pro.perfGrid} ${pro.perfFill}`} data-perf-count={bufferCharts.length}>
          {card(bufferChart, 'mysql-perf-buffer', bufferCharts.length === 1)}
          {dirtyChart.visible ? card(dirtyChart, 'mysql-perf-dirty') : null}
          {dirtyPagesChart.visible ? card(dirtyPagesChart, 'mysql-perf-dirty-pages') : null}
          {fsyncChart.visible ? card(fsyncChart, 'mysql-perf-data-fsyncs') : null}
        </div>
      </ProSection>
      {qualityCharts.length > 0 ? (
        <ProSection id="mysql-perf-quality" title={copy('connectionQuality')}>
          <div className={`${pro.perfGrid} ${pro.perfFill}`} data-perf-section="quality">
            {abortedConnectChart.visible ? card(abortedConnectChart, undefined, qualityCharts.length === 1) : null}
            {abortedClientChart.visible ? card(abortedClientChart, undefined, qualityCharts.length === 1) : null}
          </div>
        </ProSection>
      ) : null}
      <ProSection id="mysql-perf-scan-lock" title={copy('scanAndLock')}>
        <div className={`${pro.perfGrid} ${pro.perfFill}`} data-perf-section="scan-lock"
          data-perf-count={3 + Number(logWait.visible)}>
          {card(lockWait, 'mysql-perf-lock-wait')}
          {card(tmp, 'mysql-perf-tmp-disk')}
          {card(tableLock, 'mysql-perf-table-lock')}
          {logWait.visible ? card(logWait, 'mysql-perf-log-waits') : null}
        </div>
        {scanCharts.length > 0 ? (
          <div className={`${pro.perfGrid} ${pro.perfFill}`} data-perf-section="scan-lock-merged"
            data-perf-count={scanCharts.length}>
            {scan.visible ? card(scan, undefined, scanCharts.length === 1) : null}
            {locks.visible ? card(locks, undefined, scanCharts.length === 1) : null}
            {rowLockTimeChart.visible ? card(rowLockTimeChart, undefined, scanCharts.length === 1) : null}
          </div>
        ) : null}
      </ProSection>
    </>
  );
}
