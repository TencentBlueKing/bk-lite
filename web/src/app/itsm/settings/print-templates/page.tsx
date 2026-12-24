'use client';

import { Alert, Button } from 'antd';
import { useEffect, useState } from 'react';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { PrintDocument, PrintDocumentSkeleton } from '../../components/print-document';
import { getItsmInlineError } from '../../components/error-feedback';

type PrintPreviewState =
  | { status: 'loading' }
  | { status: 'ready'; html: string }
  | { status: 'error'; message: string };

export default function PrintPreviewPage() {
  const { ready, previewPrintTemplate } = useItsmApi();
  const { t } = useTranslation();
  const [preview, setPreview] = useState<PrintPreviewState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const fallback = t('itsm.print.sampleFailed');

  useEffect(() => {
    if (!ready) return;
    let current = true;
    setPreview({ status: 'loading' });
    void previewPrintTemplate().then(({ html }) => {
      if (current) setPreview({ status: 'ready', html });
    }).catch(error => {
      if (current) {
        const inlineError = getItsmInlineError(error, fallback);
        if (inlineError) setPreview({ status: 'error', message: inlineError });
      }
    });
    return () => { current = false; };
  }, [attempt, fallback, previewPrintTemplate, ready]);

  return <section className="flex h-full min-h-0 flex-col gap-3 overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <p className="m-0 mx-auto w-full max-w-5xl shrink-0 text-center text-sm text-[var(--color-text-2)]">{t('itsm.print.sampleDescription')}</p>
    {preview.status === 'loading' && <PrintDocumentSkeleton label={t('itsm.print.loading')} />}
    {preview.status === 'error' && <Alert type="error" message={preview.message}
      action={<Button onClick={() => setAttempt(value => value + 1)}>{t('itsm.common.retry')}</Button>} />}
    {preview.status === 'ready' && <PrintDocument title={t('itsm.print.samplePreview')} html={preview.html} />}
  </section>;
}
