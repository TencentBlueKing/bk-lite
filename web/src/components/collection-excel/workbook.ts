import type { useTranslation } from '@/utils/i18n';
import { excelCellToText } from '@/utils/excelCellText';
import {
  EXCEL_TEMPLATE_DATA_END_ROW,
  addExcelOptionSheet,
  applyExcelListValidation,
  applyExcelRangeValidation,
  excelColumnLetter,
} from '@/utils/excelListDataValidation';
import ExcelJS from 'exceljs';

export type Translate = ReturnType<typeof useTranslation>['t'];
export type Row = Record<string, unknown>;
export interface Option { label: string; value: unknown; name?: string }
export interface Column {
  name: string;
  label: string;
  type: string;
  required?: boolean;
  default_value?: unknown;
  widget_props?: { mode?: string; options?: Option[]; min?: number; max?: number };
  rules?: {
    type: string;
    pattern?: string;
    message?: string;
    excel_formula?: string;
    warningOnly?: boolean;
  }[];
  is_only?: boolean;
}

export interface ImportConfig {
  title: string;
  columns: Column[];
  nodeList?: Option[];
  groupList?: Option[];
  pluginName?: string;
}

export const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const multiple = (col: Column) => col.widget_props?.mode === 'multiple' || col.type === 'group_select';
const groupLabel = (group: Option) => group.label || group.name;
const splitLabels = (text: string) => text.split(',').map((part) => part.trim());

function labelsFor(col: Column, nodes: Option[], groups: Option[]): string[] {
  if (col.type === 'select' && col.name === 'node_ids') return nodes.map((node) => node.label);
  if (col.type === 'group_select') return groups.map(groupLabel);
  return col.widget_props?.options?.map((item) => item.label) ?? [];
}

export type NodeReader = (text: string, nodes: Option[], multiple: boolean) => unknown;

export function readSingleNode(text: string, nodes: Option[]) {
  const match = nodes.find((node) => node.label === text);
  return match ? match.value : null;
}

function readCell(value: string, column: Column, config: ImportConfig, readNodes: NodeReader): unknown {
  const text = excelCellToText(value);
  if (!text) return column.default_value;
  if (column.type === 'select') {
    if (column.name === 'node_ids') return readNodes(text, config.nodeList ?? [], multiple(column));
    return multiple(column) ? splitLabels(text) : text;
  }
  if (column.type === 'group_select' && column.name === 'group_ids') {
    const labels = new Set(splitLabels(text));
    return (config.groupList ?? []).filter((g) => labels.has(groupLabel(g))).map((g) => g.value);
  }
  return column.type === 'inputNumber' ? Number(text) : text;
}

// null 表示无表头。合法的空模板返回空数组，保留上传成功但不可提交的状态。
export async function readWorkbook(
  buffer: ArrayBuffer,
  config: ImportConfig,
  readNodes: NodeReader,
  t: Translate,
): Promise<Row[] | null> {
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(buffer);
  const sheet = workbook.getWorksheet(t('monitor.integrations.dataTemplate')) || workbook.worksheets[0];
  if (!sheet || !sheet.getRow(1).cellCount) return null;

  const columns: Column[] = [];
  sheet.getRow(1).eachCell((cell) => {
    const label = excelCellToText(cell.value)
      .replace(/\s*\([^)]*\)\s*$/, '')
      .trim();
    columns.push(config.columns.find((col) => col.label === label));
  });
  const rows: Row[] = [];
  for (let i = 2; i <= sheet.rowCount; i++) {
    const values: string[] = [];
    sheet.getRow(i).eachCell({ includeEmpty: true }, (cell, index) => {
      values[index - 1] = excelCellToText(cell.value);
    });
    if (!values.some(Boolean)) continue;
    const row: Row = {};
    columns.forEach((col, index) => {
      if (col) row[col.name] = readCell(values[index], col, config, readNodes);
    });
    rows.push(row);
  }
  return rows;
}

