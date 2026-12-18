import React from 'react';
import { Button, message } from 'antd';

export const PDF_EXPORT_PROGRESS_MESSAGE_KEY = 'ops-analysis-pdf-export-progress';

export type PdfExportProgressPhase = 'prepare' | 'render';

export interface PdfExportProgressMessage {
  phase: PdfExportProgressPhase;
  current: number;
  total: number;
}

type Translate = (
  id: string,
  defaultMessage?: string,
  values?: Record<string, string | number>,
) => string;

export const formatPdfExportProgress = (
  progress: PdfExportProgressMessage,
  t: Translate,
): string => {
  if (progress.phase === 'prepare') {
    return t(
      'dashboard.exportPreparingPdf',
      '正在准备导出（{settled}/{total} 组件）',
      { settled: progress.current, total: progress.total },
    );
  }
  return t(
    'dashboard.exportRenderingPdf',
    '正在导出 PDF（{current}/{total} 块）',
    { current: progress.current, total: progress.total },
  );
};

export const updatePdfExportProgress = (
  progress: PdfExportProgressMessage,
  t: Translate,
  onCancel?: () => void,
) => {
  const text = formatPdfExportProgress(progress, t);
  const content = onCancel
    ? React.createElement(
      'span',
      { className: 'inline-flex items-center gap-2' },
      text,
      React.createElement(
        Button,
        {
          type: 'link',
          size: 'small',
          className: 'h-auto p-0',
          onClick: onCancel,
        },
        t('dashboard.exportPdfCancel', '取消导出'),
      ),
    )
    : text;

  message.loading({
    key: PDF_EXPORT_PROGRESS_MESSAGE_KEY,
    content,
    duration: 0,
  });
};

export const clearPdfExportProgress = () => {
  message.destroy(PDF_EXPORT_PROGRESS_MESSAGE_KEY);
};
