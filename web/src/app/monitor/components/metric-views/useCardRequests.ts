'use client';

import { useRef, useState } from 'react';
import type { MetricItem } from '@/app/monitor/types';
import { shouldRecordCancelledMetric } from './metricQueryState';

function withoutId(ids: Set<number>, id: number) {
  const next = new Set(ids);
  next.delete(id);
  return next;
}

/** 单卡片的请求状态。排队策略由入口负责，只有仍占用该槽位的请求可以结束加载。 */
export function useCardRequests() {
  const [loadedMetricIds, setLoadedMetricIds] = useState(new Set<number>());
  const [loadingMetricIds, setLoadingMetricIds] = useState(new Set<number>());
  const [cancelledMetricIds, setCancelledMetricIds] = useState(new Set<number>());
  const [failedMetricIds, setFailedMetricIds] = useState(new Set<number>());
  const activeRequestsRef = useRef(new Map<number, AbortController>());
  const requestGenerationRef = useRef(0);

  const cancelAllRequests = () => {
    const cancelledIds = Array.from(activeRequestsRef.current.keys());

    activeRequestsRef.current.forEach((abortController) => {
      abortController.abort();
    });
    activeRequestsRef.current.clear();
    requestGenerationRef.current += 1;

    setCancelledMetricIds((prev) => {
      const newSet = new Set(prev);
      cancelledIds.forEach((id) => newSet.add(id));
      return newSet;
    });

    setLoadingMetricIds(new Set());
  };

  function resetSelection() {
    setLoadedMetricIds(new Set());
    setLoadingMetricIds(new Set());
    setFailedMetricIds(new Set());
  }

  function reset() {
    resetSelection();
    setCancelledMetricIds(new Set());
  }

  function forget(metrics: MetricItem[]) {
    const omitGroup = (ids: Set<number>) => {
      const next = new Set(ids);
      metrics.forEach(({ id }) => next.delete(id));
      return next;
    };
    setLoadedMetricIds(omitGroup);
    setFailedMetricIds(omitGroup);
  }

  function markLoaded(ids: Iterable<number>) {
    setLoadedMetricIds(prev => {
      const next = new Set(prev);
      for (const id of ids) next.add(id);
      return next;
    });
  }

  function begin(id: number, force = false) {
    const cancelled = cancelledMetricIds.has(id);
    if (!force && (
      (loadedMetricIds.has(id) && !cancelled) || failedMetricIds.has(id) || loadingMetricIds.has(id)
    )) return;

    if (cancelled) setCancelledMetricIds(prev => withoutId(prev, id));
    const generation = requestGenerationRef.current;
    setLoadingMetricIds(prev => new Set(prev).add(id));
    const isCurrent = () => generation === requestGenerationRef.current;

    function finish(controller?: AbortController) {
      setLoadingMetricIds(prev => withoutId(prev, id));
      if (controller?.signal.aborted) {
        setLoadedMetricIds(prev => withoutId(prev, id));
      }
    }

    function onFailed() {
      if (isCurrent()) setFailedMetricIds(prev => prev.has(id) ? prev : new Set(prev).add(id));
    }

    function onCancelled() {
      if (shouldRecordCancelledMetric(generation, requestGenerationRef.current)) {
        setCancelledMetricIds(prev => new Set(prev).add(id));
      }
    }

    function onLoaded() {
      markLoaded([id]);
      setFailedMetricIds(prev => prev.has(id) ? withoutId(prev, id) : prev);
      setCancelledMetricIds(prev => prev.has(id) ? withoutId(prev, id) : prev);
    }

    return { slots: activeRequestsRef.current, isCurrent, onFailed, onCancelled, onLoaded, finish };
  }

  return {
    loadedMetricIds, loadingMetricIds, failedMetricIds, cancelledMetricIds,
    begin, reset, resetSelection, cancelAllRequests, forget, markLoaded,
    isBusy: () => activeRequestsRef.current.size > 0,
  };
}
