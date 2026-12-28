'use client';

import React, { useMemo } from 'react';
import { useShallow } from 'zustand/react/shallow';
import type { ChartData } from '@/app/monitor/types';
import type { BaseMetricConfig, GuideItem, MetricSeriesBase, MetricUnit } from '../../shared/types';
import {
  buildMetricItem, formatMetricValue, getLatestChartValue, getPeriodCompare, mergeChartSeries
} from '../../shared/utils';
import { StatCard, TitleWithGuide, TrendChartPanel } from '../../shared/widgets';
import type { GuideTooltipStyles, StatCardProps, TrendChartPanelProps } from '../../shared/widgets';

type MetricMap = Record<string, MetricSeriesBase | undefined>;

export function hasSeries(metricMap: MetricMap, name: string) {
  const metric = metricMap[name];
  return metric?.loadState === 'success' && Array.isArray(metric.viewData) && metric.viewData.length > 0;
}

interface Series {
  name: string;
  label?: string;
  displayName?: string;
  factor?: number;
}

function scaleSeries(data: ChartData[], factor: number) {
  return data.map((point) => {
    const scaled = { ...point };
    Object.entries(point).forEach(([key, value]) => {
      if (key.startsWith('value') && typeof value === 'number' && Number.isFinite(value)) {
        scaled[key] = value * factor;
      }
    });
    return scaled;
  });
}

interface ClassicTrendProps extends Omit<TrendChartPanelProps, 'title' | 'data' | 'metric'> {
  title: string;
  guide: GuideItem[];
  series: readonly [Series, ...Series[]];
  metricMap: MetricMap;
  fallback: BaseMetricConfig;
}

export function ClassicTrendPanel({
  title, guide, legends, series, metricMap, fallback, seriesStyles, ...props
}: ClassicTrendProps) {
  // 其他指标分批到达时，沿用本图已有的合并结果。
  const selectData = useShallow((map: MetricMap) => series.map(({ name }) => map[name]?.viewData));
  const samples = selectData(metricMap);
  const data = useMemo(() => mergeChartSeries(series.map((item, index) => {
    const points = samples[index] ?? [];
    const label = item.label ?? legends[index].label;
    return {
      key: item.name,
      label,
      displayName: item.displayName ?? label,
      data: item.factor ? scaleSeries(points, item.factor) : points
    };
  })), [legends, samples, series]);

  return (
    <TrendChartPanel
      {...props}
      title={<TitleWithGuide styles={props.styles} title={title} items={guide} className={props.styles.panelTitleWithGuide} />}
      legends={legends}
      data={data}
      metric={buildMetricItem(metricMap[series[0].name] ?? fallback)}
      seriesStyles={seriesStyles ?? legends.map(({ color }) => ({ color, unit: props.unit }))}
    />
  );
}

interface ClassicCardProps extends Omit<StatCardProps, 'title' | 'value' | 'unit' | 'trendData' | 'noDataType'> {
  styles: StatCardProps['styles'] & GuideTooltipStyles;
  title: string;
  guide: GuideItem[];
  metricName: string;
  metricMap: MetricMap;
  previousMetricMap?: MetricMap;
  displayUnit: MetricUnit;
  hideUnit?: boolean;
  titleClassName?: string;
}

export function ClassicMetricCard({
  title, guide, metricName, metricMap, previousMetricMap, displayUnit, hideUnit, titleClassName, compare, ...props
}: ClassicCardProps) {
  const metric = metricMap[metricName];
  const data = metric?.viewData ?? [];
  const hasData = hasSeries(metricMap, metricName);
  const latest = getLatestChartValue(data);
  const display = formatMetricValue(latest, displayUnit);
  const previous = previousMetricMap?.[metricName];
  return (
    <StatCard
      {...props}
      title={<TitleWithGuide styles={props.styles} title={title} items={guide} className={titleClassName} />}
      value={hasData ? display.value : '--'}
      unit={hasData && !hideUnit ? display.unit : ''}
      compare={previousMetricMap
        ? hasData ? getPeriodCompare(latest, getLatestChartValue(previous?.viewData ?? [])) : null
        : compare}
      trendData={data}
      noDataType={metric?.loadState === 'error' ? 'error' : 'empty'}
    />
  );
}
