import React, { useEffect, useRef, useCallback, useMemo, useState } from 'react';
import ReactEcharts from 'echarts-for-react';
import { Spin } from 'antd';
import { randomColorForLegend } from '@/app/ops-analysis/utils/randomColorForChart';
import { applyBarLineGuides, withoutReferenceGuideSeries } from '@/app/ops-analysis/utils/barLineGuides';
import { ChartDataTransformer } from '@/app/ops-analysis/utils/chartDataTransform';
import { readChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';
import { withChartLinkPoints } from '@/app/ops-analysis/utils/interactionLink';
import {
  resolveDataLinkTooltipTheme,
  shouldShowDataLinkHint,
  wrapDataLinkTooltipFormatter,
} from '@/app/ops-analysis/utils/interactionLinkHint';
import {
  bindTrendGridClick,
  resolveTrendGridClick,
  trendColumnCanOpen,
  trendPointsFromTooltip,
  type TrendGridChart,
} from '@/app/ops-analysis/utils/trendLink';
import { createDelayedClickScheduler } from '@/app/ops-analysis/utils/interactionBehavior';
import { useWidgetDataLink } from '@/app/ops-analysis/components/interactionTitleIcon';
import { useTranslation } from '@/utils/i18n';
import {
  getOpsChartColorsByMode,
  getOpsChartThemeByMode,
  isScreenChartThemeMode,
  resolveOpsChartThemeName,
} from '@/app/ops-analysis/utils/chartTheme';
import ChartLegend from '@/app/ops-analysis/components/chartLegend';
import WidgetState from '@/app/ops-analysis/components/widget-state';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type {
  ScreenRenderContext,
  ValueConfig,
} from '@/app/ops-analysis/types/dashBoard';
import { toLineBarFieldMapping } from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  getScreenWidgetScale,
  scaleScreenMetric,
  scaleScreenMetricFloat,
} from './shared/screenMetrics';
import { AXIS_TOOLTIP_FONT_PX, AXIS_TOOLTIP_HEADER_GAP_PX, AXIS_TOOLTIP_MARKER_PX, AXIS_TOOLTIP_PADDING_Y_PX, AXIS_TOOLTIP_ROW_GAP_PX, ECHARTS_AXIS_TOOLTIP_BODY_ATTR, ECHARTS_AXIS_TOOLTIP_HEADER_ATTR, ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, axisTooltipComfortForScale, axisTooltipLinkHintHeight, axisTooltipSeriesColorStyle, bindAxisTooltipSeriesFocus, placeEChartsAxisTooltip, useChartTooltipWheelScrollRef } from '@/components/echarts-tooltip-card';
import {
  formatLineBarAxisTick,
  formatVisibleChartValue,
  getLineBarYAxisName,
} from '@/app/ops-analysis/utils/chartValueFormat';
import {
  countRenderableLinePoints,
  resolveLineSeriesPointMark,
} from '@/app/ops-analysis/utils/lineSeriesSymbol';

interface EChartsInstance {
  dispatchAction: (payload: Record<string, any>) => void;
}

interface TrendLineProps {
  rawData: any;
  loading?: boolean;
  onReady?: (ready: boolean) => void;
  config?: ValueConfig;
  dataSource?: DatasourceItem;
  screenRenderContext?: ScreenRenderContext;
}

// 全部显示时 selected 是 {}。不整段替换 legend，合并会留下之前的 false。
const LINE_BAR_REPLACE_MERGE = ['series', 'xAxis', 'yAxis', 'legend'];

const LINE_SMOOTHNESS = 0.36;

const linePointMark = (
  data: unknown,
  screenRenderContext?: ScreenRenderContext,
) => {
  const mark = resolveLineSeriesPointMark(countRenderableLinePoints(data));
  return {
    showSymbol: mark.showSymbol,
    showAllSymbol: mark.showAllSymbol,
    symbol: mark.symbol,
    symbolSize: scaleScreenMetric(mark.symbolSize, screenRenderContext),
  };
};

const withAlpha = (color: string, alpha: number) => {
  const normalized = color.trim();

  if (normalized.startsWith('rgba(')) {
    const parts = normalized
      .slice(5, -1)
      .split(',')
      .map((part) => part.trim());
    return `rgba(${parts[0]}, ${parts[1]}, ${parts[2]}, ${alpha})`;
  }

  if (normalized.startsWith('rgb(')) {
    const parts = normalized
      .slice(4, -1)
      .split(',')
      .map((part) => part.trim());
    return `rgba(${parts[0]}, ${parts[1]}, ${parts[2]}, ${alpha})`;
  }

  return color;
};

