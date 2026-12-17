import React from 'react';
import ChartEmptyState from '@/components/chart-empty-state';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Rectangle,
  ResponsiveContainer,
} from 'recharts';
import { chartValueTicks, getChartAxisTicks } from '@/app/alarm/utils/alarmChart';
import { useTranslation } from '@/utils/i18n';

interface StackedBarChartProps {
  data: Array<Record<string, any>>;
  colors?: Record<string, string>;
}

const GRID_STROKE = '#EBEEF2';
const BASELINE_STROKE = '#DDE3EB';
const TOOLTIP_BORDER = '#E4E9F0';
const HOVER_BAND = '#F4F7FB';

const topSegmentKey = (row: Record<string, unknown> | undefined, series: string[]) => {
  for (let index = series.length - 1; index >= 0; index -= 1) {
    const value = Number(row?.[series[index]]);
    if (Number.isFinite(value) && value > 0) return series[index];
  }
  return '';
};

const AlarmStackBar = (props: {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  fill?: string;
  payload?: Record<string, unknown>;
  dataKey?: string | number;
  series?: string[];
}) => {
  const { x = 0, y = 0, width = 0, height = 0, fill, payload, dataKey, series = [] } = props;
  if (height <= 0 || width <= 0) return null;
  const rounded = String(dataKey ?? '') === topSegmentKey(payload, series);
  return (
    <Rectangle
      x={x}
      y={y}
      width={width}
      height={height}
      fill={fill}
      radius={rounded ? [2, 2, 0, 0] : [0, 0, 0, 0]}
    />
  );
};

const CustomTooltip = ({ active, payload, label }: {
  active?: boolean;
  payload?: Array<{ name?: string; value?: number | string; color?: string }>;
  label?: string;
}) => {
  const { t } = useTranslation();
  if (!active || !payload?.length) return null;
  const total = payload.reduce((sum, entry) => {
    const value = Number(entry.value);
    return sum + (Number.isFinite(value) ? value : 0);
  }, 0);

  return (
    <div
      className="min-w-[148px] rounded-lg bg-white px-3 py-2.5"
      style={{ border: `1px solid ${TOOLTIP_BORDER}`, boxShadow: '0 4px 12px rgba(16, 24, 40, 0.06)' }}
    >
      <div className="mb-1.5 text-[14px] font-normal leading-5 text-[#344054]">{label}</div>
      <div className="mb-1.5 flex items-center justify-between gap-4 border-b border-solid border-[#EBEEF2] pb-1.5 text-[14px] font-normal leading-5">
        <span className="text-[#667085]">{t('alarms.distributionTotal')}</span>
        <span className="tabular-nums text-[#344054]">{total}</span>
      </div>
      <div className="flex flex-col gap-1">
        {payload.map((entry, index) => (
          <div
            key={`${entry.name ?? 'level'}-${index}`}
            className="flex items-center justify-between gap-4 text-[14px] font-normal leading-5"
          >
            <span className="flex min-w-0 items-center gap-1.5 text-[#667085]">
              <span
                className="inline-block h-2 w-2 shrink-0 rounded-[2px]"
                style={{ background: entry.color }}
              />
              <span className="truncate">{entry.name}</span>
            </span>
            <span className="tabular-nums text-[#344054]">{entry.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
};

const StackedBarChart: React.FC<StackedBarChartProps> = ({
  data = [],
  colors,
}) => {
  // 动态获取所有的键（除了 time，它是 X 轴的值）
  const keys = Object.keys(data[0] || {}).filter((key) => key !== 'time');
  // 默认颜色，如果没有在 colors 对象中找到对应的颜色，则使用这些颜色
  const defaultColors = ['#F43B2C', '#D97007', '#FFAD42', '#4CAF50', '#2196F3'];
  const stackPeak = data.reduce((peak, item) => {
    const total = keys.reduce((sum, key) => {
      const value = Number(item[key]);
      return sum + (Number.isFinite(value) ? value : 0);
    }, 0);
    return Math.max(peak, total);
  }, 0);
  const xAxisTicks = getChartAxisTicks(data);
  const yTicks = chartValueTicks(0, stackPeak);
  const yMax = yTicks[yTicks.length - 1] ?? 0;

  return data?.length ? (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart
        data={data}
        margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
        barCategoryGap="12%"
        barGap={2}
      >
        <CartesianGrid vertical={false} stroke={GRID_STROKE} strokeWidth={1} />
        <XAxis
          dataKey="time"
          height={32}
          ticks={xAxisTicks}
          interval="preserveStartEnd"
          minTickGap={24}
          padding={{ left: 8, right: 12 }}
          tickMargin={8}
          tickLine={false}
          axisLine={{ stroke: BASELINE_STROKE, strokeWidth: 1 }}
          tick={{ fill: '#667085', fontSize: 12 }}
        />
        <YAxis
          tick={{ fill: '#667085', fontSize: 12 }}
          ticks={yTicks}
          interval={0}
          domain={[0, yMax > 0 ? yMax : 'dataMax']}
          allowDecimals={false}
          tickMargin={10}
          tickLine={false}
          axisLine={false}
          width={40}
        />
        <Tooltip
          content={<CustomTooltip />}
          cursor={{ fill: HOVER_BAND }}
          wrapperStyle={{ zIndex: 20, pointerEvents: 'none' }}
          allowEscapeViewBox={{ x: false, y: true }}
        />
        {keys.map((key, index) => (
          <Bar
            key={key}
            dataKey={key}
            stackId="a"
            maxBarSize={16}
            shape={(barProps) => <AlarmStackBar {...barProps} series={keys} />}
            fill={colors?.[key] || defaultColors[index % defaultColors.length]}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  ) : (
    <ChartEmptyState compact />
  );
};

export default StackedBarChart;
