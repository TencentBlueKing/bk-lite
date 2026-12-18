'use client';
import React, { useState, useEffect, useRef, useMemo, RefObject } from 'react';
import { Select, Spin, Alert, Tabs } from 'antd';
import { useTranslation } from '@/utils/i18n';
import useMonitorApi from '@/app/monitor/api';
import useEventApi from '@/app/monitor/api/event';
import LineChart from '@/app/monitor/components/charts/lineChart';
import {
  ChartData,
  ChartDataItem,
  MetricItem,
  ThresholdField,
  FilterItem,
  TableDataItem
} from '@/app/monitor/types';
import { SourceFeild } from '@/app/monitor/types/event';
import { InstanceItem } from '@/app/monitor/types/search';
import { renderChart } from '@/app/monitor/utils/common';
import { sanitizeGroupBy } from '@/app/monitor/utils/metricDimensions';
import { MetricExpressionRow } from './metricExpressionTypes';
import {
  buildMetricExpressionPreviewPayload,
  MetricExpressionMode
} from './formulaExpressionUtils';
import {
  compareSpanIssue,
  partitionTimeleftPreviewSeries,
  resolvePreviewChartUnit,
  COMPARE_MODE_TIMELEFT
} from './strategyDetailUtils';

const { Option } = Select;

interface MetricPreviewProps {
  monitorObjId: string | null;
  source: SourceFeild;
  metric: string | null;
  metrics: MetricItem[];
  groupBy: string[];
  groupAlgorithm: string | null;
  conditions: FilterItem[];
  period: number | null;
  periodUnit: string;
  algorithm: string | null;
  threshold: ThresholdField[];
  calculationUnit?: string | null;
  thresholdUnit?: string | null;
  compareMode?: string | null;
  compareValueKind?: string | null;
  compareOffsetHours?: number | null;
  countPredicate?: { method?: string; value?: number | null } | null;
  forecastTarget?: number | null;
  forecastTargetUnit?: string | null;
  forecastLookback?: { type: string; value: number } | null;
  metricRows: MetricExpressionRow[];
  metricExpressionMode: MetricExpressionMode;
  resultName: string;
  expression: string;
  scrollContainerRef?: RefObject<HTMLDivElement | null>;
  anchorRef?: RefObject<HTMLDivElement | null>;
  fixedGroupByList?: string[];
  onSelectedInstanceChange?: (instanceId: string) => void;
  metricsLoading?: boolean;
  emptyScopeMessage?: string;
}

const normalizePreviewWarnings = (warnings: unknown): string[] => {
  if (!Array.isArray(warnings)) {
    return [];
  }

  return warnings
    .map((item) => {
      if (typeof item === 'string') {
        return item;
      }
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>;
        const message = record.message || record.detail || record.code;
        return typeof message === 'string' ? message : JSON.stringify(record);
      }
      return '';
    })
    .filter(Boolean);
};