const getSeriesAreaColor = (color: string) => {
  const top = 0.12;
  return {
    type: 'linear' as const,
    x: 0,
    y: 0,
    x2: 0,
    y2: 1,
    colorStops: [
      { offset: 0, color: withAlpha(color, top) },
      { offset: 0.52, color: withAlpha(color, top * 0.4) },
      { offset: 1, color: withAlpha(color, 0) },
    ],
  };
};

const TrendLine: React.FC<TrendLineProps> = ({
  rawData,
  loading = false,
  onReady,
  config,
  dataSource,
  screenRenderContext,
}) => {
  const { t } = useTranslation();
  const chartRef = useRef<any>(null);
  const chartPaneRef = useChartTooltipWheelScrollRef();
  const themeName = resolveOpsChartThemeName();
  const usesScreenChartTheme = isScreenChartThemeMode(config?.chartThemeMode);
  const chartTheme = useMemo(
    () => getOpsChartThemeByMode(config?.chartThemeMode),
    [config?.chartThemeMode, themeName],
  );
  const chartColors = useMemo(
    () => (
      usesScreenChartTheme
        ? getOpsChartColorsByMode(config?.chartThemeMode, themeName)
        : randomColorForLegend(themeName)
    ),
    [config?.chartThemeMode, themeName, usesScreenChartTheme],
  );
  const widgetScale = getScreenWidgetScale(screenRenderContext);
  const yAxisName = getLineBarYAxisName(config);
  const [legendSelected, setLegendSelected] = useState<Record<string, boolean>>({});
  const [zoomRange, setZoomRange] = useState<{ start: number; end: number }>({ start: 0, end: 100 });
  const { openPoint, link, surface, chartTooltipHint } = useWidgetDataLink(config);
  const linkTooltipTheme = resolveDataLinkTooltipTheme(config?.chartThemeMode, themeName);
  const clickSchedulerRef = useRef(createDelayedClickScheduler());

  const isZoomed = zoomRange.start !== 0 || zoomRange.end !== 100;

  const handleLegendChange = useCallback((selected: Record<string, boolean>) => {
    setLegendSelected(selected);
  }, []);

  const fieldMapping = useMemo(
    () => toLineBarFieldMapping(config, dataSource?.field_schema),
    [config, dataSource?.field_schema],
  );
  const chartData = useMemo(
    () => ChartDataTransformer.transformToLineBarData(rawData, fieldMapping),
    [fieldMapping, rawData],
  );
  const isDataReady = chartData.categories.length > 0;
  const openTrendRef = useRef<(offsetX: number, offsetY: number) => void>(() => {});
  const unbindTrendClickRef = useRef<(() => void) | null>(null);
  const unbindSeriesFocusRef = useRef<(() => void) | null>(null);
  openTrendRef.current = (offsetX, offsetY) => {
    const chart = chartRef.current?.getEchartsInstance?.() as TrendGridChart | undefined;
    if (!chart) return;
    const series = chartData.series
      ? chartData.series
      : [{ name: t('topology.treeValueTitle'), points: chartData.points }];
    openPoint(resolveTrendGridClick({
      chart,
      offsetX,
      offsetY,
      categoryCount: chartData.categories.length,
      template: link?.url,
      axisFields: [config?.dimensionField],
      series,
      legendSelected,
    }));
  };

  useEffect(() => {
    if (!loading) {
      if (onReady) {
        onReady(isDataReady);
      }
    }
  }, [isDataReady, loading, onReady]);

  useEffect(() => {
    setZoomRange({ start: 0, end: 100 });
  }, [rawData]);

  const activateDataZoomSelect = useCallback(() => {
    const instance = chartRef.current?.getEchartsInstance() as EChartsInstance | undefined;
    if (instance) {
      instance.dispatchAction({
        type: 'takeGlobalCursor',
        key: 'dataZoomSelect',
        dataZoomSelectActive: true,
      });
    }
  }, []);

  const scheduleActivateDataZoomSelect = useCallback(() => {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        activateDataZoomSelect();
      });
    });
  }, [activateDataZoomSelect]);

  useEffect(() => {
    if (!isDataReady) return;
    scheduleActivateDataZoomSelect();
  }, [legendSelected, rawData, zoomRange, isDataReady, scheduleActivateDataZoomSelect]);

  useEffect(() => () => {
    clickSchedulerRef.current.dispose();
    unbindTrendClickRef.current?.();
    unbindSeriesFocusRef.current?.();
  }, []);

  const handleDataZoom = useCallback(() => {
    clickSchedulerRef.current.cancel();
    const instance = chartRef.current?.getEchartsInstance();
    if (!instance) return;
    const opt = instance.getOption?.();
    const dz = opt?.dataZoom;
    if (dz && Array.isArray(dz) && dz.length > 0) {
      const { start, end } = dz[0] as { start: number; end: number };
      if (start !== undefined && end !== undefined) {
        if (start !== zoomRange.start || end !== zoomRange.end) {
          setZoomRange({ start, end });
        }
      }
    }
  }, [zoomRange]);

  const handleResetZoom = useCallback(() => {
    setZoomRange({ start: 0, end: 100 });
  }, []);

  const handleDblClick = useCallback(() => {
    clickSchedulerRef.current.cancel();
    if (isZoomed) {
      setZoomRange({ start: 0, end: 100 });
    }
  }, [isZoomed]);

  const handleChartReady = useCallback((chart: TrendGridChart) => {
    unbindTrendClickRef.current?.();
    unbindTrendClickRef.current = null;
    unbindSeriesFocusRef.current?.();
    unbindSeriesFocusRef.current = null;
    if (chart?.getZr) {
      unbindTrendClickRef.current = bindTrendGridClick(chart, (offsetX, offsetY) => {
        clickSchedulerRef.current.schedule(() => openTrendRef.current(offsetX, offsetY));
      });
    }
    unbindSeriesFocusRef.current = bindAxisTooltipSeriesFocus(chart);
    if (!isDataReady) return;
    scheduleActivateDataZoomSelect();
  }, [isDataReady, scheduleActivateDataZoomSelect]);

  const option = useMemo(() => {
    const built: any = {
      color: chartColors,
      animation: false,
      calculable: true,
      title: { show: false },
      legend: {
        show: false,
        selected: legendSelected,
      },
      toolbox: {
        show: true,
        feature: {
          dataZoom: {
            show: true,
            yAxisIndex: 'none',
            title: { zoom: '', back: '' },
            icon: { zoom: 'none', back: 'none' },
            brushStyle: {
              borderWidth: scaleScreenMetric(2, screenRenderContext),
              color: chartTheme.zoomBrushColor,
              borderColor: chartTheme.zoomBrushBorderColor,
            },
          },
        },
        itemSize: 0,
        top: -9999,
      },
      dataZoom: [
        {
          type: 'inside',
          xAxisIndex: 0,
          start: zoomRange.start,
          end: zoomRange.end,
          zoomOnMouseWheel: false,
          moveOnMouseMove: false,
          moveOnMouseWheel: false,
        },
      ],
      tooltip: {
        trigger: 'axis',
        axisPointer: {
          type: 'line',
          lineStyle: {
            color: chartTheme.axisPointerColor,
            type: 'dashed',
            width: scaleScreenMetricFloat(1, screenRenderContext),
          },
        },
        enterable: true,
        confine: true,
        hideDelay: 300,
        transitionDuration: 0,
        position: function (point: number[], _params: any, el: HTMLElement, _rect: any, size: any) {
          return placeEChartsAxisTooltip(point, size, el, {
            x: scaleScreenMetric(40, screenRenderContext),
            y: scaleScreenMetric(10, screenRenderContext),
            ...axisTooltipComfortForScale(
              (value) => scaleScreenMetric(value, screenRenderContext),
              shouldShowDataLinkHint(surface, link)
                ? axisTooltipLinkHintHeight(scaleScreenMetric(AXIS_TOOLTIP_FONT_PX, screenRenderContext))
                : 0,
            ),
          });
        },
        backgroundColor: chartTheme.tooltipBackgroundColor,
        borderWidth: 1,
        borderColor: chartTheme.tooltipBorderColor,
        extraCssText: `box-shadow: ${chartTheme.tooltipShadow};`,
        textStyle: {
          fontSize: scaleScreenMetric(AXIS_TOOLTIP_FONT_PX, screenRenderContext),
          color: chartTheme.tooltipTextColor,
        },
        formatter: wrapDataLinkTooltipFormatter(function (params: any) {
          if (!params || params.length === 0) return '';
          const tooltipPaddingY = scaleScreenMetric(AXIS_TOOLTIP_PADDING_Y_PX, screenRenderContext);
          const tooltipPaddingX = scaleScreenMetric(8, screenRenderContext);
          const tooltipGap = scaleScreenMetric(AXIS_TOOLTIP_HEADER_GAP_PX, screenRenderContext);
          const markerSize = scaleScreenMetric(AXIS_TOOLTIP_MARKER_PX, screenRenderContext);
          const markerGap = scaleScreenMetric(6, screenRenderContext);
          let content = `<div ${ECHARTS_AXIS_TOOLTIP_HEADER_ATTR} style="padding: ${tooltipPaddingY}px ${tooltipPaddingX}px 0; font-weight: bold;">${params[0].axisValueLabel}</div>`;
          content += `<div ${ECHARTS_AXIS_TOOLTIP_BODY_ATTR} style="padding: ${tooltipGap}px ${tooltipPaddingX}px ${tooltipPaddingY}px;">`;

          params.forEach((param: any) => {
            content += `
              <div ${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}="${Number.isInteger(param.seriesIndex) ? param.seriesIndex : ''}" style="${axisTooltipSeriesColorStyle(param.color)}display: flex; align-items: center; margin-bottom: ${scaleScreenMetric(AXIS_TOOLTIP_ROW_GAP_PX, screenRenderContext)}px;">
                <span style="display: inline-block; width: ${markerSize}px; height: ${markerSize}px; background-color: ${param.color}; border-radius: 50%; margin-right: ${markerGap}px;"></span>
                <span>${param.seriesName}: ${formatVisibleChartValue(param.value, config)}</span>
              </div>`;
          });

          content += '</div>';
          return content;
        }, {
          surface,
          link,
          footerText: chartTooltipHint,
          theme: linkTooltipTheme,
          includeFooter: (params: unknown) => trendColumnCanOpen(
            link?.url,
            [config?.dimensionField],
            trendPointsFromTooltip(params),
          ),
        }),
      },
      grid: {
        top: scaleScreenMetric(yAxisName ? 28 : 18, screenRenderContext),
        left: scaleScreenMetric(16, screenRenderContext),
        right: scaleScreenMetric(16, screenRenderContext),
        bottom: scaleScreenMetric(8, screenRenderContext),
        containLabel: true,
      },
      xAxis: {
        type: 'category',
        data: chartData?.categories || [],
        nameRotate: -90,
        axisLabel: {
          margin: scaleScreenMetric(15, screenRenderContext),
          textStyle: {
            color: chartTheme.axisLabelColor,
            fontSize: scaleScreenMetric(11, screenRenderContext),
          },
          rotate: 0,
          interval: 'auto',
          formatter: function (value: string) {
            return value;
          },
        },
        axisLine: {
          lineStyle: {
            color: chartTheme.axisLineColor,
          },
        },
        axisTick: {
          show: false,
        },
        splitLine: {
          show: false,
          lineStyle: {
            color: chartTheme.splitLineColor,
          },
        },
      },
      yAxis: {
        type: 'value',
        name: yAxisName,
        nameGap: 6,
        nameTextStyle: {
          color: chartTheme.axisLabelColor,
          fontSize: scaleScreenMetric(11, screenRenderContext),
        },
        minInterval: 1,
        axisTick: {
          show: false,
        },
        axisLine: {
          show: false,
        },
        axisLabel: {
          formatter: (value: number) => formatLineBarAxisTick(value, config),
          textStyle: {
            color: chartTheme.axisLabelColor,
            fontSize: scaleScreenMetric(11, screenRenderContext),
          },
        },
        splitLine: {
          show: true,
          lineStyle: {
            color: chartTheme.splitLineColor,
            type: 'dashed',
          },
        },
      },
    };

    // 根据数据类型设置 series
    // 自动双Y轴：当多系列最大值差距超过20倍时启用
    const DUAL_AXIS_THRESHOLD = 20;
    let useDualAxis = false;
    let largeSeriesIndices: number[] = [];

    if (chartData && chartData.series && chartData.series.length >= 2) {
      const seriesMaxValues = chartData.series.map((item: any) => {
        const nums = (item.data || []).filter((v: any) => typeof v === 'number' && v > 0);
        return nums.length > 0 ? Math.max(...nums) : 0;
      });
      const maxVal = Math.max(...seriesMaxValues);
      const minVal = Math.min(...seriesMaxValues.filter((v: number) => v > 0));
      if (minVal > 0 && maxVal / minVal >= DUAL_AXIS_THRESHOLD) {
        useDualAxis = true;
        // 把最大值最大的那些系列放左轴，其余放右轴
        const threshold = maxVal / DUAL_AXIS_THRESHOLD;
        largeSeriesIndices = seriesMaxValues
          .map((v: number, i: number) => (v >= threshold ? i : -1))
          .filter((i: number) => i >= 0);
      }
    }

    if (useDualAxis) {
      // 双Y轴配置
      built.yAxis = [
        {
          type: 'value',
          minInterval: 1,
          axisTick: { show: false },
          axisLine: { show: false },
          name: yAxisName,
          nameGap: 6,
          nameTextStyle: {
            color: chartTheme.axisLabelColor,
            fontSize: scaleScreenMetric(11, screenRenderContext),
          },
          axisLabel: {
            formatter: (value: number) => formatLineBarAxisTick(value, config),
            textStyle: {
              color: chartTheme.axisLabelColor,
              fontSize: scaleScreenMetric(11, screenRenderContext),
            },
          },
          splitLine: {
            show: true,
            lineStyle: { color: chartTheme.splitLineColor, type: 'dashed' },
          },
        },
        {
          type: 'value',
          name: yAxisName,
          nameGap: 6,
          nameTextStyle: {
            color: chartTheme.axisLabelColor,
            fontSize: scaleScreenMetric(11, screenRenderContext),
          },
          minInterval: 1,
          axisTick: { show: false },
          axisLine: { show: false },
          axisLabel: {
            formatter: (value: number) => formatLineBarAxisTick(value, config),
            textStyle: {
              color: chartTheme.axisLabelColor,
              fontSize: scaleScreenMetric(11, screenRenderContext),
            },
          },
          splitLine: { show: false },
        },
      ];
      built.grid.right = scaleScreenMetric(40, screenRenderContext);
    }

    if (chartData && chartData.series) {
      built.series = chartData.series.map((item: any, index: number) => ({
        name: item.name,
        type: 'line',
        triggerEvent: 'line',
        data: withChartLinkPoints(item.data, item.points),
        smooth: LINE_SMOOTHNESS,
        smoothMonotone: 'x',
        ...linePointMark(item.data, screenRenderContext),
        yAxisIndex: useDualAxis
          ? largeSeriesIndices.includes(index)
            ? 0
            : 1
          : 0,
        lineStyle: {
          width: scaleScreenMetricFloat(chartTheme.lineWidth, screenRenderContext),
          opacity: chartTheme.lineOpacity,
          shadowBlur: usesScreenChartTheme
            ? scaleScreenMetric(chartTheme.lineShadowBlur, screenRenderContext)
            : 0,
          shadowColor: usesScreenChartTheme
            ? chartTheme.lineShadowColor
            : 'transparent',
        },
        itemStyle: {
          borderColor: chartTheme.panelBg,
          borderWidth: scaleScreenMetricFloat(1, screenRenderContext),
        },
        areaStyle: {
          color: getSeriesAreaColor(chartColors[index % chartColors.length]),
        },
        emphasis: {
          focus: 'series',
          lineStyle: {
            width: scaleScreenMetricFloat(
              chartTheme.lineWidth + 0.8,
              screenRenderContext,
            ),
            shadowBlur: usesScreenChartTheme
              ? scaleScreenMetric(chartTheme.lineShadowBlur + 4, screenRenderContext)
              : 0,
            shadowColor: usesScreenChartTheme
              ? chartTheme.lineShadowColor
              : 'transparent',
          },
        },
      }));
    } else {
      built.series = [
        {
          name: t('topology.treeValueTitle'),
          type: 'line',
          triggerEvent: 'line',
          data: withChartLinkPoints(
            chartData && chartData.values ? chartData.values : [],
            chartData?.points,
          ),
          smooth: LINE_SMOOTHNESS,
          smoothMonotone: 'x',
          ...linePointMark(chartData?.values, screenRenderContext),
          lineStyle: {
            width: scaleScreenMetricFloat(chartTheme.lineWidth, screenRenderContext),
            opacity: chartTheme.lineOpacity,
            shadowBlur: usesScreenChartTheme
              ? scaleScreenMetric(chartTheme.lineShadowBlur, screenRenderContext)
              : 0,
            shadowColor: usesScreenChartTheme
              ? chartTheme.lineShadowColor
              : 'transparent',
          },
          itemStyle: {
            borderColor: chartTheme.panelBg,
            borderWidth: scaleScreenMetricFloat(1, screenRenderContext),
          },
          areaStyle: {
            color: getSeriesAreaColor(chartColors[0]),
          },
          emphasis: {
            focus: 'series',
            lineStyle: {
              width: scaleScreenMetricFloat(
                chartTheme.lineWidth + 0.8,
                screenRenderContext,
              ),
              shadowBlur: usesScreenChartTheme
                ? scaleScreenMetric(chartTheme.lineShadowBlur + 4, screenRenderContext)
                : 0,
              shadowColor: usesScreenChartTheme
                ? chartTheme.lineShadowColor
                : 'transparent',
            },
          },
        },
      ];
    }

    applyBarLineGuides({
      series: built.series,
      yAxis: Array.isArray(built.yAxis) ? built.yAxis[0] : built.yAxis,
    }, {
      chart: 'line',
      display: readChartDisplay(config),
      data: chartData,
      thresholdColors: config?.thresholdColors,
      scale: (px) => scaleScreenMetric(px, screenRenderContext),
      scaleFloat: (px) => scaleScreenMetricFloat(px, screenRenderContext),
    });

    return built;
  }, [
    chartColors,
    chartData,
    chartTheme,
    chartTooltipHint,
    config,
    legendSelected,
    link?.kind,
    link?.name,
    link?.openMode,
    link?.url,
    linkTooltipTheme,
    screenRenderContext,
    surface,
    t,
    usesScreenChartTheme,
    yAxisName,
    zoomRange,
  ]);

  const legendData = withoutReferenceGuideSeries(option.series).map((item: { id?: string; name?: string }) => ({
    name: item.name || t('topology.treeValueTitle'),
  }));

  if (loading) {
    return (
      <div className="h-full flex flex-col items-center justify-center">
        <Spin size="small" />
      </div>
    );
  }

  if (!isDataReady || !chartData || chartData.categories.length === 0) {
    return <WidgetState />;
  }

  return (
    <div
      className="flex h-full min-h-0 pt-2"
      style={{ gap: scaleScreenMetric(8, screenRenderContext) }}
    >
      {/* 图表区域 */}
      <div ref={chartPaneRef} className="flex-1 min-w-0 relative">
        {isZoomed && (
          <button
            onClick={handleResetZoom}
            className="absolute z-10 cursor-pointer shadow-sm transition-colors"
            style={{
              top: 0,
              right: scaleScreenMetric(4, screenRenderContext),
              padding: `${scaleScreenMetric(2, screenRenderContext)}px ${scaleScreenMetric(6, screenRenderContext)}px`,
              fontSize: scaleScreenMetric(12, screenRenderContext),
              lineHeight: 1.25,
              borderRadius: scaleScreenMetric(4, screenRenderContext),
              backgroundColor: 'var(--color-bg-2)',
              border: `${scaleScreenMetricFloat(1, screenRenderContext)}px solid var(--color-border-1)`,
              color: 'var(--color-text-2)',
            }}
            onMouseEnter={(event) => {
              event.currentTarget.style.backgroundColor = 'var(--color-fill-2)';
              event.currentTarget.style.borderColor = 'var(--color-border-2)';
              event.currentTarget.style.color = 'var(--color-text-1)';
            }}
            onMouseLeave={(event) => {
              event.currentTarget.style.backgroundColor = 'var(--color-bg-2)';
              event.currentTarget.style.borderColor = 'var(--color-border-1)';
              event.currentTarget.style.color = 'var(--color-text-2)';
            }}
          >
            {t('common.reset')}
          </button>
        )}
        <ReactEcharts
          ref={chartRef}
          option={option}
          notMerge={false}
          replaceMerge={LINE_BAR_REPLACE_MERGE}
          style={{ height: '100%', width: '100%' }}
          onChartReady={handleChartReady}
          onEvents={{
            datazoom: handleDataZoom,
            dblclick: handleDblClick,
          }}
        />
      </div>

      {/* 右侧图例 */}
      {legendData.length > 0 && (
        <ChartLegend
          data={legendData}
          colors={chartColors}
          layout="vertical"
          textColor={chartTheme.axisLabelColor}
          scale={widgetScale}
          onSelectionChange={handleLegendChange}
        />
      )}
    </div>
  );
};

export default TrendLine;
