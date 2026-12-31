'use client';
import { getChartAreaKeys, getDetails } from '@/utils/chartSeries';
import React, {
  useState,
  useEffect,
  useMemo,
  useCallback,
  memo,
  useRef,
  useId
} from 'react';
import ChartEmptyState from '@/components/chart-empty-state';
import {
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  AreaChart,
  Area,
  ResponsiveContainer,
  ReferenceArea,
  ReferenceLine
} from 'recharts';
import CustomTooltip from './customTooltips';
import EventBar from './eventBar';
import {
  useFormatTime,
  isStringArray
} from '@/app/monitor/utils/common';
import chartLineStyle from './index.module.scss';
import dayjs, { Dayjs } from 'dayjs';
import DimensionFilter from './dimensionFilter';
import DimensionTable from './dimensionTable';
import {
  ChartData,
  ListItem,
  TableDataItem,
  MetricItem,
  ThresholdField
} from '@/app/monitor/types';
import { LEVEL_MAP, CHART_COLORS } from '@/app/monitor/constants';
import { useLevelList } from '@/app/monitor/hooks';
import {
  GAP_INTERVAL_AREA_STYLE,
  GAP_INTERVAL_BOUNDARY_STYLE,
  getChartDataWithGapBreaks,
  getRenderedGapIntervals,
  type GapBreakThreshold
} from '@/app/monitor/utils/gapIntervals';
import { resolveRocketmqCollectionUpAxis } from '@/app/monitor/utils/rocketmqCollectionUpAxis';
import {
  buildNiceAxis,
  formatAxisNumber,
  getYAxisDomain,
  getThresholdLabelOffsets
} from '@/app/monitor/utils/lineChartGeometry';

// 折线图默认视觉 token（报告风）：细线 + linear 折角 + 渐变淡填充。
// 配色用固定分类色板 CHART_COLORS 按序列索引稳定分配（替代随机配色），
// 与 echarts 版折线图共用同一色板，保证两类图表配色一致。
const DEFAULT_STROKE_WIDTH = 1;
const DEFAULT_FILL_OPACITY = 0.36;
/** 没有级别的阈值（前置条件）不用告警红。取色板里的青灰，和严重度色分开。 */
const UNLEVELED_THRESHOLD_COLOR = CHART_COLORS[6];

interface LineChartProps {
  data: ChartData[];
  unit?: string;
  metric?: MetricItem;
  threshold?: ThresholdField[];
  eventData?: TableDataItem[];
  showDimensionFilter?: boolean;
  showDimensionTable?: boolean;
  allowSelect?: boolean;
  syncId?: string;
  onXRangeChange?: (arr: [Dayjs, Dayjs]) => void;
  seriesStyles?: Array<{
    dataKey?: string;
    color?: string;
    strokeDasharray?: string;
    fillOpacity?: number;
    strokeOpacity?: number;
    strokeWidth?: number;
    unit?: string;
    name?: string;
    dotStyle?: 'solid' | 'hollow';
  }>;
  xAxisTimeFormat?: string;
  leftAxisWidthOverride?: number;
  xAxisDomain?: [number, number];
  /** 告警详情操作竖线。不传时不画，其它调用方行为不变。 */
  operationMarkers?: Array<{ time: number; label: string }>;
  /** 告警详情断档门槛。不传时仍按中位点距 2 倍判断。 */
  gapBreakThreshold?: GapBreakThreshold;
  /** 默认 samples：仪表盘/阈值告警的采样中点空窗。plot：无数据告警贴边铺满。 */
  gapFit?: 'samples' | 'plot';
  /** null 全部亮着，空数组全部变淡，有值时只亮这些序列。 */
  emphasizedKeys?: string[] | null;
  /** 点击图上的一条线，激活或取消这条序列。 */
  onEmphasizedKeyChange?: (key: string) => void;
  onActivateAllSeries?: () => void;
  onDeactivateAllSeries?: () => void;
}

interface ResolvedSeriesStyle {
  color: string;
  strokeDasharray?: string;
  fillOpacity: number;
  strokeOpacity: number;
  strokeWidth: number;
  unit?: string;
  name?: string;
  dotStyle?: 'solid' | 'hollow';
}

