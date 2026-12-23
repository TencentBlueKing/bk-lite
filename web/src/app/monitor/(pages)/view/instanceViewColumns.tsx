'use client';

import React from 'react';
import { Progress, Radio, theme } from 'antd';
import {
  ChartData,
  ColumnItem,
  MetricItem,
  ObjectItem,
  TableDataItem
} from '@/app/monitor/types';
import { MiniTrendChart } from '@/app/monitor/dashboards/shared/widgets/mini-trend-chart';
import { ListItem } from '@/types';
import {
  getBaseInstanceColumn,
  getEnumColor,
  isStringArray
} from '@/app/monitor/utils/common';
import { getDisplayFieldType } from '@/app/monitor/utils/displayFieldType';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import MetricDimensionTooltip from './metricDimensionTooltip';
import { resolveDisplayMetric } from './displayFieldMetric';

export type DisplayCol = NonNullable<ObjectItem['display_fields']>[number];

const DISPLAY_FIELD_KEY_SEP = '::';
const FIELD_DISPLAY_KEY_PREFIX = 'field';

export const INSTANCE_VIEW_ACTION_KEY = 'action';

// 云平台子对象的 IP 由采集 label 提供，走展示字段列；标记为该 role 后按内置 IP 列渲染，
// 与基础对象的 asset.ip 摘要列保持同一列头与位置。
export const RESOURCE_IP_ROLE = 'resource_ip';
export const NAMESPACE_ROLE = 'namespace';

// 字段展示列的筛选参数键，与主机 asset.ip 的筛选参数互不影响（后端 FIELD_PARAM_PREFIX）。
export const displayFieldParamKey = (field?: string) => `field:${field ?? ''}`;

const isResourceIpColumn = (col: DisplayCol) =>
  col.type === 'field' && col.role === RESOURCE_IP_ROLE;

const isNamespaceColumn = (col: DisplayCol) =>
  col.type === 'field' && col.role === NAMESPACE_ROLE;

const isRoleFieldColumn = (col: DisplayCol) =>
  col.type === 'field' && Boolean(col.role);

const fieldColumnTitle = (col: DisplayCol, t?: (key: string) => string) => {
  if (isResourceIpColumn(col) && t) return t('monitor.views.assetIp');
  if (isNamespaceColumn(col) && t) return t('monitor.views.namespace');
  return col.name;
};

export interface DisplaySparkPoint {
  time: number;
  value: number;
}

/** 只有网站拨测实例列表要趋势。策略选实例和 Hive 不传。 */
export const instanceListIncludesSpark = (objectName?: string) =>
  objectName === 'Website';

const readSparkPoints = (raw: unknown): DisplaySparkPoint[] | undefined => {
  if (!Array.isArray(raw)) return undefined;
  const points: DisplaySparkPoint[] = [];
  raw.forEach((item) => {
    if (!item || typeof item !== 'object') return;
    const time = Number((item as { time?: unknown }).time);
    const value = Number((item as { value?: unknown }).value);
    if (!Number.isFinite(time) || !Number.isFinite(value)) return;
    points.push({ time, value });
  });
  return points.length ? points : undefined;
};

export const displayFieldKey = (
  plugin?: string,
  metric?: string,
  field?: string
): string => {
  if (field) {
    return `${FIELD_DISPLAY_KEY_PREFIX}${DISPLAY_FIELD_KEY_SEP}${plugin}${DISPLAY_FIELD_KEY_SEP}${metric}${DISPLAY_FIELD_KEY_SEP}${field}`;
  }
  return plugin ? `${plugin}${DISPLAY_FIELD_KEY_SEP}${metric}` : (metric ?? '');
};

const PROCESS_UNION_MAX_METRICS = new Set(['process_alive', 'process_matched_count']);

const readMetricCell = (
  record: TableDataItem,
  binding: { plugin?: string; metric?: string; field?: string },
  col: DisplayCol
) => {
  const key = displayFieldKey(
    binding.plugin,
    binding.metric,
    col.type === 'field' ? binding.field : undefined
  );
  const cell = record[key] as
    | { value?: string | number; unit?: string }
    | string
    | number
    | undefined;
  const metricCell =
    cell && typeof cell === 'object'
      ? (cell as { value?: string | number; unit?: string; spark?: unknown })
      : undefined;
  return { metricCell, value: metricCell?.value };
};

