import React, { useMemo } from 'react';
import useChartColors from '@/hooks/useChartColors';
import { renderLogChart } from '../chartBody';
import { trendOption } from '../trendOption';

interface DockerTrendProps {
  rawData: unknown;
  loading?: boolean;
  config?: {
    displayMaps?: {
      key?: string;
      barField?: string;
      lineField?: string;
      barLabel?: string;
      lineLabel?: string;
    };
  };
}

export const DockerAreaChart = (props: DockerTrendProps) => (
  <DockerTrend {...props} mode="area" />
);

export const DockerDualLine = (props: DockerTrendProps) => (
  <DockerTrend {...props} mode="dual" />
);

function DockerTrend({
  rawData,
  loading = false,
  config,
  mode
}: DockerTrendProps & { mode: 'dual' | 'area' }) {
  const colors = useChartColors();
  const option = useMemo(() => {
    if (!Array.isArray(rawData) || rawData.length === 0) return null;

    const displayMaps = config?.displayMaps || {};
    const field1 = displayMaps.barField || displayMaps.key || 'logcount';
    const field2 = displayMaps.lineField || '';
    const label1 = displayMaps.barLabel || field1;
    const label2 = displayMaps.lineLabel || field2;

    const timeData = rawData.map((item) => {
      const t = item._time || item.time || '';
      if (!t) return '';
      const d = new Date(t);
      return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    });

    const values = (field: string) => rawData.map(item => {
      const value = parseFloat(item[field]);
      return isNaN(value) ? 0 : value;
    });
    return trendOption(
      colors,
      timeData,
      { name: label1, data: values(field1) },
      field2 ? { name: label2, data: values(field2) } : undefined,
      mode
    );
  }, [rawData, config, colors, mode]);

  return renderLogChart(loading, colors.primary, option);
}
