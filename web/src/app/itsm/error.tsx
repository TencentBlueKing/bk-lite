'use client';

import { Alert, Button } from 'antd';
import { useRouter } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';

export default function ItsmError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const router = useRouter();
  const { t } = useTranslation();
  return <div className="m-6 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-6">
    <Alert type="error" showIcon message={t('itsm.ticket.loadFailed')}
      action={<div className="flex gap-2">
        <Button onClick={reset}>{t('itsm.common.tryAgain')}</Button>
        <Button onClick={() => router.push('/itsm/tickets')}>{t('itsm.common.back')}</Button>
      </div>} />
  </div>;
}
