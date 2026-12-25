'use client';

import React from 'react';
import type { FileDelivery } from './conversationRun';
import { useChatContentHost, useTranslation } from './host';

const formats = { docx: 'Word', xlsx: 'Excel', pptx: 'PPT', pdf: 'PDF' };

export function FileDeliveryStatus({ file, onRetry, disabled }: {
  file: FileDelivery;
  onRetry?: () => void;
  disabled?: boolean;
}): React.JSX.Element {
  const { t } = useTranslation();
  const { locale } = useChatContentHost();
  const retry = file.status === 'failed' && file.can_retry && onRetry;
  const expiry = file.status !== 'expired' && Number.isFinite(file.expires_at)
    ? new Date(file.expires_at).toLocaleString(locale === 'en' ? 'en' : 'zh-CN') : undefined;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-text-2)]">
      <span role="status">
        {file.partial && <span className="mr-2">{t('chat.executionPlan.outcome.partial')}</span>}
        {file.status === 'failed' ? <span className="text-[var(--color-fail)]">{file.message || t('delivery.failed')}</span>
        : file.status !== 'ready' && t('delivery.' + file.status)}
      </span>
      {retry && <button type="button" disabled={disabled} onClick={retry}
        className="cursor-pointer rounded border-0 bg-transparent p-0 text-[var(--color-primary)] disabled:cursor-not-allowed disabled:opacity-50">
        {t('delivery.retry', undefined, { format: formats[file.file_type] })}
      </button>}
      {expiry && <span>{t('delivery.expiry', undefined, { date: expiry })}</span>}
    </div>
  );
}
