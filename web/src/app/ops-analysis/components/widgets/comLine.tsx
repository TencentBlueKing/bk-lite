import { useEffect, useRef, useCallback, useState } from 'react';
import ReactEcharts from 'echarts-for-react';
import { LINE_BAR_REPLACE_MERGE, useLineBarChart, type LineBarProps } from './shared/useLineBarChart';
import { scaleScreenMetric, scaleScreenMetricFloat } from './shared/screenMetrics';
import { createDelayedClickScheduler } from '@/app/ops-analysis/utils/interactionBehavior';
import type { TrendGridChart } from '@/app/ops-analysis/utils/trendLink';

export default function TrendLine(props: LineBarProps) {
  const { rawData, screenRenderContext } = props;
  const [zoomRange, setZoomRange] = useState({ start: 0, end: 100 });
  const { chartRef, chartPaneRef, option, legend, legendSelected, bindChart, isDataReady, placeholder, t } =
    useLineBarChart(props, 'line', zoomRange);
  const clickSchedulerRef = useRef(createDelayedClickScheduler());
  const isZoomed = zoomRange.start !== 0 || zoomRange.end !== 100;

  useEffect(() => {
    setZoomRange({ start: 0, end: 100 });
  }, [rawData]);

  const activateDataZoomSelect = useCallback(() => {
    const instance = chartRef.current?.getEchartsInstance();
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
    bindChart(chart, (open) => clickSchedulerRef.current.schedule(open));
    if (isDataReady) scheduleActivateDataZoomSelect();
  }, [bindChart, isDataReady, scheduleActivateDataZoomSelect]);

  if (placeholder) return placeholder;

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
      {legend}
    </div>
  );
}
