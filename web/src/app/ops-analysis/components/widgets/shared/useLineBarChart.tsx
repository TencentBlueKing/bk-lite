import { useEffect, useRef, useCallback, useMemo, useState } from 'react';
import type ReactEcharts from 'echarts-for-react';
import { Spin } from 'antd';
import { randomColorForLegend } from '@/app/ops-analysis/utils/randomColorForChart';
import { ChartDataTransformer } from '@/app/ops-analysis/utils/chartDataTransform';
import { applyBarLineGuides, withoutReferenceGuideSeries } from '@/app/ops-analysis/utils/barLineGuides';
import {
  CHART_DISPLAY_I18N,
  readChartDisplay,
} from '@/app/ops-analysis/utils/chartDisplay';
import { buildLineBarSeries, lineBarSeriesTooltipLabel } from '@/app/ops-analysis/utils/lineBarSeries';
import {
  dashOverlayValueSplits,
  hasOverlaySeries,
  lineBarPointFormat,
  lineBarTooltipMarkerRadius,
  overlayDashedPointer,
  overlayLegendMark,
  overlaySeriesStack,
  presentConfiguredLineBar,
  restyleOverlayComboSeries,
} from '@/app/ops-analysis/utils/lineBarOverlay';
import { lineBarAxes } from './lineBarAxes';
import { useOverlayPlotWidth } from './useOverlayPlotWidth';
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
} from './screenMetrics';
import { AXIS_TOOLTIP_FONT_PX, AXIS_TOOLTIP_HEADER_GAP_PX, AXIS_TOOLTIP_MARKER_PX, AXIS_TOOLTIP_PADDING_Y_PX, AXIS_TOOLTIP_ROW_GAP_PX, ECHARTS_AXIS_TOOLTIP_BODY_ATTR, ECHARTS_AXIS_TOOLTIP_HEADER_ATTR, ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, axisTooltipComfortForScale, axisTooltipLinkHintHeight, axisTooltipSeriesColorStyle, bindAxisTooltipSeriesFocus, placeEChartsAxisTooltip, useChartTooltipWheelScrollRef } from '@/components/echarts-tooltip-card';
import { formatVisibleChartValue } from '@/app/ops-analysis/utils/chartValueFormat';

export interface LineBarProps {
  rawData: unknown;
  loading?: boolean;
  onReady?: (ready: boolean) => void;
  config?: ValueConfig;
  dataSource?: DatasourceItem;
  screenRenderContext?: ScreenRenderContext;
}

// 全部显示时 selected 是 {}。不整段替换 legend，合并会留下之前的 false。
export const LINE_BAR_REPLACE_MERGE = ['series', 'xAxis', 'yAxis', 'legend'];

interface TooltipPoint {
  axisValueLabel: string;
  color: string;
  seriesIndex: number;
  seriesName: string;
  seriesType: string;
  value: number;
}

interface ZoomRange {
  start: number;
  end: number;
}

function zoomOptions(
  zoomRange: ZoomRange | undefined,
  chartTheme: ReturnType<typeof getOpsChartThemeByMode>,
  screenRenderContext?: ScreenRenderContext,
) {
  if (!zoomRange) return { toolbox: { show: false } };
  return {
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
  };
}

