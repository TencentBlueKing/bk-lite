'use client';

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { Tabs, Skeleton } from 'antd';
import type { RadioChangeEvent } from 'antd';
import type { CheckboxChangeEvent } from 'antd/es/checkbox';
import { useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';

import type {
  PermissionRuleProps,
  PermissionsState,
  ModulePermissionConfig,
  ProviderPermissionConfig,
  PermissionConfig,
  DataPermission
} from '@/app/system-manager/types/permission';

import {
  useModuleConfig,
  usePermissionData,
  buildInitialPermissions
} from '@/app/system-manager/hooks/usePermissionData';
import {
  findPermissionInTree,
  getFirstLeafModule,
  isSubModuleOf,
  hasSubModules,
  deepClone,
  setNestedPermissionConfig,
  updateNestedAllPermission,
  updateNestedSpecificData
} from '@/app/system-manager/utils/permissionTreeUtils';

import ModuleContent from './permission/moduleContent';
import SubModuleTabs from './permission/subModuleTabs';

const EMPTY_PERMISSION_VALUE: PermissionsState = {};

const PermissionRule: React.FC<PermissionRuleProps> = ({
  value = EMPTY_PERMISSION_VALUE,
  modules = [],
  moduleConfigs,
  onChange,
  formGroupId,
  clientId: clientIdProp,
  preview = false,
}) => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const clientId = clientIdProp ?? (searchParams ? searchParams.get('clientId') : null);

  const {
    moduleConfig,
    subModuleMap,
    editableModules,
    moduleTree,
    moduleConfigLoading,
    fetchModuleConfig
  } = useModuleConfig(clientId, moduleConfigs);

  const [permissions, setPermissions] = useState<PermissionsState>(() => {
    const hasValue = value && Object.keys(value).length > 0;
    return buildInitialPermissions({ moduleList: modules, hasValue, value, moduleTree });
  });

  const {
    loading,
    moduleData,
    pagination,
    loadSpecificData,
    handleTableChange,
    updateModuleDataItem
  } = usePermissionData(clientId, permissions, formGroupId);
  const requestSpecificData = useCallback((module: string, subModule?: string) => {
    if (preview) {
      return Promise.resolve();
    }
    return loadSpecificData(module, subModule);
  }, [loadSpecificData, preview]);

  const [activeKey, setActiveKey] = useState<string>('');
  const [activeSubModule, setActiveSubModule] = useState<string>('');
  const debounceTimer = useRef<NodeJS.Timeout | null>(null);
  const permissionsRef = useRef(permissions);
  permissionsRef.current = permissions;
  const initializedRef = useRef(false);

  useEffect(() => {
    if (preview || moduleConfigs !== undefined) {
      return;
    }
    if (modules.length > 0 && moduleConfig.length === 0) {
      fetchModuleConfig();
    }
  }, [moduleConfig.length, moduleConfigs, modules, fetchModuleConfig, preview]);

  useEffect(() => {
    if (moduleConfig.length > 0 && modules.length > 0) {
      const hasValue = value && Object.keys(value).length > 0;
      const newPermissions = buildInitialPermissions({ moduleList: modules, hasValue, value, moduleTree });
      setPermissions(newPermissions);
    }
  }, [moduleConfig, modules, value, moduleTree]);

  // Initialize active tab once when moduleTree becomes available
  useEffect(() => {
    if (initializedRef.current) return;
    if (modules.length === 0 || Object.keys(moduleTree).length === 0) return;

    initializedRef.current = true;
    const firstModule = modules[0];
    setActiveKey(firstModule);

    const firstModuleConfig = moduleTree[firstModule];
    if (firstModuleConfig?.children && firstModuleConfig.children.length > 0) {
      const firstLeafModule = getFirstLeafModule(firstModuleConfig);
      setActiveSubModule(firstLeafModule);
    } else {
      setActiveSubModule('');
    }
  }, [modules, moduleTree]);

  // Load data when active tab changes
  useEffect(() => {
    if (preview) return;
    if (!activeKey || Object.keys(moduleTree).length === 0) return;

    const currentPermissions = permissionsRef.current;
    if (Object.keys(currentPermissions).length === 0) return;

    const modulePermission = currentPermissions[activeKey];
    if (!modulePermission) return;

    if (!hasSubModules(modulePermission)) {
      const modulePermConfig = modulePermission as ModulePermissionConfig;
      if (modulePermConfig.type === 'specific') {
        requestSpecificData(activeKey);
      }
    } else if (activeSubModule) {
      const providerConfig = modulePermission as ProviderPermissionConfig;
      const subModuleConfig = findPermissionInTree(providerConfig, activeSubModule);
      if (subModuleConfig?.type === 'specific') {
        requestSpecificData(activeKey, activeSubModule);
      }
    }
  }, [activeKey, activeSubModule, moduleTree, requestSpecificData, preview]);

  const handleTypeChange = useCallback((e: RadioChangeEvent, module: string, subModule?: string) => {
    if (preview) {
      return;
    }
    const newPermissions = { ...permissions };
    const modulePermission = newPermissions[module];
    const moduleHasSubModules = hasSubModules(modulePermission);

    if (subModule && moduleHasSubModules && isSubModuleOf(moduleTree, module, subModule)) {
      const providerConfig = { ...newPermissions[module] } as ProviderPermissionConfig;
      const currentConfig = findPermissionInTree(providerConfig, subModule);
      const updatedConfig: PermissionConfig = {
        type: e.target.value,
        allPermissions: currentConfig?.allPermissions || { view: true, operate: true },
        specificData: currentConfig?.specificData || []
      };

      const updateSuccess = setNestedPermissionConfig(providerConfig, subModule, updatedConfig);

      if (updateSuccess) {
        newPermissions[module] = providerConfig;
        if (e.target.value === 'specific') {
          void requestSpecificData(module, subModule);
        }
      }
    } else {
      const modulePermConfig = { ...newPermissions[module] } as ModulePermissionConfig;
      modulePermConfig.type = e.target.value;
      newPermissions[module] = modulePermConfig;

      if (e.target.value === 'specific') {
        void requestSpecificData(module);
      }
    }

    setPermissions(newPermissions);
    onChange?.(newPermissions);
  }, [permissions, moduleTree, onChange, preview, requestSpecificData]);

  const handleAllPermissionChange = useCallback((
    e: CheckboxChangeEvent,
    module: string,
    type: 'view' | 'operate',
    subModule?: string
  ) => {
    if (preview) {
      return;
    }
    const newPermissions = { ...permissions };
    const modulePermission = newPermissions[module];
    const moduleHasSubModules = hasSubModules(modulePermission);

    if (subModule && moduleHasSubModules && isSubModuleOf(moduleTree, module, subModule)) {
      const providerConfig = { ...newPermissions[module] } as ProviderPermissionConfig;
      const updateSuccess = updateNestedAllPermission(providerConfig, subModule, type, e.target.checked);
      if (updateSuccess) {
        newPermissions[module] = providerConfig;
      }
    } else {
      const modulePermConfig = {
        ...newPermissions[module],
        allPermissions: {
          ...(newPermissions[module] as ModulePermissionConfig).allPermissions
        }
      } as ModulePermissionConfig;

      if (type === 'view') {
        modulePermConfig.allPermissions.view = e.target.checked;
        if (!e.target.checked) {
          modulePermConfig.allPermissions.operate = false;
        }
      } else if (type === 'operate') {
        if (modulePermConfig.allPermissions.view) {
          modulePermConfig.allPermissions.operate = e.target.checked;
        }
      }

      newPermissions[module] = modulePermConfig;
    }

    setPermissions(newPermissions);
    onChange?.(newPermissions);
  }, [permissions, moduleTree, onChange, preview]);

  useEffect(() => () => {
    if (debounceTimer.current) {
      clearTimeout(debounceTimer.current);
    }
  }, []);

  const handleSpecificDataChange = useCallback((
    record: DataPermission | DataPermission[],
    module: string,
    type: 'view' | 'operate',
    subModule?: string
  ) => {
    if (preview) {
      return;
    }
    const records = Array.isArray(record) ? record : [record];
    if (records.length === 0) {
      return;
    }
    const newPermissions = { ...permissionsRef.current };
    const modulePermission = newPermissions[module];
    const moduleHasSubModules = hasSubModules(modulePermission);

    if (subModule && moduleHasSubModules && isSubModuleOf(moduleTree, module, subModule)) {
      const clonedProviderConfig = deepClone(newPermissions[module]) as ProviderPermissionConfig;
      const updateSuccess = records.reduce(
        (applied, item) => updateNestedSpecificData(clonedProviderConfig, subModule, item, type) || applied,
        false,
      );

      if (updateSuccess) {
        newPermissions[module] = clonedProviderConfig;
      }
    } else {
      const modulePermConfig = {
        ...newPermissions[module],
        specificData: [...((newPermissions[module] as ModulePermissionConfig).specificData || [])]
      } as ModulePermissionConfig;

      records.forEach((itemRecord) => {
        const dataIndex = modulePermConfig.specificData.findIndex(
          (item) => String(item.id) === String(itemRecord.id),
        );

        if (dataIndex === -1) {
          modulePermConfig.specificData.push(itemRecord);
          return;
        }
        const item = { ...modulePermConfig.specificData[dataIndex] };
        if (type === 'view') {
          item.view = itemRecord.view;
          if (!itemRecord.view) {
            item.operate = false;
          }
        } else if (type === 'operate') {
          if (item.view) {
            item.operate = itemRecord.operate;
          }
        }
        modulePermConfig.specificData[dataIndex] = item;
      });

      newPermissions[module] = modulePermConfig;
    }

    records.forEach((itemRecord) => {
      const updatedRecord = { ...itemRecord };
      if (type === 'view' && !itemRecord.view) {
        updatedRecord.operate = false;
      }
      updateModuleDataItem(module, updatedRecord, subModule);
    });

    permissionsRef.current = newPermissions;
    setPermissions(newPermissions);

    if (onChange) {
      if (debounceTimer.current) {
        clearTimeout(debounceTimer.current);
      }
      debounceTimer.current = setTimeout(() => {
        onChange(newPermissions);
      }, 50);
    }
  }, [moduleTree, onChange, preview, updateModuleDataItem]);

  const handleTabChange = useCallback((key: string) => {
    if (key === activeKey) return;

    setActiveKey(key);

    const tabModuleConfig = moduleTree[key];
    const tabHasSubModules = tabModuleConfig?.children && tabModuleConfig.children.length > 0;

    if (tabHasSubModules) {
      const firstLeafModule = getFirstLeafModule(tabModuleConfig);
      setActiveSubModule(firstLeafModule);

      if (!preview && editableModules.includes(firstLeafModule)) {
        const providerConfig = permissions[key] as ProviderPermissionConfig;
        const subModuleConfig = findPermissionInTree(providerConfig, firstLeafModule);
        if (subModuleConfig?.type === 'specific') {
          void requestSpecificData(key, firstLeafModule);
        }
      }
    } else {
      setActiveSubModule('');

      if (!preview && editableModules.includes(key)) {
        const modulePermConfig = permissions[key] as ModulePermissionConfig;
        if (modulePermConfig?.type === 'specific') {
          void requestSpecificData(key);
        }
      }
    }
  }, [activeKey, moduleTree, editableModules, permissions, requestSpecificData, preview]);

  const tabItems = useMemo(() => {
    return modules.map(module => {
      const config = moduleTree[module];
      const moduleHasSubModules = config?.children && config.children.length > 0;

      return {
        key: module,
        label: moduleTree[module]?.display_name,
        children: moduleHasSubModules
          ? (
            <SubModuleTabs
              module={module}
              activeSubModule={activeSubModule}
              setActiveSubModule={setActiveSubModule}
              permissions={permissions}
              moduleData={moduleData}
              loadSpecificData={requestSpecificData}
              loading={loading}
              pagination={pagination}
              activeKey={activeKey}
              handleTypeChange={handleTypeChange}
              handleAllPermissionChange={handleAllPermissionChange}
              handleSpecificDataChange={handleSpecificDataChange}
              handleTableChange={handleTableChange}
              subModuleMap={subModuleMap}
              moduleTree={moduleTree}
              readOnly={preview}
            />
          )
          : (
            <ModuleContent
              module={module}
              permissions={permissions}
              loading={loading}
              moduleData={moduleData}
              pagination={pagination}
              activeKey={activeKey}
              activeSubModule={activeSubModule}
              handleTypeChange={handleTypeChange}
              handleAllPermissionChange={handleAllPermissionChange}
              handleSpecificDataChange={handleSpecificDataChange}
              handleTableChange={handleTableChange}
              readOnly={preview}
            />
          )
      };
    });
  }, [
    modules,
    moduleTree,
    activeSubModule,
    permissions,
    moduleData,
    loading,
    pagination,
    activeKey,
    subModuleMap,
    handleTypeChange,
    handleAllPermissionChange,
    handleSpecificDataChange,
    handleTableChange,
    preview,
    requestSpecificData
  ]);

  if (moduleConfigLoading && !preview) {
    return (
      <div className="permission-rule-skeleton">
        <Skeleton.Button active size="large" style={{ width: 120, marginRight: 16 }} />
        <Skeleton.Button active size="large" style={{ width: 100, marginRight: 16 }} />
        <Skeleton.Button active size="large" style={{ width: 140 }} />
        <div className="mt-6">
          <Skeleton active paragraph={{ rows: 8 }} />
        </div>
      </div>
    );
  }

  if (modules.length === 0) {
    return <div>{t('system.permission.noAvailableModules')}</div>;
  }

  return (
    <Tabs
      activeKey={activeKey}
      onChange={handleTabChange}
      items={tabItems}
      className="permission-rule-tabs"
    />
  );
};

export default React.memo(PermissionRule);
