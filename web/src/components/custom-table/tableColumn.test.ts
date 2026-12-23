import { describe, expect, expectTypeOf, it } from 'vitest';
import { recordColumn, tableColumn } from './tableColumn';

describe('tableColumn', () => {
  it('preserves a record field without narrowing ordinary columns', () => {
    const record = recordColumn('name', 'Name', { width: 120 });
    const column = tableColumn('name', 'Name', { width: 120 });
    expectTypeOf(record.dataIndex).toEqualTypeOf<'name'>();
    expectTypeOf(record.key).toEqualTypeOf<string>();
    expectTypeOf(column.dataIndex).toEqualTypeOf<string>();
    expect(Object.keys(record)).toEqual(['title', 'dataIndex', 'key', 'width']);
    expect(record).toEqual(column);
  });

  it('keeps table field order and options', () => {
    const render = (value: string) => value.toUpperCase();
    expect(tableColumn('name', 'Name', { width: 120, render })).toEqual({
      title: 'Name',
      dataIndex: 'name',
      key: 'name',
      width: 120,
      render
    });
    expect(Object.keys(tableColumn('name', 'Name', { width: 120, render }))).toEqual([
      'title', 'dataIndex', 'key', 'width', 'render'
    ]);
    expect(tableColumn('name', 'Name', { render }).render).toBe(render);
    expect(tableColumn('id', 'ID')).toEqual({ title: 'ID', dataIndex: 'id', key: 'id' });
  });
});
