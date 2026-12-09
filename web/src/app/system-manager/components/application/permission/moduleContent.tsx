import React from 'react';
import { Form, Radio, Checkbox, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CustomTable from '@/components/custom-table';
import type {
  DataPermission,
  PermissionConfig,
  ModulePermissionConfig,
  ProviderPermissionConfig,
  ModuleContentProps,
  PermissionTypeSelectorProps,
  AllPermissionsSelectorProps,
  PermissionTableColumnsProps,
  SpecificDataTableProps
} from '@/app/system-manager/types/permission';
import {
  findPermissionInTree,
  hasSubModules
} from '@/app/system-manager/utils/permissionTreeUtils';

const PermissionTypeSelector: React.FC<PermissionTypeSelectorProps> = ({
  type,
  module,
  subModule,
  handleTypeChange,
  isEditable
}) => {
  const { t } = useTranslation();

  return (
    <Form.Item label={t('system.permission.type')} className="mb-2">
      <Radio.Group
        value={type}
        onChange={(e) => handleTypeChange(e, module, subModule)}
        disabled={!isEditable}
      >
        <Radio value="all">{t('system.permission.allData')}</Radio>
        <Radio value="specific">{t('system.permission.specificData')}</Radio>
      </Radio.Group>
    </Form.Item>
  );
};

const AllPermissionsSelector: React.FC<AllPermissionsSelectorProps> = ({
  currentModule,
  module,
  subModule,
  handleAllPermissionChange,
  isEditable
}) => {
  const { t } = useTranslation();
  return (
    <Form.Item label={t('system.permission.permissions')} className="mt-4">
      <div className="flex space-x-4">
        <Checkbox
          checked={currentModule?.allPermissions?.view ?? true}
          onChange={(e) => handleAllPermissionChange(e, module, 'view', subModule)}
          disabled={!isEditable}
        >
          {t('system.permission.view')}
        </Checkbox>
        <Checkbox
          checked={currentModule?.allPermissions?.operate ?? true}
          disabled={!isEditable || !(currentModule?.allPermissions?.view ?? true)}
          onChange={(e) => handleAllPermissionChange(e, module, 'operate', subModule)}
        >
          {t('system.permission.operate')}
        </Checkbox>
      </div>
    </Form.Item>
  );
};

const PermissionTableColumns = ({
  handleSpecificDataChange,
  activeKey,
  activeSubModule,
  module,
  subModule,
  isEditable,
}: PermissionTableColumnsProps) => {
  const { t } = useTranslation();
  return [
    {
      title: t('system.permission.data'),
      dataIndex: 'name',
      key: 'name',
    },
    {
      title: t('system.permission.actions'),
      key: 'actions',
      render: (_: unknown, record: DataPermission) => (
        <div className="flex space-x-4">
          <Checkbox
            checked={record.view}
            disabled={!isEditable}
            onChange={() => handleSpecificDataChange(
              { ...record, view: !record.view },
              module || activeKey,
              'view',
              subModule || (subModule ? activeSubModule : undefined)
            )}
          >
            {t('system.permission.view')}
          </Checkbox>
          <Checkbox
            checked={record.operate}
            disabled={!isEditable || !record.view}
            onChange={() => handleSpecificDataChange(
              { ...record, operate: !record.operate },
              module || activeKey,
              'operate',
              subModule || (subModule ? activeSubModule : undefined)
            )}
          >
            {t('system.permission.operate')}
          </Checkbox>
        </div>
      ),
    },
  ];
};

const SpecificDataTable: React.FC<SpecificDataTableProps> = ({
  isEditable,
  isModuleLoading,
  dataKey,
  moduleData,
  fallbackSpecificData,
  columns,
  pagination,
  handleTableChange,
  module,
  subModule,
  activeSubModule,
  handleSpecificDataChange
}) => {
  const { t } = useTranslation();

  const actualSubModule = subModule || activeSubModule;

  const sourceRows = (moduleData[dataKey]?.length ? moduleData[dataKey] : fallbackSpecificData) || [];
  const tableDataSource = sourceRows.map(item => ({
    ...item,
    id: item.id || item.name || Math.random().toString(36)
  }));

  return (
    <Spin spinning={isModuleLoading}>
      <CustomTable
        rowKey="id"
        scroll={{ y: '180px' }}
        columns={columns}
        dataSource={tableDataSource}
        rowSelection={{
          type: 'checkbox',
          selectedRowKeys: tableDataSource
            .filter(item => item.view)
            .map(item => item.id),
          getCheckboxProps: () => ({ disabled: !isEditable }),
          onSelect: (record: DataPermission, selected: boolean) => {
            if (!isEditable) {
              return;
            }
            const newRecord = {
              ...record,
              view: selected,
              operate: selected ? record.operate : false
            };

            handleSpecificDataChange(
              newRecord,
              module,
              'view',
              actualSubModule
            );
          },
          onSelectAll: (selected: boolean, _selectedRows: DataPermission[], changeRows: DataPermission[]) => {
            if (!isEditable || !changeRows?.length) {
              return;
            }
            changeRows.forEach(record => {
              const newRecord = {
                ...record,
                view: selected,
                operate: selected ? record.operate : false
              };

              handleSpecificDataChange(
                newRecord,
                module,
                'view',
                actualSubModule
              );
            });
          }
        }}
        pagination={{
          current: pagination.current || 1,
          pageSize: pagination.pageSize || 10,
          total: pagination.total || 0,
          showSizeChanger: true,
          showQuickJumper: true,
          showTotal: (total) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
          onChange: (page: number, pageSize: number) => handleTableChange(
            { current: page, pageSize, total: pagination.total },
            {},
            {},
            module,
            actualSubModule
          )
        }}
        className="mt-4"
      />
    </Spin>
  );
};

const ModuleContent: React.FC<ModuleContentProps> = ({
  module,
  subModule,
  permissions,
  loading,
  moduleData,
  pagination,
  activeKey,
  activeSubModule,
  handleTypeChange,
  handleAllPermissionChange,
  handleSpecificDataChange,
  handleTableChange,
  readOnly = false,
}) => {
  let currentModule: PermissionConfig | undefined;

  const modulePermission = permissions[module];
  const moduleHasSubModules = hasSubModules(modulePermission);

  if (subModule && moduleHasSubModules) {
    currentModule = findPermissionInTree(modulePermission as ProviderPermissionConfig, subModule);
  } else {
    currentModule = permissions[module] as ModulePermissionConfig;
  }

  const type = currentModule?.type || 'all';
  const dataKey = subModule ? `${module}_${subModule}` : module;
  const isModuleLoading = loading[dataKey] || false;
  const isEditable = !readOnly;

  const columns = PermissionTableColumns({
    handleSpecificDataChange,
    activeKey,
    activeSubModule,
    module,
    subModule,
    isEditable,
  });

  return (
    <div>
      <div className="mb-4">
        <PermissionTypeSelector
          type={type}
          module={module}
          subModule={subModule}
          handleTypeChange={handleTypeChange}
          isEditable={isEditable}
        />

        {type === 'all' ? (
          <AllPermissionsSelector
            currentModule={currentModule}
            module={module}
            subModule={subModule}
            handleAllPermissionChange={handleAllPermissionChange}
            isEditable={isEditable}
          />
        ) : (
          <SpecificDataTable
            isEditable={isEditable}
            isModuleLoading={isModuleLoading}
            dataKey={dataKey}
            moduleData={moduleData}
            fallbackSpecificData={currentModule?.specificData}
            columns={columns}
            pagination={pagination[dataKey] || { current: 1, pageSize: 10, total: 0 }}
            handleTableChange={handleTableChange}
            module={module}
            subModule={subModule}
            activeKey={activeKey}
            activeSubModule={activeSubModule}
            handleSpecificDataChange={handleSpecificDataChange}
          />
        )}
      </div>
    </div>
  );
};

export default ModuleContent;
export {
  PermissionTypeSelector,
  AllPermissionsSelector,
  PermissionTableColumns,
  SpecificDataTable
};
