import { useState, useEffect, useCallback, useRef } from 'react';
import { message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useUserInfoContext } from '@/context/userInfo';
import { buildModulesMap } from '@/app/system-manager/constants/application';
import { useRoleApi } from '@/app/system-manager/api/application';
import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { DataItem } from '@/app/system-manager/types/permission';
import { transformPermissionRulesForApi } from '@/app/system-manager/utils/permissionTreeUtils';

interface UseDataListParams {
  clientId: string | null;
}

export function useDataList({ clientId }: UseDataListParams) {
  const { t } = useTranslation();
  const [dataList, setDataList] = useState<DataItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState('');
  const [groupId, setGroupId] = useState('');
  const [filtersClientId, setFiltersClientId] = useState(clientId);
  if (filtersClientId !== clientId) {
    setFiltersClientId(clientId);
    setSearch('');
    setGroupId('');
    setCurrentPage(1);
    setDataList([]);
    setTotal(0);
  }

  const { getGroupDataRule, deleteGroupDataRule } = useRoleApi();
  const getGroupDataRuleRef = useRef(getGroupDataRule);
  getGroupDataRuleRef.current = getGroupDataRule;
  const deleteGroupDataRuleRef = useRef(deleteGroupDataRule);
  deleteGroupDataRuleRef.current = deleteGroupDataRule;
  const tRef = useRef(t);
  tRef.current = t;
  const fetchSeqRef = useRef(0);

  const fetchDataList = useCallback(async () => {
    if (!clientId) return;

    const seq = fetchSeqRef.current + 1;
    fetchSeqRef.current = seq;
    setLoading(true);
    try {
      const params: Record<string, unknown> = { app: clientId, page: currentPage, page_size: pageSize };
      if (search) {
        params.search = search;
      }
      if (groupId) {
        params.group_id = groupId;
      }

      const data = await getGroupDataRuleRef.current({ params });
      if (seq !== fetchSeqRef.current) {
        return;
      }
      setDataList(Array.isArray(data?.items) ? data.items : []);
      setTotal(Number(data?.count) || 0);
    } catch (error) {
      if (seq !== fetchSeqRef.current) {
        return;
      }
      console.error(`${tRef.current('common.fetchFailed')}:`, error);
      setDataList([]);
      setTotal(0);
    } finally {
      if (seq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, [clientId, currentPage, pageSize, search, groupId]);

  useEffect(() => {
    fetchDataList();
  }, [fetchDataList]);

  const handleTableChange = useCallback((page: number, size?: number) => {
    setCurrentPage(page);
    if (size) {
      setPageSize(size);
    }
  }, []);

  const handleSearch = useCallback((value: string) => {
    setCurrentPage(1);
    setSearch(value);
  }, []);

  const handleGroupFilter = useCallback((value: string) => {
    setCurrentPage(1);
    setGroupId(value);
  }, []);

  const handleDelete = useCallback(async (data: DataItem, id: string | null) => {
    if (!id) return;

    try {
      await deleteGroupDataRuleRef.current({
        id: data.id,
        client_id: id
      });
      message.success(tRef.current('common.delSuccess'));
      fetchDataList();
    } catch (error) {
      console.error('Failed:', error);
      message.error(tRef.current('common.delFailed'));
    }
  }, [fetchDataList]);

  return {
    dataList,
    loading,
    currentPage,
    pageSize,
    total,
    search,
    groupId,
    fetchDataList,
    handleTableChange,
    handleSearch,
    handleGroupFilter,
    handleDelete
  };
}

interface UseModuleConfigParams {
  clientId: string | null;
  suppressErrorNotification?: boolean;
  groupId?: string;
}

export function useModuleConfig({ clientId, suppressErrorNotification = false, groupId }: UseModuleConfigParams) {
  const { locale } = useTranslation();
  const catalogKey = clientId ? `${clientId}:${locale}:${groupId || ''}` : null;
  const [supportedModules, setSupportedModules] = useState<string[]>([]);
  const [moduleConfigLoading, setModuleConfigLoading] = useState(() => Boolean(clientId));
  const [moduleConfigs, setModuleConfigs] = useState<ModuleItem[]>([]);
  const [moduleConfigError, setModuleConfigError] = useState(false);

  const { getAppModules } = useRoleApi();
  const getAppModulesRef = useRef(getAppModules);
  getAppModulesRef.current = getAppModules;
  const loadingForRef = useRef<string | null>(null);
  const loadedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (!catalogKey) {
      loadingForRef.current = null;
      setModuleConfigLoading(false);
      return;
    }
    if (loadedForRef.current === catalogKey) {
      return;
    }
    loadedForRef.current = null;
    setSupportedModules([]);
    setModuleConfigs([]);
    setModuleConfigError(false);
    setModuleConfigLoading(true);
  }, [catalogKey]);

  const fetchAppModules = useCallback(async () => {
    if (!clientId || !catalogKey) {
      return;
    }
    if (loadedForRef.current === catalogKey || loadingForRef.current === catalogKey) {
      return;
    }

    const requestClient = clientId;
    const requestKey = catalogKey;
    loadingForRef.current = requestKey;
    setModuleConfigLoading(true);
    try {
      const modules = await getAppModulesRef.current({
        params: requestClient === 'cmdb' && groupId ? { app: requestClient, group_id: groupId } : { app: requestClient },
        ...(suppressErrorNotification ? { suppressErrorNotification: true } : {}),
      });
      if (loadingForRef.current !== requestKey) {
        return;
      }
      if (!Array.isArray(modules)) {
        setSupportedModules([]);
        setModuleConfigs([]);
        setModuleConfigError(true);
        loadedForRef.current = null;
        return;
      }
      setSupportedModules(buildModulesMap(modules));
      setModuleConfigs(modules);
      setModuleConfigError(false);
      loadedForRef.current = requestKey;
    } catch (error) {
      console.error('Failed to fetch app modules:', error);
      if (loadingForRef.current !== requestKey) {
        return;
      }
      setSupportedModules([]);
      setModuleConfigs([]);
      setModuleConfigError(true);
    } finally {
      if (loadingForRef.current === requestKey) {
        loadingForRef.current = null;
        setModuleConfigLoading(false);
      }
    }
  }, [catalogKey, clientId, groupId, suppressErrorNotification]);

  return {
    supportedModules,
    moduleConfigLoading,
    moduleConfigs,
    moduleConfigError,
    fetchAppModules
  };
}

export interface RuleFormSubmitValues {
  name: string;
  description: string;
  app: string;
  groupId?: string;
  permissionRule: Record<string, unknown>;
  permissionsUnchanged?: boolean;
}

// Omitting rules on PUT preserves the stored document, including missing legacy types.
export async function buildRuleFields(
  values: RuleFormSubmitValues,
  app: string | null,
  groupId: string,
  original: DataItem | null,
  getAppModules: ReturnType<typeof useRoleApi>['getAppModules'],
) {
  if (original && values.permissionsUnchanged && app === values.app && groupId === String(original.group_id)) {
    return {};
  }
  const catalog = await getAppModules({
    params: app === 'cmdb' && groupId ? { app, group_id: groupId } : { app },
    suppressErrorNotification: true,
  });
  if (!Array.isArray(catalog) || catalog.length === 0) {
    throw new Error('resource catalog is unavailable');
  }
  return { rules: transformPermissionRulesForApi(values.permissionRule || {}, buildModulesMap(catalog)) };
}

interface UseDataModalParams {
  clientId: string | null;
  fetchDataList: () => Promise<void>;
}

export function useDataModal({
  clientId,
  fetchDataList,
}: UseDataModalParams) {
  const { t } = useTranslation();
  const { groups } = useUserInfoContext();

  const [dataModalOpen, setDataModalOpen] = useState(false);
  const [selectedData, setSelectedData] = useState<DataItem | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const [modalLoading, setModalLoading] = useState(false);

  const { addGroupDataRule, updateGroupDataRule, getAppModules } = useRoleApi();
  const defaultGroupId = groups[0]?.id != null ? String(groups[0].id) : '';

  const showDataModal = useCallback((data: DataItem | null = null) => {
    setIsEditing(!!data);
    setSelectedData(data);
    setDataModalOpen(true);
  }, []);

  const handleDataModalSubmit = useCallback(async (values: RuleFormSubmitValues) => {
    try {
      setModalLoading(true);
      const groupId = String(values.groupId || '');
      const requestData = {
        name: values.name,
        description: values.description || '',
        group_id: groupId,
        group_name: groups.find((group) => String(group.id) === groupId)?.name || '',
        app: clientId,
        ...await buildRuleFields(values, clientId, groupId, isEditing ? selectedData : null, getAppModules),
      };

      if (isEditing && selectedData) {
        await updateGroupDataRule({
          id: selectedData.id,
          ...requestData,
        });
        message.success(t('common.updateSuccess'));
      } else {
        await addGroupDataRule(requestData);
        message.success(t('common.addSuccess'));
      }

      fetchDataList();
      setDataModalOpen(false);
    } catch (error) {
      console.error('Form submission failed:', error);
      message.error(isEditing ? t('common.updateFail') : t('common.addFail'));
    } finally {
      setModalLoading(false);
    }
  }, [
    addGroupDataRule,
    clientId,
    fetchDataList,
    getAppModules,
    groups,
    isEditing,
    selectedData,
    t,
    updateGroupDataRule,
  ]);

  const handleModalCancel = useCallback(() => {
    setDataModalOpen(false);
  }, []);

  return {
    dataModalOpen,
    selectedData,
    isEditing,
    modalLoading,
    defaultGroupId,
    showDataModal,
    handleDataModalSubmit,
    handleModalCancel,
  };
}
