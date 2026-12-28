import useLatestRef from '@/hooks/useLatestRef';
import { useState, useCallback, useEffect, useRef } from 'react';
import { useTranslation } from '@/utils/i18n';
import { useRoleApi } from '@/app/system-manager/api/application';
import type {
  PermissionsState,
  ModulePermissionConfig,
  ProviderPermissionConfig,
  PermissionConfig,
  DataPermission,
  PaginationInfo
} from '@/app/system-manager/types/permission';
import type { ModuleItem } from '@/app/system-manager/constants/application';
import {
  buildSubModulesMap,
  buildEditableModules,
  buildModuleTree
} from '@/app/system-manager/constants/application';
import {
  findPermissionInTree,
  getNestedValue
} from '@/app/system-manager/utils/permissionTreeUtils';

interface UseModuleConfigResult {
  moduleConfig: ModuleItem[];
  subModuleMap: Record<string, string[]>;
  editableModules: string[];
  moduleTree: Record<string, ModuleItem>;
  moduleConfigLoading: boolean;
  fetchModuleConfig: () => Promise<void>;
}

function applyModuleConfig(config: ModuleItem[]) {
  return {
    moduleConfig: config,
    subModuleMap: buildSubModulesMap(config),
    editableModules: buildEditableModules(config),
    moduleTree: buildModuleTree(config),
  };
}

export function useModuleConfig(clientId: string | null, provided?: ModuleItem[], groupId?: string): UseModuleConfigResult {
  const { locale } = useTranslation();
  const catalogKey = clientId ? `${clientId}:${locale}:${groupId || ''}` : null;
  const { getAppModules } = useRoleApi();
  const seeded = provided && provided.length > 0;
  const [moduleConfig, setModuleConfig] = useState<ModuleItem[]>(() => provided ?? []);
  const [subModuleMap, setSubModuleMap] = useState<Record<string, string[]>>(
    () => (seeded ? buildSubModulesMap(provided) : {}),
  );
  const [editableModules, setEditableModules] = useState<string[]>(
    () => (seeded ? buildEditableModules(provided) : []),
  );
  const [moduleTree, setModuleTree] = useState<Record<string, ModuleItem>>(
    () => (seeded ? buildModuleTree(provided) : {}),
  );
  const [moduleConfigLoading, setModuleConfigLoading] = useState(false);

  const getAppModulesRef = useLatestRef(getAppModules);
  const requestedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (provided && provided.length > 0) {
      return;
    }
    requestedForRef.current = null;
    setModuleConfig([]);
    setSubModuleMap({});
    setEditableModules([]);
    setModuleTree({});
  }, [catalogKey, provided]);

  useEffect(() => {
    if (!provided || provided.length === 0) {
      return;
    }
    const next = applyModuleConfig(provided);
    setModuleConfig(next.moduleConfig);
    setSubModuleMap(next.subModuleMap);
    setEditableModules(next.editableModules);
    setModuleTree(next.moduleTree);
  }, [provided]);

  const fetchModuleConfig = useCallback(async () => {
    if (!clientId || !catalogKey || requestedForRef.current === catalogKey) return;
    requestedForRef.current = catalogKey;

    try {
      setModuleConfigLoading(true);
      const params: Record<string, string> = { app: clientId };
      if (clientId === 'cmdb' && groupId) {
        params.group_id = groupId;
      }
      const config = await getAppModulesRef.current({ params });
      const next = applyModuleConfig(Array.isArray(config) ? config : []);
      setModuleConfig(next.moduleConfig);
      setSubModuleMap(next.subModuleMap);
      setEditableModules(next.editableModules);
      setModuleTree(next.moduleTree);
    } catch (error) {
      console.error('Failed to fetch module config:', error);
      setModuleConfig([]);
      setSubModuleMap({});
      setEditableModules([]);
      setModuleTree({});
    } finally {
      setModuleConfigLoading(false);
    }
  }, [catalogKey, clientId, groupId]);

  return {
    moduleConfig,
    subModuleMap,
    editableModules,
    moduleTree,
    moduleConfigLoading,
    fetchModuleConfig
  };
}

