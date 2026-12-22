import { describe, expect, it, vi } from 'vitest';
import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import { buildResultRows } from '../resultRows';

vi.mock('@/app/cmdb/utils/common', () => ({
  getFieldItem: ({ value }: { value: unknown }) => Array.isArray(value) ? 'display' : value,
}));

const attr = (attr_id: string, attr_name: string, attr_type = 'str'): AttrFieldType => ({
  attr_id, attr_name, attr_type, is_required: false, editable: true, option: [],
});

describe('资产搜索结果', () => {
  it('按实例原始字段顺序展示，重名定义只取首项，没有属性名的实例名不显示', () => {
    const [row] = buildResultRows(
      [{ model_id: 'host', inst_name: 'hidden', b: 'found', a: 'absent', missing: 'absent' }],
      [attr('a', 'A'), attr('b', 'B'), attr('b', 'duplicate'), attr('inst_name', ''), attr('inst_name', 'name')],
      [],
      'found'
    );
    expect(row.inst_name).toBeUndefined();
    expect(row.fields.map((field) => field.label)).toEqual(['B', 'A']);
    expect(row.fields.map((field) => field.visible)).toEqual([true, false]);
  });

  it('列表固定展示实例名和组织，标签原值命中与展示文本高亮分别计算', () => {
    const [row] = buildResultRows(
      [{ model_id: 'host', inst_name: 'A', organization: [1], tags: ['env:prod'], note: 'prod' }],
      [attr('inst_name', 'name'), attr('organization', 'org'), attr('tags', 'tag', 'tag'), attr('note', 'note')],
      [],
      'prod'
    );
    expect(row.inst_name).toBe('A');
    expect(row.fields.every(({ visible }) => visible)).toBe(true);
    expect(row.fields.map(({ highlighted }) => highlighted)).toEqual([false, false, false, true]);
    expect(row.fields[2].tags).toEqual(['env:prod']);
  });
});
