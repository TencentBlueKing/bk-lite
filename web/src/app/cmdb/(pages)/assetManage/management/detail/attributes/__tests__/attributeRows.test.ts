import { expect, it } from 'vitest';
import { attributeRows, groupAttributes } from '../attributeRows';

const attr = (id: string, isOnly = false) => ({
  attr_id: id, attr_name: `Label ${id}`, attr_type: 'str',
  is_only: isOnly, editable: true, is_required: false,
});
const groups = [
  { id: 10, attrs: [attr('a', true), attr('b'), attr('c', true)] },
  { id: 20, attrs: [attr('d'), attr('e')] },
  { id: 30 },
];

it('gives joint uniqueness priority over an individual rule and legacy flags in either order', () => {
  const rules = [['a'], ['a', 'b'], ['b'], ['d'], []].map(field_ids => ({ field_ids }));
  for (const ordered of [rules, [...rules].reverse()]) {
    const rows = attributeRows(groups, ordered);
    expect(rows.map(row => row.unique_display_type)).toEqual(['joint', 'joint', 'single', 'single', 'none']);
  }
});

it('preserves the row order and empty groups when filtering by name or id', () => {
  const rows = attributeRows(groups, []);
  const all = groupAttributes(groups, rows, '');
  expect(all['10'].map(row => row.attr_id)).toEqual(['a', 'b', 'c']);
  expect(groupAttributes(groups, rows, 'lAbEl D')).toEqual({ 10: [], 20: [rows[3]], 30: [] });
});
