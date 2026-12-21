import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import {
  estimateComposedPlotWidth,
  readComposedPlotWidth,
} from '@/app/ops-analysis/composedLineBar/lineSymbol';

export function useOverlayPlotWidth(
  chartRef: { current: { getEchartsInstance?: () => unknown } | null },
  screenScale: number,
) {
  const paneNodeRef = useRef<HTMLDivElement | null>(null);
  const [plotWidth, setPlotWidth] = useState(0);
  const publish = useCallback((width: number) => {
    if (!Number.isFinite(width) || width < 0) return;
    const next = Math.round(width);
    setPlotWidth((current) => (current === next ? current : next));
  }, []);
  const rememberPane = useCallback((node: HTMLDivElement | null) => {
    paneNodeRef.current = node;
  }, []);

  useLayoutEffect(() => {
    const sync = () => {
      const measured = readComposedPlotWidth(chartRef.current?.getEchartsInstance?.());
      if (measured != null) {
        publish(measured);
        return;
      }
      const node = paneNodeRef.current;
      if (!node) return;
      publish(estimateComposedPlotWidth(node.clientWidth, screenScale));
    };
    sync();
    const node = paneNodeRef.current;
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => sync());
    observer.observe(node);
    return () => observer.disconnect();
  }, [chartRef, publish, screenScale]);

  return { plotWidth, rememberPane };
}
