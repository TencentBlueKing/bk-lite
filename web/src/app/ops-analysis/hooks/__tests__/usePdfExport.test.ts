// @vitest-environment jsdom

import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Modal, message } from 'antd';
import { usePdfExport } from '../usePdfExport';
import { exportDashboardToPdf } from '../../utils/exportPdf';
import { PDF_EXPORT_PREPARE_TIMEOUT_MS } from '../../utils/pdfExportReadiness';

vi.mock('antd', () => ({
  Modal: { confirm: vi.fn() },
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock('../../utils/exportPdf', () => ({ exportDashboardToPdf: vi.fn() }));
vi.mock('../../utils/pdfExportProgress', () => ({
  updatePdfExportProgress: vi.fn(),
  clearPdfExportProgress: vi.fn(),
}));

const setup = (widgetIds = ['a', 'b']) => renderHook(
  ({ disabled, canvasId }) => usePdfExport({
    rootRef: { current: document.body },
    filename: 'report',
    widgetIds,
    disabled,
    canvasId,
  }),
  { initialProps: { disabled: false, canvasId: 1 } },
);

describe('manual PDF export', () => {
  const destroy = vi.fn();
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(Modal.confirm).mockReturnValue({ destroy, update: vi.fn() });
  });
  afterEach(() => {
    vi.clearAllMocks();
    vi.useRealTimers();
  });

  it('blocks export while loading but permits an already loaded empty canvas', async () => {
    const { result, rerender } = setup([]);
    rerender({ disabled: true, canvasId: 1 });
    await act(async () => { await result.current.handleExportPdf(); });
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    rerender({ disabled: false, canvasId: 1 });
    act(() => { void result.current.handleExportPdf(); });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(exportDashboardToPdf).toHaveBeenCalledOnce();
    expect(message.success).toHaveBeenCalledOnce();
  });

  it('waits for consent before exporting failed widgets and reports a partial PDF', async () => {
    const { result } = setup();
    act(() => { void result.current.handleExportPdf(); });
    result.current.recordExportStatus({ widgetId: 'a', status: 'empty' });
    result.current.recordExportStatus({ widgetId: 'b', status: 'failed' });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    expect(Modal.confirm).toHaveBeenCalledOnce();
    const dialog = vi.mocked(Modal.confirm).mock.calls[0][0];
    expect(dialog.centered).toBe(true);
    dialog.onOk?.();
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(exportDashboardToPdf).toHaveBeenCalledOnce();
    expect(message.success).not.toHaveBeenCalled();
    expect(message.warning).toHaveBeenCalledWith('dashboard.exportPdfPartialReady');
    expect(result.current.exporting).toBe(false);
  });

  it('lets a user cancel a timed-out partial export before starting the download', async () => {
    const { result } = setup();
    act(() => { void result.current.handleExportPdf(); });
    result.current.recordExportStatus({ widgetId: 'a', status: 'ready' });
    await act(() => vi.advanceTimersByTimeAsync(PDF_EXPORT_PREPARE_TIMEOUT_MS + 100));
    const dialog = vi.mocked(Modal.confirm).mock.calls[0][0];
    expect(dialog.okText).toBe('dashboard.exportPdfCurrent');
    await act(async () => { dialog.onCancel?.(); });
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    expect(result.current.exporting).toBe(false);
  });

  it('does not download when every target failed', async () => {
    const { result } = setup(['a']);
    act(() => { void result.current.handleExportPdf(); });
    result.current.recordExportStatus({ widgetId: 'a', status: 'failed' });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    expect(message.error).toHaveBeenCalledWith('dashboard.exportPdfUnavailable');
    expect(result.current.exporting).toBe(false);
  });

  it('allows further waiting when all targets time out and dismisses on a canvas switch', async () => {
    const { result, rerender } = setup(['a']);
    act(() => { void result.current.handleExportPdf(); });
    await act(() => vi.advanceTimersByTimeAsync(PDF_EXPORT_PREPARE_TIMEOUT_MS + 100));
    const dialog = vi.mocked(Modal.confirm).mock.calls[0][0];
    expect(dialog.okText).toBe('dashboard.exportPdfKeepWaiting');
    dialog.onOk?.();
    await act(() => vi.advanceTimersByTimeAsync(PDF_EXPORT_PREPARE_TIMEOUT_MS + 100));
    expect(Modal.confirm).toHaveBeenCalledTimes(2);
    rerender({ disabled: false, canvasId: 2 });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(destroy).toHaveBeenCalled();
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    expect(result.current.exporting).toBe(false);
  });

  it('checks for a late failure before capturing the painted widgets', async () => {
    const { result } = setup(['a']);
    act(() => { void result.current.handleExportPdf(); });
    result.current.recordExportStatus({ widgetId: 'a', status: 'ready' });
    await act(() => vi.advanceTimersByTimeAsync(100));
    result.current.recordExportStatus({ widgetId: 'a', status: 'failed' });
    await act(() => vi.advanceTimersByTimeAsync(100));
    expect(exportDashboardToPdf).not.toHaveBeenCalled();
    expect(message.error).toHaveBeenCalledWith('dashboard.exportPdfUnavailable');
  });

  it('cancels a render if the user changes the query', async () => {
    vi.mocked(exportDashboardToPdf).mockImplementationOnce((_root, _name, options) =>
      new Promise((_resolve, reject) => {
        options?.signal?.addEventListener('abort', () => reject(new Error('aborted')));
      }),
    );
    const { result } = setup(['a']);
    act(() => { void result.current.handleExportPdf(); });
    result.current.recordExportStatus({ widgetId: 'a', status: 'ready' });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(exportDashboardToPdf).toHaveBeenCalledOnce();
    await act(async () => { result.current.invalidateExport(); });
    expect(message.warning).toHaveBeenCalledWith('dashboard.exportPdfChanged');
    expect(message.success).not.toHaveBeenCalled();
    expect(result.current.exporting).toBe(false);
  });
});
