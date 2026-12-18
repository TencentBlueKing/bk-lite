import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { Button, Modal, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { DashboardWidgetRenderResult } from '../renderContract';
import { exportDashboardToPdf } from '../utils/exportPdf';
import {
  getPdfWidgetReadiness,
  PdfExportCancelledError,
  waitForPdfWidgetsReady,
  type PdfExportReadinessResult,
} from '../utils/pdfExportReadiness';
import { clearPdfExportProgress, updatePdfExportProgress } from '../utils/pdfExportProgress';

interface PdfExportOptions {
  rootRef: RefObject<HTMLElement | null>;
  canvasId?: number | string;
  filename: string;
  widgetIds: string[];
  disabled: boolean;
}

type ExportChoice = 'wait' | 'partial' | 'cancel';

const confirmIncompleteExport = (
  { failedWidgetIds, pendingWidgetIds }: Omit<PdfExportReadinessResult, 'timedOut'>,
  total: number,
  signal: AbortSignal,
  t: ReturnType<typeof useTranslation>['t'],
) => new Promise<ExportChoice>((resolve) => {
  const canExport = failedWidgetIds.length + pendingWidgetIds.length < total;
  const choose = (choice: ExportChoice) => {
    signal.removeEventListener('abort', cancel);
    resolve(choice);
  };
  const cancel = () => {
    dialog.destroy();
    choose('cancel');
  };
  const dialog = Modal.confirm({
    centered: true,
    zIndex: 1200,
    title: t('dashboard.exportPdfIncomplete'),
    content: t('dashboard.exportPdfMissing', undefined, {
      failed: failedWidgetIds.length,
      pending: pendingWidgetIds.length,
    }),
    cancelText: t('dashboard.exportPdfCancel'),
    okText: canExport ? t('dashboard.exportPdfCurrent') : t('dashboard.exportPdfKeepWaiting'),
    onOk: () => choose(canExport ? 'partial' : 'wait'),
    onCancel: () => choose('cancel'),
    footer: pendingWidgetIds.length > 0 && canExport ? (_, { OkBtn, CancelBtn }) => (
      <>
        <CancelBtn />
        <Button onClick={() => {
          dialog.destroy();
          choose('wait');
        }}>
          {t('dashboard.exportPdfKeepWaiting')}
        </Button>
        <OkBtn />
      </>
    ) : undefined,
    afterClose: () => choose('cancel'),
  });
  signal.addEventListener('abort', cancel, { once: true });
});

export const usePdfExport = ({
  rootRef, canvasId, filename, widgetIds, disabled,
}: PdfExportOptions) => {
  const { t } = useTranslation();
  const [exporting, setExporting] = useState(false);
  const [exportReadinessProbe, setExportReadinessProbe] = useState(0);
  const controllerRef = useRef<AbortController | null>(null);
  const resultsRef = useRef(new Map<string, DashboardWidgetRenderResult>());
  const recordExportStatus = useCallback((result: DashboardWidgetRenderResult) => {
    if (controllerRef.current) resultsRef.current.set(result.widgetId, result);
  }, []);
  const invalidateExport = useCallback(() => controllerRef.current?.abort('changed'), []);

  useLayoutEffect(() => () => {
    controllerRef.current?.abort();
  }, [canvasId]);

  useLayoutEffect(() => {
    if (disabled) invalidateExport();
  }, [disabled, invalidateExport]);

  const handleExportPdf = useCallback(async () => {
    if (disabled || controllerRef.current || !rootRef.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    const cancel = () => controller.abort();
    controllerRef.current = controller;
    resultsRef.current.clear();
    setExportReadinessProbe((version) => version + 1);
    setExporting(true);
    try {
      let partial = false;
      while (!signal.aborted) {
        const { timedOut } = await waitForPdfWidgetsReady({
          widgetIds,
          resultsRef,
          signal,
          timeoutMs: partial ? 0 : undefined,
          onProgress: ({ settled, total }) => {
            updatePdfExportProgress({ phase: 'prepare', current: settled, total }, t, cancel);
          },
        });
        await new Promise<void>((resolve) => {
          requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
        });
        if (signal.aborted) return;
        // 在绘制或确认弹窗期间，迟到的组件可能再次上报状态。
        const readiness = getPdfWidgetReadiness(widgetIds, resultsRef.current);
        const unavailable = readiness.failedWidgetIds.length + readiness.pendingWidgetIds.length;
        if (!unavailable) {
          partial = false;
          break;
        }
        if (!timedOut && readiness.pendingWidgetIds.length) continue;
        if (readiness.failedWidgetIds.length === widgetIds.length) {
          message.error(t('dashboard.exportPdfUnavailable'));
          return;
        }
        if (partial && unavailable < widgetIds.length) break;
        clearPdfExportProgress();
        const choice = await confirmIncompleteExport(readiness, widgetIds.length, signal, t);
        if (choice === 'cancel') return;
        partial = choice === 'partial';
      }
      if (signal.aborted || !rootRef.current?.isConnected) return;
      await exportDashboardToPdf(rootRef.current, filename, {
        signal,
        onProgress: ({ current, total }) => {
          updatePdfExportProgress({ phase: 'render', current, total }, t, cancel);
        },
      });
      if (signal.aborted) return;
      if (partial) {
        message.warning(t('dashboard.exportPdfPartialReady'));
      } else {
        message.success(t('dashboard.exportPdfSuccess'));
      }
    } catch (error) {
      if (!signal.aborted && !(error instanceof PdfExportCancelledError)) {
        message.error(t('dashboard.exportPdfFailed'));
      }
    } finally {
      if (signal.reason === 'changed') message.warning(t('dashboard.exportPdfChanged'));
      clearPdfExportProgress();
      controllerRef.current = null;
      resultsRef.current.clear();
      setExporting(false);
    }
  }, [disabled, filename, rootRef, t, widgetIds]);

  return { exporting, exportReadinessProbe, handleExportPdf, recordExportStatus, invalidateExport };
};
