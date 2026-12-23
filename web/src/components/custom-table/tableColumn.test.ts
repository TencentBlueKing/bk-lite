import { describe, expect, it } from 'vitest';
import { tableColumn } from './tableColumn';

describe('tableColumn', () => {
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
