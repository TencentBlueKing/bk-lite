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
  recordExportStatus: (result: DashboardWidgetRenderResult) => void;
} & ({ kind: 'dashboard'; hold: boolean } | { kind: 'report'; loading: boolean });

export function useCanvasRenderSignal(options: Options) {
  const {
    kind, state, canvasId, renderMode, widgetIds, titleTemplateTexts,
    appliedFilterDefinitions, recordExportStatus,
  } = options;
  const dashboardBlocked = kind === 'dashboard' && options.hold;
  const reportLoading = kind === 'report' && options.loading;
  const dashboardId = String(canvasId || 'unknown');

  const emitPrepared = useCallback(async (signal: DashboardRenderSignal) => {
    if (state.current.emitted) return;
    state.current.emitted = true;
    if (signal.type === 'report-ready') {
      try {
        if (kind === 'dashboard') await prepareDashboardPrintLayout();
        else await prepareReportPrintLayout();
      } catch (error) {
        const label = kind === 'dashboard' ? 'Dashboard' : 'Report';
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
    if (!renderMode || state.current.emitted || dashboardBlocked) return;
    if (kind === 'dashboard' && !widgetIds.length) {
      void emitPrepared({ type: 'report-ready', dashboardId, widgets: [] });
      return;
    }
    const signal = buildDashboardRenderSignal(dashboardId, widgetIds, state.current.results);
    if (!signal) return;
    if (signal.type === 'report-ready' && labelsPending && !labelsSettled.current) return;
    void emitPrepared(signal);
  }, [dashboardBlocked, dashboardId, emitPrepared, kind, labelsPending, renderMode, state, widgetIds]);

  useEffect(() => {
    if (kind === 'dashboard') flush();
  }, [kind, flush]);

  // 空报告没有组件回调，沿用报告布局完成后的双帧等待。
  useEffect(() => {
    if (kind !== 'report' || !renderMode || state.current.emitted || reportLoading || widgetIds.length) return;
    const frame = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (labelsPending && !labelsSettled.current) return;
        void emitPrepared({ type: 'report-ready', dashboardId, widgets: [] });
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [dashboardId, emitPrepared, kind, labelsPending, renderMode, reportLoading, state, widgetIds.length]);

  const handleWidgetRenderStatus = useCallback((result: DashboardWidgetRenderResult) => {
    recordExportStatus(result);
    if (!renderMode || state.current.emitted) return;
    state.current.results.set(result.widgetId, result);
    flush();
  }, [flush, recordExportStatus, renderMode, state]);

  const handleTitleLabelsSettled = useCallback(() => {
    labelsSettled.current = true;
    flush();
  }, [flush]);

  return { handleWidgetRenderStatus, handleTitleLabelsSettled };
}
