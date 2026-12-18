'use client';

import type { ComponentProps, ReactNode } from 'react';
import { ProCardStatus, type ProCardPhase } from './pro-card-status';

/**
 * 趋势卡壳。标题在上，图例和曲线由子节点自己撑高，不要再套一个固定 156px
 * 把图裁出边框。fill 时和图旁的排行拉成一样高。
 */
export function ProTrendFrame({
  title,
  hint,
  extra,
  fill = false,
  status = 'value',
  emptyText,
  onRetry,
  overlay,
  children,
  titleClassName,
  className,
  ...rest
}: {
  title: ReactNode;
  hint?: ReactNode;
  extra?: ReactNode;
  fill?: boolean;
  status?: ProCardPhase;
  emptyText?: string;
  onRetry?: () => void;
  overlay?: ReactNode;
  children?: ReactNode;
  titleClassName?: string;
} & ComponentProps<'section'>) {
  return (
    <section
      {...rest}
      className={['flex min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2', fill ? 'h-full w-full' : '', className].filter(Boolean).join(' ')}
    >
      <div className="flex h-5 min-w-0 items-center gap-2">
        <span className={['min-w-0 truncate', titleClassName].filter(Boolean).join(' ')}>{title}</span>
        {hint}
        {extra}
      </div>
      <div className={fill ? 'relative mt-1 min-h-[156px] flex-1' : 'relative mt-1'}>
        <ProCardStatus status={status} emptyText={emptyText} onRetry={onRetry} />
        {status === 'value' ? children : null}
        {status === 'value' && overlay ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-[13px] text-[var(--color-text-3)]">
            {overlay}
          </div>
        ) : null}
      </div>
    </section>
  );
}
