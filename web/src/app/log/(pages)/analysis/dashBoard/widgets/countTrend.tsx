import React, { useMemo } from 'react';
import ReactEcharts from 'echarts-for-react';
import { Spin } from 'antd';
import ChartEmptyState from '@/components/chart-empty-state';
import { ChartDataTransformer } from '@/app/log/utils/chartDataTransform';
import useChartColors, { type ChartColors } from './docker/useChartColors';
import { createSoftLineArea, createVerticalBarGradient } from './chartStyle';

interface CountSeries {
  name: string;
  field: string;
  type: 'bar' | 'line';
  color: string;
  yAxisIndex?: 0 | 1;
  width?: number;
}

interface CountTrendConfig {
  minInterval?: number;
  formatTick?: (value: number) => string;
  series: (colors: ChartColors) => CountSeries[];
}

interface CountTrendProps {
  rawData: unknown;
  loading?: boolean;
}

export const formatCountTick = (value: number) => {
  if (!Number.isFinite(value)) return '--';
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (Math.abs(value) >= 1_000) return `${(value / 1_000).toFixed(0)}k`;
  return String(Math.round(value));
};

function countOption(rawData: unknown, colors: ChartColors, config: CountTrendConfig) {
  if (!Array.isArray(rawData) || rawData.length === 0) return null;

  const rows = [...rawData].sort(
    (a, b) => new Date(a._time).getTime() - new Date(b._time).getTime()
  );
  const metrics = config.series(colors);
  const leftAxis = {
    type: 'value',
    ...(config.minInterval === undefined ? {} : { minInterval: config.minInterval }),
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: colors.axisLabel, formatter: config.formatTick ?? formatCountTick },
    splitLine: { lineStyle: { color: colors.splitLine } }
  };
  const dualAxis = metrics.some(({ yAxisIndex }) => yAxisIndex === 1);

  return {
    animation: false,
    color: metrics.map(({ color }) => color),
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      appendToBody: true,
      confine: false,
      textStyle: { fontSize: 12 }
    },
    legend: {
      top: 0,
      left: 18,
      textStyle: { color: colors.textSecondary, fontSize: 12 },
      itemWidth: 12,
      itemHeight: 4,
      icon: 'rect'
    },
    grid: {
      top: 34,
      left: 18,
      right: 18,
      bottom: 20,
      containLabel: true
    },
    xAxis: {
      type: 'category',
      data: rows.map((row) => ChartDataTransformer.formatTimeValue(row._time)),
      axisLabel: {
        color: colors.axisLabel,
        fontSize: 11,
        interval: 'auto',
        hideOverlap: true
      },
      axisLine: { lineStyle: { color: colors.axisLine } },
      axisTick: { show: false }
    },
    yAxis: dualAxis ? [leftAxis, { ...leftAxis, splitLine: { show: false } }] : leftAxis,
    series: metrics.map(({ field, color, width, ...metric }) => {
      const data = rows.map((row) => Number(row[field] || 0));
      if (metric.type === 'bar') {
        return {
          ...metric,
          data,
          barMaxWidth: width ?? 12,
          itemStyle: { borderRadius: [3, 3, 0, 0], color: createVerticalBarGradient(color) }
        };
      }
      return {
        ...metric,
        data,
        smooth: true,
        symbol: 'none',
        lineStyle: { width: width ?? 2, color },
        areaStyle: createSoftLineArea(color)
      };
    })
  };
}

export function createCountTrend(config: CountTrendConfig) {
  return function CountTrend({ rawData, loading = false }: CountTrendProps) {
    const colors = useChartColors();
    const option = useMemo(() => countOption(rawData, colors, config), [colors, rawData]);

    if (loading) {
      return (
        <div className="h-full flex items-center justify-center">
          <Spin size="small" />
        </div>
      );
    }

    if (!option) {
      return <ChartEmptyState compact />;
    }

    return <ReactEcharts option={option} style={{ height: '100%', width: '100%' }} />;
  };
}
