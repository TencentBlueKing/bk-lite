import type { ChartColors } from '@/hooks/useChartColors';

type CategoryChart =
  | { type: 'bar'; horizontal: boolean }
  | { type: 'line'; getTooltipFieldName: () => string };

interface TooltipPoint {
  axisValueLabel: string;
  color: string;
  seriesName: string;
  value: unknown;
}

function categoryTooltip(chart: CategoryChart) {
  const isLine = chart.type === 'line';
  const radius = isLine ? '50%' : '2px';
  return {
    trigger: 'axis',
    appendToBody: true,
    axisPointer: { type: isLine ? 'cross' : 'shadow' },
    enterable: true,
    confine: false,
    extraCssText: 'box-shadow: 0 0 3px rgba(150,150,150, 0.7);',
    textStyle: { fontSize: 12 },
    formatter(params: TooltipPoint[]) {
      if (!params?.length) return '';
      const fallback = isLine ? chart.getTooltipFieldName() : undefined;
      let content = `<div style="padding: 4px 8px;">
          <div style="margin-bottom: 4px; font-weight: bold;">${params[0].axisValueLabel}</div>`;
      params.forEach((point) => {
        const name = isLine ? point.seriesName || fallback : point.seriesName;
        const value = isLine ? point.value ?? '--' : point.value;
        content += `
            <div style="display: flex; align-items: center; margin-bottom: 2px;">
              <span style="display: inline-block; width: 10px; height: 10px; background-color: ${point.color}; border-radius: ${radius}; margin-right: 6px;"></span>
              <span>${name}: ${value}</span>
            </div>`;
      });
      return content + '</div>';
    }
  };
}

function valueAxis(colors: ChartColors) {
  return {
    type: 'value',
    minInterval: 1,
    axisTick: { show: false },
    axisLine: { show: false },
    axisLabel: {
      formatter(value: number) {
        return value >= 1000 ? (value / 1000).toFixed(1) + 'k' : value.toString();
      },
      textStyle: { color: colors.axisLabel }
    },
    splitLine: {
      show: true,
      lineStyle: { color: colors.splitLine, type: 'solid' }
    }
  };
}

function categoryAxis(colors: ChartColors, data: string[], horizontal: boolean) {
  const textStyle = { color: colors.axisLabel, fontSize: 11 };
  const axisLine = { lineStyle: { color: colors.axisLine } };
  const axisTick = { show: false };
  if (horizontal) {
    return {
      type: 'category',
      data,
      axisLabel: {
        textStyle,
        formatter(value: string) {
          return value.length > 12 ? value.slice(0, 12) + '...' : value;
        }
      },
      axisLine,
      axisTick,
      inverse: true
    };
  }
  return {
    type: 'category',
    data,
    nameRotate: -90,
    axisLabel: {
      margin: 15,
      textStyle,
      rotate: 0,
      interval: 'auto',
      formatter: (value: string) => value
    },
    axisLine,
    axisTick,
    splitLine: { show: false, lineStyle: { color: colors.splitLine } }
  };
}

export function categoryChartOption(
  colors: ChartColors,
  seriesColors: string[],
  categories: string[],
  chart: CategoryChart
) {
  const horizontal = chart.type === 'bar' && chart.horizontal;
  const category = categoryAxis(colors, categories, horizontal);
  const value = valueAxis(colors);
  return {
    color: seriesColors,
    animation: false,
    calculable: true,
    title: { show: false },
    legend: { show: false },
    toolbox: { show: false },
    tooltip: categoryTooltip(chart),
    grid: { top: 14, left: 18, right: 24, bottom: 20, containLabel: true },
    xAxis: horizontal ? value : category,
    yAxis: horizontal ? category : value
  };
}
