import type { ReactNode } from 'react';

export const DESCRIPTION_COLUMN = 2;

export const TABLE_DESCRIPTION_CLASS = 'cmdb-desc-table-field';

interface DescriptionSpanItem {
  attr_type?: string;
  span?: number;
  className?: string;
  children: ReactNode;
}

const numericSpan = (span: number | undefined) =>
  typeof span === 'number' && span > 0 ? span : 1;

/**
 * Descriptions 在当前行放不下时会把 span 截成剩余列，不会换行。
 * 表格字段要独占一行：先补齐未满的上一行，再让表格 span 等于整行列数。
 */
export function layoutDescriptionItems<T extends DescriptionSpanItem>(
  items: T[],
  column = DESCRIPTION_COLUMN,
): T[] {
  const laidOut = items.map((item) => ({ ...item }));
  let used = 0;

  laidOut.forEach((item, index) => {
    if (item.attr_type !== 'table') {
      const span = numericSpan(item.span);
      item.span = span;
      used = (used + span) % column;
      return;
    }

    const remainder = used % column;
    if (remainder !== 0 && index > 0) {
      const previous = laidOut[index - 1];
      previous.span = numericSpan(previous.span) + (column - remainder);
    }

    item.span = column;
    item.className = [item.className, TABLE_DESCRIPTION_CLASS].filter(Boolean).join(' ');
    used = 0;
  });

  return laidOut;
}
