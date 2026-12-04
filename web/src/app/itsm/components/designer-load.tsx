'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button } from 'antd';
import { ItsmBackButton } from './back-button';

const pulse = 'animate-neutral-pulse motion-reduce:animate-none rounded-md bg-[var(--color-fill-1)]';

function DesignerSkeleton() {
  return <div role="status" aria-busy="true" aria-label="正在加载设计" className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg bg-[var(--color-bg)]">
    <div aria-hidden="true" className="flex shrink-0 items-center justify-between gap-4 border-b border-[var(--color-border)] px-4 py-2">
      <div className="flex items-center gap-2">
        <div className={`h-8 w-8 ${pulse}`} />
        <div className={`h-5 w-40 ${pulse}`} />
        <div className={`h-5 w-10 ${pulse}`} />
      </div>
      <div className="flex items-center gap-2">
        <div className={`h-8 w-16 ${pulse}`} />
        <div className={`h-8 w-16 ${pulse}`} />
        <div className={`h-8 w-20 ${pulse}`} />
      </div>
    </div>
    <div aria-hidden="true" className="grid min-h-0 flex-1" style={{ gridTemplateColumns: '210px minmax(0,1fr) 380px' }}>
      <div className="flex flex-col gap-2 p-3">
        {Array.from({ length: 8 }, (_, index) => <div key={index} className={`h-7 ${pulse}`} />)}
      </div>
      <div className="bg-[var(--color-fill-1)] p-3">
        <div className="h-full rounded-lg border-[1px] border-solid border-[var(--color-border)] bg-[var(--color-bg)]" />
      </div>
      <div className="flex flex-col gap-3 p-4">
        <div className={`h-4 w-24 ${pulse}`} />
        {Array.from({ length: 5 }, (_, index) => <div key={index} className={`h-8 ${pulse}`} />)}
      </div>
    </div>
  </div>;
}

export function useDesignerLoad<T>(enabled: boolean, read: () => Promise<T>, apply: (data: T) => void) {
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
      if (request === sequence.current) setError(cause instanceof Error ? cause.message : '加载失败');
    }
  }, [read, apply]);

  useEffect(() => {
    if (enabled) void load();
    return () => { sequence.current++; };
  }, [enabled, load]);

  return { ready, error, load };
}

export function DesignerLoadStatus({ error, retry, href, label }: { error: string; retry: () => void; href: string; label: string }) {
  if (!error) return <DesignerSkeleton />;
  return <Alert type="error" message={error} action={<div className="flex gap-2">
    <ItsmBackButton href={href} label={label} /><Button onClick={retry}>重试</Button>
  </div>} />;
}