interface UsePermissionDataResult {
  loading: Record<string, boolean>;
  loadError: Record<string, boolean>;
  moduleData: Record<string, DataPermission[]>;
  pagination: Record<string, PaginationInfo>;
  loadSpecificData: (module: string, subModule?: string) => Promise<void>;
  handleTableChange: (
    paginationInfo: PaginationInfo,
    filters: unknown,
    sorter: unknown,
    module?: string,
    subModule?: string
  ) => Promise<void>;
  updateModuleDataItem: (module: string, record: DataPermission, subModule?: string) => void;
  resetQueries: () => void;
}

const SERVER_SEARCH_APPS = new Set(['cmdb', 'monitor', 'log', 'job']);

function withQuery(
  params: Record<string, unknown>,
  clientId: string | null,
  query?: string,
) {
  if (clientId && SERVER_SEARCH_APPS.has(clientId) && query) {
    params.query = query;
  }
  return params;
}

function grantsFor(
  permissions: PermissionsState,
  module: string,
  subModule?: string,
): DataPermission[] {
  const modulePermission = permissions[module];
  if (!modulePermission) {
    return [];
  }
  if (subModule) {
    return findPermissionInTree(modulePermission as ProviderPermissionConfig, subModule)?.specificData || [];
  }
  return (modulePermission as ModulePermissionConfig).specificData || [];
}

function matchGrant(grants: DataPermission[], item: DataPermission): DataPermission | undefined {
  return grants.find((grant) => String(grant.id) === String(item.id));
}

