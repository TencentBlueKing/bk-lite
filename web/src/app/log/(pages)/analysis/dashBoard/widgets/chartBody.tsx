import React from 'react';
import ReactEcharts from 'echarts-for-react';
import ChartEmptyState from '@/components/chart-empty-state';

export function renderChartLoading(primary: string) {
  return (
    <div className="h-full flex items-center justify-center">
      <div
        className="w-5 h-5 rounded-full border-2 border-t-transparent animate-spin"
        style={{
          borderColor: `${primary}33`,
          borderTopColor: 'transparent'
        }}
      />
    </div>
  );
}

export function renderLogChart(loading: boolean, primary: string, chartOption: object | null) {
  if (loading) return renderChartLoading(primary);
  if (!chartOption) return <ChartEmptyState compact />;

  return (
    <ReactEcharts
      option={chartOption}
      style={{ height: '100%', width: '100%' }}
      opts={{ renderer: 'canvas' }}
      notMerge
    />
  );
}
