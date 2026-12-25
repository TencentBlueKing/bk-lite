import React, { useRef, useState } from 'react';
import ReactEcharts from 'echarts-for-react';
import ChartLegend from '../components/chartLegend';
import type { DashboardChartProps } from '@/app/log/types';
import { renderChartStatus } from './chartBody';
import { categoryChartOption } from './categoryChartOption';
import { useLegendChart } from './useChartReady';
import { ChartDataTransformer } from '@/app/log/utils/chartDataTransform';
import useChartColors from '@/hooks/useChartColors';
import { createSoftLineArea } from './chartStyle';

const TrendLine: React.FC<DashboardChartProps> = ({
  rawData,
  loading = false,
  config,
  onReady
}) => {
  const [chartInstance, setChartInstance] = useState<any>(null);
  const chartRef = useRef<any>(null);
  const colors = useChartColors();
  const seriesColors = colors.series;

  const transformData = (rawData: any) => {
    // 处理嵌套的配置结构
    const chartConfig = config?.displayMaps || config;
    return ChartDataTransformer.transformToLineBarData(rawData, chartConfig);
  };

  const chartData: any = transformData(rawData);

  // 获取tooltip显示的字段名
  const getTooltipFieldName = () => {
    const chartConfig = config?.displayMaps || config;
    return chartConfig?.tooltipField || '告警数';
  };

  const getSeriesOptions = () => {
    const chartConfig = config?.displayMaps || config;
    const isStacked = chartConfig?.stack === 'total';

    return {
      isStacked,
      lineWidth: isStacked ? 1.5 : 1,
      areaOpacity: isStacked ? 0.18 : 0.1
    };
  };

  const { isDataReady, showLegend, containerCallbackRef } = useLegendChart(chartData, loading, onReady);

  const option: any = categoryChartOption(colors, seriesColors, chartData?.categories || [], {
    type: 'line', getTooltipFieldName
  });

  const { isStacked, lineWidth, areaOpacity } = getSeriesOptions();

  // 根据数据类型设置 series
  if (chartData && chartData.series) {
    option.series = chartData.series.map((item: any, index: number) => ({
      name: item.name,
      type: 'line',
      data: item.data,
      ...(isStacked ? { stack: 'total' } : {}),
      smooth: true,
      symbol: 'none',
      lineStyle: {
        width: lineWidth
      },
      areaStyle: {
        opacity: areaOpacity,
        color: createSoftLineArea(
          seriesColors[index % seriesColors.length] || colors.primary
        ).color
      },
      emphasis: {
        focus: 'series'
      }
    }));
  } else {
    option.series = [
      {
        name: getTooltipFieldName(),
        type: 'line',
        data: chartData && chartData.values ? chartData.values : [],
        smooth: true,
        symbol: 'none',
        lineStyle: {
          width: lineWidth
        },
        areaStyle: {
          opacity: areaOpacity,
          color: createSoftLineArea(seriesColors[0] || colors.primary).color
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
          onChartReady={(chart: any) => {
            setChartInstance(chart);
          }}
        />
      </div>

      {showLegend && chartData?.series && chartData.series.length > 1 && (
        <div
          className="ml-2 h-full w-40 flex-shrink-0 min-w-0"
        >
          <ChartLegend
            chart={chartInstance}
            data={chartData.series}
            colors={seriesColors}
          />
        </div>
      )}
    </div>
  );
};

export default TrendLine;
