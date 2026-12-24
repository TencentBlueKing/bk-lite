'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button } from 'antd';
import { ItsmBackButton } from './back-button';
import { useTranslation } from '@/utils/i18n';

const pulse = 'animate-neutral-pulse motion-reduce:animate-none rounded-md bg-[var(--color-fill-1)]';

function DesignerSkeleton({ className = 'h-full' }: { className?: string }) {
  const { t } = useTranslation();
  return <div role="status" aria-busy="true" aria-label={t('itsm.designerLoad.loading')} className={`flex min-h-0 w-full flex-col overflow-hidden rounded-lg bg-[var(--color-bg)] ${className}`}>
    <div aria-hidden="true" className="flex shrink-0 items-center justify-between gap-4 border-b border-[var(--color-border)] px-4 py-2">
      <div className="flex items-center gap-2.5">
        <div className={`h-8 w-8 ${pulse}`} />
        <div className={`h-5 w-40 ${pulse}`} />
        <div className={`h-5 w-8 ${pulse}`} />
        <div className={`h-5 w-10 ${pulse}`} />
      </div>
      <div className="flex items-center gap-2">
        <div className={`h-8 w-20 ${pulse}`} />
        <div className={`h-8 w-20 ${pulse}`} />
        <div className="mx-1 h-4 w-px bg-[var(--color-border)]" />
        <div className={`h-8 w-20 ${pulse}`} />
        <div className={`h-8 w-20 ${pulse}`} />
      </div>
    </div>
    <div aria-hidden="true" className="grid min-h-0 flex-1 px-3 pt-2" style={{ gridTemplateColumns: '210px minmax(0,1fr) 380px' }}>
      <div className="flex min-h-0 flex-col gap-3 py-3 pr-3">
        <div className={`h-8 ${pulse}`} />
        <div className="flex flex-col gap-2">
          {Array.from({ length: 6 }, (_, index) => <div key={index} className={`h-8 ${pulse}`} />)}
        </div>
      </div>
      <div className="min-h-0 bg-[var(--color-fill-1)] p-3">
        <div className="flex h-full min-h-48 flex-col gap-4 bg-[var(--color-bg)] p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
          <div className={`h-4 w-16 ${pulse}`} />
          <div className="grid grid-cols-2 gap-4">
            <div className={`h-16 ${pulse}`} />
            <div className={`h-16 ${pulse}`} />
          </div>
        </div>
      </div>
      <div className="flex min-h-0 flex-col gap-3 py-4 pl-5 pr-4">
        <div className={`h-4 w-16 ${pulse}`} />
        <div className={`h-8 ${pulse}`} />
        <div className={`h-8 ${pulse}`} />
      </div>
    </div>
  </div>;
}

export function useDesignerLoad<T>(enabled: boolean, read: () => Promise<T>, apply: (data: T) => void) {
  const { t } = useTranslation();
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const sequence = useRef(0);
  const load = useCallback(async () => {
    const request = ++sequence.current;
    setReady(false);
    setError('');
    try {
      const data = await read();
      if (request !== sequence.current) return;
      apply(data);
      setReady(true);
    } catch (cause) {
      if (request === sequence.current) setError(cause instanceof Error ? cause.message : t('itsm.designerLoad.failed'));
    }
  }, [read, apply, t]);

  useEffect(() => {
    if (enabled) void load();
    return () => { sequence.current++; };
  }, [enabled, load]);

  return { ready, error, load };
}

export function DesignerLoadStatus({ error, retry, href, label, className }: { error: string; retry: () => void; href: string; label: string; className?: string }) {
  const { t } = useTranslation();
  if (!error) return <DesignerSkeleton className={className} />;
  return <Alert type="error" message={error} action={<div className="flex gap-2">
    <ItsmBackButton href={href} label={label} /><Button onClick={retry}>{t('itsm.designerLoad.retry')}</Button>
  </div>} />;
}
