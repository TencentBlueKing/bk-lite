import { describe, expect, it } from 'vitest';
import { findDuplicateCollectionValue, validateCollectionCell } from '../tableValidation';

const t = (key: string) => key;
const column = { name: 'ip', label: '地址', required: true, is_only: true };

describe('监控接入表格', () => {
  it('0 和 false 不是空值，线上必填字段还要拒绝全空白', () => {
    for (const value of [false, 0]) {
      expect(validateCollectionCell(column, value, t).error).toBeNull();
    }
    for (const value of [null, undefined, '', '  ', []]) {
      expect(validateCollectionCell(column, value, t).error).toBe('common.required');
    }
  });

  it('编辑保留首条警告和首条错误，Excel 碰到警告也会终止', () => {
    const rules = [
      { type: 'pattern', pattern: '^a', warningOnly: true, message: '前缀' },
      { type: 'pattern', pattern: 'b', warningOnly: true, message: '中间' },
      { type: 'pattern', pattern: 'c$', message: '后缀' }
    ];
    expect(validateCollectionCell({ ...column, rules }, 'x', t)).toEqual({
      error: '后缀',
      warning: '前缀'
    });
    expect(validateCollectionCell({ ...column, rules }, 'x', t, 'excel')).toEqual({
      error: '前缀',
      warning: null
    });
  });

  it('Excel 富文本先取显示值再匹配', () => {
    const value = { richText: [{ text: 'a' }, { text: 'b' }] };
    const rules = [{ type: 'pattern', pattern: '^ab$' }];
    expect(validateCollectionCell({ ...column, rules }, value, t, 'excel').error).toBeNull();
  });

  it('按列顺序查重，跳过空值，字符串和数字表示相同的键会冲突', () => {
    const columns = [column, { ...column, name: 'host', label: '主机' }];
    const rows = [{ ip: null, host: 'a' }, { ip: '', host: 'a' }, { ip: 0 }, { ip: '0' }];
    expect(findDuplicateCollectionValue(columns, rows)).toEqual({ field: '地址', value: '0' });
    expect(findDuplicateCollectionValue([column], rows.slice(0, 2))).toBeNull();
  });
});
