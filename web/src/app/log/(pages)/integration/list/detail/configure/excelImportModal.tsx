'use client';

import { createExcelImportModal } from '@/components/collection-excel';
import { readSingleNode } from '@/components/collection-excel/workbook';

export type { ExcelImportModalRef } from '@/components/collection-excel';

export default createExcelImportModal({
  // 日志导入只接受当前应用可操作的组织，模板只使用列类型和必填约束。
  prepare({ title, columns, nodeList, pluginName }) {
    return {
      title,
      nodeList,
      pluginName,
      columns: columns.map(({ name, label, type, default_value, widget_props, required }) => ({
        name,
        label,
        type,
        default_value,
        widget_props,
        required,
      })),
    };
  },
  readNodes: readSingleNode,
  cellError({ required }, value, t) {
    const blank = value == null || value === '' || (Array.isArray(value) && !value.length);
    return required && blank ? t('common.required') : null;
  },
});