export const resolveDisplayCell = (record: TableDataItem, col: DisplayCol) => {
  const unionMax = (col.metrics || []).some((binding) =>
    PROCESS_UNION_MAX_METRICS.has(binding.metric || '')
  );
  if (unionMax && col.type !== 'field') {
    let chosen:
      | {
          value: string | number;
          unit?: string;
          spark?: unknown;
          metricName?: string;
          pluginName?: string;
        }
      | undefined;
    for (const binding of col.metrics || []) {
      const { metricCell, value } = readMetricCell(record, binding, col);
      if (value == null || value === '') {
        continue;
      }
      const numeric = Number(value);
      const chosenNumeric = chosen ? Number(chosen.value) : Number.NEGATIVE_INFINITY;
      if (!chosen || (Number.isFinite(numeric) && numeric > chosenNumeric)) {
        chosen = {
          value,
          unit: metricCell?.unit,
          spark: metricCell?.spark,
          metricName: binding.metric,
          pluginName: binding.plugin
        };
      }
    }
    if (chosen) {
      return {
        value: chosen.value,
        unit: chosen.unit,
        spark: readSparkPoints(chosen.spark),
        metricName: chosen.metricName,
        pluginName: chosen.pluginName
      };
    }
  }
  for (const binding of col.metrics || []) {
    const key = displayFieldKey(
      binding.plugin,
      binding.metric,
      col.type === 'field' ? binding.field : undefined
    );
    const cell = record[key] as
      | { value?: string | number; unit?: string }
      | string
      | number
      | undefined;
    if (col.type === 'field') {
      if (cell != null && cell !== '') {
        return {
          value: cell as string | number,
          unit: undefined,
          spark: undefined,
          metricName: binding.metric,
          pluginName: binding.plugin
        };
      }
      continue;
    }
    const metricCell =
      cell && typeof cell === 'object'
        ? (cell as { value?: string | number; unit?: string; spark?: unknown })
        : undefined;
    const v = metricCell?.value;
    if (v != null && v !== '') {
      return {
        value: v,
        unit: metricCell?.unit,
        spark: readSparkPoints(metricCell?.spark),
        metricName: binding.metric,
        pluginName: binding.plugin
      };
    }
  }
  const primary = col.metrics?.[0]?.metric;
  return {
    value: undefined as string | number | undefined,
    unit: undefined as string | undefined,
    spark: undefined as DisplaySparkPoint[] | undefined,
    metricName: primary,
    pluginName: col.metrics?.[0]?.plugin
  };
};

const DisplaySpark = ({ points }: { points?: DisplaySparkPoint[] }) => {
  const { token } = theme.useToken();
  if (!points?.length) return null;
  const data: ChartData[] = points.map((point) => ({
    time: point.time,
    value1: point.value
  }));
  return (
    <span
      className="inline-block h-5 w-24 shrink-0"
      data-testid="instance-metric-spark"
    >
      <MiniTrendChart data={data} color={token.colorPrimary} styles={{}} />
    </span>
  );
};

const formatSparkPercent = (value: string | number | undefined) => {
  if (value == null || value === '') return '--';
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return '--';
  return `${getPercent(numeric).toFixed(2)}%`;
};

const getPercent = (value: number) => {
  return +(+value).toFixed(2);
};

interface BuildReportTimeColumnOptions {
  t: (key: string) => string;
  convertToLocalizedTime: (value: string) => string;
  /** 服务端排序受控态：当前排序列的 Ant Design sortOrder */
  sortOrder?: 'ascend' | 'descend' | null;
}

