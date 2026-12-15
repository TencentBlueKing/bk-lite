import { describe, expect, it } from 'vitest';

import { getAssetColumns } from '@/app/cmdb/utils/common';
import { columnSortOrder, readColumnSortOrder } from '../listSort';

describe('asset list sort', () => {
  it('turns a column click into the search order field', () => {
    expect(readColumnSortOrder({ columnKey: 'boot_at', order: 'descend' })).toBe('-boot_at');
    expect(readColumnSortOrder({ columnKey: 'cores', order: 'ascend' })).toBe('cores');
    expect(readColumnSortOrder({ columnKey: 'enabled', order: null })).toBe('');
    expect(columnSortOrder('-boot_at', 'boot_at')).toBe('descend');
    expect(columnSortOrder('cores', 'boot_at')).toBeNull();
  });

  it('enables server sort for time, number, boolean, and string columns', () => {
    const columns = getAssetColumns({
      sortable: true,
      attrList: [
        { attr_id: 'inst_name', attr_name: '名称', attr_type: 'str' },
        { attr_id: 'cores', attr_name: '核数', attr_type: 'int' },
        { attr_id: 'ratio', attr_name: '比率', attr_type: 'float' },
        { attr_id: 'boot_at', attr_name: '时间', attr_type: 'time' },
        { attr_id: 'enabled', attr_name: '启用', attr_type: 'bool' },
        { attr_id: 'owner', attr_name: '组织', attr_type: 'organization' },
      ] as never,
    });
    const sorterOf = (key: string) => columns.find((column) => column.key === key)?.sorter;

    expect(typeof sorterOf('inst_name')).toBe('function');
    expect(sorterOf('owner')).toBeUndefined();
    expect(typeof sorterOf('cores')).toBe('function');
    expect(typeof sorterOf('ratio')).toBe('function');
    expect(typeof sorterOf('boot_at')).toBe('function');
    expect(typeof sorterOf('enabled')).toBe('function');
    expect((sorterOf('cores') as () => number)()).toBe(0);
  });
});