const resolveSeriesStyleInput = (
  seriesStyles: LineChartProps['seriesStyles'] = [],
  dataKey: string,
  index: number
) => seriesStyles.find((item) => item.dataKey === dataKey) || seriesStyles[index] || {};

const renderAlertTriggerDot = (
  color: string,
  active: boolean,
  props: {
    cx?: number;
    cy?: number;
    index?: number;
    payload?: { trigger?: boolean };
  }
) => {
  const { cx, cy, index, payload } = props;
  if (typeof cx !== 'number' || typeof cy !== 'number') {
    return <g />;
  }
  if (payload?.trigger === true) {
    return (
      <circle
        key={`trigger-${active ? 'active' : 'dot'}-${index ?? cx}`}
        cx={cx}
        cy={cy}
        r={active ? 4.5 : 3.5}
        fill="var(--color-bg-1)"
        stroke={color}
        strokeWidth={active ? 2 : 1.5}
      />
    );
  }
  if (!active) {
    return <g key={`trigger-empty-${index ?? cx}`} />;
  }
  return (
    <circle
      key={`trigger-active-${index ?? cx}`}
      cx={cx}
      cy={cy}
      r={4}
      fill={color}
      stroke={color}
      strokeWidth={2}
    />
  );
};

const resolveSeriesDot = (style: ResolvedSeriesStyle, active = false) => {
  if (style.dotStyle === 'solid') {
    return {
      r: active ? 4 : 3,
      fill: style.color,
      stroke: style.color,
      strokeWidth: active ? 2 : 1
    };
  }
  if (style.dotStyle === 'hollow') {
    return {
      r: active ? 4.5 : 3.5,
      fill: 'var(--color-bg-1)',
      stroke: style.color,
      strokeWidth: active ? 2 : 1.5
    };
  }
  return active ? { r: 4, strokeWidth: 2, fill: style.color } : false;
};

/** 与 Y 轴 tick 渲染、左侧宽度预留共用，避免长枚举名撑宽后实际短文案导致漂移。 */
const Y_AXIS_TICK_LABEL_MAX_LENGTH = 6;

const formatYAxisTickLabel = (value: number | string, unit?: string) => {
  let label = String(value);
  if (isStringArray(unit || '')) {
    try {
      const unitName = (JSON.parse(unit as string) as ListItem[]).find(
        (item) => item.id === Number(value)
      )?.name;
      label = unitName || formatAxisNumber(Number(value));
    } catch {
      label = formatAxisNumber(Number(value));
    }
  } else {
    label = formatAxisNumber(Number(value));
  }
  if (label.length > Y_AXIS_TICK_LABEL_MAX_LENGTH) {
    return `${label.slice(0, Y_AXIS_TICK_LABEL_MAX_LENGTH - 1)}...`;
  }
  return label;
};

