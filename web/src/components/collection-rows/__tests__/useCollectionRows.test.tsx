import { act, renderHook } from '@testing-library/react';
import { Modal } from 'antd';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { mergeImportedAssetRows } from '@/app/monitor/(pages)/integration/list/detail/configure/automaticAssetCount';
import { useCollectionRows } from '../useCollectionRows';

const columns = [
  { name: 'node_ids', label: 'Node', type: 'select', required: true },
  { name: 'host', label: 'Host', type: 'input', required: true }
];
const nodeList = [{ id: 'node-1', name: 'Agent' }];

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

function setup(
  rowKey: 'key' | 'instance_id',
  mergePlaceholder = false,
  extraBatchAction?: { key: string; label: string; onClick: () => void }
) {
  const initialRow = { node_ids: null, host: null, group_ids: ['group-1'], [rowKey]: 'placeholder' };
  const filledRow = { node_ids: 'node-1', host: 'db.example', group_ids: ['group-1'], [rowKey]: 'filled' };
  const initialRows = [initialRow, filledRow];
  const view = renderHook(() => {
    const [rows, setRows] = useState(initialRows);
    const actions = useCollectionRows({
      rows,
      setRows,
      rowKey,
      initialRow,
      columns,
      nodeList,
      pluginName: 'Database',
      groupIds: ['group-1'],
      extraBatchAction,
      ...(mergePlaceholder ? {
        mergeImportedRows: (existing: typeof initialRows, imported: typeof initialRows) =>
          mergeImportedAssetRows(existing, imported, columns, initialRow)
      } : {})
    });
    return { rows, ...actions };
  });
  return { ...view, initialRow, filledRow };
}

afterEach(() => vi.restoreAllMocks());

describe('collection row actions', () => {
  it.each(['key', 'instance_id'] as const)('edits only selected %s rows and opens both modals with current config', (rowKey) => {
    const { result } = setup(rowKey);
    const showBatch = vi.fn();
    const showImport = vi.fn();
    result.current.editModalProps.ref.current = { showModal: showBatch };
    result.current.importModalProps.ref.current = { showModal: showImport };

    act(() => result.current.rowSelection.onChange(['filled']));
    act(() => result.current.menu.onClick?.({ key: 'batchEdit' } as Parameters<NonNullable<typeof result.current.menu.onClick>>[0]));
    expect(showBatch).toHaveBeenCalledWith({ columns, nodeList });
    act(() => result.current.openImport());
    expect(showImport).toHaveBeenCalledWith({
      title: 'monitor.integrations.importData', columns, nodeList, pluginName: 'Database'
    });
    act(() => result.current.editModalProps.onSuccess({ host: 'edited.example' }));
    expect(result.current.rows.map((row) => row.host)).toEqual([null, 'edited.example']);
    expect(result.current.selectedRowKeys).toEqual(['filled']);
  });

  it.each(['key', 'instance_id'] as const)('keeps an empty %s placeholder after confirmed batch deletion', (rowKey) => {
    const confirm = vi.spyOn(Modal, 'confirm').mockImplementation(() => ({ destroy: vi.fn(), update: vi.fn() }));
    const { result } = setup(rowKey);
    act(() => result.current.rowSelection.onChange(['placeholder', 'filled']));
    act(() => result.current.menu.onClick?.({ key: 'batchDelete' } as Parameters<NonNullable<typeof result.current.menu.onClick>>[0]));
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({
      title: 'common.prompt', content: 'monitor.integrations.batchDeleteConfirm', centered: true
    }));
    expect(result.current.rows).toHaveLength(2);
    act(() => (confirm.mock.calls[0][0].onOk as () => void)());
    expect(result.current.rows).toHaveLength(1);
    expect(result.current.rows[0]).toMatchObject({ node_ids: null, host: null, group_ids: ['group-1'] });
    expect(result.current.rows[0][rowKey]).not.toBe('placeholder');
    expect(result.current.selectedRowKeys).toEqual([]);
    expect(result.current.menu.items).toEqual([
      { key: 'batchEdit', label: 'common.batchEdit' },
      { key: 'batchDelete', label: 'common.batchDelete', disabled: true }
    ]);
  });

  it('keeps the monitor detect action first and dispatches it without changing rows', () => {
    const detect = vi.fn();
    const { result } = setup('key', true, {
      key: 'batchCollectDetect', label: 'Detect', onClick: detect
    });
    expect(result.current.menu.items).toEqual([
      { key: 'batchCollectDetect', label: 'Detect' },
      { key: 'batchEdit', label: 'common.batchEdit' },
      { key: 'batchDelete', label: 'common.batchDelete', disabled: false }
    ]);
    act(() => result.current.menu.onClick?.({ key: 'batchCollectDetect' } as Parameters<NonNullable<typeof result.current.menu.onClick>>[0]));
    expect(detect).toHaveBeenCalledOnce();
    expect(result.current.rows).toHaveLength(2);
  });

  it('keeps the log placeholder when importing and retains selection', () => {
    const { result } = setup('instance_id');
    act(() => result.current.rowSelection.onChange(['filled']));
    act(() => result.current.importModalProps.onSuccess([{ node_ids: 'node-1', host: 'import.example', group_ids: [] }]));
    expect(result.current.rows.map((row) => row.host)).toEqual([null, 'db.example', 'import.example']);
    expect(result.current.rows[2].group_ids).toEqual([]);
    expect(result.current.rows[2].instance_id).toBeTruthy();
    expect(result.current.selectedRowKeys).toEqual(['filled']);
  });

  it('replaces the monitor placeholder on import and fills absent groups', () => {
    const { result } = setup('key', true);
    act(() => result.current.importModalProps.onSuccess([{ node_ids: 'node-1', host: 'import.example' }]));
    expect(result.current.rows.map((row) => row.host)).toEqual(['db.example', 'import.example']);
    expect(result.current.rows[1].group_ids).toEqual(['group-1']);
    expect(result.current.rows[1].key).toBeTruthy();
  });
});
