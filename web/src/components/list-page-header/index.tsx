'use client';

import type { ReactNode } from 'react';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';

interface ListPageHeaderProps {
  title: string;
  description?: string;
  filters?: ReactNode;
  actions?: ReactNode;
}

/** 列表页头：左侧标题+简介；查询筛选与操作靠右分组，查询在前。说明最多两行。 */
export default function ListPageHeader({
  title,
  description,
  filters,
  actions,
}: ListPageHeaderProps) {
  return (
    <div className="mb-3 flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-3">
      <div className="min-w-0 flex-1">
        <div className="text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)]">{title}</div>
        {description ? (
          <EllipsisWithTooltip
            className="mt-1 line-clamp-2 text-xs leading-snug text-[var(--color-text-3)]"
            text={description}
          />
        ) : null}
      </div>
      {filters || actions ? (
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-x-4 gap-y-3">
          {filters ? (
            <div className="flex min-w-0 flex-wrap items-center gap-2">{filters}</div>
          ) : null}
          {actions ? (
            <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">{actions}</div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
