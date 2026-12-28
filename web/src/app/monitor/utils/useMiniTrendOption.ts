import { useMemo } from 'react';
import type { ChartData } from '@/app/monitor/types';

interface MiniTrendStyle {
  lineWidth: number;
  startAlpha: string;
  endAlpha: string;
}

const getPointValue = (point: ChartData) => {
  const values = Object.entries(point)
    .filter(([key, value]) => /^value\d+$/.test(key) && typeof value === 'number' && Number.isFinite(value))
    .map(([, value]) => value as number);

  if (values.length === 0) return null;
  return values.reduce((sum, value) => sum + value, 0);
};

export const useMiniTrendOption = (data: ChartData[], color: string, style: MiniTrendStyle) => {
  const chartData = useMemo(
    () => data
      .map((point) => ({ time: Number(point.time), value: getPointValue(point) }))
      .filter((point): point is { time: number; value: number } =>
        Number.isFinite(point.time) && typeof point.value === 'number'
      ),
    [data]
  );

  const isSinglePoint = chartData.length === 1;
  const seriesData = useMemo(() => {
    if (!isSinglePoint) {
      return chartData.map((point) => [point.time, point.value] as [number, number]);
    }

    const point = chartData[0];
    return [
      [point.time - 1, point.value],
      [point.time, point.value],
      [point.time + 1, point.value]
    ] as Array<[number, number]>;
  }, [chartData, isSinglePoint]);
  const xAxisMin = seriesData[0]?.[0];
  const xAxisMax = seriesData[seriesData.length - 1]?.[0];

  return useMemo(() => {
    if (!chartData.length) return null;

    const values = chartData.map((point) => point.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const padding = (max - min) * 0.15 || 1;

    return {
      animation: false,
      grid: { top: 2, right: 0, bottom: 2, left: 0 },
      xAxis: {
        type: 'value' as const,
        show: false,
        min: xAxisMin,
        max: xAxisMax
      },
      yAxis: {
        type: 'value' as const,
        show: false,
        min: min - padding,
        max: max + padding
      },
      series: [
        {
          type: 'line' as const,
          data: seriesData,
          smooth: 0.4,
          showSymbol: isSinglePoint,
          symbol: isSinglePoint ? 'circle' : 'none',
          symbolSize: isSinglePoint ? 6 : 0,
          lineStyle: { color, width: style.lineWidth },
          areaStyle: {
            color: {
              type: 'linear' as const,
              x: 0, y: 0, x2: 0, y2: 1,
              colorStops: [
                { offset: 0, color: `${color}${style.startAlpha}` },
                { offset: 1, color: `${color}${style.endAlpha}` }
              ]
            }
          }
        }
      ],
      tooltip: { show: false }
    };
  }, [chartData, color, isSinglePoint, seriesData, style, xAxisMax, xAxisMin]);
};
