import { areComparableValuesEqual, type AssetCountColumn, type AssetRow } from '@/utils/assetRows';

export const isPlaceholderAssetRow = (
  row: AssetRow,
  visibleColumns: AssetCountColumn[],
  placeholderRow: AssetRow = {}
): boolean => {
  if (!visibleColumns.length) return false;
  return visibleColumns.every((column) =>
    areComparableValuesEqual(row[column.name], placeholderRow[column.name])
  );
};

export const rowsAfterExcelImport = <T extends AssetRow>(
  existingRows: T[],
  importedRows: T[],
  visibleColumns: AssetCountColumn[],
  placeholderRow: AssetRow = {}
): T[] => {
  const keptRows = existingRows.filter(
    (row) => !isPlaceholderAssetRow(row, visibleColumns, placeholderRow)
  );
  return keptRows.concat(importedRows);
};
