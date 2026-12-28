'use client';

import { useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Button, Spin } from 'antd';
import { signIn, useSession } from 'next-auth/react';
import { useParams, useRouter } from 'next/navigation';
import { prepareShareToken } from '@/app/ops-analysis/api/dashboardShare';
import { useTranslation } from '@/utils/i18n';

export default function DashboardShareTokenPage() {
  const params = useParams<{ token: string }>();
  const router = useRouter();
  const { t } = useTranslation();
  const { status } = useSession();
  const [invalid, setInvalid] = useState(false);

  useCurrentEffect(({ guard }) => {
    if (status === 'loading' || !params.token) return;

    prepareShareToken(params.token)
      .then(guard((result) => {
        const continuePath = `/ops-analysis/share/continue?state=${encodeURIComponent(result.state)}`;
        if (status === 'unauthenticated') {
          void signIn(undefined, {
            callbackUrl: `${window.location.origin}${continuePath}`,
          });
          return;
        }
        router.replace(continuePath);
      }))
      .catch(guard(() => { setInvalid(true); }));
  }, [params.token, router, status]);

  if (invalid) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--color-bg-1)] p-8">
        <div className="w-full max-w-[400px] text-center">
          <h2 className="mb-6 text-base font-medium text-[var(--color-text-1)]">
            {t('dashboard.shareInvalid')}
          </h2>
          <Button type="primary" onClick={() => router.push('/')}>
            {t('common.backToHome')}
          </Button>
        </div>
      </div>
    );
  }
  return <Spin fullscreen tip={t('dashboard.shareOpening')} />;
}
