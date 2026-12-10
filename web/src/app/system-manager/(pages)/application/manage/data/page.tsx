"use client";
import React, { useMemo } from 'react';
import { Button, Popconfirm } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import CustomTable from '@/components/custom-table';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import PermissionWrapper from "@/components/permission";
import SearchActionBar from '@/components/search-action-bar';
import UserRuleFormModal from '@/app/system-manager/components/user/userRuleFormModal';
import type { DataItem } from '@/app/system-manager/types/permission';
import {
  useDataList,
  useDataModal
} from '@/app/system-manager/hooks/useDataManagement';

const DataManagement: React.FC = () => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const id = searchParams ? searchParams.get('id') : null;
  const clientId = searchParams ? searchParams.get('clientId') : null;

  const {
    dataList,
    loading,
    currentPage,
    pageSize,
    total,
    fetchDataList,
    handleTableChange,
    handleSearch,
    handleDelete
  } = useDataList({ clientId });

  const {
    dataModalOpen,
    selectedData,
    isEditing,
    modalLoading,
    defaultGroupId,
    showDataModal,
    handleDataModalSubmit,
    handleModalCancel,
  } = useDataModal({
    clientId,
    fetchDataList,
  });

  const columns = useMemo(() => [
    {
      title: t('common.name'),
      dataIndex: 'name',
      key: 'name',
    },
    {
      title: t('system.data.description'),
      dataIndex: 'description',
      key: 'description',
    },
    {
      title: t('system.data.group'),
      dataIndex: 'group_name',
      key: 'group_name',
      render: (group_name: string) => group_name || '-'
    },
    {
      title: t('common.actions'),
      key: 'actions',
      render: (_: unknown, record: DataItem) => (
        <div className="flex space-x-2">
          <PermissionWrapper requiredPermissions={['Edit']}>
            <Button
              type="link"
              onClick={() => showDataModal(record)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('common.delConfirm')}
              okText={t('common.confirm')}
              cancelText={t('common.cancel')}
              onConfirm={() => handleDelete(record, id)}
            >
              <Button type="link">
                {t('common.delete')}
              </Button>
            </Popconfirm>
          </PermissionWrapper>
        </div>
      ),
    },
  ], [t, showDataModal, handleDelete, id]);

  return (
    <div className="flex h-full min-h-0 w-full flex-col rounded-md bg-[var(--color-bg)] p-4">
      <SearchActionBar
        searchProps={{
          placeholder: `${t('common.search')}`,
          onSearch: handleSearch,
        }}
        actions={(
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              type="primary"
              onClick={() => showDataModal()}
              icon={<PlusOutlined />}
            >
              {t('common.new')}
            </Button>
          </PermissionWrapper>
        )}
      />
      <SystemManagerFillTable>
        <CustomTable
          loading={loading}
          columns={columns}
          dataSource={dataList}
          rowKey={(record) => record.id}
          pagination={{
            current: currentPage,
            pageSize: pageSize,
            total: total,
            showSizeChanger: true,
            onChange: handleTableChange,
          }}
        />
      </SystemManagerFillTable>
      <UserRuleFormModal
        open={dataModalOpen}
        mode={isEditing ? 'edit' : 'create'}
        app={clientId || ''}
        appLocked
        orgLocked={false}
        orgId={selectedData?.group_id || defaultGroupId}
        orgName={selectedData?.group_name || ''}
        defaultGroupId={isEditing ? selectedData?.group_id : defaultGroupId}
        rule={isEditing ? selectedData : null}
        confirmLoading={modalLoading}
        onCancel={handleModalCancel}
        onCreate={handleDataModalSubmit}
      />
    </div>
  );
};

export default DataManagement;
