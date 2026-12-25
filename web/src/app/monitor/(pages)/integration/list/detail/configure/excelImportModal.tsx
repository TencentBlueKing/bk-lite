'use client';

import { createExcelImportModal } from '@/components/collection-excel';
import { readSingleNode } from '@/components/collection-excel/workbook';
import {
  findDuplicateCollectionValue,
  validateCollectionCell,
} from '@/app/monitor/hooks/integration/tableValidation';

export type { ExcelImportModalRef } from '@/components/collection-excel';

export default createExcelImportModal({
  readNodes(text, nodes, multiple) {
    if (!multiple) return readSingleNode(text, nodes);
    const labels = new Set(text.split(',').map((part) => part.trim()));
    const ids = nodes.filter((node) => labels.has(node.label)).map((node) => node.value);
    return ids.length ? ids : null;
  },
  cellError: (column, value, t) => validateCollectionCell(column, value, t, 'excel').error,
  rowsError(columns, rows, t) {
    const duplicate = findDuplicateCollectionValue(columns, rows);
    if (!duplicate) return null;
    return t('monitor.integrations.duplicateFieldError', '', {
      field: duplicate.field || '',
      value: duplicate.value || '',
    });
  },
});
