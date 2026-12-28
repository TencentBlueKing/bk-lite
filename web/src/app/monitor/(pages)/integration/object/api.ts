import useApiClient from '@/utils/request';
import type { MetricCatalogPage } from '@/app/monitor/api';
import {
  METRIC_CATALOG_PAGE_SIZE,
  readMetricCatalogPage
} from '@/app/monitor/api/fetchMetricCatalogPages';
import {
  MonitorObjectType,
  MonitorObjectItem,
  GetObjectsParams,
  ObjectTypeFormData,
  ObjectFormData,
  ChildObject,
  DisplayColumn,
  PluginOption,
  MetricOption
} from './types';

interface ObjectMetricQuery {
  signal?: AbortSignal;
  page?: number;
  keyword?: string;
  name_in?: string;
}

const normalizeObject = (item: MonitorObjectItem): MonitorObjectItem => ({
  ...item,
  type_id: item.type,
  display_name: item.display_name || item.name
});

const useObjectApi = () => {
  const { get, post, patch, del } = useApiClient();

  // ============ 对象类型 API ============

  // 获取对象类型列表
  const getObjectTypes = async (): Promise<MonitorObjectType[]> => {
    const res = await get('/monitor/api/monitor_object_type/');
    // 显示名称优先级：display_name（国际化） > name（用户输入） > id
    return (res || []).map((item: any) => ({
      ...item,
      name: item.display_name || item.name || item.id
    }));
  };

  // 创建对象类型
  const createObjectType = async (
    data: ObjectTypeFormData
  ): Promise<MonitorObjectType> => {
    // 前端传 id 和 name
    return await post('/monitor/api/monitor_object_type/', {
      id: data.id,
      name: data.name
    });
  };

  // 更新对象类型
  const updateObjectType = async (
    id: string,
    data: Partial<ObjectTypeFormData>
  ): Promise<MonitorObjectType> => {
    // 更新时只传 name
    return await patch(`/monitor/api/monitor_object_type/${id}/`, {
      name: data.name
    });
  };

  // 删除对象类型
  const deleteObjectType = async (id: string): Promise<void> => {
    return await del(`/monitor/api/monitor_object_type/${id}/`);
  };

  // ============ 对象 API ============

  // 获取对象列表
  const getObjects = async (
    params: GetObjectsParams = {},
    signal?: AbortSignal
  ): Promise<{ results: MonitorObjectItem[]; count: number }> => {
    const res = await get('/monitor/api/monitor_object/', {
      params: {
        parent_only: true,
        ...(params.type_id ? { type: params.type_id } : {}),
        ...(params.name ? { name: params.name } : {}),
        ...(params.page ? { page: params.page } : {}),
        ...(params.page_size ? { page_size: params.page_size } : {})
      },
      signal
    });

    // 兼容旧数组接口；分页结果已经包含展示字段。
    if (!Array.isArray(res)) return res;
    const results = res.map(normalizeObject);
    return { results, count: results.length };
  };

  // 获取单个对象详情
  const getObjectDetail = async (
    id: number,
    signal?: AbortSignal
  ): Promise<MonitorObjectItem> => {
    const res = await get(`/monitor/api/monitor_object/${id}/`, { signal });
    return normalizeObject(res);
  };

  // 获取对象的子对象列表
  const getObjectChildren = async (parentId: number): Promise<ChildObject[]> => {
    const res = await get('/monitor/api/monitor_object/', {
      params: { parent: parentId }
    });
    const items = Array.isArray(res) ? res : res?.results || [];
    return items.map((item: MonitorObjectItem) => ({
      id: item.name,
      name: item.display_name || item.name,
      _isExisting: true // 标记为已存在的子对象
    }));
  };

  // 获取子对象原始数据（含真实 id 与 display_fields，用于展示列配置）
  const getObjectChildrenRaw = async (
    parentId: number,
    signal?: AbortSignal
  ): Promise<MonitorObjectItem[]> => {
    const res = await get('/monitor/api/monitor_object/', {
      params: { parent: parentId },
      signal
    });
    const items: MonitorObjectItem[] = Array.isArray(res) ? res : res?.results || [];
    return items.map(normalizeObject);
  };

  // 创建对象（支持同时创建子对象）
  const createObject = async (
    data: ObjectFormData
  ): Promise<MonitorObjectItem> => {
    const postData: Record<string, any> = {
      name: data.name,
      display_name: data.display_name || data.name,
      icon: data.icon || '',
      type: data.type_id,
      description: data.description || '',
      level: 'base',
      is_visible: true
    };
    postData.cleanup_policy = data.cleanup_policy || 'no_cleanup';
    postData.cleanup_timeout_value =
      data.cleanup_timeout_value ?? data.cleanup_timeout_days ?? 1;
    postData.cleanup_timeout_unit = data.cleanup_timeout_unit ?? 'day';

    // 如果有子对象，一并传给后端
    if (data.children && data.children.length > 0) {
      postData.children = data.children.filter((c) => c.id && c.name);
    }

    return await post('/monitor/api/monitor_object/', postData);
  };

  // 更新对象
  const updateObject = async (
    id: number,
    data: Partial<ObjectFormData>
  ): Promise<MonitorObjectItem> => {
    const patchData: Record<string, any> = {};

    if (data.name !== undefined) patchData.name = data.name;
    if (data.display_name !== undefined)
      patchData.display_name = data.display_name;
    if (data.icon !== undefined) patchData.icon = data.icon;
    if (data.type_id !== undefined) patchData.type = data.type_id;
    if (data.description !== undefined)
      patchData.description = data.description;
    if (data.cleanup_policy !== undefined)
      patchData.cleanup_policy = data.cleanup_policy;
    if (data.cleanup_timeout_value !== undefined)
      patchData.cleanup_timeout_value = data.cleanup_timeout_value;
    if (data.cleanup_timeout_unit !== undefined)
      patchData.cleanup_timeout_unit = data.cleanup_timeout_unit;

    // 传递子对象（更新名称或新增）
    if (data.children !== undefined) {
      patchData.children = data.children.filter((c) => c.id && c.name);
    }

    return await patch(`/monitor/api/monitor_object/${id}/`, patchData);
  };

  // 删除对象
  const deleteObject = async (id: number): Promise<void> => {
    return await del(`/monitor/api/monitor_object/${id}/`);
  };

  // 更新对象可见性
  const updateObjectVisibility = async (
    id: number,
    isVisible: boolean
  ): Promise<void> => {
    return await post(`/monitor/api/monitor_object/${id}/visibility/`, {
      is_visible: isVisible
    });
  };

  // 类型和对象排序都按类型提交对象 ID 列表。
  const updateObjectOrder = async (
    orderData: { type: string; object_list: string[] }[]
  ): Promise<void> => {
    return await post('/monitor/api/monitor_object/order/', orderData);
  };

  // 保存对象展示列配置
  const saveDisplayFields = async (
    id: number,
    displayFields: DisplayColumn[]
  ): Promise<DisplayColumn[]> => {
    return await post(`/monitor/api/monitor_object/${id}/display_fields/`, {
      display_fields: displayFields
    });
  };

  // 获取对象绑定的插件（模板）列表
  const getObjectPlugins = async (
    objectId: number,
    signal?: AbortSignal
  ): Promise<PluginOption[]> => {
    return await get('/monitor/api/monitor_plugin/', {
      params: { monitor_object_id: objectId },
      signal,
      metricRequestSlot: true
    });
  };

  // 获取对象指定插件下的指标列表
  const getObjectMetrics = async (
    objectId: number,
    pluginId: number | string,
    query: ObjectMetricQuery = {}
  ): Promise<MetricCatalogPage<MetricOption>> => {
    const response: unknown = await get('/monitor/api/metrics/', {
      params: {
        monitor_object_id: objectId,
        monitor_plugin_id: pluginId,
        page: query.page || 1,
        ...(query.keyword ? { keyword: query.keyword } : {}),
        ...(query.name_in ? { name_in: query.name_in } : {}),
        page_size: METRIC_CATALOG_PAGE_SIZE
      },
      signal: query.signal,
      metricRequestSlot: true
    });
    return readMetricCatalogPage<MetricOption>(response);
  };

  const getMetricVmFields = async (
    metricId: number | string,
    signal?: AbortSignal
  ): Promise<string[]> => {
    return await get(`/monitor/api/metrics/${metricId}/vm-fields/`, { signal, metricRequestSlot: true });
  };

  return {
    // 对象类型
    getObjectTypes,
    createObjectType,
    updateObjectType,
    deleteObjectType,
    // 对象
    getObjects,
    getObjectDetail,
    getObjectChildren,
    getObjectChildrenRaw,
    createObject,
    updateObject,
    deleteObject,
    updateObjectVisibility,
    updateObjectOrder,
    saveDisplayFields,
    getObjectPlugins,
    getObjectMetrics,
    getMetricVmFields
  };
};

export default useObjectApi;
