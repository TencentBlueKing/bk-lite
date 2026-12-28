import { useCallback, useEffect, useMemo, useRef, type RefObject } from 'react';
import {
  buildDashboardRenderSignal,
  emitDashboardRenderSignal,
  type DashboardRenderSignal,
  type DashboardWidgetRenderResult,
} from '@/app/ops-analysis/renderContract';
import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import { filterTemplateAsyncDependencies } from '@/app/ops-analysis/utils/filterTemplate';
import {
  prepareDashboardPrintLayout,
  prepareReportPrintLayout,
  prepareScreenPrintLayout,
} from '@/app/ops-analysis/utils/prepareDashboardPrintLayout';

export const createCanvasRenderState = () => ({
  emitted: false,
  results: new Map<string, DashboardWidgetRenderResult>(),
});

type Options = {
  state: RefObject<ReturnType<typeof createCanvasRenderState>>;
  canvasId?: string | number | null;
  renderMode: boolean;
  widgetIds: string[];
  titleTemplateTexts: string[];
  appliedFilterDefinitions: UnifiedFilterDefinition[];
  recordExportStatus?: (result: DashboardWidgetRenderResult) => void;
} & (
  | { kind: 'dashboard'; hold: boolean }
  | { kind: 'report'; loading: boolean }
  | { kind: 'screen'; loading: boolean; failedRef: RefObject<boolean> }
);

export function useCanvasRenderSignal(options: Options) {
  const {
    kind, state, canvasId, renderMode, widgetIds, titleTemplateTexts,
    appliedFilterDefinitions, recordExportStatus,
  } = options;
  const blocked = kind === 'dashboard' ? options.hold : kind === 'screen' && options.loading;
  const reportLoading = kind === 'report' && options.loading;
  const failedRef = kind === 'screen' ? options.failedRef : undefined;
  const dashboardId = String(kind === 'screen' ? canvasId : canvasId || 'unknown');

  const emitPrepared = useCallback(async (signal: DashboardRenderSignal) => {
    if (state.current.emitted) return;
    state.current.emitted = true;
    if (signal.type === 'report-ready') {
      try {
        if (kind === 'dashboard') await prepareDashboardPrintLayout();
        else if (kind === 'report') await prepareReportPrintLayout();
        else if (signal.widgets.length) await prepareScreenPrintLayout();
      } catch (error) {
        const label = kind === 'dashboard' ? 'Dashboard' : kind === 'report' ? 'Report' : 'Screen';
        emitDashboardRenderSignal({
          ...signal,
          type: 'report-failed',
          error: error instanceof Error ? error.message : label + ' print preparation failed',
        });
        return;
      }
    }
    emitDashboardRenderSignal(signal);
  }, [kind, state]);

  const labelsPending = useMemo(() => {
    const deps = filterTemplateAsyncDependencies(titleTemplateTexts, appliedFilterDefinitions);
    return renderMode && (deps.dynamicFilterIds.length > 0 || deps.needsOrganization);
  }, [appliedFilterDefinitions, renderMode, titleTemplateTexts]);
  const labelsSettled = useRef(!labelsPending);
  const labelsKey = useRef('');
  const key = String(canvasId ?? '') + '\0' + titleTemplateTexts.join('\0');
  if (key !== labelsKey.current) {
    labelsKey.current = key;
    labelsSettled.current = !labelsPending;
  }

  const flush = useCallback(() => {
    if (!renderMode || state.current.emitted || blocked || failedRef?.current) return;
    if (kind !== 'report' && !widgetIds.length) {
      if (kind === 'screen' && labelsPending && !labelsSettled.current) return;
      void emitPrepared({ type: 'report-ready', dashboardId, widgets: [] });
      return;
    }
    const signal = buildDashboardRenderSignal(dashboardId, widgetIds, state.current.results);
    if (!signal) return;
    if (signal.type === 'report-ready' && labelsPending && !labelsSettled.current) return;
    void emitPrepared(signal);
  }, [blocked, dashboardId, emitPrepared, failedRef, kind, labelsPending, renderMode, state, widgetIds]);

  useEffect(() => {
    if (kind === 'dashboard' || (kind === 'screen' && widgetIds.length)) flush();
  }, [kind, flush, widgetIds.length]);

  // 空画布没有组件回调，等待两帧。大屏也允许标题先就绪并触发 flush。
  useEffect(() => {
    if (kind === 'dashboard' || !renderMode || state.current.emitted || blocked || reportLoading || widgetIds.length) return;
    let cancelled = false;
    const frame = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (kind === 'screen') {
          if (!cancelled) flush();
          return;
        }
        if (labelsPending && !labelsSettled.current) return;
        void emitPrepared({ type: 'report-ready', dashboardId, widgets: [] });
      });
    });
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, [blocked, dashboardId, emitPrepared, kind, labelsPending, renderMode, reportLoading, state, widgetIds.length, flush]);

  const handleWidgetRenderStatus = useCallback((result: DashboardWidgetRenderResult) => {
    recordExportStatus?.(result);
    if (!renderMode || state.current.emitted || failedRef?.current) return;
    state.current.results.set(result.widgetId, result);
    flush();
  }, [failedRef, flush, recordExportStatus, renderMode, state]);

  const handleTitleLabelsSettled = useCallback(() => {
    labelsSettled.current = true;
    flush();
  }, [flush]);

  return { handleWidgetRenderStatus, handleTitleLabelsSettled };
}
