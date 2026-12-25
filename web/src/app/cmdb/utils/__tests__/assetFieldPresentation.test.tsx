import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import { getAssetColumns, getFieldItem } from '../common';

const field = (type: string, option: AttrFieldType['option'] = {}): AttrFieldType => ({
  attr_id: 'sample', attr_name: 'Sample', attr_type: type, option,
  is_required: false, editable: true,
});

function cellText(item: AttrFieldType, value: unknown) {
  const [column] = getAssetColumns({ attrList: [item] });
  return renderToStaticMarkup(column.render!(undefined, { sample: value }));
}

it('keeps enum order and the distinct list and detail separators', () => {
  const item = field('enum', [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }]);
  const value = ['b', 'missing', 'a'];
  expect(cellText(item, value)).toBe('B, A');
  expect(getFieldItem({ fieldItem: item, value, isEdit: false })).toBe('B，A');
  expect(cellText(item, ['missing'])).toBe('--');
});

it('masks password cells and prevents sorting uploaded files', () => {
  expect(cellText(field('pwd'), 'sample')).toBe('***');
  const files = getAssetColumns({ attrList: [field('image'), field('attachment')], sortable: true });
  expect(files.map(column => column.sorter)).toEqual([false, false]);
});

it('renders date ranges and formats a single date in detail mode', () => {
  const item = field('time', { display_format: 'date' });
  const start = '2026-01-01 08:00:00';
  expect(cellText(item, [start, '2026-01-04 23:59:00'])).toBe('2026-01-01 - 2026-01-04');
  expect(getFieldItem({ fieldItem: item, value: start, isEdit: false })).toBe('2026-01-01');
});

it('copies table columns in configured order and preserves zero', () => {
  const item = field('table', [
    { column_id: 'a', column_name: 'A', column_type: 'number', order: 2 },
    { column_id: 'b', column_name: 'B', column_type: 'str', order: 1 },
  ]);
  const text = getFieldItem({
    fieldItem: item, isEdit: false, hideUserAvatar: true,
    value: '[{"a":0,"b":"example"},{"b":"second"}]',
  });
  expect(text).toBe('B\tA\nexample\t0\nsecond\t--');
});
