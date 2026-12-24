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

  it('keeps the same width, callback and key order for rendered cells', () => {
    const render = (value: string, row: { id: number }) => row.id + value;
    const column = tableColumn('name', 'Name', { width: 120, render });
    const record = recordColumn('name', 'Name', { width: '25%', render });
    expectTypeOf(column.width).toEqualTypeOf<number>();
    expectTypeOf(column.dataIndex).toEqualTypeOf<string>();
    expectTypeOf(record.width).toEqualTypeOf<string>();
    expectTypeOf(record.dataIndex).toEqualTypeOf<'name'>();
    expectTypeOf(record.render).toEqualTypeOf<typeof render>();
    expect(column.render).toBe(render);
    expect(column.width).toBe(120);
    expect(record.width).toBe('25%');
    expect(Object.keys(record)).toEqual(['title', 'dataIndex', 'key', 'width', 'render']);
    expect(record.render).toBe(render);
    expect(record.render('a', { id: 2 })).toBe('2a');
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
