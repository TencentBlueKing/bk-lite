'use client';

import React, { useState } from 'react';
import { useSettingsList } from '../useSettingsList';
import OperateModal from './operateModal';
import PermissionWrapper from '@/components/permission';
import { Button, Select, Space, Tag } from 'antd';
import { PlusOutlined, UploadOutlined } from '@ant-design/icons';
import OpsAnalysisSettingsListShell from '@/app/ops-analysis/components/ops-analysis-settings-list-shell';
import { useTranslation } from '@/utils/i18n';
import {
  DatasourceItem,
  type DataSourceSourceType,
} from '@/app/ops-analysis/types/dataSource';
import { useDataSourceApi } from '@/app/ops-analysis/api/dataSource';
import { useSettingsExport } from '../useSettingsExport';
import { ImportModal } from '@/app/ops-analysis/components/importExport';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useUserInfoContext } from '@/context/userInfo';
import {
  canEditBuiltinDatasourceGroups,
  isBuiltinDatasource,
  SOURCE_TYPE_ELASTICSEARCH,
  SOURCE_TYPE_EXCEL,
  SOURCE_TYPE_MYSQL,
  SOURCE_TYPE_NATS,
  SOURCE_TYPE_POSTGRESQL,
  SOURCE_TYPE_PROMETHEUS,
  SOURCE_TYPE_REST_API,
} from './operateModalUtils';