export function usePermissionData(
  clientId: string | null,
  permissions: PermissionsState,
  formGroupId?: string,
  onRowsLoaded?: (module: string, subModule: string | undefined, rows: DataPermission[]) => void,
): UsePermissionDataResult {
  const { getAppData } = useRoleApi();
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [loadError, setLoadError] = useState<Record<string, boolean>>({});
  const [moduleData, setModuleData] = useState<Record<string, DataPermission[]>>({});
  const [pagination, setPagination] = useState<Record<string, PaginationInfo>>({});

  const permissionsRef = useLatestRef(permissions);
  const paginationRef = useRef(pagination);
  paginationRef.current = pagination;
  const getAppDataRef = useLatestRef(getAppData);
  const fetchSeq = useRef<Record<string, number>>({});
  const queryGeneration = useRef(0);
  const groupRef = useRef(formGroupId);

  const resetQueries = useCallback(() => {
    queryGeneration.current += 1;
    fetchSeq.current = {};
    setLoading({});
    setLoadError({});
    setModuleData({});
    setPagination({});
    paginationRef.current = {};
  }, []);

  useEffect(() => {
    if (groupRef.current === formGroupId) {
      return;
    }
    groupRef.current = formGroupId;
    resetQueries();
  }, [formGroupId, resetQueries]);

  const loadSpecificData = useCallback(async (module: string, subModule?: string) => {
    if (formGroupId === undefined || formGroupId === null || formGroupId === '') {
      return;
    }

    const dataKey = subModule ? `${module}_${subModule}` : module;
    const seq = (fetchSeq.current[dataKey] || 0) + 1;
    fetchSeq.current[dataKey] = seq;
    const generation = queryGeneration.current;

    try {
      setLoading(prev => ({ ...prev, [dataKey]: true }));
      setLoadError(prev => ({ ...prev, [dataKey]: false }));

      const previous = paginationRef.current[dataKey] || { current: 1, pageSize: 10, total: 0 };
      const paginationInfo = { ...previous, current: 1, query: '' };
      paginationRef.current = { ...paginationRef.current, [dataKey]: paginationInfo };

      const params = withQuery({
        app: clientId,
        module,
        child_module: subModule || '',
        page: paginationInfo.current,
        page_size: paginationInfo.pageSize,
        group_id: formGroupId
      }, clientId, paginationInfo.query);

      const data = await getAppDataRef.current({ params });
      if (generation !== queryGeneration.current || fetchSeq.current[dataKey] !== seq) {
        return;
      }
      const grants = grantsFor(permissionsRef.current, module, subModule);

      const formattedData = data.items.map((item: DataPermission) => {
        const currentPermission = matchGrant(grants, item);

        return {
          ...item,
          view: currentPermission?.view ?? false,
          operate: currentPermission?.operate ?? false
        };
      });

      setLoadError(prev => ({ ...prev, [dataKey]: false }));
      setModuleData(prev => ({
        ...prev,
        [dataKey]: formattedData
      }));

      setPagination(prev => ({
        ...prev,
        [dataKey]: {
          ...paginationInfo,
          total: data.count
        }
      }));
      onRowsLoaded?.(module, subModule, formattedData);
    } catch (error) {
      console.error('Failed to load specific data:', error);
      if (generation === queryGeneration.current && fetchSeq.current[dataKey] === seq) {
        setLoadError(prev => ({ ...prev, [dataKey]: true }));
        setModuleData(prev => ({ ...prev, [dataKey]: [] }));
      }
    } finally {
      if (generation === queryGeneration.current && fetchSeq.current[dataKey] === seq) {
        setLoading(prev => ({ ...prev, [dataKey]: false }));
      }
    }
  }, [clientId, formGroupId, onRowsLoaded]);

  const handleTableChange = useCallback(async (
    paginationInfo: PaginationInfo,
    _filters: unknown,
    _sorter: unknown,
    module?: string,
    subModule?: string
  ) => {
    if (!module) return;
    if (formGroupId === undefined || formGroupId === null || formGroupId === '') {
      return;
    }

    const dataKey = subModule ? `${module}_${subModule}` : module;
    const seq = (fetchSeq.current[dataKey] || 0) + 1;
    fetchSeq.current[dataKey] = seq;
    const generation = queryGeneration.current;

    setPagination(prev => ({
      ...prev,
      [dataKey]: {
        current: paginationInfo.current,
        pageSize: paginationInfo.pageSize,
        total: prev[dataKey]?.total || 0,
        query: paginationInfo.query,
      }
    }));

    try {
      setLoading(prev => ({ ...prev, [dataKey]: true }));

      const params = withQuery({
        app: clientId,
        module,
        child_module: subModule || '',
        page: paginationInfo.current,
        page_size: paginationInfo.pageSize,
        group_id: formGroupId
      }, clientId, paginationInfo.query);

      const data = await getAppDataRef.current({ params });
      if (generation !== queryGeneration.current || fetchSeq.current[dataKey] !== seq) {
        return;
      }
      const grants = grantsFor(permissionsRef.current, module, subModule);

      const formattedData = data.items.map((item: DataPermission) => {
        const currentPermission = matchGrant(grants, item);

        return {
          ...item,
          view: currentPermission?.view ?? false,
          operate: currentPermission?.operate ?? false
        };
      });

      setLoadError(prev => ({ ...prev, [dataKey]: false }));
      setModuleData(prev => ({
        ...prev,
        [dataKey]: formattedData
      }));
      setPagination(prev => ({
        ...prev,
        [dataKey]: {
          current: paginationInfo.current,
          pageSize: paginationInfo.pageSize,
          total: data.count,
          query: paginationInfo.query,
        }
      }));
      onRowsLoaded?.(module, subModule, formattedData);
    } catch (error) {
      console.error('Failed to load specific data:', error);
      if (generation === queryGeneration.current && fetchSeq.current[dataKey] === seq) {
        setLoadError(prev => ({ ...prev, [dataKey]: true }));
        setModuleData(prev => ({ ...prev, [dataKey]: [] }));
      }
    } finally {
      if (generation === queryGeneration.current && fetchSeq.current[dataKey] === seq) {
        setLoading(prev => ({ ...prev, [dataKey]: false }));
      }
    }
  }, [clientId, formGroupId, onRowsLoaded]);

  const updateModuleDataItem = useCallback((
    module: string,
    record: DataPermission,
    subModule?: string
  ) => {
    const dataKey = subModule ? `${module}_${subModule}` : module;
    setModuleData(prev => {
      const currentData = prev[dataKey];
      if (!currentData) return prev;
      const newData = currentData.map(item =>
        item.id === record.id ? { ...item, view: record.view, operate: record.operate } : item
      );
      return { ...prev, [dataKey]: newData };
    });
  }, []);

  return {
    loading,
    loadError,
    moduleData,
    pagination,
    loadSpecificData,
    handleTableChange,
    updateModuleDataItem,
    resetQueries,
  };
}

