'use client';

import Link from 'next/link';

import { rumTraceHref } from '@/app/rum/sessions/lib/timeline-error';

export function NetworkTraceLink({ traceId }: { traceId: unknown }) {
  const id = typeof traceId === 'string' ? traceId.trim() : '';
  const href = rumTraceHref(id);
  if (!href) return null;
  return (
    <Link
      href={href}
      className="font-mono text-xs text-[var(--color-text-3)] hover:text-[var(--color-primary)] hover:underline break-all"
    >
      {`Trace: ${id}`}
    </Link>
  );
}
