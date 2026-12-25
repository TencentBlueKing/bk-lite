import type { ResponseFieldDefinition } from '@/app/ops-analysis/types/dataSource';
import type { TableColumnConfigItem } from '@/app/ops-analysis/types/dashBoard';

export type DisplayColumnRow = TableColumnConfigItem & {
  id: string;
  isDefault?: boolean;
};

export const isDisplayableDefaultField = (key: string): boolean => {
  const normalized = (key || '').trim();
  return Boolean(normalized) && !normalized.startsWith('_');
};

const defaultColumn = (key: string, title: string, order: number, source: 'schema' | 'detected'): DisplayColumnRow => ({
  id: `column_${source}_${Date.now()}_${order}`,
  key,
  title: title || key,
  visible: true,
  order,
  isDefault: true,
});

export const buildDisplayColumnsFromSchema = (
  fields: ResponseFieldDefinition[],
): DisplayColumnRow[] => (fields || [])
  .filter((field) => isDisplayableDefaultField(field.key))
  .map((field, index) => defaultColumn(field.key, field.title || field.key, index, 'schema'));

/** 自定义标题优先，其次是字段定义，最后才用探测结果。隐藏字段可恢复标题，但不自动勾选。 */
export const restoreDisplayColumns = (
  stored: TableColumnConfigItem[],
  schema: ResponseFieldDefinition[],
  probed: DisplayColumnRow[],
): DisplayColumnRow[] => {
  const titles = new Map(schema.filter(field => field.key).map(field => [field.key, field.title || field.key]));
  const defaults = new Set([...titles.keys()].filter(isDisplayableDefaultField));
  for (const { key, title } of probed) {
    defaults.add(key);
    if (key && !titles.has(key)) titles.set(key, title || key);
  }
  return stored.map((column, index) => ({
    ...column,
    id: `column_${index}_${Date.now()}`,
    title: column.title && column.title !== column.key
      ? column.title
      : titles.get(column.key) || column.title || column.key,
    isDefault: defaults.has(column.key),
  }));
};

/**
 * Extract the first record from source data for field detection
 * Handles multiple data structures: table format {items: [...]} and chart format [...]
 */
export const extractFirstRecordFromSourceData = (
  sourceData: any,
): Record<string, unknown> | null => {
  if (!sourceData) return null;

  if (
    typeof sourceData === 'object' &&
    !Array.isArray(sourceData) &&
    Array.isArray(sourceData.items)
  ) {
    const first = sourceData.items.find(
      (item: any) => item && typeof item === 'object',
    );
    return first || null;
  }

  if (Array.isArray(sourceData)) {
    const first = sourceData.find(
      (item: any) => item && typeof item === 'object',
    );
    return first || null;
  }

  return null;
};

/**
 * Merge detected field keys with schema definitions to build display columns
 */
export const mergeDetectedFieldsWithSchema = (
  detectedFieldKeys: string[],
  schemaFields: ResponseFieldDefinition[],
): DisplayColumnRow[] => {
  const schemaTitleMap = new Map(
    (schemaFields || []).map((field) => [field.key, field.title || field.key]),
  );

  return detectedFieldKeys
    .filter((key) => isDisplayableDefaultField(key))
    .map((key, index) => defaultColumn(key, schemaTitleMap.get(key) || key, index, 'detected'));
};

/**
 * Create a new default display column
 */
export const createDefaultDisplayColumn = (
  currentLength: number,
): DisplayColumnRow => ({
  id: `column_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
  key: '',
  title: '',
  visible: true,
  order: currentLength,
  isDefault: false,
});