export async function downloadTemplate(
  { columns, nodeList = [], groupList = [], pluginName }: ImportConfig,
  t: Translate,
) {
  const workbook = new ExcelJS.Workbook();
  const mainSheet = workbook.addWorksheet(t('monitor.integrations.dataTemplate'));
  // 设置表头（添加多选提示）
  const headers = columns.map((col) => {
    return multiple(col) ? `${col.label} (${t('monitor.integrations.multipleSupport')})` : col.label;
  });
  mainSheet.addRow(headers);
  // 预留一行空白数据行，Excel 打开即可填写，且 rowCount >= 2
  mainSheet.addRow(columns.map(() => ''));
  // 设置表头样式
  mainSheet.getRow(1).font = { bold: true };
  mainSheet.getRow(1).fill = {
    type: 'pattern',
    pattern: 'solid',
    fgColor: { argb: 'FFE0E0E0' },
  };
  columns.forEach((column, colIndex) => {
    const columnLetter = excelColumnLetter(colIndex);
    const range = `${columnLetter}2:${columnLetter}${EXCEL_TEMPLATE_DATA_END_ROW}`;
    const options = labelsFor(column, nodeList, groupList);
    mainSheet.getColumn(colIndex + 1).width = 25;
    if (options.length) {
      const sheetName = addExcelOptionSheet(
        workbook,
        column.label + t('monitor.integrations.optionsSuffix'),
        options,
      );

      applyExcelListValidation(mainSheet, colIndex, sheetName, options.length, {
        allowBlank: !column.required,
        // 多选列允许手写逗号分隔，关闭错误拦截以免 Office/WPS 拒收
        showErrorMessage: !multiple(column),
        errorTitle: t('monitor.integrations.inputError'),
        error: t('monitor.integrations.selectFromDropdown'),
        promptTitle: column.label,
        showInputMessage: true,
      });
      return;
    }
    if (column.required && column.type !== 'inputNumber' && !column.rules?.length) {
      applyExcelRangeValidation(mainSheet, range, {
        type: 'textLength',
        operator: 'greaterThan',
        allowBlank: false,
        formulae: [0],
        showErrorMessage: true,
        errorTitle: t('monitor.integrations.inputError'),
        error: t('common.required'),
        promptTitle: column.label,
        showInputMessage: true,
      });
      return;
    }
    if (column.type === 'inputNumber') {
      const min = column.widget_props?.min ?? 0;
      const max = column.widget_props?.max ?? 999999999;
      applyExcelRangeValidation(mainSheet, range, {
        type: 'whole',
        operator: 'between',
        allowBlank: !column.required,
        formulae: [min, max],
        showErrorMessage: true,
        errorTitle: t('monitor.integrations.inputError'),
        error: t('monitor.integrations.numberRangeError', '', {
          min,
          max,
        }),
        promptTitle: column.label,
        showInputMessage: true,
        prompt: t('monitor.integrations.numberRangeError', '', {
          min,
          max,
        }),
      });
      return;
    }
    if (column.rules && column.rules.length > 0) {
      const patternRule = column.rules.find((r) => r.type === 'pattern');
      if (patternRule && patternRule.excel_formula) {
        let excelFormula = patternRule.excel_formula.replace(/\{\{CELL\}\}/g, `${columnLetter}2`);
        if (column.required) {
          excelFormula = `AND(LEN(${columnLetter}2)>0,${excelFormula})`;
        } else {
          excelFormula = `OR(LEN(${columnLetter}2)=0,${excelFormula})`;
        }
        applyExcelRangeValidation(mainSheet, range, {
          type: 'custom',
          allowBlank: !column.required,
          formulae: [excelFormula],
          showErrorMessage: true,
          errorTitle: t('monitor.integrations.inputError'),
          error: patternRule.message || t('common.required'),
          promptTitle: column.label,
          showInputMessage: true,
        });
      }
    }
  });
  // 为 is_only 字段添加条件格式，高亮显示重复值
  columns.forEach((col, index) => {
    if (col.is_only === true) {
      const columnLetter = excelColumnLetter(index);
      const range = `${columnLetter}2:${columnLetter}${EXCEL_TEMPLATE_DATA_END_ROW}`;
      // 添加条件格式：检测重复值
      mainSheet.addConditionalFormatting({
        ref: range,
        rules: [
          {
            type: 'expression',
            priority: 1,
            formulae: [
              `COUNTIF($${columnLetter}$2:$${columnLetter}$${EXCEL_TEMPLATE_DATA_END_ROW},${columnLetter}2)>1`,
            ],
            style: {
              fill: {
                type: 'pattern',
                pattern: 'solid',
                bgColor: { argb: 'FFFFC7CE' }, // 浅红色背景
              },
              font: {
                color: { argb: 'FF9C0006' }, // 深红色文字
              },
            },
          },
        ],
      });
      // 为表头添加注释提示
      const headerCell = mainSheet.getCell(`${columnLetter}1`);
      headerCell.note = {
        texts: [
          {
            font: { size: 10, name: 'Arial' },
            text: t('monitor.integrations.uniqueFieldTip'),
          },
        ],
        margins: {
          insetmode: 'auto',
          inset: [0.13, 0.13, 0.25, 0.25],
        },
      };
    }
  });
  // 生成文件并下载
  const buffer = await workbook.xlsx.writeBuffer();
  const blob = new Blob([buffer], {
    type: XLSX_MIME,
  });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  const templateName = t('monitor.integrations.importTemplate');
  link.download = pluginName ? `${pluginName}_${templateName}.xlsx` : `${templateName}.xlsx`;
  link.click();
  window.URL.revokeObjectURL(url);
}
