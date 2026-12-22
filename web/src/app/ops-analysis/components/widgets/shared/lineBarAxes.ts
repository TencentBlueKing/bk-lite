import type { LineBarChartData } from '@/app/ops-analysis/utils/chartDataTransform';
import type { ScreenRenderContext, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import type { getOpsChartThemeByMode } from '@/app/ops-analysis/utils/chartTheme';
import {
  hasOverlaySeries,
  OVERLAY_CATEGORY_LABEL_INTERVAL,
  overlayValueFormat,
  planLineBarYAxis,
} from '@/app/ops-analysis/utils/lineBarOverlay';
import { formatLineBarAxisTick, getLineBarYAxisName } from '@/app/ops-analysis/utils/chartValueFormat';
import { scaleScreenMetric } from './screenMetrics';

export function lineBarAxes(
  chartType: 'line' | 'bar',
  chartData: LineBarChartData,
  config: ValueConfig | undefined,
  chartTheme: ReturnType<typeof getOpsChartThemeByMode>,
  screenRenderContext?: ScreenRenderContext,
) {
  const isLine = chartType === 'line';
  const yAxisName = getLineBarYAxisName(config);
  const top = isLine ? (yAxisName ? 28 : 18) : (yAxisName ? 24 : 8);
  const grid = {
    top: scaleScreenMetric(top, screenRenderContext),
    left: scaleScreenMetric(16, screenRenderContext),
    right: scaleScreenMetric(16, screenRenderContext),
    bottom: scaleScreenMetric(8, screenRenderContext),
    containLabel: true,
  };
  const xAxis = {
    type: 'category',
    data: chartData?.categories || [],
    nameRotate: -90,
    axisLabel: {
      margin: scaleScreenMetric(15, screenRenderContext),
      textStyle: {
        color: chartTheme.axisLabelColor,
        fontSize: scaleScreenMetric(11, screenRenderContext),
      },
      rotate: 0,
      interval: hasOverlaySeries(chartData)
        ? OVERLAY_CATEGORY_LABEL_INTERVAL
        : 'auto',
      formatter: function (value: string) {
        return value;
      },
    },
    axisLine: {
      lineStyle: {
        color: chartTheme.axisLineColor,
      },
    },
    axisTick: {
      show: false,
    },
    splitLine: {
      show: false,
      lineStyle: {
        color: chartTheme.splitLineColor,
      },
    },
  };
  const left = {
    type: 'value',
    name: yAxisName,
    nameGap: 6,
    nameTextStyle: {
      color: chartTheme.axisLabelColor,
      fontSize: scaleScreenMetric(11, screenRenderContext),
    },
    minInterval: 1,
    axisTick: {
      show: false,
    },
    axisLine: {
      show: false,
    },
    axisLabel: {
      formatter: (value: number) => formatLineBarAxisTick(value, config),
      textStyle: {
        color: chartTheme.axisLabelColor,
        fontSize: scaleScreenMetric(11, screenRenderContext),
      },
    },
    splitLine: {
      show: true,
      lineStyle: {
        color: chartTheme.splitLineColor,
        type: isLine ? 'dashed' : 'solid',
      },
    },
  };
  const axisPlan = chartData?.series
    ? planLineBarYAxis({
      chartType,
      series: chartData.series,
      rightAxis: config?.overlayRightAxis === true,
    })
    : { mode: 'single' as const, yAxisIndex: [] as number[] };
  const dualAxis = axisPlan.mode !== 'single';
  const rightFormat = axisPlan.mode === 'overlay' ? overlayValueFormat(config) : config;
  const yAxis = dualAxis ? [
    left,
    {
      ...left,
      name: getLineBarYAxisName(rightFormat),
      axisLabel: {
        ...left.axisLabel,
        formatter: (value: number) => formatLineBarAxisTick(value, rightFormat),
      },
      splitLine: { show: false },
    },
  ] : left;
  if (dualAxis) grid.right = scaleScreenMetric(40, screenRenderContext);
  return { grid, xAxis, yAxis, yAxisIndex: axisPlan.yAxisIndex };
}