export function useLineBarChart(
  { rawData, loading = false, onReady, config, dataSource, screenRenderContext }: LineBarProps,
  chartType: 'bar' | 'line',
  zoomRange?: ZoomRange,
) {
  const { t } = useTranslation();
  const chartRef = useRef<ReactEcharts>(null);
  const bindTooltipPane = useChartTooltipWheelScrollRef();
  const { plotWidth, rememberPane } = useOverlayPlotWidth(chartRef, getScreenWidgetScale(screenRenderContext));
  const chartPaneRef = useCallback((node: HTMLDivElement | null) => {
    rememberPane(node);
    bindTooltipPane(node);
  }, [bindTooltipPane, rememberPane]);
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
  const [legendSelected, handleLegendChange] = useState<Record<string, boolean>>({});
  const { openPoint, link, surface, chartTooltipHint } = useWidgetDataLink(config);
  const linkTooltipTheme = resolveDataLinkTooltipTheme(config?.chartThemeMode, themeName);

  const fieldMapping = useMemo(
    () => toLineBarFieldMapping(config, dataSource?.field_schema),
    [config, dataSource?.field_schema],
  );
  const chartData = useMemo(
    () => presentConfiguredLineBar(
      ChartDataTransformer.transformToLineBarData(rawData, fieldMapping),
      config,
      {
        rawData,
        mapping: fieldMapping,
        otherName: t(CHART_DISPLAY_I18N.other),
        chartType,
      },
    ),
    [chartType, config, fieldMapping, rawData, t],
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

  const bindChart = useCallback((chart: TrendGridChart, defer?: (open: () => void) => void) => {
    unbindTrendClickRef.current?.();
    unbindTrendClickRef.current = null;
    unbindSeriesFocusRef.current?.();
    unbindSeriesFocusRef.current = null;
    if (chart?.getZr) {
      unbindTrendClickRef.current = bindTrendGridClick(chart, (offsetX, offsetY) => {
        const open = () => openTrendRef.current(offsetX, offsetY);
        if (defer) defer(open);
        else open();
      });
    }
    unbindSeriesFocusRef.current = bindAxisTooltipSeriesFocus(chart);
  }, []);

  useEffect(() => () => {
    unbindTrendClickRef.current?.();
    unbindSeriesFocusRef.current?.();
  }, []);

  useEffect(() => {
    if (!loading) onReady?.(isDataReady);
  }, [isDataReady, loading, onReady]);

  const overlay = hasOverlaySeries(chartData);
  const option = useMemo(() => {
    const isLine = chartType === 'line';
    const { grid, xAxis, yAxis, yAxisIndex } = lineBarAxes(chartType, chartData, config, chartTheme, screenRenderContext);
    const series = buildLineBarSeries({
      data: chartData?.series
        ? chartData
        : { ...chartData, values: chartData?.values ?? [] },
      role: chartType,
      overlayRole: isLine ? 'bar' : 'line',
      palette: chartColors,
      singleSeriesName: t('topology.treeValueTitle'),
      style: {
        scale: (px: number) => scaleScreenMetric(px, screenRenderContext),
        scaleFloat: (px: number) => scaleScreenMetricFloat(px, screenRenderContext),
        usesScreenChartTheme,
        lineWidth: chartTheme.lineWidth,
        lineOpacity: chartTheme.lineOpacity,
        lineShadowBlur: chartTheme.lineShadowBlur,
        lineShadowColor: chartTheme.lineShadowColor,
        panelBg: chartTheme.panelBg,
        barShadowBlur: chartTheme.barShadowBlur,
        barShadowColor: chartTheme.barShadowColor,
      },
    });
    const frame = {
      color: chartColors,
      animation: false,
      calculable: true,
      title: { show: false },
      legend: { show: false, selected: legendSelected },
      ...zoomOptions(zoomRange, chartTheme, screenRenderContext),
      tooltip: {
        trigger: 'axis',
        axisPointer: isLine || overlay
          ? overlayDashedPointer(
            chartTheme.axisPointerColor,
            scaleScreenMetricFloat(1, screenRenderContext),
          )
          : { type: 'shadow' },
        enterable: true,
        confine: true,
        hideDelay: 300,
        transitionDuration: 0,
        position: function (point: number[], _params: unknown, el: HTMLElement, _rect: unknown, size: Parameters<typeof placeEChartsAxisTooltip>[1]) {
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
        formatter: wrapDataLinkTooltipFormatter(function (params: TooltipPoint[]) {
          if (!params || params.length === 0) return '';
          const tooltipPaddingY = scaleScreenMetric(AXIS_TOOLTIP_PADDING_Y_PX, screenRenderContext);
          const tooltipPaddingX = scaleScreenMetric(8, screenRenderContext);
          const tooltipGap = scaleScreenMetric(AXIS_TOOLTIP_HEADER_GAP_PX, screenRenderContext);
          const markerSize = scaleScreenMetric(AXIS_TOOLTIP_MARKER_PX, screenRenderContext);
          const markerGap = scaleScreenMetric(6, screenRenderContext);
          let content = `<div ${ECHARTS_AXIS_TOOLTIP_HEADER_ATTR} style="padding: ${tooltipPaddingY}px ${tooltipPaddingX}px 0; font-weight: bold;">${params[0].axisValueLabel}</div>`;
          content += `<div ${ECHARTS_AXIS_TOOLTIP_BODY_ATTR} style="padding: ${tooltipGap}px ${tooltipPaddingX}px ${tooltipPaddingY}px;">`;

          const radius = scaleScreenMetric(2, screenRenderContext);
          params.forEach((param) => {
            const markerRadius = overlay
              ? lineBarTooltipMarkerRadius(param.seriesType, radius)
              : isLine ? '50%' : `${radius}px`;
            const format = overlay ? lineBarPointFormat(config, chartData.series?.[param.seriesIndex]) : config;
            content += `
              <div ${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}="${Number.isInteger(param.seriesIndex) ? param.seriesIndex : ''}" style="${axisTooltipSeriesColorStyle(param.color)}display: flex; align-items: center; min-width: 0; max-width: 100%; margin-bottom: ${scaleScreenMetric(AXIS_TOOLTIP_ROW_GAP_PX, screenRenderContext)}px;">
                <span style="display: inline-block; flex-shrink: 0; width: ${markerSize}px; height: ${markerSize}px; background-color: ${param.color}; border-radius: ${markerRadius}; margin-right: ${markerGap}px;"></span>
                <span style="min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${lineBarSeriesTooltipLabel(series, param.seriesIndex, param.seriesName)}</span>
                <span style="flex-shrink: 0; white-space: nowrap;">: ${formatVisibleChartValue(param.value, format)}</span>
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
    };
    const built = { ...frame, grid, xAxis, yAxis, series };
    // 右轴关掉后 yAxis 回到单个对象。系列不写 yAxisIndex 时，ECharts 从双轴切回来会报 yAxis "0" not found。
    if (chartData?.series) {
      series.forEach((item, index) => {
        item.yAxisIndex = yAxisIndex[index] ?? 0;
      });
    }
    if (overlay) {
      restyleOverlayComboSeries(built.series, {
        plotWidth,
        categoryCount: chartData?.categories.length ?? 0,
        screenScale: widgetScale,
        palette: chartColors,
      });
    }

    const display = readChartDisplay(config);
    applyBarLineGuides({
      series: built.series,
      yAxis: Array.isArray(built.yAxis) ? built.yAxis[0] : built.yAxis,
      ...(Array.isArray(built.yAxis) ? { yAxes: built.yAxis } : {}),
    }, {
      chart: chartType,
      display,
      data: chartData,
      ...(overlay ? { seriesStack: overlaySeriesStack(built.series, display.stackBars === true) } : {}),
      thresholdColors: config?.thresholdColors,
      scale: (px) => scaleScreenMetric(px, screenRenderContext),
      scaleFloat: (px) => scaleScreenMetricFloat(px, screenRenderContext),
    });
    if (overlay) {
      dashOverlayValueSplits(built.yAxis);
    }

    return built;
  }, [
    chartType,
    zoomRange,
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
    overlay,
    plotWidth,
    screenRenderContext,
    surface,
    t,
    usesScreenChartTheme,
    widgetScale,
  ]);

  const legendData = withoutReferenceGuideSeries(option.series).map((item: {
    id?: string;
    name?: string;
    displayName?: string;
    type?: string;
  }) => ({
    name: item.name || t('topology.treeValueTitle'),
    ...(item.displayName ? { label: item.displayName } : {}),
    ...(overlay ? { mark: overlayLegendMark(item.type) } : {}),
  }));

  const placeholder = loading ? (
    <div className="h-full flex flex-col items-center justify-center">
      <Spin size="small" />
    </div>
  ) : !isDataReady ? <WidgetState /> : null;
  const legend = legendData.length > 0 && (
    <ChartLegend
      data={legendData}
      colors={chartColors}
      layout="vertical"
      textColor={chartTheme.axisLabelColor}
      scale={widgetScale}
      onSelectionChange={handleLegendChange}
    />
  );

  return { chartRef, chartPaneRef, option, legend, legendSelected, bindChart, isDataReady, placeholder, t };
}
