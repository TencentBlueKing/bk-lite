import type {
  ChangeRecordAttribute,
  TableCellDiff,
  TableColumn,
  TableFieldDiff,
  TableRowDiff,
  TableRowDiffStatus,
} from './changeRecordTypes';

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const stableSerialize = (value: unknown): string => {
  if (Array.isArray(value)) {
    return `[${value.map(stableSerialize).join(',')}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${stableSerialize(value[key])}`)
      .join(',')}}`;
  }
  return JSON.stringify(value) ?? String(value);
};

const isEmptyTableCell = (value: unknown): boolean =>
  value === undefined || value === null || value === '';

const normalizeTableCellForComparison = (value: unknown): unknown =>
  isEmptyTableCell(value) ? '' : value;

const normalizeTableRowForComparison = (
  row: Record<string, unknown>
): Record<string, unknown> =>
  Object.fromEntries(
    Object.entries(row)
      .filter(([, value]) => !isEmptyTableCell(value))
  );

const tableCellValuesEqual = (left: unknown, right: unknown): boolean =>
  stableSerialize(normalizeTableCellForComparison(left)) ===
  stableSerialize(normalizeTableCellForComparison(right));

const tableRowSignature = (row: Record<string, unknown>): string =>
  stableSerialize(normalizeTableRowForComparison(row));

type TableRow = Record<string, unknown>;

const decodeTableValue = (value: unknown): unknown => {
  if (typeof value !== 'string') return value;
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
};

const isTable = (value: unknown): value is TableRow[] =>
  Array.isArray(value) && value.every(isRecord);

const getTableColumns = (attribute: ChangeRecordAttribute): TableColumn[] => {
  if (!Array.isArray(attribute.option)) return [];
  return attribute.option
    .filter((column): column is TableColumn =>
      isRecord(column) && typeof column.column_id === 'string'
    )
    .sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
};

// 字段已删除且没有历史定义时，仅从对象数组推断旧表格，单个对象仍按标量展示。
const inferColumns = (values: unknown[]): TableColumn[] | undefined => {
  const ids = new Set<string>();
  for (const rows of values) {
    if (!isTable(rows)) continue;
    for (const row of rows) Object.keys(row).forEach((id) => ids.add(id));
  }
  if (!ids.size) return undefined;
  return Array.from(ids, (column_id) => ({ column_id }));
};

const formatNestedValue = (value: unknown): string => {
  if (isEmptyTableCell(value)) return '--';
  return typeof value === 'object' ? stableSerialize(value) : String(value);
};

const formatRow = (row: unknown, columns: TableColumn[]): string => {
  if (!isRecord(row) || !columns.length) return formatNestedValue(row);
  return columns.map(({ column_id, column_name }) =>
    `${column_name || column_id}：${formatNestedValue(row[column_id])}`
  ).join('；');
};

const describeValue = (raw: unknown, decoded: unknown, columns?: TableColumn[]) => {
  if (!columns) {
    return {
      text: formatNestedValue(raw),
      signature: stableSerialize(isEmptyTableCell(raw) ? null : raw),
      rows: null,
    };
  }

  const rows = Array.isArray(decoded) ? decoded : isRecord(decoded) ? [decoded] : null;
  const normalized = rows?.length ? rows.map((row) =>
    isRecord(row) ? normalizeTableRowForComparison(row) : normalizeTableCellForComparison(row)
  ) : null;
  return {
    text: rows
      ? rows.map((row) => formatRow(row, columns)).join('\n') || '--'
      : formatNestedValue(raw),
    signature: stableSerialize(normalized),
    rows: isEmptyTableCell(raw) ? [] : isTable(rows) ? rows : null,
  };
};

interface RowAlignment {
  leftIndex?: number;
  rightIndex?: number;
  ambiguous?: boolean;
  moved?: boolean;
}

const rowsEqual = (
  left: Record<string, unknown>,
  right: Record<string, unknown>
) => tableRowSignature(left) === tableRowSignature(right);

const alignPureReorder = (
  leftRows: Record<string, unknown>[],
  rightRows: Record<string, unknown>[]
): RowAlignment[] | null => {
  if (leftRows.length !== rightRows.length || leftRows.length < 2) return null;
  const leftIndexByValue = new Map<string, number>();
  for (let index = 0; index < leftRows.length; index += 1) {
    const value = tableRowSignature(leftRows[index]);
    if (leftIndexByValue.has(value)) return null;
    leftIndexByValue.set(value, index);
  }
  const rightValues = rightRows.map(tableRowSignature);
  if (new Set(rightValues).size !== rightValues.length) return null;
  if (rightValues.some((value) => !leftIndexByValue.has(value))) return null;
  const alignments = rightValues.map((value, rightIndex) => ({
    leftIndex: leftIndexByValue.get(value),
    rightIndex,
    moved: leftIndexByValue.get(value) !== rightIndex,
  }));
  return alignments.some(({ leftIndex, rightIndex }) => leftIndex !== rightIndex)
    ? alignments
    : null;
};

const alignRowsByPosition = (
  leftRows: Record<string, unknown>[],
  rightRows: Record<string, unknown>[]
): RowAlignment[] => {
  const reordered = alignPureReorder(leftRows, rightRows);
  if (reordered) return reordered;

  if (leftRows.length === rightRows.length) {
    return leftRows.map((_, index) => ({
      leftIndex: index,
      rightIndex: index,
    }));
  }

  let prefixLength = 0;
  while (
    prefixLength < leftRows.length &&
    prefixLength < rightRows.length &&
    rowsEqual(leftRows[prefixLength], rightRows[prefixLength])
  ) {
    prefixLength += 1;
  }

  let suffixLength = 0;
  while (
    suffixLength < leftRows.length - prefixLength &&
    suffixLength < rightRows.length - prefixLength &&
    rowsEqual(
      leftRows[leftRows.length - suffixLength - 1],
      rightRows[rightRows.length - suffixLength - 1]
    )
  ) {
    suffixLength += 1;
  }

  const alignments: RowAlignment[] = Array.from(
    { length: prefixLength },
    (_, index) => ({ leftIndex: index, rightIndex: index })
  );
  const leftMiddleLength = leftRows.length - prefixLength - suffixLength;
  const rightMiddleLength = rightRows.length - prefixLength - suffixLength;
  const middleLength = Math.max(leftMiddleLength, rightMiddleLength);
  const ambiguous = leftMiddleLength > 1 && rightMiddleLength > 1;
  for (let offset = 0; offset < middleLength; offset += 1) {
    alignments.push({
      leftIndex:
        offset < leftMiddleLength ? prefixLength + offset : undefined,
      rightIndex:
        offset < rightMiddleLength ? prefixLength + offset : undefined,
      ambiguous,
    });
  }
  for (let offset = suffixLength; offset > 0; offset -= 1) {
    alignments.push({
      leftIndex: leftRows.length - offset,
      rightIndex: rightRows.length - offset,
    });
  }
  return alignments;
};

interface RowMatch {
  key: string;
  beforeIndex?: number;
  afterIndex?: number;
  currentIndex?: number;
  ambiguous?: boolean;
  moved?: boolean;
}

type Alignment = Pick<TableFieldDiff, 'matchMode' | 'rowKeyColumnId' | 'fallbackReason'> & {
  matches: RowMatch[];
};

const alignByPosition = (
  before: TableRow[],
  after: TableRow[],
  current: TableRow[],
  fallbackReason?: TableFieldDiff['fallbackReason']
): Alignment => {
  const currentByAfter = new Map<number, number>();
  const currentOnly: RowMatch[] = [];
  for (const { leftIndex, rightIndex } of alignRowsByPosition(after, current)) {
    if (rightIndex === undefined) continue;
    if (leftIndex === undefined) {
      currentOnly.push({ key: `current-only:${rightIndex}`, currentIndex: rightIndex });
    } else {
      currentByAfter.set(leftIndex, rightIndex);
    }
  }

  const matches = alignRowsByPosition(before, after).map((pair, index) => ({
    key: `position:${index}`,
    beforeIndex: pair.leftIndex,
    afterIndex: pair.rightIndex,
    currentIndex: pair.rightIndex === undefined ? undefined : currentByAfter.get(pair.rightIndex),
    ambiguous: pair.ambiguous,
    moved: pair.moved,
  }));
  const ambiguous = matches.some((pair) => pair.ambiguous);
  return {
    matchMode: ambiguous ? 'row-level' : 'position',
    fallbackReason: fallbackReason ?? (ambiguous ? 'ambiguous-rows' : undefined),
    matches: [...matches, ...currentOnly],
  };
};

const normalizeRowKey = (
  value: unknown,
  column: TableColumn
): string | null => {
  if (value === undefined || value === null || value === '') return null;
  if (column.column_type === 'number') {
    const numberValue = Number(value);
    return Number.isFinite(numberValue) ? `number:${numberValue}` : null;
  }
  const stringValue = String(value).trim();
  return stringValue ? `string:${stringValue}` : null;
};

const indexTableRows = (rows: TableRow[], column: TableColumn) => {
  const indexed = new Map<string, number>();
  for (let i = 0; i < rows.length; i += 1) {
    const key = normalizeRowKey(rows[i][column.column_id], column);
    if (key === null) return 'missing-row-key' as const;
    if (indexed.has(key)) return 'duplicate-row-key' as const;
    indexed.set(key, i);
  }
  return indexed;
};

const alignByRowKey = (
  before: TableRow[],
  after: TableRow[],
  current: TableRow[],
  column: TableColumn
): Alignment => {
  const beforeIndex = indexTableRows(before, column);
  const afterIndex = indexTableRows(after, column);
  const currentIndex = indexTableRows(current, column);
  if (typeof beforeIndex === 'string') return alignByPosition(before, after, current, beforeIndex);
  if (typeof afterIndex === 'string') return alignByPosition(before, after, current, afterIndex);
  if (typeof currentIndex === 'string') return alignByPosition(before, after, current, currentIndex);

  const keys = new Set([...afterIndex.keys(), ...beforeIndex.keys(), ...currentIndex.keys()]);
  return {
    matchMode: 'row-key',
    rowKeyColumnId: column.column_id,
    matches: Array.from(keys, (key) => ({
      key: `row-key:${key}`,
      beforeIndex: beforeIndex.get(key),
      afterIndex: afterIndex.get(key),
      currentIndex: currentIndex.get(key),
      moved: beforeIndex.get(key) !== afterIndex.get(key),
    })),
  };
};

const rowStatus = (match: RowMatch, cells: TableCellDiff[]): TableRowDiffStatus => {
  if (match.ambiguous) return 'ambiguous';
  if (match.beforeIndex === undefined && match.afterIndex !== undefined) return 'added';
  if (match.beforeIndex !== undefined && match.afterIndex === undefined) return 'removed';
  if (cells.some((cell) => cell.changed)) return 'modified';
  return match.moved ? 'moved' : 'unchanged';
};

const buildTableDiff = (
  before: TableRow[],
  after: TableRow[],
  current: TableRow[],
  columns: TableColumn[]
): TableFieldDiff => {
  const rowKey = columns.find((column) => column.is_row_key === true);
  const { matches, ...mode } = rowKey
    ? alignByRowKey(before, after, current, rowKey)
    : alignByPosition(before, after, current);

  const summary = { addedRows: 0, removedRows: 0, modifiedRows: 0, changedCells: 0 };
  const rows = matches.map((match): TableRowDiff => {
    const { key, beforeIndex, afterIndex, currentIndex } = match;
    const beforeRow = beforeIndex === undefined ? undefined : before[beforeIndex];
    const afterRow = afterIndex === undefined ? undefined : after[afterIndex];
    const currentRow = currentIndex === undefined ? undefined : current[currentIndex];
    // 仅当前态存在的行在位置匹配模式下整行标为差异，含空单元格。
    const currentOnly = mode.matchMode !== 'row-key' && !beforeRow && !afterRow;
    const cells = columns.map(({ column_id, column_name }): TableCellDiff => {
      const oldValue = beforeRow?.[column_id];
      const newValue = afterRow?.[column_id];
      const currentValue = currentRow?.[column_id];
      const changed = !tableCellValuesEqual(oldValue, newValue);
      if (changed) summary.changedCells += 1;
      return {
        columnId: column_id,
        columnName: column_name || column_id,
        before: formatNestedValue(oldValue),
        after: formatNestedValue(newValue),
        current: formatNestedValue(currentValue),
        changed,
        currentDiff: currentOnly || !tableCellValuesEqual(newValue, currentValue),
      };
    });
    const status = rowStatus(match, cells);
    if (status === 'added') summary.addedRows += 1;
    if (status === 'removed') summary.removedRows += 1;
    if (status === 'modified') summary.modifiedRows += 1;
    return { key, beforeIndex, afterIndex, currentIndex, status, cells };
  });

  return { ...mode, rows, summary };
};

export const compareFieldValues = (
  beforeValue: unknown,
  afterValue: unknown,
  currentValue: unknown,
  attribute?: ChangeRecordAttribute
) => {
  const raw = [beforeValue, afterValue, currentValue];
  const decoded = !attribute || attribute.attr_type === 'table' ? raw.map(decodeTableValue) : [];
  const columns = !attribute
    ? inferColumns(decoded)
    : attribute.attr_type === 'table' ? getTableColumns(attribute) : undefined;
  const [before, after, current] = raw.map((value, index) =>
    describeValue(value, decoded[index], columns)
  );
  const table = columns?.length && before.rows && after.rows && current.rows
    ? buildTableDiff(before.rows, after.rows, current.rows, columns)
    : undefined;

  return {
    before: before.text,
    after: after.text,
    current: current.text,
    changed: before.signature !== after.signature,
    currentDiff: after.signature !== current.signature,
    table,
  };
};