const LineChart: React.FC<LineChartProps> = memo(
  ({
    data,
    unit = '',
    showDimensionFilter = false,
    metric,
    threshold = [],
    eventData = [],
    allowSelect = true,
    showDimensionTable = false,
    syncId,
    onXRangeChange,
    seriesStyles = [],
    xAxisTimeFormat,
    leftAxisWidthOverride,
    xAxisDomain,
    operationMarkers = [],
    gapBreakThreshold,
    gapFit = 'samples',
    emphasizedKeys = null,
    onEmphasizedKeyChange,
    onActivateAllSeries,
    onDeactivateAllSeries
  }) => {
    const { formatTime } = useFormatTime();
    const levelList = useLevelList();
    const [startX, setStartX] = useState<number | null>(null);
    const [endX, setEndX] = useState<number | null>(null);
    const [isDragging, setIsDragging] = useState(false);
    const [visibleAreas, setVisibleAreas] = useState<string[]>([]);
    const gradientId = useId().replace(/:/g, '');
    const [hoveredThreshold, setHoveredThreshold] =
      useState<ThresholdField | null>(null);
    const [mousePosition, setMousePosition] = useState({ x: 0, y: 0 });
    const containerRef = useRef<HTMLDivElement>(null);
    const [containerHeight, setContainerHeight] = useState<number>(0);
    const [containerWidth, setContainerWidth] = useState<number>(0);

    // 监听容器尺寸变化
    useEffect(() => {
      const updateSize = () => {
        if (containerRef.current) {
          setContainerHeight(containerRef.current.clientHeight);
          setContainerWidth(containerRef.current.clientWidth);
        }
      };
      updateSize();
      window.addEventListener('resize', updateSize);
      return () => window.removeEventListener('resize', updateSize);
    }, []);

    const chartAreaKeys = useMemo(() => getChartAreaKeys(data), [data]);
    const hasTriggerPoints = useMemo(
      () => data.some((item) => item.trigger === true),
      [data]
    );

    const details = useMemo(() => getDetails(data), [data]);

    const resolvedSeriesStyles = useMemo<ResolvedSeriesStyle[]>(
      () =>
        chartAreaKeys.map((key, index) => {
          const matched = resolveSeriesStyleInput(seriesStyles, key, index);
          return {
            color:
              matched.color ||
              (index === 0 && metric && typeof metric.color === 'string' ? metric.color : '') ||
              CHART_COLORS[index % CHART_COLORS.length],
            strokeDasharray: matched.strokeDasharray,
            fillOpacity: matched.fillOpacity ?? DEFAULT_FILL_OPACITY,
            strokeOpacity: matched.strokeOpacity ?? 1,
            strokeWidth: matched.strokeWidth ?? DEFAULT_STROKE_WIDTH,
            unit: matched.unit,
            name: matched.name,
            dotStyle: matched.dotStyle
          };
        }),
      [chartAreaKeys, metric, seriesStyles]
    );

    const seriesUnits = useMemo(
      () => Object.fromEntries(chartAreaKeys.map((key, index) => [key, resolvedSeriesStyles[index]?.unit || unit])),
      [chartAreaKeys, resolvedSeriesStyles, unit]
    );

    const renderedGapIntervals = useMemo(
      () => getRenderedGapIntervals(data, data[0]?.gapIntervals || [], xAxisDomain, gapBreakThreshold),
      [data, xAxisDomain, gapBreakThreshold]
    );

    const chartDataWithGapBreaks = useMemo(
      () => getChartDataWithGapBreaks(data, data[0]?.gapIntervals || [], xAxisDomain, gapBreakThreshold),
      [data, xAxisDomain, gapBreakThreshold]
    );

    const yAxisTickCount = useMemo(() => {
      if (containerHeight && containerHeight <= 220) {
        return 3;
      }

      return 4;
    }, [containerHeight]);

    const visibleColors = useMemo<string[]>(() => resolvedSeriesStyles.map((item) => item.color), [resolvedSeriesStyles]);

    const xAxisTickCount = useMemo(() => {
      if (containerWidth >= 1400) {
        return 7;
      }

      if (containerWidth >= 1100) {
        return 6;
      }

      if (containerWidth >= 800) {
        return 5;
      }

      return 4;
    }, [containerWidth]);

    const levelNameMap = useMemo(() => {
      return levelList.reduce(
        (acc, item) => {
          if (item.value) {
            acc[item.value as string] = item.label || '';
          }
          return acc;
        },
        {} as Record<string, string>
      );
    }, [levelList]);

    const thresholdLevelName = (level?: string) => {
      if (!level) {
        return '';
      }
      return levelNameMap[level] || level;
    };

    const thresholdLevelColor = (level?: string) => {
      if (!level) {
        return UNLEVELED_THRESHOLD_COLOR;
      }
      return (LEVEL_MAP[level] as string) || '#F43B2C';
    };

    // 格式化数值：固定最大宽度，超出显示省略号
    const formatThresholdValue = useCallback((num: number): string => {
      const MAX_LENGTH = 6; // 数值最大显示长度，超过5位数才显示省略号
      const str = String(num);
      if (str.length <= MAX_LENGTH) {
        return str;
      }
      return str.slice(0, MAX_LENGTH - 1) + '…';
    }, []);

    const { minTime, maxTime } = useMemo(() => {
      if (xAxisDomain) {
        return {
          minTime: xAxisDomain[0],
          maxTime: xAxisDomain[1]
        };
      }
      const times = data.map((d) => d.time);
      return {
        minTime: +new Date(Math.min(...times)),
        maxTime: +new Date(Math.max(...times))
      };
    }, [data, xAxisDomain]);

    const gapBoundaryTimes = useMemo(
      () => Array.from(new Set(
        renderedGapIntervals
          .flatMap((gap) => [gap.start, gap.end])
          .filter((time) =>
            gapFit === 'plot'
              ? time >= minTime && time <= maxTime
              : time > minTime && time < maxTime
          )
      )),
      [gapFit, maxTime, minTime, renderedGapIntervals]
    );

    const yAxisDomain = useMemo(
      () => getYAxisDomain(data, chartAreaKeys, threshold),
      [data, chartAreaKeys, threshold]
    );

    const rocketmqUpAxis = useMemo(
      () => resolveRocketmqCollectionUpAxis(metric?.name),
      [metric?.name]
    );
    const niceYAxis = useMemo(
      () => rocketmqUpAxis ?? buildNiceAxis(yAxisDomain, yAxisTickCount),
      [rocketmqUpAxis, yAxisDomain, yAxisTickCount]
    );

    const leftAxisWidth = useMemo(() => {
      if (typeof leftAxisWidthOverride === 'number') {
        return leftAxisWidthOverride;
      }

      // 必须与 formatYAxisTickLabel 最终展示的文案一致，否则枚举长文案会把左侧撑得过宽，
      // 而实际刻度是短数字时就会出现「整图往右漂」的观感。
      const tickLabels = niceYAxis.ticks.map((tick) =>
        formatYAxisTickLabel(tick, unit)
      );

      const maxLabelLength = Math.max(
        ...tickLabels.map((label) => label.length),
        1
      );
      const hasWideChars = tickLabels.some((label) =>
        /[\u4e00-\u9fff]/.test(label)
      );
      const charWidth = hasWideChars ? 12 : 8;
      return Math.min(Math.max(maxLabelLength * charWidth + 12, 36), 80);
    }, [leftAxisWidthOverride, niceYAxis.ticks, unit]);

    const operationMarkerRows = useMemo(() => {
      const rows = new Map<string, number>();
      if (!operationMarkers.length) {
        return rows;
      }
      const plotWidth = Math.max((containerWidth || 400) - leftAxisWidth, 1);
      const span = maxTime - minTime || 1;
      const placed: Array<{ left: number; right: number; row: number }> = [];
      [...operationMarkers]
        .sort((left, right) => left.time - right.time)
        .forEach((marker) => {
          const x = ((marker.time - minTime) / span) * plotWidth;
          const width = Math.max(24, marker.label.length * 12);
          let row = 0;
          while (
            placed.some(
              (item) => item.row === row && x < item.right && x + width > item.left
            )
          ) {
            row += 1;
          }
          placed.push({ left: x, right: x + width, row });
          rows.set(`${marker.time}-${marker.label}`, row);
        });
      return rows;
    }, [containerWidth, leftAxisWidth, maxTime, minTime, operationMarkers]);

    // 计算阈值标签信息（包含格式化文本和偏移量）
    const thresholdLabelInfo = useMemo(() => {
      const validItems = threshold
        .filter((item) => item.value !== null && item.value !== undefined)
        .map((item) => {
          const levelName = thresholdLevelName(item.level);
          const formattedValue = formatThresholdValue(item.value as number);
          return {
            ...item,
            numValue: item.value as number,
            formattedValue,
            labelText: levelName ? `${levelName} ${formattedValue}` : formattedValue,
            // 使用 level + value 作为唯一标识
            uniqueKey: `${item.level || 'value'}_${item.value}`
          };
        })
        .sort((a, b) => b.numValue - a.numValue); // 按值从大到小排序

      const labelOffsets = getThresholdLabelOffsets(
        validItems,
        containerHeight,
        niceYAxis.domain
      );

      return {
        items: validItems,
        labelOffsets,
        maxLabelLength: Math.max(
          ...validItems.map((i) => i.labelText.length),
          0
        )
      };
    }, [
      threshold,
      levelNameMap,
      formatThresholdValue,
      containerHeight,
      niceYAxis
    ]);

    // 计算右侧 margin：级别名称动态 + 数值动态（有最大宽度限制）
    const rightMargin = useMemo(() => {
      if (!threshold?.length) {
        return eventData?.length ? 20 : 0;
      }
      const validItems = threshold.filter(
        (item) => item.value !== null && item.value !== undefined
      );
      // 获取最长的级别名称长度
      const maxLevelNameLength = Math.max(
        ...validItems.map(
          (item) => thresholdLevelName(item.level).length
        ),
        0
      );
      // 获取格式化后的数值最大长度（最多 6 个字符）
      const maxValueLength = Math.max(
        ...validItems.map(
          (item) => formatThresholdValue(item.value as number).length
        ),
        0
      );
      // 级别名称宽度（中文字符约 12px）+ 数值宽度（数字约 8px）+ 间距
      const levelNameWidth = maxLevelNameLength * 12;
      const valueWidth = maxValueLength * 8;
      const padding = 15;
      return levelNameWidth + valueWidth + padding;
    }, [threshold, eventData?.length, levelNameMap, formatThresholdValue]);

    // 获取所有有效的阈值配置，用于渲染阴影区域
    const validThresholds = useMemo(() => {
      return threshold
        .filter((item) => item.value !== null && item.value !== undefined)
        .map((item) => ({
          level: item.level,
          value: item.value as number,
          method: item.method || '>'
        }));
    }, [threshold]);

    const hasDimension = useMemo(() => {
      return !Object.values(details || {}).every((item) => !item.length);
    }, [details]);

    // 默认展示全部序列
    useEffect(() => {
      setVisibleAreas(chartAreaKeys);
    }, [chartAreaKeys]);

    useEffect(() => {
      if (!allowSelect) return;
      const handleGlobalMouseUp = () => {
        if (isDragging) {
          handleMouseUp();
        }
      };
      window.addEventListener('mouseup', handleGlobalMouseUp);
      return () => {
        window.removeEventListener('mouseup', handleGlobalMouseUp);
      };
    }, [isDragging, startX, endX]);

    const handleMouseDown = useCallback(
      (e: any) => {
        if (!allowSelect) return;
        if (typeof e?.activeLabel !== 'number') return;
        setStartX(e.activeLabel);
        setEndX(null);
        setIsDragging(true);
        document.body.style.userSelect = 'none'; // 禁用文本选择
      },
      [allowSelect]
    );

    const handleMouseMove = useCallback(
      (e: any) => {
        if (!allowSelect) return;
        if (isDragging) {
          if (typeof e?.activeLabel !== 'number') return;
          setEndX(e.activeLabel);
        }
      },
      [allowSelect, isDragging]
    );

    const handleMouseUp = useCallback(() => {
      if (!allowSelect) return;
      setIsDragging(false);
      document.body.style.userSelect = ''; // 重新启用文本选择
      if (typeof startX === 'number' && typeof endX === 'number' && startX !== endX) {
        const selectedTimeRange: [Dayjs, Dayjs] = [
          dayjs(Math.min(startX, endX) * 1000),
          dayjs(Math.max(startX, endX) * 1000)
        ];
        onXRangeChange && onXRangeChange(selectedTimeRange);
      }
      setStartX(null);
      setEndX(null);
    }, [allowSelect, startX, endX, onXRangeChange]);

    const handleLegendClick = useCallback((key: string) => {
      setVisibleAreas((prevVisibleAreas) =>
        prevVisibleAreas.includes(key)
          ? prevVisibleAreas.filter((area) => area !== key)
          : [...prevVisibleAreas, key]
      );
    }, []);

    const renderYAxisTick = useCallback(
      (props: any) => {
        const { x, y, payload } = props;
        const label = formatYAxisTickLabel(payload.value, unit);
        const fullText =
          isStringArray(unit || '')
            ? (() => {
              try {
                return (
                  (JSON.parse(unit as string) as ListItem[]).find(
                    (item) => item.id === Number(payload.value)
                  )?.name || String(payload.value)
                );
              } catch {
                return String(payload.value);
              }
            })()
            : formatAxisNumber(Number(payload.value));
        return (
          <text
            x={x}
            y={y}
            textAnchor="end"
            fontSize={12}
            fill="var(--color-text-3)"
            dy={4}
            dx={0}
          >
            {fullText.length > Y_AXIS_TICK_LABEL_MAX_LENGTH && (
              <title>{fullText}</title>
            )}
            {label}
          </text>
        );
      },
      [unit]
    );

    const formatXAxisTick = useCallback(
      (tick: number) => {
        if (xAxisTimeFormat) {
          return dayjs(tick * 1000).format(xAxisTimeFormat);
        }

        return formatTime(tick, minTime, maxTime);
      },
      [formatTime, maxTime, minTime, xAxisTimeFormat]
    );

    return (
      <div
        ref={containerRef}
        className={`flex w-full h-full ${
          showDimensionFilter || showDimensionTable ? 'flex-row' : 'flex-col'
        }`}
      >
        {!!data.length ? (
          <>
            <ResponsiveContainer className={chartLineStyle.chart}>
              <AreaChart
                data={chartDataWithGapBreaks}
                syncId={syncId}
                margin={{
                  top: 10,
                  right: Math.max(rightMargin, 8),
                  left: 4,
                  bottom: 10
                }}
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
              >
                <XAxis
                  dataKey="time"
                  type="number"
                  domain={xAxisDomain || ['dataMin', 'dataMax']}
                  allowDataOverflow={!!xAxisDomain}
                  tick={{ fill: 'var(--color-text-3)', fontSize: 12 }}
                  tickFormatter={formatXAxisTick}
                  tickCount={xAxisTickCount}
                  minTickGap={36}
                  dy={8}
                />
                <YAxis
                  yAxisId="left"
                  orientation="left"
                  axisLine={false}
                  tickLine={false}
                  tick={renderYAxisTick}
                  domain={niceYAxis.domain}
                  allowDataOverflow={Boolean(rocketmqUpAxis)}
                  ticks={niceYAxis.ticks}
                  interval={0}
                  width={leftAxisWidth}
                />
                <CartesianGrid vertical={false} stroke="var(--color-border-1)" />
                {renderedGapIntervals.map((gap) => (
                  <ReferenceArea
                    key={`gap-${gap.start}-${gap.end}`}
                    x1={gap.start}
                    x2={gap.end}
                    {...(gapFit === 'plot'
                      ? {
                        y1: niceYAxis.domain[0],
                        y2: niceYAxis.domain[1],
                      }
                      : {})}
                    yAxisId="left"
                    {...GAP_INTERVAL_AREA_STYLE}
                    ifOverflow={gapFit === 'plot' ? 'visible' : 'hidden'}
                  />
                ))}
                {gapBoundaryTimes.map((time) => (
                  <ReferenceLine
                    key={`gap-boundary-${time}`}
                    x={time}
                    yAxisId="left"
                    {...GAP_INTERVAL_BOUNDARY_STYLE}
                    ifOverflow="hidden"
                  />
                ))}
                {operationMarkers.map((marker) => {
                  const row = operationMarkerRows.get(`${marker.time}-${marker.label}`) || 0;
                  return (
                    <ReferenceLine
                      key={`operation-${marker.time}-${marker.label}`}
                      x={marker.time}
                      yAxisId="left"
                      stroke="var(--color-text-3)"
                      strokeDasharray="4 3"
                      ifOverflow="visible"
                      label={({ viewBox }) => {
                        const vb = viewBox as { x?: number; y?: number };
                        return (
                          <text
                            data-operation-marker={String(marker.time)}
                            data-operation-marker-row={String(row)}
                            x={(vb.x ?? 0) + 4}
                            y={(vb.y ?? 0) + 12 + row * 14}
                            fill="var(--color-text-2)"
                            fontSize={12}
                          >
                            {marker.label}
                          </text>
                        );
                      }}
                    />
                  );
                })}
                <Tooltip
                  offset={-1}
                  filterNull={gapFit !== 'plot'}
                  cursor={{
                    stroke: 'var(--color-text-3)',
                    strokeWidth: 1,
                    strokeDasharray: '3 3'
                  }}
                  content={
                    <CustomTooltip
                      unit={unit}
                      visible={!isDragging}
                      dark
                      metric={metric as MetricItem}
                      seriesUnits={seriesUnits}
                      maxHeight={
                        containerHeight ? containerHeight * 0.75 : undefined
                      }
                      maxWidth={
                        containerWidth ? containerWidth * 0.8 : undefined
                      }
                    />
                  }
                />
                {/* 每条序列的渐变填充：顶部为该序列色（透明度=fillOpacity），底部淡出 */}
                <defs>
                  {chartAreaKeys.map((key, index) => {
                    const color = resolvedSeriesStyles[index]?.color;
                    const dimmed = emphasizedKeys != null && !emphasizedKeys.includes(key);
                    const fillOpacity =
                      (resolvedSeriesStyles[index]?.fillOpacity ?? DEFAULT_FILL_OPACITY) *
                      (dimmed ? 0.2 : 1);
                    return (
                      <linearGradient
                        key={`grad-${key}`}
                        id={`${gradientId}-${index}`}
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="1"
                      >
                        <stop offset="0%" stopColor={color} stopOpacity={fillOpacity} />
                        <stop offset="100%" stopColor={color} stopOpacity={0} />
                      </linearGradient>
                    );
                  })}
                </defs>
                {chartAreaKeys.map((key, index) => {
                  const dimmed = emphasizedKeys != null && !emphasizedKeys.includes(key);
                  return (
                    <Area
                      key={key}
                      type="linear"
                      dataKey={key}
                      name={resolvedSeriesStyles[index]?.name || key}
                      yAxisId="left"
                      stroke={resolvedSeriesStyles[index]?.color}
                      strokeDasharray={resolvedSeriesStyles[index]?.strokeDasharray}
                      strokeOpacity={
                        (resolvedSeriesStyles[index]?.strokeOpacity ?? 1) *
                        (dimmed ? 0.18 : 1)
                      }
                    fillOpacity={1}
                    fill={`url(#${gradientId}-${index})`}
                    strokeWidth={resolvedSeriesStyles[index]?.strokeWidth ?? DEFAULT_STROKE_WIDTH}
                    dot={
                      resolvedSeriesStyles[index]?.dotStyle
                        ? resolveSeriesDot(resolvedSeriesStyles[index])
                        : hasTriggerPoints
                          ? (props) =>
                            renderAlertTriggerDot(
                              resolvedSeriesStyles[index]?.color || '',
                              false,
                              props
                            )
                          : false
                    }
                    activeDot={
                      hasTriggerPoints && !resolvedSeriesStyles[index]?.dotStyle
                        ? (props) =>
                          renderAlertTriggerDot(
                            resolvedSeriesStyles[index]?.color || '',
                            true,
                            props
                          )
                        : resolveSeriesDot(resolvedSeriesStyles[index], true)
                    }
                    connectNulls={false}
                    isAnimationActive={false}
                    strokeLinecap={resolvedSeriesStyles[index]?.dotStyle === 'hollow' ? 'butt' : 'round'}
                    strokeLinejoin="round"
                    hide={!visibleAreas.includes(key)}
                    style={onEmphasizedKeyChange ? { cursor: 'pointer' } : undefined}
                    onClick={
                      onEmphasizedKeyChange
                        ? () => onEmphasizedKeyChange(key)
                        : undefined
                    }
                  />
                  );
                })}
                {/* 为每个阈值级别渲染阴影区域 */}
                {validThresholds.map((item, index) => {
                  const levelColor = thresholdLevelColor(item.level);
                  // 将颜色转换为 rgba 格式，透明度 0.1
                  const fillColor = levelColor.startsWith('#')
                    ? `rgba(${parseInt(levelColor.slice(1, 3), 16)}, ${parseInt(levelColor.slice(3, 5), 16)}, ${parseInt(levelColor.slice(5, 7), 16)}, 0.1)`
                    : levelColor;

                  const yMax = niceYAxis.domain[1];

                  // = 等于：不显示阴影区域（只显示阈值线）
                  if (item.method === '=') {
                    return null;
                  }

                  // != 不等于：显示全部区域（0 到最大值）
                  if (item.method === '!=') {
                    return (
                      <ReferenceArea
                        key={`area-${item.level}-${index}`}
                        yAxisId="left"
                        y1={0}
                        y2={yMax}
                        fill={fillColor}
                        fillOpacity={1}
                      />
                    );
                  }

                  // < 或 <= ：从 0 到阈值
                  const isLessThan =
                    item.method === '<' || item.method === '<=';

                  return (
                    <ReferenceArea
                      key={`area-${item.level}-${index}`}
                      yAxisId="left"
                      y1={isLessThan ? 0 : item.value}
                      y2={isLessThan ? item.value : yMax}
                      fill={fillColor}
                      fillOpacity={1}
                    />
                  );
                })}
                {/* 阈值线的鼠标触发区域（透明，较粗） */}
                {threshold.map((item, index) => (
                  <ReferenceLine
                    key={`trigger-${index}`}
                    y={`${item.value}`}
                    yAxisId="left"
                    isFront={true}
                    stroke="transparent"
                    strokeWidth={8}
                    style={{ cursor: 'pointer' }}
                    onMouseEnter={(e) => {
                      setHoveredThreshold(item);
                      setMousePosition({ x: e.clientX, y: e.clientY });
                    }}
                    onMouseLeave={() => {
                      setHoveredThreshold(null);
                    }}
                    onMouseMove={(e) => {
                      setMousePosition({ x: e.clientX, y: e.clientY });
                    }}
                  />
                ))}

                {/* 阈值线的可视部分（实线），使用排序后的列表确保正确的偏移计算 */}
                {thresholdLabelInfo.items.map((item) => {
                  const formattedValue = item.formattedValue;
                  const originalValue = String(item.numValue);
                  const levelName = thresholdLevelName(item.level);
                  const levelColor = thresholdLevelColor(item.level);
                  const fullText = levelName
                    ? `${levelName} ${originalValue}`
                    : originalValue;
                  // 使用 uniqueKey 获取偏移量
                  const dy =
                    thresholdLabelInfo.labelOffsets[item.uniqueKey] || 0;

                  return (
                    <ReferenceLine
                      key={`visual-${item.uniqueKey}`}
                      y={`${item.numValue}`}
                      yAxisId="left"
                      isFront={true}
                      stroke={levelColor}
                      strokeWidth={1}
                      style={{ pointerEvents: 'none' }}
                      label={({ viewBox }) => {
                        const vb = viewBox as {
                          x: number;
                          y: number;
                          width: number;
                          height: number;
                        };
                        return (
                          <text
                            x={vb.x + vb.width + 4}
                            y={vb.y}
                            dy={dy}
                            fill={levelColor}
                            fontSize={12}
                            dominantBaseline="middle"
                          >
                            <title>{fullText}</title>
                            {levelName ? <tspan>{levelName}</tspan> : null}
                            <tspan dx={levelName ? 2 : 0}>{formattedValue}</tspan>
                          </text>
                        );
                      }}
                    />
                  );
                })}

                {isDragging &&
                  startX !== null &&
                  endX !== null &&
                  allowSelect && (
                  <ReferenceArea
                    x1={Math.min(startX, endX)}
                    x2={Math.max(startX, endX)}
                    yAxisId="left"
                    strokeOpacity={0.3}
                    fill="rgba(0, 0, 255, 0.1)"
                  />
                )}
              </AreaChart>
            </ResponsiveContainer>

            <EventBar
              eventData={eventData}
              minTime={minTime}
              maxTime={maxTime}
            />

            {showDimensionFilter && hasDimension && (
              <DimensionFilter
                data={data}
                colors={visibleColors}
                visibleAreas={visibleAreas}
                details={details}
                onLegendClick={handleLegendClick}
              />
            )}
            {showDimensionTable && hasDimension && (
              <DimensionTable
                data={data}
                colors={visibleColors}
                details={details}
                unit={unit}
                emphasizedKeys={emphasizedKeys}
                onSeriesClick={onEmphasizedKeyChange}
                onActivateAll={onActivateAllSeries}
                onDeactivateAll={onDeactivateAllSeries}
              />
            )}

            {/* 自定义阈值tooltip */}
            {hoveredThreshold && (
              <div
                style={{
                  position: 'fixed',
                  left: mousePosition.x + 10,
                  top: mousePosition.y - 10,
                  background: 'rgba(0, 0, 0, 0.8)',
                  color: 'white',
                  padding: '8px 12px',
                  borderRadius: '4px',
                  fontSize: '12px',
                  pointerEvents: 'none',
                  zIndex: 1000,
                  whiteSpace: 'nowrap'
                }}
              >
                {hoveredThreshold.value}
              </div>
            )}
          </>
        ) : (
          <div className={`${chartLineStyle.chart} ${chartLineStyle.noData}`}>
            <ChartEmptyState compact />
          </div>
        )}
      </div>
    );
  }
);

LineChart.displayName = 'LineChart';

export default LineChart;