const CHAIN_BLOCKER_LABEL: Record<string, string> = {
  access_node_removed: 'monitor.views.chainBlockerLabel.nodeRemoved',
  access_config_missing: 'monitor.views.chainBlockerLabel.configMissing',
  collector_node_lost: 'monitor.views.chainBlockerLabel.nodeLost',
  collector_abnormal: 'monitor.views.chainBlockerLabel.collectorAbnormal',
  collector_credential_forbidden: 'monitor.views.chainBlockerLabel.credentialForbidden',
  collector_credential_disabled: 'monitor.views.chainBlockerLabel.credentialDisabled',
  collector_credential_not_found: 'monitor.views.chainBlockerLabel.credentialMissing',
  collector_partial: 'monitor.views.chainBlockerLabel.partialReport',
  no_data: 'monitor.views.chainBlockerLabel.noData',
  not_in_group: 'monitor.views.chainBlockerLabel.notInGroup',
  ok: 'monitor.views.chainBlockerLabel.ok'
};

const JOIN_FAILED_MARK = '加入失败';

export const chainBlockerListLabel = (
  blocker: { code?: string; label?: string } | null | undefined,
  t: (key: string) => string
) => {
  const code = String(blocker?.code || '');
  if (!code) return '';
  if (code === 'not_in_group' && String(blocker?.label || '').includes(JOIN_FAILED_MARK)) {
    return t('monitor.views.chainBlockerLabel.joinFailed');
  }
  const key = CHAIN_BLOCKER_LABEL[code];
  return key ? t(key) : String(blocker?.label || '');
};

export const buildChainStatusColumns = ({
  t,
  onOpen,
  problemOnly = false
}: {
  t: (key: string) => string;
  onOpen: (record: TableDataItem) => void;
  problemOnly?: boolean;
}): ColumnItem[] => {
  return [
    {
      title: t('monitor.views.chainBlocker'),
      dataIndex: 'blocker',
      key: 'chain_blocker',
      width: 112,
      filterMultiple: false,
      filteredValue: problemOnly ? ['problem'] : null,
      filterDropdown: ({
        selectedKeys,
        setSelectedKeys,
        confirm
      }: {
        selectedKeys: React.Key[];
        setSelectedKeys: (keys: React.Key[]) => void;
        confirm: (param?: { closeDropdown?: boolean }) => void;
      }) => (
        <div className="p-3">
          <Radio.Group
            className="flex flex-col gap-2"
            value={selectedKeys[0] ? String(selectedKeys[0]) : 'all'}
            onChange={(event) => {
              const value = String(event.target.value);
              setSelectedKeys(value === 'all' ? [] : [value]);
              confirm({ closeDropdown: true });
            }}
          >
            <Radio value="all">{t('monitor.views.chainBlockerAll')}</Radio>
            <Radio value="problem">{t('monitor.views.chainProblemsOnly')}</Radio>
          </Radio.Group>
        </div>
      ),
      render: (_, record) => {
        const code = String(record.blocker?.code || '');
        const label = chainBlockerListLabel(record.blocker, t);
        if (!label) return <>{'—'}</>;
        if (!code || code === 'ok') return <>{label}</>;
        return (
          <button
            type="button"
            className="cursor-pointer border-0 bg-transparent p-0 text-left text-[var(--color-primary)]"
            onClick={() => onOpen(record)}
          >
            {label}
          </button>
        );
      }
    }
  ];
};

export const buildReportTimeColumn = ({
  t,
  convertToLocalizedTime,
  sortOrder = null
}: BuildReportTimeColumnOptions): ColumnItem => ({
  title: t('monitor.views.reportTime'),
  dataIndex: 'time',
  key: 'time',
  onCell: () => ({ style: { minWidth: 160 } }),
  sorter: true,
  sortOrder,
  render: (_, { time }) => (
    <>{time ? convertToLocalizedTime(new Date(time * 1000) + '') : '--'}</>
  )
});

interface BuildDisplayFieldColumnsOptions {
  displayFields: DisplayCol[];
  metrics: MetricItem[];
  getEnumValueUnit: (
    metricItem: any,
    value: string | number | undefined,
    unit: string
  ) => string;
  objectId?: React.Key;
  includeDimensionTooltip?: boolean;
  t?: (key: string) => string;
  fieldFilterOptions?: Record<string, string[]>;
  /** 当前服务端排序列 key 与方向（Ant Design） */
  activeSort?: { key: string; order: 'ascend' | 'descend' } | null;
  /** 网站拨测实例列表才画迷你趋势。默认不画。 */
  includeSpark?: boolean;
}

