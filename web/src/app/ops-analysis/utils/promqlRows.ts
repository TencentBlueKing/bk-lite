export interface PromqlRow {
  legend: string;
  query: string;
}

const rowFromItem = (item: unknown): PromqlRow | undefined => {
  if (!item || typeof item !== 'object' || !('query' in item)) {
    return undefined;
  }
  return {
    legend: String((item as { legend?: unknown }).legend ?? ''),
    query: String((item as { query?: unknown }).query ?? ''),
  };
};

/** 编辑器始终至少一行。字符串是没有图例的一行。 */
export const editorPromqlRows = (value: unknown): PromqlRow[] => {
  if (typeof value === 'string') {
    return [{ legend: '', query: value }];
  }
  if (Array.isArray(value)) {
    const rows = value.flatMap((item) => {
      const row = rowFromItem(item);
      return row ? [row] : [];
    });
    if (rows.length) {
      return rows;
    }
  }
  return [{ legend: '', query: '' }];
};

/** 在现有语句后加一条空查询。 */
export const appendPromqlQuery = (value: unknown): PromqlRow[] => [
  ...editorPromqlRows(value),
  { legend: '', query: '' },
];

const filledRows = (value: unknown): PromqlRow[] => (
  editorPromqlRows(value).flatMap((row) => {
    const query = row.query.trim();
    if (!query) {
      return [];
    }
    return [{ legend: row.legend.trim(), query }];
  })
);

export const isPromqlRowList = (value: unknown): boolean => (
  Array.isArray(value) && value.some((item) => Boolean(rowFromItem(item)))
);

/** 发给接口的 query。没图例的一条仍是字符串，有图例或两条以上是数组。 */
export const promqlRequestValue = (value: unknown): string | PromqlRow[] | undefined => {
  if (typeof value === 'string') {
    const query = value.trim();
    return query || undefined;
  }
  if (!isPromqlRowList(value)) {
    return undefined;
  }
  const filled = filledRows(value);
  if (!filled.length) {
    return undefined;
  }
  if (filled.length === 1 && !filled[0].legend) {
    return filled[0].query;
  }
  return filled;
};
