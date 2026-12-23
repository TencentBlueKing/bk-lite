import React, { useMemo } from 'react';
import { renderLogChart } from '../chartBody';
import useChartColors from '@/hooks/useChartColors';
import { toChartNumber } from '../chartData';
import { trendOption } from '../trendOption';

// Redis 日志量趋势折线图（双系列：总量 + 错误量）
// displayMaps.key        = 时间字段（_time）
// displayMaps.totalField = 总量字段名
// displayMaps.errField   = 错误量字段名（可选）
// displayMaps.totalLabel / errLabel = 图例标签

interface RedisTrendLineProps {
  rawData: unknown;
  loading?: boolean;
  config?: {
    displayMaps?: {
      key?: string;
      totalField?: string;
      errField?: string;
      totalLabel?: string;
      errLabel?: string;
    };
  };
}

const formatTs = (v: unknown): string => {
  if (!v) return '';
  try {
    const d = new Date(String(v));
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  } catch {
    return String(v);
  }
};

const RedisTrendLine: React.FC<RedisTrendLineProps> = ({
  rawData,
  loading = false,
  config
}) => {
  const colors = useChartColors();
  const dm = config?.displayMaps || {};
  const keyField = dm.key || '_time';
  const totalField = dm.totalField || 'total_count';
  const errField = dm.errField || 'err_count';
  const totalLabel = dm.totalLabel || '日志总量';
  const errLabel = dm.errLabel || 'ERR 错误';

  const chartOption = useMemo(() => {
    if (!Array.isArray(rawData) || rawData.length === 0) return null;

    const xData = rawData.map((r) => formatTs(r[keyField]));
    const totalData = rawData.map(row => toChartNumber(row[totalField]));
    const errData = rawData.map(row => toChartNumber(row[errField]));
    const hasErr = errData.some(value => value > 0);

    return trendOption(
      colors,
      xData,
      { name: totalLabel, data: totalData },
      hasErr ? { name: errLabel, data: errData } : undefined,
      'errors'
    );
  }, [
    rawData,
    config,
    colors,
    keyField,
    totalField,
    errField,
    totalLabel,
    errLabel
  ]);

  return renderLogChart(loading, colors.primary, chartOption);
};

export default RedisTrendLine;
