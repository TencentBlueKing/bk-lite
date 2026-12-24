import { useRef, useState } from 'react';
import type { Dispatch, Key, SetStateAction } from 'react';
import { Modal } from 'antd';
import type { MenuProps } from 'antd';
import { v4 as uuidv4 } from 'uuid';
import { useTranslation } from '@/utils/i18n';

type Row = Record<string, unknown>;

interface CollectionRowsOptions<T extends Row> {
  rows: T[];
  setRows: Dispatch<SetStateAction<T[]>>;
  rowKey: 'key' | 'instance_id';
  initialRow: T;
  columns: Row[];
  nodeList: Row[];
  pluginName: string;
  groupIds: string[];
  mergeImportedRows?: (existing: T[], imported: T[]) => T[];
  extraBatchAction?: { key: string; label: string; onClick: () => void };
}

export function useCollectionRows<T extends Row>({
  rows,
  setRows,
  rowKey,
  initialRow,
  columns,
  nodeList,
  pluginName,
  groupIds,
  mergeImportedRows,
  extraBatchAction
}: CollectionRowsOptions<T>) {
  const { t } = useTranslation();
  const [selectedRowKeys, setSelectedRowKeys] = useState<Key[]>([]);
  const batchEditModalRef = useRef<any>(null);
  const excelImportModalRef = useRef<any>(null);

  const handleBatchDelete = () => {
    Modal.confirm({
      title: t('common.prompt'),
      content: t('monitor.integrations.batchDeleteConfirm'),
      centered: true,
      onOk() {
        const remaining = rows.filter((row) => !selectedRowKeys.includes(row[rowKey] as Key));
        setRows(remaining.length ? remaining : [{ ...initialRow, [rowKey]: uuidv4() } as T]);
        setSelectedRowKeys([]);
      }
    });
  };

  const handleBatchEdit = () => {
    batchEditModalRef.current?.showModal({ columns, nodeList });
  };

  const handleBatchEditSuccess = (fields: Row) => {
    setRows(rows.map((row) => selectedRowKeys.includes(row[rowKey] as Key) ? { ...row, ...fields } : row));
  };

  const handleImport = () => {
    excelImportModalRef.current?.showModal({
      title: t('monitor.integrations.importData'),
      columns,
      nodeList,
      pluginName
    });
  };

  const handleImportSuccess = (data: T[]) => {
    const imported = data.map((row) => ({
      ...row,
      [rowKey]: uuidv4(),
      group_ids: row.group_ids || groupIds
    }));
    setRows(mergeImportedRows ? mergeImportedRows(rows, imported) : [...rows, ...imported]);
  };

  const menu: MenuProps = {
    items: [
      ...(extraBatchAction ? [{ key: extraBatchAction.key, label: extraBatchAction.label }] : []),
      { key: 'batchEdit', label: t('common.batchEdit') },
      { key: 'batchDelete', label: t('common.batchDelete'), disabled: rows.length === 1 }
    ],
    onClick({ key }) {
      if (key === extraBatchAction?.key) extraBatchAction.onClick();
      else if (key === 'batchEdit') handleBatchEdit();
      else if (key === 'batchDelete') handleBatchDelete();
    }
  };

  return {
    selectedRowKeys,
    setSelectedRowKeys,
    rowSelection: { selectedRowKeys, onChange: setSelectedRowKeys },
    menu,
    openImport: handleImport,
    editModalProps: { ref: batchEditModalRef, onSuccess: handleBatchEditSuccess },
    importModalProps: { ref: excelImportModalRef, onSuccess: handleImportSuccess }
  };
}
