'use client';

import React, { useState } from 'react';
import { useSettingsList } from '../useSettingsList';
import OperateModal from './operateModal';
import PermissionWrapper from '@/components/permission';
import { Button, Tag, Space } from 'antd';
import { PlusOutlined, UploadOutlined } from '@ant-design/icons';
import OpsAnalysisSettingsListShell from '@/app/ops-analysis/components/ops-analysis-settings-list-shell';
import { useTranslation } from '@/utils/i18n';
import { NamespaceItem } from '@/app/ops-analysis/types/namespace';
import { useNamespaceApi } from '@/app/ops-analysis/api/namespace';
import { useOpsAnalysis } from '@/app/ops-analysis/context/common';
import { useSettingsExport } from '../useSettingsExport';
import { ImportModal } from '@/app/ops-analysis/components/importExport';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';

const Namespace: React.FC = () => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getNamespaceList, deleteNamespace } = useNamespaceApi();
  const { refreshNamespaces } = useOpsAnalysis();
  const { listProps, reload, confirmDelete: handleDelete } = useSettingsList<NamespaceItem>({
    list: getNamespaceList,
    listError: '获取命名空间列表失败:',
    searchField: 'name',
    remove: deleteNamespace,
    afterDelete: refreshNamespaces,
  });
  const { exportLoading, handleExport } = useSettingsExport('namespace');
  const [modalVisible, setModalVisible] = useState(false);
  const [currentRow, setCurrentRow] = useState<any>(null);
  const [importModalVisible, setImportModalVisible] = useState(false);

  const handleEdit = (type: 'add' | 'edit', row?: NamespaceItem) => {
    if (type === 'edit' && row) {
      setCurrentRow(row);
    } else {
      setCurrentRow(null);
    }
    setModalVisible(true);
  };

  const columns = [
    { title: t('namespace.name'), dataIndex: 'name', key: 'name', width: 150 },
    {
      title: t('namespace.account'),
      dataIndex: 'account',
      key: 'account',
      width: 150,
    },
    {
      title: t('namespace.domain'),
      dataIndex: 'domain',
      key: 'domain',
      width: 150,
    },
    {
      title: t('namespace.title'),
      dataIndex: 'namespace',
      key: 'namespace',
      width: 150,
    },
    {
      title: t('namespace.tls'),
      dataIndex: 'enable_tls',
      key: 'enable_tls',
      width: 80,
      render: (enable_tls: boolean) => (
        <Tag color={enable_tls ? 'green' : 'default'}>
          {enable_tls ? t('namespace.tlsEnabled') : t('namespace.tlsDisabled')}
        </Tag>
      ),
    },
    {
      title: t('namespace.describe'),
      dataIndex: 'desc',
      key: 'desc',
      width: 200,
    },
    {
      title: t('namespace.createdTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 180,
      render: (text: string) => (text ? convertToLocalizedTime(text) : '-'),
    },
    {
      title: t('common.actions'),
      key: 'operation',
      width: 150,
      fixed: 'right' as const,
      render: (_: any, row: NamespaceItem) => (
        <div className="space-x-4">
          <PermissionWrapper requiredPermissions={['Edit']}>
            <Button
              type="link"
              size="small"
              onClick={() => handleEdit('edit', row)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['View']}>
            <Button
              type="link"
              size="small"
              loading={exportLoading === row.id}
              onClick={() => handleExport(row)}
            >
              {t('common.export')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Delete']}>
            <Button type="link" size="small" danger onClick={() => handleDelete(row)}>
              {t('common.delete')}
            </Button>
          </PermissionWrapper>
        </div>
      ),
    },
  ];

  return (
    <OpsAnalysisSettingsListShell
      introTitle={t('namespace.introTitle')}
      introDescription={t('namespace.introMsg')}
      {...listProps}
      searchPlaceholder={t('common.search')}
      actions={(
        <Space>
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              icon={<UploadOutlined />}
              onClick={() => setImportModalVisible(true)}
            >
              {t('common.import')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => handleEdit('add')}
            >
              {t('common.new')}
            </Button>
          </PermissionWrapper>
        </Space>
      )}
      columns={columns}
      modal={(
        <>
          <OperateModal
            open={modalVisible}
            currentRow={currentRow}
            onClose={() => setModalVisible(false)}
            onSuccess={() => {
              setModalVisible(false);
              void refreshNamespaces();
              reload();
            }}
          />
          <ImportModal
            visible={importModalVisible}
            onCancel={() => setImportModalVisible(false)}
            targetDirectoryId={null}
            onSuccess={() => {
              reload();
            }}
          />
        </>
      )}
    />
  );
};

export default Namespace;
