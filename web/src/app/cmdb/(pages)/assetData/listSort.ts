export const SORTABLE_ATTR_TYPES = new Set(['int', 'float', 'time', 'bool', 'str']);

export const isSortableAttrType = (attrType?: string) => SORTABLE_ATTR_TYPES.has(attrType || '');

interface ColumnSorter {
  columnKey?: unknown;
  field?: unknown;
  order?: 'ascend' | 'descend' | null;
}

export const readColumnSortOrder = (
  sorter?: ColumnSorter | readonly ColumnSorter[] | null,
) => {
  const current = Array.isArray(sorter) ? sorter[0] : sorter;
  if (!current?.order) return '';
  const field = String(current.columnKey || current.field || '');
  if (!field) return '';
  return current.order === 'descend' ? `-${field}` : field;
};

export const columnSortOrder = (order: string, columnKey: string) => {
  const descending = order.startsWith('-');
  const field = descending ? order.slice(1) : order;
  if (!field || field !== columnKey) return null;
  return descending ? 'descend' : 'ascend';
};
