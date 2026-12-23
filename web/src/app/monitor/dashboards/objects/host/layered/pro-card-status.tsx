'use client';

import ProDashLoading from './pro-dash-loading';

export type ProCardPhase = 'loading' | 'error' | 'empty' | 'value';

/** 卡内加载、失败、空态。加载只用专业盘那一套圆点，不要再写静态「加载中」。 */
export function ProCardStatus({
  status,
  emptyText = '暂无数据',
  onRetry
}: {
  status: ProCardPhase;
  emptyText?: string;
  onRetry?: () => void;
}) {
  if (status === 'loading') {
    return (
      <div className="flex flex-1 items-center justify-center">
        <ProDashLoading size="small" />
      </div>
    );
  }
  if (status === 'error') {
    return (
      <div className="flex flex-1 items-center justify-center gap-2 text-[13px] text-[var(--color-text-3)]">
        <span>加载失败</span>
        {onRetry ? (
          <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button>
        ) : null}
      </div>
    );
  }
  if (status === 'empty') {
    return (
      <div className="flex flex-1 items-center justify-center px-2 text-center text-[13px] text-[var(--color-text-3)]">
        {emptyText}
      </div>
    );
  }
  return null;
}
