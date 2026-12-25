import type { ChartColors } from '@/hooks/useChartColors';
import { createSoftLineArea } from './chartStyle';

interface TrendLine {
  name: string;
  data: number[];
}

const axisFormatter = (v: number): string => {
  if (Math.abs(v) >= 1_000_000) return (v / 1_000_000).toFixed(1) + 'M';
  if (Math.abs(v) >= 1_000) return (v / 1_000).toFixed(1) + 'k';
  return String(v);
};

export function trendOption(
  colors: ChartColors,
  times: string[],
  primary: TrendLine,
  secondary: TrendLine | undefined,
  mode: 'area' | 'dual' | 'errors'
) {
  const area = mode === 'area';
  const lines = secondary ? [primary, secondary] : [primary];
  const showLegend = mode !== 'errors' || !!secondary;
  const axis = (right: boolean) => ({
    type: 'value',
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: right ? { show: false } : { lineStyle: { color: colors.splitLine } },
    axisLabel: {
      color: colors.axisLabel,
      fontSize: 10,
      ...(area ? {} : { formatter: axisFormatter })
    }
  });

  return {
    tooltip: {
      trigger: 'axis',
      appendToBody: true,
      confine: false,
      backgroundColor: colors.tooltipBg,
      borderColor: colors.tooltipBorder,
      textStyle: { color: colors.textPrimary, fontSize: 12 }
    },
    legend: {
      ...(mode === 'errors' ? { show: showLegend } : {}),
      top: 4,
      left: 8,
      textStyle: { color: colors.textSecondary, fontSize: 11 },
      itemWidth: 12,
      itemHeight: 4,
      icon: 'rect'
    },
    grid: {
      top: showLegend ? 36 : 16,
      right: !area && secondary ? 52 : 16,
      bottom: 24,
      left: area ? 48 : 52
    },
    xAxis: {
      type: 'category',
      data: times,
      boundaryGap: false,
      axisLine: { lineStyle: { color: colors.axisLine } },
      axisTick: { show: false },
      axisLabel: {
        color: colors.axisLabel,
        fontSize: 10,
        ...(area ? { rotate: 0 } : {}),
        interval: 'auto'
      }
    },
    yAxis: area ? axis(false) : lines.map((_, index) => axis(index === 1)),
    series: lines.map(({ name, data }, index) => {
      const color = colors.series[index === 0 ? 0 : 4];
      return {
        name,
        type: 'line',
        smooth: true,
        ...(area
          ? { symbol: 'circle', symbolSize: 4 }
          : { symbol: 'none', yAxisIndex: index }),
        lineStyle: { width: 2, color },
        itemStyle: { color },
        areaStyle: createSoftLineArea(color),
        data
      };
    })
  };
}