export const buildDisplayFieldColumns = ({
  displayFields,
  metrics,
  getEnumValueUnit,
  objectId,
  includeDimensionTooltip = true,
  t,
  fieldFilterOptions,
  activeSort = null,
  includeSpark = false
}: BuildDisplayFieldColumnsOptions): ColumnItem[] => {
  const displayCols = (displayFields || [])
    .slice()
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));

  return displayCols.map((col: DisplayCol, colIndex: number) => {
    const primaryMeta = resolveDisplayMetric(metrics, col.metrics?.[0] || {});
    const colType = getDisplayFieldType(primaryMeta);
    const dataKey = col.column_key || `df_${colIndex}`;
    const columnSortOrder =
      activeSort?.key === dataKey ? activeSort.order : null;

    if (col.type === 'field') {
      const filterParam = displayFieldParamKey(col.metrics?.[0]?.field);
      const fieldFilters = (fieldFilterOptions?.[filterParam] || []).map(
        (value) => ({ text: value, value })
      );
      return {
        title: fieldColumnTitle(col, t),
        ...(isRoleFieldColumn(col)
          ? {
            role: col.role,
            filterMultiple: true,
            filterSearch: true,
            filterParam,
            filters: fieldFilters.length ? fieldFilters : undefined
          }
          : {}),
        dataIndex: dataKey,
        key: dataKey,
        onCell: () => ({ style: { minWidth: 150 } }),
        // MVP：field 列不做全局排序，避免误导性本页排序。
        render: (_: unknown, record: TableDataItem) => {
          const value = resolveDisplayCell(record, col).value;
          return (
            <EllipsisWithTooltip
              text={value == null || value === '' ? '--' : String(value)}
              className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
            />
          );
        }
      };
    }

    if (colType === 'progress') {
      return {
        title: col.name,
        dataIndex: dataKey,
        key: dataKey,
        type: 'progress',
        sorter: true,
        sortOrder: columnSortOrder,
        ...(includeSpark
          ? { onCell: () => ({ style: { minWidth: 160 } }) }
          : {}),
        render: (_: unknown, record: TableDataItem) => {
          const cell = resolveDisplayCell(record, col);
          const meta =
            resolveDisplayMetric(metrics, {
              plugin: cell.pluginName,
              metric: cell.metricName
            }) || primaryMeta;
          const hasDimensions = (meta?.dimensions?.length ?? 0) > 1;
          const size: [number, number] = hasDimensions ? [220, 20] : [240, 20];
          const metricUnit = cell.unit || meta?.unit || '';
          const dimensionTooltip =
            includeDimensionTooltip && hasDimensions && objectId != null ? (
              <MetricDimensionTooltip
                instanceId={record.instance_id}
                monitorObjectId={objectId}
                metricInfo={{ metricItem: meta, metricUnit }}
              />
            ) : null;
          if (includeSpark) {
            return (
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <DisplaySpark points={cell.spark} />
                  <span className="whitespace-nowrap text-[var(--color-text-1)]">
                    {formatSparkPercent(cell.value)}
                  </span>
                </div>
                {dimensionTooltip}
              </div>
            );
          }
          return (
            <div className="flex items-center justify-between">
              <Progress
                className="flex"
                strokeLinecap="butt"
                strokeColor="var(--color-primary)"
                showInfo={!!cell.value}
                format={(percent) => (
                  <span style={{ color: 'var(--color-text-1)' }}>
                    {percent?.toFixed(2)}%
                  </span>
                )}
                percent={getPercent(Number(cell.value) || 0)}
                percentPosition={{ align: 'start', type: 'outer' }}
                size={size}
              />
              {dimensionTooltip}
            </div>
          );
        }
      };
    }

    return {
      title: col.name,
      dataIndex: dataKey,
      key: dataKey,
      onCell: () => ({ style: { minWidth: 150 } }),
      ...(colType === 'value'
        ? { sorter: true, sortOrder: columnSortOrder }
        : {}),
      ...(colType === 'enum' &&
      primaryMeta?.name &&
      isStringArray(primaryMeta?.unit || '')
        ? {
          filterMultiple: true,
          filterParam: primaryMeta.name,
          filters: (JSON.parse(primaryMeta.unit || '[]') as ListItem[]).map(
            (item) => ({
              text: String(item.name ?? item.id ?? ''),
              value: String(item.id ?? '')
            })
          )
        }
        : {}),
      render: (_: unknown, record: TableDataItem) => {
        const cell = resolveDisplayCell(record, col);
        const meta =
          resolveDisplayMetric(metrics, {
            plugin: cell.pluginName,
            metric: cell.metricName
          }) || primaryMeta;
        const color = getEnumColor(meta, cell.value);
        const hasDimensions = (meta?.dimensions?.length ?? 0) > 1;
        const metricUnit = cell.unit || meta?.unit || '';
        const metricItem: any = {
          unit: metricUnit,
          name: meta?.name,
          dimensions: meta?.dimensions || []
        };
        return (
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              {includeSpark && colType === 'value' ? (
                <DisplaySpark points={cell.spark} />
              ) : null}
              <span style={{ color }}>
                <EllipsisWithTooltip
                  text={getEnumValueUnit(metricItem, cell.value, metricUnit)}
                  className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
                />
              </span>
            </div>
            {includeDimensionTooltip && hasDimensions && objectId != null && (
              <MetricDimensionTooltip
                instanceId={record.instance_id}
                monitorObjectId={objectId}
                metricInfo={{ metricItem: meta, metricUnit }}
              />
            )}
          </div>
        );
      }
    };
  });
};

