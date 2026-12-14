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

  const { getGroupDataRule, deleteGroupDataRule } = useRoleApi();

  const fetchDataList = useCallback(async (search?: string) => {
    if (!clientId) return;

    setLoading(true);
    try {
      const params: Record<string, unknown> = { app: clientId, page: currentPage, page_size: pageSize };
      if (search) {
        params.search = search;
      }

      const data = await getGroupDataRule({ params });
      setDataList(data.items);
      setTotal(data.count);
    } catch (error) {
      console.error(`${t('common.fetchFailed')}:`, error);
    } finally {
      setLoading(false);
    }
  }, [clientId, currentPage, pageSize, getGroupDataRule, t]);

  useEffect(() => {
    fetchDataList();
  }, [currentPage, pageSize, clientId]);

  const handleTableChange = useCallback((page: number, size?: number) => {
    setCurrentPage(page);
    if (size) {
      setPageSize(size);
    }
  }, []);

  const handleSearch = useCallback((value: string) => {
    setCurrentPage(1);
    fetchDataList(value);
  }, [fetchDataList]);

  const handleDelete = useCallback(async (data: DataItem, id: string | null) => {
    if (!id) return;

    try {
      await deleteGroupDataRule({
        id: data.id,
        client_id: id
      });
      message.success(t('common.delSuccess'));
      fetchDataList();
    } catch (error) {
      console.error('Failed:', error);
      message.error(t('common.delFailed'));
    }
  }, [deleteGroupDataRule, fetchDataList, t]);

  return {
    dataList,
    loading,
    currentPage,
    pageSize,
    total,
    fetchDataList,
    handleTableChange,
    handleSearch,
    handleDelete
  };
}

interface UseModuleConfigParams {
  clientId: string | null;
}

export function useModuleConfig({ clientId }: UseModuleConfigParams) {
  const [supportedModules, setSupportedModules] = useState<string[]>([]);
  const [moduleConfigLoading, setModuleConfigLoading] = useState(() => Boolean(clientId));
  const [moduleConfigs, setModuleConfigs] = useState<ModuleItem[]>([]);

  const { getAppModules } = useRoleApi();
  const getAppModulesRef = useRef(getAppModules);
  getAppModulesRef.current = getAppModules;
  const loadingForRef = useRef<string | null>(null);
  const loadedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (!clientId) {
      loadingForRef.current = null;
      setModuleConfigLoading(false);
      return;
    }
    if (loadedForRef.current === clientId) {
      return;
    }
    setSupportedModules([]);
    setModuleConfigs([]);
    setModuleConfigLoading(true);
  }, [clientId]);

  const fetchAppModules = useCallback(async () => {
    if (!clientId) {
      return;
    }
    if (loadedForRef.current === clientId || loadingForRef.current === clientId) {
      return;
    }

    const requestClient = clientId;
    loadingForRef.current = requestClient;
    setModuleConfigLoading(true);
    try {
      const modules = await getAppModulesRef.current({ params: { app: requestClient } });
      if (loadingForRef.current !== requestClient) {
        return;
      }
      const list = Array.isArray(modules) ? modules : [];
      setSupportedModules(buildModulesMap(list));
      setModuleConfigs(list);
      loadedForRef.current = requestClient;
    } catch (error) {
      console.error('Failed to fetch app modules:', error);
      if (loadingForRef.current !== requestClient) {
        return;
      }
      setSupportedModules([]);
      setModuleConfigs([]);
    } finally {
      if (loadingForRef.current === requestClient) {
        loadingForRef.current = null;
        setModuleConfigLoading(false);
      }
    }
  }, [clientId]);

  return {
    supportedModules,
    moduleConfigLoading,
    moduleConfigs,
    fetchAppModules
  };
}

interface RuleFormSubmitValues {
  name: string;
  description: string;
  app: string;
  groupId?: string;
  permissionRule: Record<string, unknown>;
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
      const modules = await getAppModules({ params: { app: clientId } });
      const supportedModules = buildModulesMap(Array.isArray(modules) ? modules : []);
      const transformedRules = transformPermissionRulesForApi(
        values.permissionRule || {},
        supportedModules,
      );
      const groupId = String(values.groupId || '');
      const requestData = {
        name: values.name,
        description: values.description || '',
        group_id: groupId,
        group_name: groups.find((group) => String(group.id) === groupId)?.name || '',
        app: clientId,
        rules: transformedRules,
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
