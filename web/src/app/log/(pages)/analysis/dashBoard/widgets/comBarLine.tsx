import React, { useRef, useState } from 'react';
import ReactEcharts from 'echarts-for-react';
import type { DashboardChartProps } from '@/app/log/types';
import { renderChartStatus } from './chartBody';
import { useLegendChart } from './useChartReady';
import { ChartDataTransformer } from '@/app/log/utils/chartDataTransform';
import ChartLegend from '../components/chartLegend';
import useChartColors from '@/hooks/useChartColors';
import { createSoftLineArea, createVerticalBarGradient } from './chartStyle';

const ComBarLine: React.FC<DashboardChartProps> = ({
  rawData,
  loading = false,
  config,
  onReady
}) => {
  const [chartInstance, setChartInstance] = useState<any>(null);
  const chartRef = useRef<any>(null);
  const colors = useChartColors();
  const chartColors = colors.series;

  const chartConfig = config?.displayMaps || config;
  const chartData = ChartDataTransformer.transformToLineBarData(rawData, chartConfig);

  const { isDataReady, showLegend, containerCallbackRef } = useLegendChart(chartData, loading, onReady);

  const barLabel = chartConfig?.barLabel || '数量';
  const lineLabel = chartConfig?.lineLabel || '趋势';

  const option: any = {
    color: chartColors,
    animation: false,
    title: { show: false },
    legend: { show: false },
    toolbox: { show: false },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      appendToBody: true,
      confine: false,
      textStyle: { fontSize: 12 }
    },
    grid: {
      top: 10,
      left: 18,
      right: 18,
      bottom: 20,
      containLabel: true
    },
    xAxis: {
      type: 'category',
      data: chartData?.categories || [],
      axisLabel: {
        textStyle: { color: colors.axisLabel, fontSize: 11 },
        interval: 'auto'
      },
      axisLine: { lineStyle: { color: colors.axisLine } },
      axisTick: { show: false }
    },
    yAxis: [
      {
        type: 'value',
        minInterval: 1,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          formatter: (v: number) => (v >= 1000 ? (v / 1000).toFixed(1) + 'k' : v.toString()),
          textStyle: { color: colors.axisLabel }
        },
        splitLine: {
          lineStyle: { color: colors.splitLine, type: 'solid' }
        }
      },
      {
        type: 'value',
        minInterval: 1,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          formatter: (v: number) => (v >= 1000 ? (v / 1000).toFixed(1) + 'k' : v.toString()),
          textStyle: { color: colors.axisLabel }
        },
        splitLine: { show: false }
      }
    ],
    series: []
  };

  if (chartData?.series && chartData.series.length >= 2) {
    option.series = [
      {
        name: chartData.series[0].name || barLabel,
        type: 'bar',
        data: chartData.series[0].data,
        yAxisIndex: 0,
        barMaxWidth: 12,
        itemStyle: {
          borderRadius: [3, 3, 0, 0],
          color: createVerticalBarGradient(chartColors[0])
        }
      },
      {
        name: chartData.series[1].name || lineLabel,
        type: 'line',
        data: chartData.series[1].data,
        yAxisIndex: 1,
        smooth: true,
        symbol: 'none',
        lineStyle: { width: 2, color: chartColors[1] },
        areaStyle: createSoftLineArea(chartColors[1])
      }
    ];
  } else if (chartData?.values) {
    option.series = [
      {
        name: barLabel,
        type: 'bar',
        data: chartData.values,
        barMaxWidth: 12,
        itemStyle: {
          borderRadius: [3, 3, 0, 0],
          color: createVerticalBarGradient(chartColors[0])
        }
      }
    ];
  }

  if (loading || !isDataReady || !chartData || chartData.categories.length === 0) {
    return renderChartStatus(loading, 'h-full flex items-center justify-center');
  }

  const seriesData = chartData?.series && chartData.series.length > 1 ? chartData.series : null;

  return (
    <div className="h-full flex w-full overflow-hidden" ref={containerCallbackRef}>
      <div className="flex-1 min-w-[200px]">
        <ReactEcharts
          ref={chartRef}
          option={option}
          style={{ height: '100%', width: '100%' }}
          onChartReady={(chart: any) => setChartInstance(chart)}
        />
      </div>
      {showLegend && seriesData && (
        <div className="ml-2 h-full w-40 flex-shrink-0 min-w-0">
          <ChartLegend
            chart={chartInstance}
            data={seriesData}
            colors={chartColors}
          />
        </div>
      )}
    </div>
  );
};

export default ComBarLine;
