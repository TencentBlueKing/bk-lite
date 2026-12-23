'use client';

import { useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Spin } from 'antd';
import { useParams, useRouter } from 'next/navigation';
import { activateScreenDisplay } from '@/app/ops-analysis/api/screenDisplay';
import { useLocaleFromSearch } from '@/context/locale';
import { useTranslation } from '@/utils/i18n';
import { normalizeLocale } from '@/utils/userPreferences';

const reasonMessage = (reason: string, t: (id: string) => string) => {
  if (reason === 'paused') return t('opsAnalysis.screen.displayPausedPage');
  if (reason === 'expired') return t('opsAnalysis.screen.displayExpiredPage');
  return t('opsAnalysis.screen.displayInvalid');
};

export default function ScreenDisplayActivatePage() {
  const params = useParams<{ token: string }>();
  const router = useRouter();
  const { t } = useTranslation();
  const [reason, setReason] = useState<string | null>(null);
  useLocaleFromSearch();

  useCurrentEffect(({ guard }) => {
    const token = params.token;
    if (!token) {
      setReason('invalid');
      return;
    }
    activateScreenDisplay(decodeURIComponent(token))
      .then(guard(() => {
        const locale = new URLSearchParams(window.location.search).get('locale');
        const next = locale
          ? `/ops-analysis/display/view?locale=${encodeURIComponent(normalizeLocale(locale))}`
          : '/ops-analysis/display/view';
        router.replace(next);
      }))
      .catch(guard((error: { reason?: string }) => {
        setReason(error.reason || 'invalid');
      }));
  }, [params.token, router]);

  if (reason) {
    return (
      <div className="flex h-screen items-center justify-center bg-[var(--color-bg-1)] p-8">
        <p className="m-0 max-w-[420px] text-center text-base text-[var(--color-text-1)]">
          {reasonMessage(reason, t)}
        </p>
      </div>
    );
  }

  return <Spin fullscreen tip={t('opsAnalysis.screen.displayLoading')} />;
}
