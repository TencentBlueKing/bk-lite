import { excelCellToText } from '@/utils/excelCellText';

export interface CollectionColumn {
  name: string;
  label: string;
  is_only?: boolean;
  required?: boolean;
  rules?: {
    type: string;
    pattern?: string;
    warningOnly?: boolean;
    message?: string;
  }[];
}

const isEmpty = (value: unknown) => value == null || value === '';

// 表格只提示 warningOnly，导入按原规则遇到第一条不匹配即拒绝。
export const validateCollectionCell = (
  { required, rules = [] }: CollectionColumn,
  value: unknown,
  t: (key: string) => string,
  source: 'table' | 'excel' = 'table'
) => {
  const blank = isEmpty(value) || (Array.isArray(value) && !value.length);
  const whitespace = source === 'table' && typeof value === 'string' && !value.trim();
  if (required && (blank || whitespace)) {
    return { error: t('common.required'), warning: null };
  }

  let warning: string | null = null;
  if (!isEmpty(value)) {
    for (const rule of rules) {
      if (rule.type !== 'pattern') continue;
      const text = source === 'excel' ? excelCellToText(value) : String(value);
      if (new RegExp(rule.pattern).test(text)) continue;
      const message = rule.message || t('common.required');
      if (source === 'excel' || !rule.warningOnly) {
        return { error: message, warning };
      }
      warning ||= message;
    }
  }
  return { error: null, warning };
};

export const findDuplicateCollectionValue = (
  columns: CollectionColumn[],
  rows: Record<string, unknown>[]
) => {
  for (const column of columns) {
    if (column.is_only !== true) continue;
    const seen = new Set<string>();
    for (const row of rows) {
      const raw = row[column.name];
      if (isEmpty(raw)) continue;
      const value = String(raw);
      if (seen.has(value)) return { field: column.label, value };
      seen.add(value);
    }
  }
  return null;
};
