import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { expect, it, vi } from 'vitest';
import { useCollectionRows } from '@/components/collection-rows/useCollectionRows';
import { mergeImportedAssetRows } from '../automaticAssetCount';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it('replaces the monitor placeholder on import and fills absent groups', () => {
  const columns = [
    { name: 'node_ids', label: 'Node', type: 'select', required: true },
    { name: 'host', label: 'Host', type: 'input', required: true }
  ];
  const initialRow = { node_ids: null, host: null, group_ids: ['group-1'], key: 'placeholder' };
  const filled = { node_ids: 'node-1', host: 'db.example', group_ids: ['group-1'], key: 'filled' };
  const { result } = renderHook(() => {
    const [rows, setRows] = useState<Record<string, unknown>[]>([initialRow, filled]);
    const batch = useCollectionRows({
      rows, setRows, rowKey: 'key', initialRow, columns,
      nodeList: [{ id: 'node-1', name: 'Agent' }], pluginName: 'Database', groupIds: ['group-1'],
      mergeImportedRows: (existing, imported) => mergeImportedAssetRows(existing, imported, columns, initialRow)
    });
    return { rows, importModalProps: batch.importModalProps };
  });
  act(() => result.current.importModalProps.onSuccess([{ node_ids: 'node-1', host: 'import.example' }]));
  expect(result.current.rows.map((row) => row.host)).toEqual(['db.example', 'import.example']);
  expect(result.current.rows[1].group_ids).toEqual(['group-1']);
  expect(result.current.rows[1].key).toBeTruthy();
});
