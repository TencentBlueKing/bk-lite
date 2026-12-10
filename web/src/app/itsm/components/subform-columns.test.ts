import { expect, it } from 'vitest';
import { subformColumns } from './subform-columns';

it('默认子表列名使用调用方提供的翻译', () => {
  const translations: Record<string, string> = {
    'itsm.design.jobSettings.defaultColumnName': 'Name',
    'itsm.design.jobSettings.defaultColumnQuantity': 'Quantity',
  };
  expect(subformColumns({ key: 'table', label: 'Table', type: 'table' }, id => translations[id] || id)).toEqual([
    { key: 'name', label: 'Name', type: 'input' },
    { key: 'quantity', label: 'Quantity', type: 'number' },
  ]);
});