interface BuildInstanceViewColumnsOptions {
  objects: ObjectItem[];
  targetObject?: ObjectItem;
  t: (key: string) => string;
  convertToLocalizedTime: (value: string) => string;
  metrics: MetricItem[];
  getEnumValueUnit: (
    metricItem: any,
    value: string | number | undefined,
    unit: string
  ) => string;
  objectId?: React.Key;
  queryData?: any[];
  ipFilterOptions?: string[];
  fieldFilterOptions?: Record<string, string[]>;
  includeDimensionTooltip?: boolean;
  activeSort?: { key: string; order: 'ascend' | 'descend' } | null;
  includeSpark?: boolean;
}

export const buildInstanceViewColumns = ({
  objects,
  targetObject,
  t,
  convertToLocalizedTime,
  metrics,
  getEnumValueUnit,
  objectId,
  queryData,
  ipFilterOptions,
  fieldFilterOptions,
  includeDimensionTooltip = true,
  activeSort = null,
  includeSpark = false
}: BuildInstanceViewColumnsOptions): ColumnItem[] => {
  const displayColumns = buildDisplayFieldColumns({
    displayFields: targetObject?.display_fields || [],
    metrics,
    getEnumValueUnit,
    objectId,
    includeDimensionTooltip,
    t,
    fieldFilterOptions,
    activeSort,
    includeSpark
  });
  // 命名空间紧跟集群列；内置 IP 列再跟其后，与基础对象的 asset.ip 摘要列同位置；
  // 其余展示列排在上报时间之后。
  const namespaceColumns = displayColumns.filter(
    (column) => column.role === NAMESPACE_ROLE
  );
  const resourceIpColumns = displayColumns.filter(
    (column) => column.role === RESOURCE_IP_ROLE
  );
  const restDisplayColumns = displayColumns.filter(
    (column) =>
      column.role !== RESOURCE_IP_ROLE && column.role !== NAMESPACE_ROLE
  );
  return [
    ...getBaseInstanceColumn({
      objects,
      row: targetObject,
      t,
      queryData,
      ipFilterOptions
    }),
    ...namespaceColumns,
    ...resourceIpColumns,
    buildReportTimeColumn({
      t,
      convertToLocalizedTime,
      sortOrder: activeSort?.key === 'time' ? activeSort.order : null
    }),
    ...restDisplayColumns
  ];
};
