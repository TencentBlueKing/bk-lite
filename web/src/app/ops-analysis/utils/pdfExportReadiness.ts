import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';

export const PDF_EXPORT_PREPARE_TIMEOUT_MS = 120_000;
export const PDF_EXPORT_PREPARE_POLL_INTERVAL_MS = 100;

export interface PdfExportReadinessProgress {
  settled: number;
  total: number;
}

export interface PdfExportReadinessResult {
  timedOut: boolean;
  pendingWidgetIds: string[];
  failedWidgetIds: string[];
}

export class PdfExportCancelledError extends Error {
  constructor() {
    super('PDF export cancelled');
    this.name = 'PdfExportCancelledError';
  }
}

export interface WaitForPdfWidgetsReadyOptions {
  widgetIds: string[];
  /** 动态目标列表：等待期间折叠分组/删组件后，已不在目标里的组件不再阻塞导出。 */
  resolveWidgetIds?: () => string[];
  resultsRef: { current: Map<string, DashboardWidgetRenderResult> };
  signal?: AbortSignal;
  timeoutMs?: number;
  pollIntervalMs?: number;
  onProgress?: (progress: PdfExportReadinessProgress) => void;
}

export const getPdfWidgetReadiness = (
  widgetIds: string[],
  results: ReadonlyMap<string, DashboardWidgetRenderResult>,
) => {
  const failedWidgetIds: string[] = [];
  const pendingWidgetIds: string[] = [];
  widgetIds.forEach((widgetId) => {
    const status = results.get(widgetId)?.status;
    if (status === 'failed') {
      failedWidgetIds.push(widgetId);
    } else if (status !== 'ready' && status !== 'empty') {
      pendingWidgetIds.push(widgetId);
    }
  });
  return { failedWidgetIds, pendingWidgetIds };
};

export const waitForPdfWidgetsReady = ({
  widgetIds,
  resolveWidgetIds,
  resultsRef,
  signal,
  timeoutMs = PDF_EXPORT_PREPARE_TIMEOUT_MS,
  pollIntervalMs = PDF_EXPORT_PREPARE_POLL_INTERVAL_MS,
  onProgress,
}: WaitForPdfWidgetsReadyOptions): Promise<PdfExportReadinessResult> =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new PdfExportCancelledError());
      return;
    }

    let timer: number | null = null;
    let finished = false;

    const cleanup = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      signal?.removeEventListener('abort', handleAbort);
    };

    const finish = (
      callback: () => void,
    ) => {
      if (finished) return;
      finished = true;
      cleanup();
      callback();
    };

    const handleAbort = () => {
      finish(() => reject(new PdfExportCancelledError()));
    };

    signal?.addEventListener('abort', handleAbort, { once: true });

    const startedAt = Date.now();
    let lastSettled = -1;
    let lastTotal = -1;

    const tick = () => {
      if (finished) return;
      if (signal?.aborted) {
        handleAbort();
        return;
      }

      const targetWidgetIds = resolveWidgetIds ? resolveWidgetIds() : widgetIds;
      const total = targetWidgetIds.length;
      const { failedWidgetIds, pendingWidgetIds } = getPdfWidgetReadiness(
        targetWidgetIds, resultsRef.current,
      );
      const settled = total - pendingWidgetIds.length;
      if (settled !== lastSettled || total !== lastTotal) {
        lastSettled = settled;
        lastTotal = total;
        onProgress?.({ settled, total });
      }

      const elapsed = Date.now() - startedAt;
      if (pendingWidgetIds.length === 0 || elapsed >= timeoutMs) {
        finish(() => resolve({
          timedOut: pendingWidgetIds.length > 0,
          failedWidgetIds,
          pendingWidgetIds,
        }));
        return;
      }

      timer = window.setTimeout(
        tick,
        Math.min(pollIntervalMs, Math.max(1, timeoutMs - elapsed)),
      );
    };

    tick();
  });
