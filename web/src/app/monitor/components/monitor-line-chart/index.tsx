import React, {
  useState,
  useEffect,
  useMemo,
  useCallback,
  memo,
  useRef
} from 'react';
import {
  ReferenceArea,
  ReferenceLine
} from 'recharts';
import ChartSeriesTooltip from '@/components/chart-series-tooltip';
import EventBar from '../charts/eventBar';
import { useChartTime } from '@/hooks/useChartTime';
import { calculateMetrics } from '@/app/monitor/utils/chartMetrics';
import {
  generateUniqueRandomColor,
  isStringArray,
  getEnumValue,
  type ChartData,
  type ListItem,
  type MetricItem,
  type TableDataItem,
  type ThresholdField,
} from '@/app/monitor/components/monitor-chart-runtime';
import chartLineStyle from './index.module.scss';
import dayjs, { Dayjs } from 'dayjs';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import ChartAxisTickLabel from '@/components/chart-axis-tick-label';
import ChartWithDimensionPanel from '@/components/chart-with-dimension-panel';
import TimeSeriesAreaChartCanvas from '@/components/time-series-area-chart-canvas';
import { useChartSeriesState } from '@/hooks/useChartSeriesState';
import { LEVEL_MAP as MONITOR_LEVEL_MAP } from '@/app/monitor/components/monitor-shared';
import { useMonitorLevelOptions } from '@/app/monitor/components/monitor-shared';
import { resolveMonitorUnitLabel } from '@/app/monitor/components/monitor-shared';
import {
  GAP_INTERVAL_AREA_STYLE,
  GAP_INTERVAL_BOUNDARY_STYLE,
  getChartDataWithGapBreaks,
  getRenderedGapIntervals
} from '@/app/monitor/components/monitor-chart-runtime/gap-intervals';
import { resolveRocketmqCollectionUpAxis } from '@/app/monitor/utils/rocketmqCollectionUpAxis';
import {
  buildNiceAxis,
  formatAxisNumber,
  getYAxisDomain,
  getThresholdLabelOffsets
} from '@/app/monitor/utils/lineChartGeometry';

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
    color?: string;
    strokeDasharray?: string;
    fillOpacity?: number;
    strokeOpacity?: number;
    strokeWidth?: number;
    unit?: string;
  }>;
  xAxisTimeFormat?: string;
  leftAxisWidthOverride?: number;
  resolveUnitLabel?: (value: unknown, displayUnit?: string) => string;
  xAxisDomain?: [number, number];
}

