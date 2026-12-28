import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react';
import type { DashboardChartProps } from '@/app/log/types';
import { ChartDataTransformer, type LineBarChartData, type PieChartData } from '@/app/log/utils/chartDataTransform';

export function useChartReady(
  data: unknown,
  loading: boolean,
  onReady: DashboardChartProps['onReady'],
  check: () => boolean
) {
  const [ready, setReady] = useState(false);
  // 数据或回调改变时重新通知，即使两次都有数据。检查函数本身不触发通知。
  const hasData = useEffectEvent(check);
  useEffect(() => {
    if (loading) return;
    const next = hasData();
    setReady(next);
    onReady?.(next);
  }, [data, loading, onReady]);
  return ready;
}

const LEGEND_WIDTH_PX = 160;
const LEGEND_GAP_PX = 8;

export function useLegendChart(
  data: LineBarChartData | PieChartData,
  loading: boolean,
  onReady: DashboardChartProps['onReady'],
  minChartWidth = 200
) {
  const [showLegend, setShowLegend] = useState(true);
  const observer = useRef<ResizeObserver | null>(null);
  const containerCallbackRef = useCallback((node: HTMLDivElement | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!node) return;
    const next = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setShowLegend(entry.contentRect.width >= minChartWidth + LEGEND_WIDTH_PX + LEGEND_GAP_PX);
      }
    });
    next.observe(node);
    observer.current = next;
  }, [minChartWidth]);

  useEffect(() => () => observer.current?.disconnect(), []);

  const isDataReady = useChartReady(data, loading, onReady, () => ChartDataTransformer.hasValidData(data));
  return { isDataReady, showLegend, containerCallbackRef };
}
