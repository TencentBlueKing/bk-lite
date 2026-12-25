import ReactEcharts from 'echarts-for-react';
import { LINE_BAR_REPLACE_MERGE, useLineBarChart, type LineBarProps } from './shared/useLineBarChart';

export default function BarChart(props: LineBarProps) {
  const { chartRef, chartPaneRef, option, legend, bindChart, placeholder } = useLineBarChart(props, 'bar');
  if (placeholder) return placeholder;

  return (
    <div className="flex h-full min-h-0 flex-row pt-2">
      {/* 图表区域 */}
      <div ref={chartPaneRef} className="flex-1 min-h-0">
        <ReactEcharts
          ref={chartRef}
          option={option}
          notMerge={false}
          replaceMerge={LINE_BAR_REPLACE_MERGE}
          onChartReady={bindChart}
          style={{ height: '100%', width: '100%' }}
        />
      </div>
      {legend}
    </div>
  );
}
