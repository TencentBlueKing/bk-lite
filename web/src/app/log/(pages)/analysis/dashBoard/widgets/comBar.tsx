import React, { useRef } from 'react';
import ReactEcharts from 'echarts-for-react';
import ChartLegend from '../components/chartLegend';
import type { DashboardChartProps } from '@/app/log/types';
import { renderChartStatus } from './chartBody';
import { categoryChartOption } from './categoryChartOption';
import { useLegendChart } from './useChartReady';
import { ChartDataTransformer } from '@/app/log/utils/chartDataTransform';
import useChartColors from '@/hooks/useChartColors';
import { createHorizontalBarGradient, createVerticalBarGradient } from './chartStyle';

const normalizeCategoryLabel = (value: unknown) => {
  if (value === null || value === undefined) return '--';
  const text = String(value).trim();
  return text ? text : '--';
};

const BarChart: React.FC<DashboardChartProps> = ({
  rawData,
  loading = false,
  config,
  onReady
}) => {
  const chartRef = useRef<any>(null);
  const colors = useChartColors();
  const chartColors = config?.barColor ? [config.barColor, ...colors.series] : colors.series;

  const transformData = (rawData: any) => {
    const maps = config?.displayMaps;
    if (maps?.key && maps?.value && Array.isArray(rawData)) {
      const mapped = rawData.map((item: any) => ({
        name: normalizeCategoryLabel(item[maps.key]),
        count: Number(item[maps.value]) || 0
      }));
      return ChartDataTransformer.transformToLineBarData(mapped);
    }
    return ChartDataTransformer.transformToLineBarData(rawData);
  };

  const chartData = transformData(rawData);
  const isHorizontal = config?.direction === 'horizontal';

  const { isDataReady, showLegend, containerCallbackRef } = useLegendChart(chartData, loading, onReady);

  const option: any = categoryChartOption(colors, chartColors, chartData?.categories || [], {
    type: 'bar', horizontal: isHorizontal
  });

  // 根据数据类型设置 series
  const barRadius = isHorizontal ? [0, 3, 3, 0] : [3, 3, 0, 0];
  const barMaxWidth = isHorizontal ? 16 : 12;
  if (chartData && chartData.series) {
    option.series = chartData.series.map((item: any, index: number) => ({
      name: item.name,
      type: 'bar',
      data: item.data,
      barMaxWidth,
      itemStyle: {
        borderRadius: barRadius,
        color: isHorizontal
          ? createHorizontalBarGradient(chartColors[index % chartColors.length] || colors.primary)
          : createVerticalBarGradient(chartColors[index % chartColors.length] || colors.primary)
      },
      emphasis: {
        focus: 'series'
      }
    }));
  } else {
    option.series = [
      {
        name: '数量',
        type: 'bar',
        data: chartData && chartData.values ? chartData.values : [],
        barMaxWidth,
        itemStyle: {
          borderRadius: barRadius,
          color: isHorizontal
            ? createHorizontalBarGradient(chartColors[0] || colors.primary)
            : createVerticalBarGradient(chartColors[0] || colors.primary)
        },
        emphasis: {
          focus: 'series'
        }
      }
    ];
  }

  if (loading || !isDataReady || !chartData || chartData.categories.length === 0) {
    return renderChartStatus(loading);
  }

  return (
    <div
      className="h-full flex w-full overflow-hidden"
      ref={containerCallbackRef}
    >
      {/* 图表区域 */}
      <div className="flex-1 min-w-[200px]">
        <ReactEcharts
          ref={chartRef}
          option={option}
          style={{ height: '100%', width: '100%' }}
        />
      </div>

      {/* 图例区域 - 仅在多系列数据时显示 */}
      {showLegend && chartData?.series && chartData.series.length > 1 && (
        <div
          className="ml-2 h-full w-40 flex-shrink-0 min-w-0"
        >
          <ChartLegend
            chart={chartRef.current?.getEchartsInstance()}
            data={chartData.series}
            colors={chartColors}
          />
        </div>
      )}
    </div>
  );
};

export default BarChart;
