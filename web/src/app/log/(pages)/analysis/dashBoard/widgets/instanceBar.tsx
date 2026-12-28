import React, { useMemo } from 'react';
import { renderLogChart } from './chartBody';
import useChartColors from '@/hooks/useChartColors';
import { createHorizontalBarGradient } from './chartStyle';
import { toChartNumber } from './chartData';

interface InstanceBarProps {
  rawData: unknown;
  loading?: boolean;
  config?: { displayMaps?: { key: string; value: string } };
}

export const MysqlInstanceBar = (props: InstanceBarProps) => (
  <InstanceBar {...props} defaultField="slow_count" />
);

export const RedisInstanceBar = (props: InstanceBarProps) => (
  <InstanceBar {...props} defaultField="log_count" />
);

export const RedisNodeCompareBar = ({
  rawData,
  loading
}: Pick<InstanceBarProps, 'rawData' | 'loading'>) => (
  <InstanceBar rawData={rawData} loading={loading} defaultField="log_count" compareErrors />
);

const normLabel = (v: unknown): string => {
  if (v === null || v === undefined || v === '') return '(空)';
  return String(v);
};

function InstanceBar({
  rawData,
  loading = false,
  config,
  defaultField,
  compareErrors = false
}: InstanceBarProps & { defaultField: string; compareErrors?: boolean }) {
  const colors = useChartColors();
  const keyField = config?.displayMaps?.key || 'node_ip';
  const valueField = config?.displayMaps?.value || defaultField;

  const chartOption = useMemo(() => {
    if (!Array.isArray(rawData) || rawData.length === 0) return null;

    const cats = rawData.map((r) => normLabel(r[keyField]));
    const labelLimit = compareErrors ? 16 : 18;
    const bar = (field: string, color: string, name?: string) => ({
      ...(name ? { name } : {}),
      type: 'bar',
      data: rawData.map(row => toChartNumber(row[field])).reverse(),
      barMaxWidth: 16,
      itemStyle: {
        color: createHorizontalBarGradient(color),
        borderRadius: [0, 3, 3, 0]
      },
      label: compareErrors
        ? { show: false }
        : { show: true, position: 'right', fontSize: 11, color: colors.textSecondary }
    });
    const comparisonLegend = compareErrors ? {
      legend: {
        top: 4,
        right: 8,
        itemWidth: 12,
        itemHeight: 12,
        textStyle: { color: colors.textSecondary, fontSize: 11 }
      }
    } : {};

    return {
      tooltip: {
        trigger: 'axis',
        appendToBody: true,
        confine: false,
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        textStyle: { color: colors.textPrimary, fontSize: 12 },
        axisPointer: { type: 'shadow' }
      },
      ...comparisonLegend,
      grid: { left: 8, right: 32, top: compareErrors ? 28 : 8, bottom: 8, containLabel: true },
      xAxis: {
        type: 'value',
        axisLabel: { color: colors.axisLabel, fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: colors.splitLine, type: 'dashed' } }
      },
      yAxis: {
        type: 'category',
        data: [...cats].reverse(),
        axisLine: { lineStyle: { color: colors.axisLine } },
        axisTick: { show: false },
        axisLabel: {
          color: colors.axisLabel,
          fontSize: 11,
          width: compareErrors ? 110 : 120,
          overflow: 'truncate',
          formatter: (v: string) => (v.length > labelLimit ? `${v.slice(0, labelLimit - 1)}…` : v)
        }
      },
      series: compareErrors
        ? [bar(valueField, colors.series[0], '日志量'), bar('err_count', colors.series[4], '错误数')]
        : [bar(valueField, colors.series[0])]
    };
  }, [rawData, keyField, valueField, colors, compareErrors]);

  return renderLogChart(loading, colors.primary, chartOption);
}