interface BuildInitialPermissionsParams {
  moduleList: string[];
  hasValue: boolean;
  value: Record<string, unknown>;
  moduleTree: Record<string, ModuleItem>;
}

export function buildInitialPermissions({
  moduleList,
  hasValue,
  value,
  moduleTree
}: BuildInitialPermissionsParams): PermissionsState {
  const initialPermissions: PermissionsState = {};

  moduleList.forEach(module => {
    const config = moduleTree[module];

    if (!config) {
      initialPermissions[module] = createFlatModulePermission(hasValue, value, module);
      return;
    }

    if (config.children && config.children.length > 0) {
      const providerConfig: ProviderPermissionConfig = {};

      const buildNestedPermissions = (
        children: ModuleItem[],
        currentPath: string[] = [],
        parentConfig: ProviderPermissionConfig = providerConfig
      ) => {
        children.forEach(child => {
          const childPath = [...currentPath, child.name];

          if (!child.children || child.children.length === 0) {
            const valueConfig = hasValue && getNestedValue(value, [module, ...childPath]);
            parentConfig[child.name] = createLeafPermission(valueConfig as PermissionConfig | undefined);
          } else {
            parentConfig[child.name] = {};
            buildNestedPermissions(child.children, childPath, parentConfig[child.name] as ProviderPermissionConfig);
          }
        });
      };

      buildNestedPermissions(config.children);
      initialPermissions[module] = providerConfig;
    } else {
      initialPermissions[module] = createFlatModulePermission(hasValue, value, module);
    }
  });

  return initialPermissions;
}

function createFlatModulePermission(
  hasValue: boolean,
  value: Record<string, unknown>,
  module: string
): ModulePermissionConfig {
  const moduleValue = value[module] as ModulePermissionConfig | undefined;
  return {
    type: 'specific',
    allEnabled: Boolean(hasValue && moduleValue?.allEnabled),
    allPermissions: {
      view: hasValue && moduleValue?.allPermissions?.view !== undefined
        ? moduleValue.allPermissions.view
        : true,
      operate: hasValue && moduleValue?.allPermissions?.operate !== undefined
        ? moduleValue.allPermissions.operate
        : false
    },
    specificData: hasValue && moduleValue?.specificData
      ? moduleValue.specificData.map((item: DataPermission) => ({
        ...item,
        operate: item.operate === true
      }))
      : [],
    conditionData: hasValue && moduleValue?.conditionData
      ? moduleValue.conditionData
      : [],
  };
}

function createLeafPermission(valueConfig: PermissionConfig | undefined): PermissionConfig {
  return {
    type: 'specific',
    allEnabled: Boolean(valueConfig?.allEnabled),
    allPermissions: {
      view: valueConfig?.allPermissions?.view !== undefined
        ? valueConfig.allPermissions.view
        : true,
      operate: valueConfig?.allPermissions?.operate !== undefined
        ? valueConfig.allPermissions.operate
        : false
    },
    specificData: valueConfig?.specificData
      ? valueConfig.specificData.map((item: DataPermission) => ({
        ...item,
        operate: item.operate === true
      }))
      : [],
    conditionData: valueConfig?.conditionData || [],
  };
}
