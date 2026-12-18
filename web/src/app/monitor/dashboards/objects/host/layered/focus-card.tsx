'use client';

import React from 'react';
import classic from '../index.module.scss';
import host from './layered.module.scss';

/**
 * KPI / 焦点卡壳的公共类名。数值来自主机 layered.module.scss，对象只拿这份入口：
 * 圆角 12、KPI padding 8×12、栅格 gap 12、焦点卡 min-height 112、折角 22×22。
 */
/** 重点关注和「名字在左、数字在右」的指标卡共用这行标题。 */
export const proQuietTitleClass = 'flex min-w-0 items-center gap-1 text-[12px] font-normal leading-4 text-[var(--color-text-3)]';

export const proChromeClass = {
  kpiGrid: host.kpiGrid,
  kpiCard: host.kpiCard,
  kpiCardLoading: host.kpiCardLoading,
  kpiLabel: host.kpiLabel,
  quietTitle: proQuietTitleClass,
  kpiValueRow: host.kpiValueRow,
  kpiValue: host.kpiValue,
  kpiAside: host.kpiAside,
  shortcutGrid: host.shortcutGrid,
  shortcutCard: host.shortcutCard,
  shortcutCopy: host.shortcutCopy,
  shortcutValue: host.shortcutValue,
  shortcutSub: host.shortcutSub,
  shortcutMain: host.shortcutMain,
  focusChart: host.focusChart,
  jumpBtn: host.jumpBtn
} as const;

/** 重点关注卡：左文右图。边框与圆角来自 classic.panel，排布来自 shortcutCard。 */
export function ProFocusCard({
  children,
  className,
  ...rest
}: React.ComponentProps<'div'>) {
  return (
    <div {...rest} className={[classic.panel, host.shortcutCard, className].filter(Boolean).join(' ')}>
      {children}
    </div>
  );
}