const MetricPreview: React.FC<MetricPreviewProps> = ({
  monitorObjId,
  source,
  metric,
  metrics,
  groupBy,
  groupAlgorithm,
  conditions,
  period,
  periodUnit,
  algorithm,
  threshold,
  calculationUnit,
  thresholdUnit,
  compareMode,
  compareValueKind,
  compareOffsetHours,
  countPredicate,
  forecastTarget,
  forecastTargetUnit,
  forecastLookback,
  metricRows,
  metricExpressionMode,
  resultName,
  expression,
  scrollContainerRef,
  anchorRef,
  fixedGroupByList = [],
  onSelectedInstanceChange,
  metricsLoading = false,
  emptyScopeMessage
}) => {
  const { t } = useTranslation();
  const { getInstanceList } = useMonitorApi();
  const { previewMonitorPolicy } = useEventApi();
  const [loading, setLoading] = useState<boolean>(false);
  const [instanceLoading, setInstanceLoading] = useState<boolean>(false);
  const [chartData, setChartData] = useState<ChartData[]>([]);
  const [previewChartUnit, setPreviewChartUnit] = useState<string | null>(null);
  const [previewDisplayUnit, setPreviewDisplayUnit] = useState('');
  const [previewError, setPreviewError] = useState<string>('');
  const [previewWarnings, setPreviewWarnings] = useState<string[]>([]);
  const [previewCards, setPreviewCards] = useState<
    Array<{
      ref?: string;
      metric_name?: string;
      chart_unit?: string;
      threshold?: ThresholdField[];
      data?: { unit?: string; data?: { result?: unknown[] } };
    }>
  >([]);
  const [activePreviewRef, setActivePreviewRef] = useState('');
  const [activePreviewThreshold, setActivePreviewThreshold] = useState<
    ThresholdField[] | null
  >(null);
  const [selectedInstance, setSelectedInstance] = useState<string | null>(null);
  const [instances, setInstances] = useState<InstanceItem[]>([]);
  const [allInstances, setAllInstances] = useState<TableDataItem[]>([]);
  const [topOffset, setTopOffset] = useState<number>(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const instanceAbortControllerRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef<number>(0);
  const previewRef = useRef<HTMLDivElement>(null);

  // 逻辑：预览组件始终可见，通过调整 top 值确保不覆盖"基本信息"区域
  useEffect(() => {
    const scrollContainer = scrollContainerRef?.current;
    const anchorElement = anchorRef?.current;
    if (!scrollContainer || !anchorElement) {
      setTopOffset(0);
      return;
    }
    const handleScroll = () => {
      const containerRect = scrollContainer.getBoundingClientRect();
      const anchorRect = anchorElement.getBoundingClientRect();
      // 计算"基本信息"底部相对于滚动容器顶部的位置
      const anchorBottomRelativeToContainer =
        anchorRect.bottom - containerRect.top;
      const minTop = Math.max(0, anchorBottomRelativeToContainer + 16);
      setTopOffset(minTop);
    };
    // 初始计算
    handleScroll();
    scrollContainer.addEventListener('scroll', handleScroll);
    return () => {
      scrollContainer.removeEventListener('scroll', handleScroll);
    };
  }, [scrollContainerRef, anchorRef]);

  useEffect(() => {
    if (!monitorObjId) return;
    getInstances();
  }, [monitorObjId]);

  // 根据 source.type 和 source.values 设置资产列表
  useEffect(() => {
    if (source?.type !== 'instance' || !source?.values?.length) {
      setInstances([]);
      setSelectedInstance(null);
      return;
    }
    // 当 allInstances 已加载时，直接使用其中的名称信息
    const instanceItems: InstanceItem[] = source.values.map((val: string) => {
      const foundInstance = allInstances.find(
        (item) => item.instance_id === val
      );
      return {
        instance_id: val,
        instance_name: foundInstance?.instance_name || val,
        instance_id_values: foundInstance?.instance_id_values || [val]
      };
    });
    setInstances(instanceItems);
    if (instanceItems.length > 0) {
      const currentExists = instanceItems.some(
        (item) => item.instance_id === selectedInstance
      );
      if (!currentExists) {
        setSelectedInstance(instanceItems[0].instance_id);
      }
    }
  }, [source?.type, source?.values, allInstances]);

  useEffect(() => {
    onSelectedInstanceChange?.(selectedInstance || '');
  }, [selectedInstance, onSelectedInstanceChange]);

  // 判断是否可以查询
  const canQuery = useMemo(() => {
    const previewGroupBy =
      metricExpressionMode === 'metric'
        ? sanitizeGroupBy(groupBy)
        : sanitizeGroupBy(metricRows[0]?.groupBy || []);
    const hasMetricExpression =
      metricExpressionMode === 'formula' || metricExpressionMode === 'multi'
        ? metricRows.length > 0
        : !!metric;
    const hasAlgorithm =
      metricExpressionMode === 'multi'
        ? metricRows.every((row) => row.algorithm)
        : !!algorithm;
    return !!(
      monitorObjId &&
      hasMetricExpression &&
      hasAlgorithm &&
      previewGroupBy.length > 0 &&
      selectedInstance &&
      instances.length > 0
    );
  }, [
    monitorObjId,
    metric,
    metricRows,
    metricExpressionMode,
    algorithm,
    groupBy,
    selectedInstance,
    instances.length
  ]);

  // 获取当前选中的指标信息
  const currentMetric = useMemo(() => {
    const anchorRow = metricRows[0];
    if (anchorRow?.metricId || anchorRow?.metricName) {
      return metrics.find(
        (item) =>
          (anchorRow.metricId != null &&
            String(item.id) === String(anchorRow.metricId)) ||
          (!!anchorRow.metricName && item.name === anchorRow.metricName)
      );
    }
    return metrics.find((item) => item.name === metric);
  }, [metrics, metric, metricRows]);

  // 构建后端策略预览参数，PromQL 由后端统一构造
  const getPreviewPayload = () => {
    if (!selectedInstance) return null;
    const selectedInst = instances.find(
      (item) => item.instance_id === selectedInstance
    );
    if (!selectedInst) return null;
    const ruleGroupBy =
      metricExpressionMode === 'metric' && metricRows[0]?.groupBy?.length
        ? metricRows[0].groupBy
        : groupBy;
    const ruleGroupAlgorithm =
      metricExpressionMode === 'metric' && metricRows[0]?.groupAlgorithm
        ? metricRows[0].groupAlgorithm
        : groupAlgorithm;
    return buildMetricExpressionPreviewPayload({
      monitorObjId,
      source,
      metrics,
      mode: metricExpressionMode,
      resultName,
      expression,
      rows: metricRows,
      selectedInstance: selectedInst,
      period,
      periodUnit,
      algorithm,
      groupAlgorithm: ruleGroupAlgorithm,
      groupBy: ruleGroupBy,
      threshold,
      calculationUnit,
      thresholdUnit,
      compareMode,
      compareValueKind,
      compareOffsetHours,
      countPredicate,
      forecastTarget,
      forecastTargetUnit,
      forecastLookback
    });
  };

  const getInstances = async () => {
    // 取消之前的请求
    instanceAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    instanceAbortControllerRef.current = abortController;
    try {
      setInstanceLoading(true);
      const data = await getInstanceList(
        monitorObjId as React.Key,
        {
          page: 1,
          page_size: -1,
          name: ''
        },
        {
          signal: abortController.signal
        }
      );
      const results = data?.results || [];
      setAllInstances(results);
    } catch (error: any) {
      if (error?.name !== 'AbortError') {
        setAllInstances([]);
      }
    } finally {
      if (!abortController.signal.aborted) {
        setInstanceLoading(false);
      }
    }
  };

  // 查询数据
  const clearPreview = (message = '') => {
    setChartData([]);
    setPreviewWarnings([]);
    setPreviewChartUnit(null);
    setPreviewDisplayUnit('');
    setPreviewError(message);
  };

  const fetchData = async () => {
    if (metricsLoading) {
      setLoading(true);
      setPreviewError('');
      return;
    }
    const spanIssue = compareSpanIssue({
      mode: compareMode,
      amount: compareOffsetHours,
      periodType: periodUnit,
      periodValue: period,
      t
    });
    if (
      !canQuery ||
      (compareMode === COMPARE_MODE_TIMELEFT &&
        (forecastTarget == null || !Number.isFinite(forecastTarget)))
    ) {
      clearPreview();
      return;
    }
    if (spanIssue) {
      requestIdRef.current += 1;
      abortControllerRef.current?.abort();
      clearPreview(spanIssue);
      return;
    }
    let payload = null;
    try {
      payload = getPreviewPayload();
    } catch (error) {
      clearPreview(
        error instanceof Error
          ? error.message
          : t('monitor.events.metricValidate')
      );
      return;
    }
    if (!payload) {
      clearPreview();
      return;
    }
    // 取消之前的请求
    abortControllerRef.current?.abort();
    const abortController = new AbortController();
    abortControllerRef.current = abortController;
    const currentRequestId = ++requestIdRef.current;
    try {
      setLoading(true);
      setPreviewError('');
      setPreviewWarnings([]);
      const responseData = await previewMonitorPolicy(payload, {
        signal: abortController.signal
      });
      if (currentRequestId !== requestIdRef.current) {
        return;
      }
      const cards = Array.isArray(responseData?.conditions)
        ? responseData.conditions
        : [];
      setPreviewCards(cards);
      const activeCard =
        cards.find((item: { ref?: string }) => item.ref === activePreviewRef) ||
        cards[0];
      const vmData = activeCard?.data || responseData?.data || {};
      const data = vmData.data?.result || [];
      setActivePreviewThreshold(activeCard?.threshold || null);
      if (activeCard?.ref) {
        setActivePreviewRef(activeCard.ref);
      } else {
        setActivePreviewRef('');
      }
      const partitioned =
        compareMode === COMPARE_MODE_TIMELEFT
          ? partitionTimeleftPreviewSeries(
            data,
            threshold.map((item) => item.value)
          )
          : { kept: data, omitted: 0 };
      const warnings = normalizePreviewWarnings(
        responseData?.warnings || vmData.warnings
      );
      if (partitioned.omitted > 0) {
        warnings.push(
          t(
            'monitor.events.timeleftPreviewOffScale',
            '斜率过小，剩余时间超出图表范围'
          )
        );
      }
      setPreviewWarnings(warnings);
      setPreviewChartUnit(
        activeCard?.chart_unit != null
          ? activeCard.chart_unit
          : responseData?.chart_unit != null
            ? responseData.chart_unit
            : null
      );
      setPreviewDisplayUnit(
        typeof vmData.unit === 'string' ? vmData.unit : ''
      );
      // 渲染图表数据
      const selectedInst = instances.find(
        (item) => item.instance_id === selectedInstance
      );
      // 判断 showInstName：groupBy 为空或 groupBy 的值都在固定列表中时为 true
      const sanitizedGroupBy =
        metricExpressionMode === 'formula'
          ? sanitizeGroupBy(metricRows[0]?.groupBy || [])
          : sanitizeGroupBy(groupBy);
      const showInstName = sanitizedGroupBy.some((item) =>
        fixedGroupByList.includes(item)
      );
      let list = [];
      if (selectedInst) {
        list = [
          {
            instance_id_values: selectedInst.instance_id_values,
            instance_name: selectedInst.instance_name,
            instance_id: selectedInst.instance_id,
            instance_id_keys: currentMetric?.instance_id_keys || [],
            dimensions: currentMetric?.dimensions || [],
            title:
              metricExpressionMode === 'formula'
                ? resultName || currentMetric?.display_name || '--'
                : currentMetric?.display_name || '--',
            showInstName
          }
        ];
      }
      const _chartData = renderChart(partitioned.kept, list);
      setChartData(_chartData);
    } catch (error: any) {
      if (
        error?.name !== 'AbortError' &&
        error?.name !== 'CanceledError' &&
        error?.code !== 'ERR_CANCELED' &&
        currentRequestId === requestIdRef.current
      ) {
        setChartData([]);
        setPreviewWarnings([]);
        setPreviewChartUnit(null);
        setPreviewDisplayUnit('');
        setPreviewError(
          error?.response?.data?.message ||
            error?.message ||
            t('common.error')
        );
      }
    } finally {
      if (currentRequestId === requestIdRef.current) {
        setLoading(false);
      }
    }
  };

  // 监听依赖变化，自动重新查询
  useEffect(() => {
    fetchData();
    return () => {
      abortControllerRef.current?.abort();
    };
  }, [
    selectedInstance,
    instances,
    metrics,
    metric,
    groupBy,
    conditions,
    period,
    periodUnit,
    groupAlgorithm,
    algorithm,
    calculationUnit,
    thresholdUnit,
    compareMode,
    compareValueKind,
    compareOffsetHours,
    forecastTarget,
    forecastTargetUnit,
    forecastLookback,
    metricRows,
    metricExpressionMode,
    resultName,
    expression,
    metricsLoading
  ]);

  // 清理
  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  // 处理实例选择变化
  const handleInstanceChange = (value: string) => {
    setSelectedInstance(value);
  };

  const groupHasNoInstances =
    Boolean(emptyScopeMessage) &&
    source?.type === 'instance' &&
    (!Array.isArray(source.values) || source.values.length === 0);
  if (groupHasNoInstances) {
    return (
      <div
        ref={previewRef}
        className="w-full sticky h-fit self-start border border-[var(--color-border-2)] rounded-md p-4 bg-[var(--color-bg-1)] shadow-md"
      >
        <div className="mb-3 font-medium text-[14px]">
          {t('monitor.events.metricPreview')}
        </div>
        <div className="flex h-[160px] items-center justify-center px-4 text-center text-[12px] text-[var(--color-text-3)]">
          {emptyScopeMessage}
        </div>
      </div>
    );
  }

  // 如果不满足显示条件，返回 null
  if (
    instances.length === 0 ||
    (metricExpressionMode !== 'formula' &&
      metricExpressionMode !== 'multi' &&
      !metric)
  ) {
    return null;
  }

  // 过滤掉空值的阈值
  const validThreshold = (activePreviewThreshold || threshold).filter(
    (item) => item.value !== null && item.value !== undefined
  );
  const effectiveChartUnit =
    previewChartUnit != null
      ? previewChartUnit || null
      : resolvePreviewChartUnit(null, thresholdUnit, calculationUnit);
  const activePreviewCard =
    previewCards.find(
      (card) => card.ref === (activePreviewRef || previewCards[0]?.ref)
    ) || previewCards[0];
  const hasPreviewTabs = previewCards.length > 1;
  const previewTitle = hasPreviewTabs
    ? activePreviewCard?.metric_name || activePreviewCard?.ref || ''
    : metricExpressionMode === 'formula'
      ? resultName || currentMetric?.display_name || metric
      : currentMetric?.display_name || metric;

  return (
    <div
      ref={previewRef}
      className="w-full sticky h-fit self-start border border-[var(--color-border-2)] rounded-md p-4 bg-[var(--color-bg-1)] shadow-md transition-[top] duration-150"
      style={{ top: topOffset }}
    >
      {/* 标题和资产选择器 - 水平排列 */}
      <div className="flex items-center justify-between mb-3">
        <div className="font-medium text-[14px]">
          {t('monitor.events.metricPreview')}
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[var(--color-text-3)] text-[12px]">
            {t('monitor.asset')}:
          </span>
          <Select
            className="w-[200px]"
            placeholder={t('monitor.events.index')}
            value={selectedInstance}
            loading={instanceLoading}
            onChange={handleInstanceChange}
            showSearch
            filterOption={(input, option) =>
              (option?.children as unknown as string)
                ?.toLowerCase()
                .includes(input.toLowerCase())
            }
          >
            {instances.map((item) => (
              <Option value={item.instance_id} key={item.instance_id}>
                {item.instance_name}
              </Option>
            ))}
          </Select>
        </div>
      </div>
      {hasPreviewTabs ? (
        <Tabs
          className="mb-1"
          size="small"
          activeKey={activePreviewRef || previewCards[0]?.ref}
          items={previewCards.map((card) => ({
            key: card.ref || '',
            label: (
              <span
                className="inline-block min-w-6 px-2 text-center"
                title={card.metric_name || undefined}
              >
                {card.ref || card.metric_name || '--'}
              </span>
            )
          }))}
          onChange={(ref) => {
            const card = previewCards.find((item) => item.ref === ref);
            setActivePreviewRef(ref);
            setActivePreviewThreshold(card?.threshold || []);
            setPreviewChartUnit(card?.chart_unit || null);
            setPreviewDisplayUnit(
              typeof card?.data?.unit === 'string' ? card.data.unit : ''
            );
            const selectedInst = instances.find(
              (item) => item.instance_id === selectedInstance
            );
            const list = selectedInst
              ? [
                {
                  instance_id_values: selectedInst.instance_id_values,
                  instance_name: selectedInst.instance_name,
                  instance_id: selectedInst.instance_id,
                  instance_id_keys: currentMetric?.instance_id_keys || [],
                  dimensions: currentMetric?.dimensions || [],
                  title: card?.metric_name || '--',
                  showInstName: true
                }
              ]
              : [];
            setChartData(
              renderChart(
                (card?.data?.data?.result || []) as ChartDataItem[],
                list
              )
            );
          }}
        />
      ) : null}
      {currentMetric && (
        <div className="mb-2 text-[12px] text-[var(--color-text-2)]">
          {previewTitle}
          {previewDisplayUnit ? (
            <span className="ml-1 text-[var(--color-text-3)]">
              （{previewDisplayUnit}）
            </span>
          ) : null}
        </div>
      )}
      {previewWarnings.length > 0 && (
        <Alert
          className="mb-2 text-[12px]"
          type="warning"
          showIcon
          message={previewWarnings.join('；')}
        />
      )}
      {/* 图表区域 */}
      <Spin spinning={loading}>
        <div className="h-[200px]">
          {previewError ? (
            <div className="h-full flex items-center justify-center text-[12px] text-[var(--color-text-3)] px-4 text-center">
              {previewError}
            </div>
          ) : chartData.length > 0 ? (
            <LineChart
              data={chartData}
              unit={effectiveChartUnit}
              metric={currentMetric}
              threshold={validThreshold}
              allowSelect={false}
              showDimensionFilter={true}
            />
          ) : loading ? (
            <div className="h-full" />
          ) : (
            <div className="flex h-full items-center justify-center text-[12px] text-[var(--color-text-3)]">
              暂无数据
            </div>
          )}
        </div>
      </Spin>
    </div>
  );
};

export default MetricPreview;
