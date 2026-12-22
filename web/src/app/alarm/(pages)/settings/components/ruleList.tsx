'use client';

import React, { useMemo } from 'react';
import { Button, Switch, type TableColumnsType } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import PermissionWrapper from '@/components/permission';
import TopSection from '@/components/top-section';
import SearchActionBar from '@/components/search-action-bar';
import { useTranslation } from '@/utils/i18n';
import { useSettingsTable, type UseSettingsTableOptions } from '@/app/alarm/hooks/useSettingsTable';

interface RuleListProps<T> extends UseSettingsTableOptions<T> {
  title: string;
  content: string;
  columns: TableColumnsType<T>;
  editor: React.ComponentType<{
    open: boolean;
    currentRow: T | null;
    onClose: () => void;
    onSuccess: () => void;
  }>;
}

export default function RuleList<T extends { id: number }>({
  title, content, columns, editor: Editor, fetchList, deleteItem, patchItem,
}: RuleListProps<T>) {
  const { t } = useTranslation();
  const {
    tableLoading,
    loadingIds,
    operateVisible,
    setOperateVisible,
    searchKey,
    setSearchKey,
    dataList,
    currentRow,
    pagination,
    handleEdit,
    handleDelete,
    handleFilterChange,
    handleFilterClear,
    handleTableChange,
    handleStatusToggle,
    refreshList,
  } = useSettingsTable<T>({ fetchList, deleteItem, patchItem });

  const tableColumns = useMemo<TableColumnsType<T>>(() => [
    ...columns,
    {
      title: t('settings.assignStartStop'),
      dataIndex: 'is_active',
      key: 'is_active',
      width: 110,
      render: (val: boolean, row: T) => (
        <Switch
          loading={!!loadingIds[row.id]}
          checked={val}
          onChange={(checked) => handleStatusToggle(row, checked)}
        />
      ),
    },
    {
      title: t('settings.assignActions'),
      key: 'operation',
      width: 130,
      render: (_: unknown, row: T) => (
        <div className="flex gap-4">
          <PermissionWrapper requiredPermissions={['Edit']}>
            <Button
              type="link"
              size="small"
              onClick={() => handleEdit('edit', row)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Delete']}>
            <Button
              type="link"
              size="small"
              danger
              onClick={() => handleDelete(row)}
            >
              {t('common.delete')}
            </Button>
          </PermissionWrapper>
        </div>
      ),
    },
  ], [columns, t, loadingIds, handleStatusToggle, handleEdit, handleDelete]);

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col">
      <TopSection
        className="mb-4"
        title={title}
        content={content}
      />
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] p-4">
        <SearchActionBar
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: searchKey,
            onChange: (e) => setSearchKey(e.target.value),
            onPressEnter: handleFilterChange,
            onSearch: handleFilterChange,
            onClear: handleFilterClear,
          }}
          actions={(
            <PermissionWrapper requiredPermissions={['Add']}>
              <Button type="primary" icon={<PlusOutlined />} onClick={() => handleEdit('add')}>
                {t('common.new')}
              </Button>
            </PermissionWrapper>
          )}
        />
        <div className="min-h-0 flex-1 overflow-hidden">
          <CustomTable
            size="middle"
            rowKey="id"
            loading={tableLoading}
            columns={tableColumns}
            dataSource={dataList}
            pagination={pagination}
            onChange={handleTableChange}
          />
        </div>
        <Editor
          open={operateVisible}
          onClose={() => setOperateVisible(false)}
          currentRow={currentRow}
          onSuccess={() => refreshList({ current: 1 })}
        />
      </div>
    </div>
  );
}