interface ResolvedSeriesStyle {
  color: string;
  strokeDasharray?: string;
  fillOpacity: number;
  strokeOpacity: number;
  strokeWidth: number;
  unit?: string;
}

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
    resolveUnitLabel,
    xAxisDomain,
  }) => {
    const { t } = useTranslation();
    const { formatTime } = useChartTime('seconds');
    const { convertToLocalizedTime } = useLocalizedTime();
    const levelList = useMonitorLevelOptions();
    const resolveUnitLabelSafe = useCallback(
      (value: unknown, displayUnit?: string) =>
        resolveUnitLabel
          ? resolveUnitLabel(value, displayUnit)
          : resolveMonitorUnitLabel(value, displayUnit),
      [resolveUnitLabel]
    );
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

    const {
      chartKeys: chartAreaKeys,
      colors,
      details: rawDetails,
      hasDimension,
      toggleVisibleArea,
      visibleAreas,
    } = useChartSeriesState<ChartData, Record<string, ListItem[]>>({
      data,
      generateColor: generateUniqueRandomColor,
    });
    const details = rawDetails as Record<string, ListItem[]>;

    const resolvedSeriesStyles = useMemo<ResolvedSeriesStyle[]>(
      () =>
        chartAreaKeys.map((_, index) => ({
          color:
            seriesStyles[index]?.color ||
            (index === 0 && metric && typeof metric.color === 'string' ? metric.color : '') ||
            colors[index] ||
            generateUniqueRandomColor(),
          strokeDasharray: seriesStyles[index]?.strokeDasharray,
          fillOpacity: seriesStyles[index]?.fillOpacity ?? 0,
          strokeOpacity: seriesStyles[index]?.strokeOpacity ?? 1,
          strokeWidth: seriesStyles[index]?.strokeWidth ?? 2.5,
          unit: seriesStyles[index]?.unit
        })),
      [chartAreaKeys, colors, metric, seriesStyles]
    );

    const seriesUnits = useMemo(
      () => Object.fromEntries(chartAreaKeys.map((key, index) => [key, resolvedSeriesStyles[index]?.unit || unit])),
      [chartAreaKeys, resolvedSeriesStyles, unit]
    );

    const renderedGapIntervals = useMemo(
      () => getRenderedGapIntervals(data, data[0]?.gapIntervals || [], xAxisDomain),
      [data, xAxisDomain]
    );

    const chartDataWithGapBreaks = useMemo(
      () => getChartDataWithGapBreaks(data, data[0]?.gapIntervals || [], xAxisDomain),
      [data, xAxisDomain]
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

    const unitName = useMemo(
      () => resolveUnitLabelSafe(unit),
      [resolveUnitLabelSafe, unit]
    );

    const formatMetricValue = useCallback(
      (value: unknown) => {
        const formattedValue = Number(value ?? 0).toFixed(2);
        return unitName ? `${formattedValue} ${unitName}` : formattedValue;
      },
      [unitName]
    );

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
          .filter((time) => time > minTime && time < maxTime)
      )),
      [maxTime, minTime, renderedGapIntervals]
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

      if (isStringArray(unit)) {
        return 56;
      }

      const maxLabelLength = Math.max(
        ...niceYAxis.ticks.map((tick) => formatAxisNumber(Number(tick)).length),
        1
      );

      return Math.min(Math.max(maxLabelLength * 8 + 8, 32), 50);
    }, [leftAxisWidthOverride, niceYAxis.ticks, unit]);

    // 计算阈值标签信息（包含格式化文本和偏移量）
    const thresholdLabelInfo = useMemo(() => {
      const validItems = threshold
        .filter((item) => item.value !== null && item.value !== undefined)
        .map((item) => ({
          ...item,
          numValue: item.value as number,
          formattedValue: formatThresholdValue(item.value as number),
          labelText: `${levelNameMap[item.level] || item.level} ${formatThresholdValue(item.value as number)}`,
          // 使用 level + value 作为唯一标识
          uniqueKey: `${item.level}_${item.value}`
        }))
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
          (item) => (levelNameMap[item.level] || item.level).length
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

    const renderYAxisTick = useCallback(
      (props: any) => {
        const { x, y, payload } = props;
        let label = String(payload.value);
        if (isStringArray(unit)) {
          const unitName = JSON.parse(unit).find(
            (item: ListItem) => item.id === +label
          )?.name;
          label = unitName || label;
        } else {
          label = formatAxisNumber(Number(payload.value));
        }
        return (
          <ChartAxisTickLabel
            x={x}
            y={y}
            dx={2}
            label={label}
          />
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
      <ChartWithDimensionPanel
        ref={containerRef}
        hasData={!!data.length}
        containerClassName={`flex h-full w-full ${
          showDimensionFilter || showDimensionTable ? 'flex-row' : 'flex-col'
        }`}
        emptyClassName={`${chartLineStyle.chart} ${chartLineStyle.noData}`}
        chart={
          <>
            <TimeSeriesAreaChartCanvas
              allowSelect={allowSelect}
              className={chartLineStyle.chart}
              data={chartDataWithGapBreaks}
              gridStroke="rgba(107, 127, 152, 0.28)"
              gridStrokeDasharray="4 6"
              margin={{
                top: 10,
                right: rightMargin,
                left: 0,
                bottom: 6
              }}
              onXRangeChange={onXRangeChange}
              overlaysBeforeTooltip={(
                <>
                  {renderedGapIntervals.map((gap) => (
                    <ReferenceArea
                      key={`gap-${gap.start}-${gap.end}`}
                      x1={gap.start}
                      x2={gap.end}
                      yAxisId="left"
                      {...GAP_INTERVAL_AREA_STYLE}
                      ifOverflow="hidden"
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
                </>
              )}
              overlaysAfterSeries={
                <>
                  {validThresholds.map((item, index) => {
                    const levelColor =
                      (MONITOR_LEVEL_MAP[item.level] as string) || '#F43B2C';
                    const fillColor = levelColor.startsWith('#')
                      ? `rgba(${parseInt(levelColor.slice(1, 3), 16)}, ${parseInt(levelColor.slice(3, 5), 16)}, ${parseInt(levelColor.slice(5, 7), 16)}, 0.1)`
                      : levelColor;

                    const yMax = niceYAxis.domain[1];

                    if (item.method === '=') {
                      return null;
                    }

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
                  {thresholdLabelInfo.items.map((item) => {
                    const formattedValue = item.formattedValue;
                    const originalValue = String(item.numValue);
                    const levelColor =
                      (MONITOR_LEVEL_MAP[item.level] as string) || '#F43B2C';
                    const fullText = `${levelNameMap[item.level] || item.level} ${originalValue}`;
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
                          const levelName =
                            levelNameMap[item.level] || item.level;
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
                              <tspan>{levelName}</tspan>
                              <tspan dx={2}>{formattedValue}</tspan>
                            </text>
                          );
                        }}
                      />
                    );
                  })}
                </>
              }
              renderTooltip={(visible) => (
                <ChartSeriesTooltip
                  visible={visible}
                  maxHeight={
                    containerHeight ? containerHeight * 0.75 : undefined
                  }
                  maxWidth={
                    containerWidth ? containerWidth * 0.8 : undefined
                  }
                  renderTitle={(tooltipLabel) =>
                    `${convertToLocalizedTime(
                      new Date(Number(tooltipLabel) * 1000) + ''
                    )}`
                  }
                  getItems={(tooltipPayload) =>
                    tooltipPayload.map((item: any) => {
                      const value = getEnumValue(metric as MetricItem, item.value);
                      const currentUnit =
                        (item.dataKey && seriesUnits[item.dataKey]) || unit;
                      return {
                        key: item.dataKey,
                        color: item.color,
                        description: (item.payload.details?.[item.dataKey] || [])
                          .map((detail: any) => {
                            const labelText = detail.label?.trim() || '';
                            const valueText = detail.value?.trim() || '';
                            if (labelText && valueText && labelText !== valueText) {
                              return `${labelText}：${valueText}`;
                            }
                            return valueText || labelText;
                          })
                          .filter(Boolean)
                          .join('-'),
                        value:
                          value === '--'
                            ? value
                            : `${value} ${resolveUnitLabelSafe(currentUnit)}`.trim(),
                        sortValue:
                          typeof value === 'number'
                            ? value
                            : Number(item.value ?? 0),
                      };
                    })
                  }
                />
              )}
              requireDistinctRange
              selectionYAxisId="left"
              series={chartAreaKeys.map((key, index) => ({
                dataKey: key,
                type: 'monotoneX',
                yAxisId: 'left',
                stroke: resolvedSeriesStyles[index]?.color || colors[index],
                strokeDasharray: resolvedSeriesStyles[index]?.strokeDasharray,
                strokeOpacity: resolvedSeriesStyles[index]?.strokeOpacity,
                fillOpacity: resolvedSeriesStyles[index]?.fillOpacity ?? 0,
                fill: resolvedSeriesStyles[index]?.color || colors[index],
                strokeWidth: resolvedSeriesStyles[index]?.strokeWidth ?? 2.5,
                dot: false,
                activeDot: {
                  r: 4,
                  strokeWidth: 2,
                  fill: resolvedSeriesStyles[index]?.color || colors[index],
                },
                isAnimationActive: false,
                strokeLinecap: 'round',
                strokeLinejoin: 'round',
                hide: !visibleAreas.includes(key),
              }))}
              syncId={syncId}
              toRangeValue={(label) => dayjs(label * 1000)}
              xAxisDataKey="time"
              xAxisDomain={xAxisDomain || ['dataMin', 'dataMax']}
              xAxisAllowDataOverflow={!!xAxisDomain}
              xAxisDy={8}
              xAxisMinTickGap={36}
              xAxisTickCount={xAxisTickCount}
              xAxisTickFormatter={formatXAxisTick}
              xAxisType="number"
              yAxisAllowDataOverflow={Boolean(rocketmqUpAxis)}
              yAxisDomain={niceYAxis.domain}
              yAxisId="left"
              yAxisInterval={0}
              yAxisTick={renderYAxisTick}
              yAxisTicks={niceYAxis.ticks}
              yAxisWidth={leftAxisWidth}
            />

            <EventBar
              eventData={eventData}
              minTime={minTime}
              maxTime={maxTime}
            />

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
        }
        filterProps={
          showDimensionFilter && hasDimension
            ? {
              data,
              colors: visibleColors,
              visibleAreas,
              details,
              onLegendClick: toggleVisibleArea,
              title: t('monitor.integrations.dimension'),
            }
            : undefined
        }
        tableProps={
          showDimensionTable && hasDimension
            ? {
              data,
              colors: visibleColors,
              details,
              calculateMetrics,
              detailMode: 'identifier',
              detailColumnTitle: t('monitor.search.identifier'),
              metricColumns: [
                {
                  key: 'minValue',
                  title: t('monitor.search.min'),
                  renderText: (value) => formatMetricValue(value),
                },
                {
                  key: 'maxValue',
                  title: t('monitor.search.max'),
                  renderText: (value) => formatMetricValue(value),
                },
                {
                  key: 'avgValue',
                  title: t('monitor.search.avg'),
                  renderText: (value) => formatMetricValue(value),
                },
              ],
              scroll: { y: 240 },
            }
            : undefined
        }
      />
    );
  }
);

LineChart.displayName = 'LineChart';

export default LineChart;
