import ExcelJS from 'exceljs';
import { describe, expect, it } from 'vitest';
import { readSingleNode, readWorkbook, type ImportConfig } from '../workbook';

const config: ImportConfig = {
  title: '批量导入',
  columns: [
    { type: 'input', name: 'host', label: '主机名' },
    { type: 'select', name: 'node_ids', label: '节点' },
    { type: 'group_select', name: 'group_ids', label: '组织' },
    { type: 'inputNumber', name: 'port', label: '端口', default_value: 22 },
  ],
  groupList: [{ label: '父/子', value: 2 }, { label: '父', value: 1 }],
  nodeList: [{ label: 'A', value: 7 }],
};

async function read(rows: ExcelJS.CellValue[][]) {
  const book = new ExcelJS.Workbook();
  book.addWorksheet('选项').addRow(['不要读取']);
  book.addWorksheet('数据模板').addRows(rows);
  return readWorkbook(await book.xlsx.writeBuffer(), config, readSingleNode, () => '数据模板');
}

describe('采集 Excel 导入', () => {
  const headers = ['主机名', '节点', '组织 (逗号分隔)', '端口'];

  it('区分缺失表头、只有表头和空行', async () => {
    expect(await read([])).toBeNull();
    expect(await read([headers])).toEqual([]);
    expect(await read([headers, ['', '  ']])).toEqual([]);
  });

  it('保留超链接与富文本，按组织选项顺序返回 ID，空单元格应用默认值', async () => {
    const rows = await read([
      headers,
      [{ text: 'example', hyperlink: 'https://example.org' }, 'A', '父, 父/子'],
      [{ richText: [{ text: 'abc' }, { text: '123' }] }, 'A, B', '子', { formula: '22+1', result: 23 }],
    ]);
    expect(rows).toEqual([
      { host: 'example', node_ids: 7, group_ids: [2, 1], port: 22 },
      { host: 'abc123', node_ids: null, group_ids: [], port: 23 },
    ]);
  });
});