const getRestPath = (url?: string) => {
  if (!url) return '';
  try {
    const parsed = new URL(url);
    return parsed.pathname || '/';
  } catch {
    const [path] = url.split(/[?#]/);
    return path || url;
  }
};

const ALL_SOURCE_TYPES = '';

const Datasource: React.FC = () => {
  const { t } = useTranslation();
  const { isSuperUser } = useUserInfoContext();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getDataSourceList, deleteDataSource } = useDataSourceApi();
  const [sourceTypeFilter, setSourceTypeFilter] = useState(ALL_SOURCE_TYPES);
  const { listProps, reload, filterByType, confirmDelete: handleDelete } = useSettingsList<DatasourceItem>({
    list: getDataSourceList,
    listError: '获取数据源列表失败:',
    searchField: 'search',
    remove: deleteDataSource,
    sourceType: sourceTypeFilter,
  });
  const { exportLoading, handleExport } = useSettingsExport('datasource');
  const [modalVisible, setModalVisible] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit' | 'view'>('add');
  const [currentRow, setCurrentRow] = useState<DatasourceItem | undefined>();
  const [importModalVisible, setImportModalVisible] = useState(false);

  const sourceTypeLabels: Record<DataSourceSourceType, string> = {
    nats: t('dataSource.sourceTypes.nats'),
    mysql: t('dataSource.sourceTypes.mysql'),
    postgresql: t('dataSource.sourceTypes.postgresql'),
    rest_api: t('dataSource.sourceTypes.restApi'),
    excel: t('dataSource.sourceTypes.excel'),
    prometheus: t('dataSource.sourceTypes.prometheus'),
    elasticsearch: t('dataSource.sourceTypes.elasticsearch'),
  };

  const sourceTypeFilterOptions: Array<{
    value: string;
    label: string;
  }> = [
    { value: SOURCE_TYPE_NATS, label: sourceTypeLabels.nats },
    { value: SOURCE_TYPE_REST_API, label: sourceTypeLabels.rest_api },
    { value: SOURCE_TYPE_POSTGRESQL, label: sourceTypeLabels.postgresql },
    { value: SOURCE_TYPE_MYSQL, label: sourceTypeLabels.mysql },
    { value: SOURCE_TYPE_EXCEL, label: sourceTypeLabels.excel },
    { value: SOURCE_TYPE_PROMETHEUS, label: sourceTypeLabels.prometheus },
    { value: SOURCE_TYPE_ELASTICSEARCH, label: sourceTypeLabels.elasticsearch },
  ];

  const handleSourceTypeFilter = (type?: string | null) => {
    const nextType = !type || type === 'all' ? ALL_SOURCE_TYPES : type;
    if (nextType === sourceTypeFilter) return;
    setSourceTypeFilter(nextType);
    filterByType(nextType);
  };

  const handleEdit = (type: 'add' | 'edit' | 'view', row?: DatasourceItem) => {
    setModalMode(type);
    if (type !== 'add' && row) {
      setCurrentRow(row);
    } else {
      setCurrentRow(undefined);
    }
    setModalVisible(true);
  };

  const renderSourceObject = (_: unknown, row: DatasourceItem) => {
    const sourceType = row.source_type || 'nats';
    const connectionConfig = row.connection_config || {};
    const queryConfig = row.query_config || {};

    if (sourceType === 'nats') {
      return row.rest_api || '-';
    }

    if (sourceType === 'rest_api') {
      const method = String(connectionConfig.method || 'GET').toUpperCase();
      const path = getRestPath(String(connectionConfig.url || ''));
      return path ? `${method} ${path}` : '-';
    }

    if (sourceType === 'mysql' || sourceType === 'postgresql') {
      if (queryConfig.sql) {
        return t('dataSource.sqlQuery');
      }
      const database = connectionConfig.database;
      const table = queryConfig.table;
      if (database && table) {
        return `${database}.${table}`;
      }
      return table || '-';
    }

    if (sourceType === 'excel') {
      return connectionConfig.filename || t('dataSource.excelImportedData');
    }

    if (sourceType === 'prometheus') {
      return connectionConfig.url || '-';
    }

    if (sourceType === 'elasticsearch') {
      const index = row.connection_overrides?.index || connectionConfig.index;
      return index || t('dataSource.queryDsl');
    }

    return '-';
  };

  const columns = [
    {
      title: t('dataSource.name'),
      dataIndex: 'name',
      key: 'name',
      width: 180,
      render: (name: string, row: DatasourceItem) => (
        <Space size={6}>
          <span>{name}</span>
          {isBuiltinDatasource(row) ? (
            <Tag
              bordered={false}
              style={{
                marginInlineEnd: 0,
                paddingInline: 6,
                borderRadius: 4,
                background: 'var(--color-fill-2)',
                color: 'var(--color-text-3)',
                fontSize: 12,
                fontWeight: 400,
                lineHeight: '18px',
              }}
            >
              {t('common.builtIn')}
            </Tag>
          ) : null}
        </Space>
      ),
    },
    {
      title: t('dataSource.sourceType'),
      dataIndex: 'source_type',
      key: 'source_type',
      width: 100,
      render: (value: DataSourceSourceType | string) =>
        sourceTypeLabels[(value || 'nats') as DataSourceSourceType] || value || '-',
    },
    {
      title: t('dataSource.sourceObject'),
      key: 'source_object',
      width: 190,
      ellipsis: true,
      render: renderSourceObject,
    },
    {
      title: t('dataSource.describe'),
      dataIndex: 'desc',
      key: 'desc',
      width: 256,
    },
    {
      title: t('dataSource.createdTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 164,
      render: (text: string) => (text ? convertToLocalizedTime(text) : '-'),
    },
    {
      title: t('common.actions'),
      key: 'operation',
      width: 190,
      fixed: 'right' as const,
      render: (_: unknown, row: DatasourceItem) => (
        <div className="space-x-4">
          {isBuiltinDatasource(row) ? (
            canEditBuiltinDatasourceGroups(isSuperUser, row) ? (
              <PermissionWrapper requiredPermissions={['Edit']}>
                <Button
                  type="link"
                  size="small"
                  onClick={() => handleEdit('edit', row)}
                >
                  {t('common.edit')}
                </Button>
              </PermissionWrapper>
            ) : (
              <PermissionWrapper requiredPermissions={['View']}>
                <Button
                  type="link"
                  size="small"
                  onClick={() => handleEdit('view', row)}
                >
                  {t('common.view')}
                </Button>
              </PermissionWrapper>
            )
          ) : (
            <PermissionWrapper requiredPermissions={['Edit']}>
              <Button
                type="link"
                size="small"
                onClick={() => handleEdit('edit', row)}
              >
                {t('common.edit')}
              </Button>
            </PermissionWrapper>
          )}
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
          {!isBuiltinDatasource(row) ? (
            <PermissionWrapper requiredPermissions={['Delete']}>
              <Button type="link" size="small" danger onClick={() => handleDelete(row)}>
                {t('common.delete')}
              </Button>
            </PermissionWrapper>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <OpsAnalysisSettingsListShell
      introTitle={t('dataSource.introTitle')}
      introDescription={t('dataSource.introMsg')}
      {...listProps}
      searchPlaceholder={t('dataSource.searchPlaceholder')}
      filters={(
        <Select
          allowClear
          placeholder={t('dataSource.sourceType')}
          value={sourceTypeFilter || undefined}
          onChange={(value) => handleSourceTypeFilter(value)}
          options={sourceTypeFilterOptions}
          className="w-[160px]"
        />
      )}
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
            mode={modalMode}
            currentRow={currentRow}
            onClose={() => setModalVisible(false)}
            onSuccess={async () => {
              setModalVisible(false);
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

export default Datasource;
