'use client';

import PermissionButton from '@/components/permission/PermissionButton';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState } from 'react';
import { useSettingsList } from '../useSettingsList';
import OperateModal from './operateModal';
import PermissionWrapper from '@/components/permission';
import { message, Modal, Switch } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import OpsAnalysisSettingsListShell from '@/app/ops-analysis/components/ops-analysis-settings-list-shell';
import { useTranslation } from '@/utils/i18n';
import { DataConnectionItem } from '@/app/ops-analysis/types/dataConnection';
import { useDataConnectionApi } from '@/app/ops-analysis/api/dataConnection';
import { hasInstanceOperate } from '@/app/ops-analysis/utils/canvasDirectoryCopy';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';

const DataConnectionPage: React.FC = () => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const {
    getDataConnectionList,
    deleteDataConnection,
    updateDataConnection,
    testDataConnection,
    getDataConnectionReferences,
  } = useDataConnectionApi();
  const { listProps, reload, setRows, confirmDelete } = useSettingsList<DataConnectionItem>({
    list: getDataConnectionList,
    resource: 'dataConnection',
    searchField: 'search',
    remove: deleteDataConnection,
    deleteError: 'dataConnection.operationFailed',
  });
  const [testingId, setTestingId] = useState<number | null>(null);
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [modalVisible, setModalVisible] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit' | 'view'>('add');
  const [currentRow, setCurrentRow] = useState<DataConnectionItem | undefined>();

  const typeLabels: Record<string, string> = {
    mysql: 'MySQL',
    postgresql: 'PostgreSQL',
    rest_api: 'REST API',
    elasticsearch: 'Elasticsearch',
  };

  const handleEdit = (type: 'add' | 'edit' | 'view', row?: DataConnectionItem) => {
    setModalMode(type);
    if (type !== 'add' && row) {
      setCurrentRow(row);
    } else {
      setCurrentRow(undefined);
    }
    setModalVisible(true);
  };

  const handleDelete = async (row: DataConnectionItem) => {
    try {
      const refs = await getDataConnectionReferences(row.id);
      const refList = Array.isArray(refs) ? refs : [];
      if (refList.length > 0) {
        Modal.warning({
          title: t('dataConnection.deleteBlocked'),
          content: t(
            'dataConnection.deleteBlockedContent',
            '仍有 {count} 个数据源引用该连接，请先解除引用。',
            { count: refList.length },
          ),
          centered: true,
        });
        return;
      }
    } catch {
      // 后端删除仍会 PROTECT，继续走确认即可
    }

    confirmDelete(row);
  };

  const handleToggleActive = async (
    row: DataConnectionItem,
    checked: boolean,
  ) => {
    try {
      setTogglingId(row.id);
      await updateDataConnection(row.id, { is_active: checked });
      setRows((prev) =>
        prev.map((item) =>
          item.id === row.id ? { ...item, is_active: checked } : item,
        ),
      );
      message.success(t('dataConnection.updateSuccess'));
    } catch (error: any) {
      message.error(error?.message || t('dataConnection.operationFailed'));
    } finally {
      setTogglingId(null);
    }
  };

  const handleTest = async (row: DataConnectionItem) => {
    try {
      setTestingId(row.id);
      await testDataConnection(row.id, { suppressErrorNotification: true });
      message.success(t('dataSource.testConnectionSuccess'));
    } catch (error: any) {
      message.error(error?.message || t('dataSource.testConnectionFailed'));
    } finally {
      setTestingId(null);
    }
  };

  const columns = [
    tableColumn('name', t('dataConnection.name'), {
      width: 180,
    }),
    tableColumn('connection_type', t('dataConnection.type'), {
      width: 140,
      render: (value: string) => typeLabels[value] || value || '-',
    }),
    tableColumn('endpoint_summary', t('dataConnection.endpoint'), {
      width: 220,
      ellipsis: true,
      render: (value: string) => value || '-',
    }),
    tableColumn('reference_count', t('dataConnection.references'), {
      width: 100,
      render: (value: number) => value ?? 0,
    }),
    tableColumn('is_active', t('dataConnection.enabled'), {
      width: 100,
      render: (value: boolean, row: DataConnectionItem) => (
        <PermissionWrapper requiredPermissions={['Edit']}>
          {hasInstanceOperate(row.permissions) ? (
          <Switch
            size="small"
            checked={!!value}
            loading={togglingId === row.id}
            disabled={togglingId !== null && togglingId !== row.id}
            onChange={(checked) => handleToggleActive(row, checked)}
          />
          ) : null}
        </PermissionWrapper>
      ),
    }),
    tableColumn('description', t('dataConnection.describe'), {
      width: 200,
      ellipsis: true,
      render: (value: string) => value || '-',
    }),
    tableColumn('created_at', t('dataConnection.createdTime'), {
      width: 180,
      render: (text: string) => (text ? convertToLocalizedTime(text) : '-'),
    }),
    {
      title: t('common.actions'),
      key: 'operation',
      width: 180,
      fixed: 'right' as const,
      render: (_: unknown, row: DataConnectionItem) => (
        <div className="space-x-4">
          {hasInstanceOperate(row.permissions) ? (
            <>
          <PermissionButton permission="Edit"
            type="link"
            size="small"
            loading={testingId === row.id}
            disabled={testingId !== null && testingId !== row.id}
            onClick={() => handleTest(row)}
          >
            {t('dataSource.testConnection')}
          </PermissionButton>
          <PermissionButton permission="Edit"
            type="link"
            size="small"
            onClick={() => handleEdit('edit', row)}
          >
            {t('common.edit')}
          </PermissionButton>
          <PermissionButton permission="Delete"
            type="link"
            size="small"
            danger
            onClick={() => handleDelete(row)}
          >
            {t('common.delete')}
          </PermissionButton>
            </>
          ) : (
            <PermissionButton permission="View"
              type="link"
              size="small"
              onClick={() => handleEdit('view', row)}
            >
              {t('common.view')}
            </PermissionButton>
          )}
        </div>
      ),
    },
  ];

  return (
    <OpsAnalysisSettingsListShell
      introTitle={t('dataConnection.introTitle')}
      introDescription={t('dataConnection.introMsg')}
      {...listProps}
      searchPlaceholder={t('common.search')}
      actions={(
        <PermissionButton permission="Add"
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => handleEdit('add')}
        >
          {t('common.new')}
        </PermissionButton>
      )}
      columns={columns}
      modal={(
        <OperateModal
          open={modalVisible}
          mode={modalMode}
          currentRow={currentRow}
          onClose={() => setModalVisible(false)}
          onSuccess={() => {
            setModalVisible(false);
            reload();
          }}
        />
      )}
    />
  );
};

export default DataConnectionPage;
