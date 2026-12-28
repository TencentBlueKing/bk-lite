import {
  areComparableValuesEqual,
  getRelevantAssetColumns,
  hasAssetValue,
  type AssetCountColumn,
  type AssetRow,
} from '@/utils/assetRows';

/** 仍为初始化默认值/空值的占位行，导入时应剔除，避免空行压在导入数据上方。 */
export const isPlaceholderAssetRow = (
  row: AssetRow,
  visibleColumns: AssetCountColumn[],
  placeholderRow: AssetRow = {}
): boolean => {
  if (!visibleColumns.length) return true;

  const relevantColumns = getRelevantAssetColumns(visibleColumns);
  return relevantColumns.every(
    (column) =>
      !hasAssetValue(row[column.name]) ||
      areComparableValuesEqual(row[column.name], placeholderRow[column.name])
  );
};

/** 保留已填写行，去掉空占位行后追加导入数据。 */
export const mergeImportedAssetRows = <T extends AssetRow>(
  existingRows: T[],
  importedRows: T[],
  visibleColumns: AssetCountColumn[],
  placeholderRow: AssetRow = {}
): T[] => {
  const retainedRows = existingRows.filter(
    (row) => !isPlaceholderAssetRow(row, visibleColumns, placeholderRow)
  );
  return [...retainedRows, ...importedRows];
};
