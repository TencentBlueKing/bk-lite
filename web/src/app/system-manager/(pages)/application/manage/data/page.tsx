"use client";
import React, { useCallback, useEffect, useMemo, useState } from 'react';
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
  useDataModal,
  useModuleConfig,
} from '@/app/system-manager/hooks/useDataManagement';
import { describeRuleRange, moduleDisplayNames } from '@/app/system-manager/utils/ruleRange';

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
  const { moduleConfigs, moduleConfigLoading, fetchAppModules } = useModuleConfig({ clientId });
  const [copyDraft, setCopyDraft] = useState<DataItem | null>(null);
  const formRule = isEditing ? selectedData : copyDraft;

  useEffect(() => {
    void fetchAppModules();
  }, [fetchAppModules]);

  const rangeLabels = useMemo(() => moduleDisplayNames(moduleConfigs), [moduleConfigs]);
  const tableRows = useMemo(
    () => moduleConfigLoading ? [] : dataList.map((item) => ({
      ...item,
      rangeText: describeRuleRange(item.rules, t, rangeLabels),
    })),
    [dataList, moduleConfigLoading, rangeLabels, t],
  );

  const openCreate = useCallback(() => {
    setCopyDraft(null);
    showDataModal();
  }, [showDataModal]);

  const openEdit = useCallback((record: DataItem) => {
    setCopyDraft(null);
    showDataModal(record);
  }, [showDataModal]);

  const openCopy = useCallback((record: DataItem) => {
    setCopyDraft({ ...record, name: '', description: '' });
    showDataModal();
  }, [showDataModal]);

  const closeForm = useCallback(() => {
    setCopyDraft(null);
    handleModalCancel();
  }, [handleModalCancel]);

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
      title: t('system.user.form.ruleRange'),
      dataIndex: 'rangeText',
      key: 'rangeText',
      ellipsis: true,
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
              onClick={() => openEdit(record)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              type="link"
              onClick={() => openCopy(record)}
            >
              {t('common.copy')}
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
  ], [t, openEdit, openCopy, handleDelete, id]);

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
              onClick={openCreate}
              icon={<PlusOutlined />}
            >
              {t('common.new')}
            </Button>
          </PermissionWrapper>
        )}
      />
      <SystemManagerFillTable>
        <CustomTable
          loading={loading || moduleConfigLoading}
          columns={columns}
          dataSource={tableRows}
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
        orgId={formRule?.group_id || defaultGroupId}
        orgName={formRule?.group_name || ''}
        defaultGroupId={formRule?.group_id || defaultGroupId}
        rule={formRule}
        confirmLoading={modalLoading}
        onCancel={closeForm}
        onCreate={handleDataModalSubmit}
      />
    </div>
  );
};

export default DataManagement;
