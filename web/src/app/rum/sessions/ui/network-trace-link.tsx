'use client';

import Link from 'next/link';

import { rumTraceHref } from '@/app/rum/sessions/lib/timeline-error';
import { useTranslation } from '@/utils/i18n';

export function NetworkTraceLink({ traceId }: { traceId: unknown }) {
  const { t } = useTranslation();
  const href = rumTraceHref(typeof traceId === 'string' ? traceId : '');
  if (!href) return null;
  return (
    <Link
      href={href}
      className="font-mono text-xs text-[var(--color-text-3)] hover:text-[var(--color-primary)] hover:underline"
    >
      {t('rum.sessions.traceLink', '调用链')}
    </Link>
  );
}
