'use client';

import { PrinterOutlined } from '@ant-design/icons';
import { Alert, Button } from 'antd';
import { useParams, useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { useItsmApi } from '../../../api/useItsmApi';
import { ItsmBackButton } from '../../../components/back-button';
import { useTranslation } from '@/utils/i18n';
import { PrintDocument, PrintDocumentSkeleton } from '../../../components/print-document';
import { getItsmInlineError } from '../../../components/error-feedback';

type TicketPrintState =
  | { status: 'loading' }
  | { status: 'ready'; html: string }
  | { status: 'error'; message: string };

export default function Page() {
  const id = Number(useParams<{ id: string }>().id);
  const fromTicketCenter = useSearchParams().get('from') === 'tickets';
  const { getTicketPrint, ready } = useItsmApi();
  const frame = useRef<HTMLIFrameElement>(null);
  const { t } = useTranslation();
  const [preview, setPreview] = useState<TicketPrintState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const fallback = t('itsm.print.ticketFailed');
  const [canPrint, setCanPrint] = useState(false);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    setPreview({ status: 'loading' });
    setCanPrint(false);
    void getTicketPrint(id).then(({ html }) => {
      if (current) setPreview({ status: 'ready', html });
    }).catch(error => {
      if (current) {
        const inlineError = getItsmInlineError(error, fallback);
        if (inlineError) setPreview({ status: 'error', message: inlineError });
      }
    });
    return () => { current = false; };
  }, [attempt, fallback, getTicketPrint, id, ready]);

  const previewFrame = 'h-full min-h-0 w-full overflow-hidden';
  return <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden">
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-md bg-[var(--color-bg)] px-4 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <ItsmBackButton label={t('itsm.print.backToDetail')} href={`/itsp/tickets/${id}${fromTicketCenter ? '?from=tickets' : ''}`} />
        <h1 className="m-0 truncate text-base font-semibold text-[var(--color-text-1)]">{t('itsm.print.title')}</h1>
      </div>
      <Button type="primary" icon={<PrinterOutlined aria-hidden />} disabled={preview.status !== 'ready' || !canPrint}
        onClick={() => frame.current?.contentWindow?.print()}>{t('itsm.print.action')}</Button>
    </header>
    {preview.status === 'error' && <Alert type="error" message={preview.message}
      action={<Button onClick={() => setAttempt(value => value + 1)}>{t('itsm.common.retry')}</Button>} />}
    {preview.status !== 'error' && <div className="min-h-0 flex-1 overflow-hidden rounded-md bg-[var(--color-bg)]">
      {preview.status === 'loading' && <PrintDocumentSkeleton className={previewFrame} label={t('itsm.print.loading')} />}
      {preview.status === 'ready' && <PrintDocument className={previewFrame} title={t('itsm.print.ticketPreview')} html={preview.html} frameRef={frame} onLoad={() => setCanPrint(true)} />}
    </div>}
  </div>;
}
